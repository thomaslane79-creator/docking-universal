"""A durable queue of screens using existing approved protocols."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from docking_universal_bundle import CONTROL_VALIDATED, protocol_type

from ..application import ActiveStageError
from ..models import CompletionStatus, JobStatus
from ..protocol_finalization import sha256
from ..runtime_setup import atomic_json
from .batch_receptors import approved_protocol, sources
from .screening import read_protocol_record


QUEUE_FILE = ".batch-screening-queue.json"
IN_FLIGHT = {"starting", "running", "stopping"}
PENDING = IN_FLIGHT | {"queued"}
RETRYABLE = {"cancelled", "failed"}


class BatchScreeningQueue:
    """Only the serialized application host may change the queue."""

    def __init__(self, store, runner, launch):
        self.store = store
        self.runner = runner
        self.launch = launch
        self.path = store.root / QUEUE_FILE
        self._batches = None
        self.parallel_cpu = False
        self.paused = False
        self.error = None

    @property
    def batches(self):
        if self._batches is None:
            record = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {
                "version": 1, "batches": [],
            }
            if not isinstance(record, dict) or record.get("version") != 1 or not isinstance(record.get("batches"), list):
                raise ValueError("The saved batch screening queue has an unsupported format.")
            self._batches = record["batches"]
            # Reopening the app must not silently start additional docking.
            self.paused = any(job["status"] in PENDING for _, job in self._jobs())
        return self._batches

    def _write(self):
        atomic_json(self.path, {"version": 1, "batches": self.batches})

    def _jobs(self):
        for batch in self.batches:
            for job in batch["jobs"]:
                yield batch, job

    @staticmethod
    def _protocol(state):
        artifact = approved_protocol(state)
        if artifact is None:
            raise ValueError(f"{state.name} needs a finalized, approved protocol.")
        return artifact

    def sources(self):
        return sources(self.store)

    def plan(self, payload):
        from .gnina import find_gnina, resolve_pose_ranking
        from .ligand_library import selected_library_records

        required = {"study_ids", "ligand_source", "ligand_selection", "output_directory"}
        if not required <= payload.keys() or payload.keys() - required - {"protocol_choices"}:
            raise ValueError("A batch uses approved studies, selected ligands, and an output folder.")
        study_ids = payload["study_ids"]
        if (not isinstance(study_ids, list) or not study_ids
                or any(not isinstance(value, str) for value in study_ids)
                or len(set(study_ids)) != len(study_ids)):
            raise ValueError("Select one or more distinct receptor studies.")
        chosen_protocols = payload.get("protocol_choices")
        if chosen_protocols is not None and (not isinstance(chosen_protocols, dict)
                or set(chosen_protocols) != set(study_ids)
                or any(not isinstance(value, str) or not value for value in chosen_protocols.values())):
            raise ValueError("Choose an approved docking protocol for each selected receptor.")
        if any(not isinstance(payload[key], str) or not payload[key].strip()
               for key in ("ligand_source", "output_directory")):
            raise ValueError("Choose a ligand library and an output folder.")
        source = Path(payload["ligand_source"]).expanduser().resolve()
        output = Path(payload["output_directory"]).expanduser().resolve()
        if not output.is_dir():
            raise ValueError("Choose an existing parent folder for the batch outputs.")
        selection = payload["ligand_selection"]
        _, records = selected_library_records(source, selection)
        compounds = [{"id": row["record_id"], "name": row.get("display_name_override", row["name"])}
                     for row, _ in records]
        receptors = {}
        gnina_available = find_gnina() is not None
        for study_id in study_ids:
            state = self.store.load(study_id)
            artifact = self._protocol(state)
            if chosen_protocols is not None and chosen_protocols[study_id] != artifact.sha256:
                raise ValueError(f"The selected protocol for {state.name} changed. Refresh the receptor list and choose it again.")
            if sha256(artifact.path) != artifact.sha256:
                raise ValueError(f"The approved protocol for {state.name} changed on disk.")
            protocol = read_protocol_record(artifact.path)
            kind = protocol_type(protocol)
            engine = protocol.get("engine", "")
            parameters = protocol.get("parameters") or {}
            locked = protocol.get("locked_inputs") or {}
            boxes = locked.get("boxes") or [locked.get("box")]
            ranking = resolve_pose_ranking("auto", engine, "representatives",
                                           gnina_available=gnina_available, boltz_available=False)
            receptors[study_id] = {"name": state.name, "target": protocol.get("target") or state.name,
                                   "path": str(Path(artifact.path).resolve()), "sha256": artifact.sha256,
                                   "engine": engine, "protocol_type": kind, "pose_ranking": ranking,
                                   "starts": parameters.get("conformers_per_state"),
                                   "seeds": parameters.get("seeds") or [], "regions": sum(bool(box) for box in boxes),
                                   "exploratory": kind != CONTROL_VALIDATED}
        plan = {"receptors": receptors, "compounds": compounds, "source": str(source),
                "selection": selection, "output_directory": str(output)}
        digest = hashlib.sha256(json.dumps(plan, sort_keys=True).encode("utf-8")).hexdigest()
        return {**plan, "review_sha256": digest, "job_count": len(receptors) * len(compounds)}

    def enqueue(self, payload, request_id):
        for batch in self.batches:
            if batch["request_id"] == request_id:
                return {"id": batch["id"], "job_count": len(batch["jobs"]), "output": batch["output"]}
        fields = dict(payload)
        reviewed = fields.pop("review_sha256", None)
        exploratory_approved = fields.pop("exploratory_use_approved", False)
        if type(exploratory_approved) is not bool:
            raise ValueError("Exploratory use requires a reviewed approval.")
        plan = self.plan(fields)
        if reviewed != plan["review_sha256"]:
            raise ValueError("The batch inputs changed. Preview the protocols and compounds again.")
        if any(receptor["exploratory"] for receptor in plan["receptors"].values()) and exploratory_approved is not True:
            raise ValueError("Approve exploratory use for the listed protocols before queueing.")
        batch_id = f"batch-{uuid4().hex}"
        output = Path(plan["output_directory"]) / batch_id
        jobs = []
        for receptor_index, study_id in enumerate(plan["receptors"], 1):
            for compound_index, compound in enumerate(plan["compounds"], 1):
                jobs.append({"id": f"{batch_id}-{receptor_index}-{compound_index}",
                             "study_id": study_id, "compound_id": compound["id"],
                             "compound": compound["name"], "status": "queued",
                             "output": str(output / f"receptor-{receptor_index:03d}" / f"compound-{compound_index:05d}")})
        batch = {"id": batch_id, "request_id": request_id, "output": str(output), "jobs": jobs,
                 "source": plan["source"], "selection": plan["selection"], "receptors": plan["receptors"],
                 "exploratory_use_approved": exploratory_approved is True}
        self._append_batch(batch)
        return {"id": batch_id, "job_count": len(jobs), "output": str(output)}

    def _append_batch(self, batch):
        self.batches.append(batch)
        try:
            self._write()
        except OSError:
            self.batches.pop()
            raise

    def retry(self, job_id, request_id):
        for batch in self.batches:
            if batch["request_id"] == request_id:
                previous = next((job for job in batch["jobs"] if job.get("retry_of") == job_id), None)
                if previous is None:
                    raise ValueError("This queue request was already used.")
                return previous
        original = next(((batch, job) for batch, job in self._jobs() if job["id"] == job_id), None)
        if original is None or original[1]["status"] not in RETRYABLE:
            raise ValueError("Select a stopped or failed job to retry.")
        batch, job = original
        original_id = job.get("original_job_id", job["id"])
        attempts = [item for _, item in self._jobs() if item.get("original_job_id", item["id"]) == original_id]
        if any(attempt["status"] in PENDING for attempt in attempts):
            raise ValueError("A retry for this job is already in the queue.")
        receptor = batch["receptors"][job["study_id"]]
        self._verify_approved_protocol(self.store.load(job["study_id"]), receptor)
        retry_id = f"batch-{uuid4().hex}"
        output = Path(batch["output"]).parent / retry_id
        retry = {key: job[key] for key in ("study_id", "compound_id", "compound")}
        retry.update(id=f"{retry_id}-1-1", status="queued", output=str(output / "receptor-001" / "compound-00001"),
                     attempt=max(item.get("attempt", 1) for item in attempts) + 1,
                     original_job_id=original_id, retry_of=job["id"])
        self._append_batch({
            "id": retry_id, "request_id": request_id, "output": str(output), "jobs": [retry],
            "source": batch["source"], "selection": batch["selection"],
            "receptors": {job["study_id"]: receptor},
            "exploratory_use_approved": batch["exploratory_use_approved"],
        })
        return retry

    def status(self):
        rows = []
        pending_retries = {job["original_job_id"] for _, job in self._jobs()
                           if "original_job_id" in job and job["status"] in PENDING}
        for batch, job in self._jobs():
            receptor = batch["receptors"][job["study_id"]]
            row = {**job, "receptor": receptor["name"], "engine": receptor["engine"],
                   "can_retry": job["status"] in RETRYABLE
                   and job.get("original_job_id", job["id"]) not in pending_retries}
            if job["status"] in IN_FLIGHT:
                _, current = self._retained_job(job)
                if current:
                    row.update(progress=current.progress, completed=current.progress_completed,
                               total=current.progress_total, message=current.progress_message)
            rows.append(row)
        return {"paused": self.paused, "rows": rows, "error": self.error, "parallel_cpu": self.parallel_cpu}

    def _retained_job(self, job):
        try:
            state = self.store.load(job["study_id"])
        except FileNotFoundError:
            return None, None
        return state, next((entry for entry in reversed(state.jobs) if entry.request_id == job["id"]), None)

    def stop(self, job_id):
        job = next((item for _, item in self._jobs() if item["id"] == job_id), None)
        if job is None:
            raise ValueError("Select a job in the batch queue.")
        if job["status"] == "queued":
            job["status"] = "cancelled"
        elif job["status"] in {"starting", "running"}:
            state, current = self._retained_job(job)
            if (current is None or state.active_job is not current
                    or not self.runner.cancel(job["study_id"])):
                raise ValueError("This job is no longer running.")
            job["status"] = "stopping"
        else:
            raise ValueError("This job has already stopped or finished.")
        self._write()

    def _verify_approved_protocol(self, state, reviewed):
        artifact = self._protocol(state)
        if (artifact.sha256 != reviewed["sha256"] or str(Path(artifact.path).resolve()) != reviewed["path"]
                or sha256(artifact.path) != reviewed["sha256"]):
            raise ValueError("The approved receptor protocol changed after this batch was queued.")

    def stop_running_for_exit(self):
        changed = False
        for _, job in self._jobs():
            if job["status"] in {"starting", "running"} and self.runner.cancel(job["study_id"]):
                job["status"] = "stopping"
                changed = True
        self.paused = True
        if changed:
            self._write()

    def tick(self):
        active = []
        updated = False
        for _, job in self._jobs():
            if job["status"] not in IN_FLIGHT:
                continue
            if self.runner.has_live_worker(job["study_id"]):
                active.append(job)
                continue
            state, retained = self._retained_job(job)
            if retained is None or retained.status in {JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.WAITING_FOR_DECISION}:
                job.update(status="interrupted", error="The scientific worker ended before the queue received a result.")
            elif retained.status == JobStatus.COMPLETED and (
                    state.workflow_data.get("latest_screening_output") != job["output"]
                    or state.completion_status == CompletionStatus.FAILED):
                job.update(status="failed", error="Screening exited before its outputs could be registered.")
            else:
                job.update(status=retained.status.value, error=retained.error, job_id=retained.id,
                           progress=retained.progress, completed=retained.progress_completed,
                           total=retained.progress_total)
            updated = True
        if updated:
            self._write()
        if self.paused or len(active) >= (2 if self.parallel_cpu else 1):
            return
        if active and not all(job.get("parallel_cpu") for job in active):
            return
        active_studies = frozenset(job["study_id"] for job in active)
        for batch, job in self._jobs():
            if job["status"] != "queued":
                continue
            reviewed = batch["receptors"][job["study_id"]]
            parallel_cpu = self.parallel_cpu and reviewed["engine"] == "vina" and reviewed["pose_ranking"] in {"engine", "gnina"}
            if active and not parallel_cpu:
                return
            if job["study_id"] not in active_studies:
                self._launch_job(batch, job, reviewed, active_studies, parallel_cpu)
                return

    def _launch_job(self, batch, job, reviewed, active_studies, parallel_cpu):
        try:
            self.runner._assert_no_active_stage(active_studies)
        except ActiveStageError:
            return
        try:
            state = self.store.load(job["study_id"])
            self._verify_approved_protocol(state, reviewed)
            if Path(job["output"]).exists():
                raise ValueError("The job output folder already exists.")
            selection = dict(batch["selection"])
            selection["record_ids"] = [job["compound_id"]]
            if "name_overrides" in selection:
                selection["name_overrides"] = {key: value for key, value in selection["name_overrides"].items()
                                               if key == job["compound_id"]}
            payload = {"ligand_source": batch["source"], "ligand_selection": selection,
                       "output_directory": job["output"], "pose_ranking": reviewed["pose_ranking"],
                       "exploratory_use_approved": batch["exploratory_use_approved"]}
            job.update(status="starting", parallel_cpu=parallel_cpu)
            self._write()
            result = self.launch(job["study_id"], payload, job["id"], state.revision,
                                 active_studies=active_studies, parallel_cpu=parallel_cpu)
            job.update(status="running", job_id=result["job_id"])
        except (OSError, ValueError, RuntimeError) as exc:
            if not self.runner.has_live_worker(job["study_id"]):
                job.update(status="failed", error=str(exc))
        self._write()
