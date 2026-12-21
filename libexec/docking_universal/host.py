"""Serialized, versioned application host for desktop and CLI clients."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import IO, Any
from uuid import uuid4

from .file_lock import acquire as acquire_file_lock, release as release_file_lock

from .application import StudyController
from .models import JobStatus, PocketCandidate, record_to_dict, utc_now
from .orchestration import ProtocolWorkflowRunner
from .state import JsonStudyStore, RevisionConflictError
from .viewer.messages import Command, Response


class HostAlreadyRunning(RuntimeError):
    pass


class ApplicationHostLease:
    """Exclusive process lease; windows connect to one authoritative host."""

    def __init__(self, root: Path | str):
        self.path = Path(root) / ".application-host.lock"
        self.handle: IO[str] | None = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+")
        try:
            acquire_file_lock(handle, blocking=False)
        except BlockingIOError as exc:
            handle.close()
            raise HostAlreadyRunning("Another Docking Universal application host owns this workspace") from exc
        except BaseException:
            handle.close()
            raise
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "acquired_at": utc_now()}) + "\n")
        handle.flush()
        self.handle = handle

    def release(self) -> None:
        if self.handle is None:
            return
        release_file_lock(self.handle)
        self.handle.close()
        self.handle = None

    def __enter__(self) -> "ApplicationHostLease":
        self.acquire()
        return self

    def __exit__(self, *_error: object) -> None:
        self.release()


class CommandDispatcher:
    """Apply a small command whitelist under one serialized mutation lock."""

    MUTATIONS = {
        "create_study", "remove_study", "start_pocket_review", "resolve_decision", "reopen_site_review",
        "restart_study_setup", "discard_unsaved_study",
        "start_receptor_preparation", "retry_site_exploration", "retry_recorded_stage", "start_protocol_finalization", "start_screening",
        "start_control_validation",
        "prepare_reviewed_receptor",
        "prepare_receptor_changes",
        "review_site_reference",
        "apply_site_expansion",
        "start_pose_interaction",
        "cancel_active_job", "stop_pdb_evidence_search",
        "import_protocol_bundle",
        "batch_screening_enqueue", "batch_screening_stop", "batch_screening_retry", "batch_screening_pause",
        "batch_screening_create_receptor", "batch_screening_parallelism", "batch_screening_stop_running",
    }

    def __init__(
        self,
        controller: StudyController,
        session_id: str | None = None,
        preparation_executable: Path | str | None = None,
        *, workflow_guard=None,
    ):
        self.controller = controller
        self.workflow_guard = workflow_guard
        self.session_id = session_id or f"session-{uuid4().hex}"
        self._lock = threading.RLock()
        self._responses: dict[str, Response] = {}
        self.workflow_runner = (
            ProtocolWorkflowRunner(controller, preparation_executable)
            if preparation_executable is not None else None
        )
        self.batch_queue = None
        self._batch_stop = threading.Event()
        self._batch_thread = None
        if self.workflow_runner:
            from .services.batch_screening import BatchScreeningQueue
            self.batch_queue = BatchScreeningQueue(controller.store, self.workflow_runner, self._launch_batch_screen)

    def dispatch(self, command: Command) -> Response:
        if command.session_id != self.session_id:
            return Response(command.request_id, "rejected", error="Stale or unknown application session")
        with self._lock:
            if command.request_id in self._responses:
                prior = self._responses[command.request_id]
                return Response(prior.request_id, "replayed", prior.revision, prior.result)
            try:
                response = self._apply(command)
            except (KeyError, ValueError, RuntimeError, FileNotFoundError) as exc:
                revision = self._revision_if_available(command.study_id)
                response = Response(command.request_id, "rejected", revision, error=str(exc))
            if command.operation in self.MUTATIONS and response.status == "applied":
                self._responses[command.request_id] = response
            return response

    def shutdown(self) -> None:
        self._batch_stop.set()
        if self._batch_thread:
            self._batch_thread.join(timeout=2)
        if self.workflow_runner is not None:
            self.workflow_runner.shutdown()

    def _launch_batch_screen(self, study_id, payload, request_id, revision, *, active_studies, parallel_cpu):
        command = Command(study_id, self.session_id, request_id, "start_screening", payload, revision)
        return self._apply(command, parallel_batch_studies=active_studies, parallel_batch_cpu=parallel_cpu).result

    def start_batch_worker(self) -> None:
        if self.batch_queue is None or self._batch_thread is not None:
            return

        def work():
            while not self._batch_stop.wait(.75):
                with self._lock:
                    if self._batch_stop.is_set():
                        break
                    try:
                        self.batch_queue.tick()
                    except (OSError, ValueError, RuntimeError) as exc:
                        self.batch_queue.paused = True
                        self.batch_queue.error = str(exc)
                        print(f"Batch screening queue paused: {exc}", file=sys.stderr, flush=True)
                        break

        self._batch_thread = threading.Thread(target=work, name="du-batch-screening", daemon=True)
        self._batch_thread.start()

    def _batch_command(self, command):
        queue = self.batch_queue
        if queue is None:
            raise ValueError("Batch screening requires a configured scientific host.")
        operation = command.operation
        payload = command.payload
        if operation == "batch_screening_sources":
            return {"sources": queue.sources()}
        if operation == "batch_screening_search_receptors":
            from .services.batch_receptors import search_related
            study_id = payload.get("study_id")
            if set(payload) != {"study_id"} or not isinstance(study_id, str):
                raise ValueError("Select a receptor before searching for related structures.")
            return {"entries": search_related(self.controller.store, study_id)}
        if operation == "batch_screening_create_receptor":
            from .services.batch_receptors import create_draft
            return {"study_id": create_draft(self.controller, payload, command.request_id)}
        if operation == "batch_screening_plan":
            return {"plan": queue.plan(payload)}
        if operation == "batch_screening_enqueue":
            return {"batch": queue.enqueue(payload, command.request_id)}
        if operation == "batch_screening_stop":
            queue.stop(payload.get("job_id"))
        if operation == "batch_screening_stop_running":
            if payload:
                raise ValueError("Stopping the running batch jobs does not take additional options.")
            queue.stop_running_for_exit()
        if operation == "batch_screening_retry":
            job_id = payload.get("job_id")
            if set(payload) != {"job_id"} or not isinstance(job_id, str):
                raise ValueError("Select a stopped or failed job to retry.")
            retry = queue.retry(job_id, command.request_id)
            return {"attempt": retry["attempt"], "queue": queue.status()}
        if operation == "batch_screening_parallelism":
            enabled = payload.get("parallel_cpu")
            if set(payload) != {"parallel_cpu"} or type(enabled) is not bool:
                raise ValueError("Choose whether to run eligible batch jobs together.")
            queue.parallel_cpu = enabled
        if operation == "batch_screening_pause":
            paused = payload.get("paused")
            if type(paused) is not bool:
                raise ValueError("Choose whether to pause or resume the queue.")
            queue.status()  # Restore saved queue state before applying a new decision.
            queue.paused = paused
            if not paused and self._batch_thread and not self._batch_thread.is_alive():
                self._batch_thread = None
                queue.error = None
                self.start_batch_worker()
        return {"queue": queue.status()}

    def _apply(self, command: Command, *, parallel_batch_studies=frozenset(), parallel_batch_cpu=False) -> Response:
        if command.operation in {
            "batch_screening_sources", "batch_screening_plan", "batch_screening_enqueue",
            "batch_screening_status", "batch_screening_stop", "batch_screening_retry", "batch_screening_pause",
            "batch_screening_search_receptors", "batch_screening_create_receptor", "batch_screening_parallelism",
            "batch_screening_stop_running",
        }:
            try:
                result = self._batch_command(command)
            except OSError as exc:
                raise RuntimeError(f"Batch screening could not load the requested data: {exc}") from exc
            return Response(command.request_id, "applied", result=result)
        if self.workflow_guard is not None:
            self.workflow_guard(command, self.controller)
        if command.operation == "create_study":
            try:
                state = self.controller.get_study(command.study_id)
            except FileNotFoundError:
                state = self.controller.create_study(
                    command.study_id,
                    str(command.payload.get("name") or command.study_id),
                    str(command.payload.get("workflow") or "site_guided_protocol"),
                    request_id=command.request_id,
                )
            else:
                if state.workflow_data.get("creation_request_id") != command.request_id:
                    raise FileExistsError(f"Study already exists: {command.study_id}")
            return Response(command.request_id, "applied", state.revision, {"study": state.to_dict()})
        if command.operation == "remove_study":
            if self.workflow_runner and self.workflow_runner.has_live_worker(command.study_id):
                raise RuntimeError("A calculation is still running. Cancel it before deleting this study.")
            state = self.controller.remove_study_from_library(
                command.study_id,
                override_stale_job=command.payload.get("override_stale_job") is True,
            )
            return Response(
                command.request_id, "applied", state.revision,
                {"study_id": command.study_id, "external_outputs_preserved": True},
            )
        if command.operation == "snapshot":
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, {"study": state.to_dict()})
        if command.operation in {'preview_site_expansion', 'apply_site_expansion'}:
            from .pocket_sites import preview_site_expansion, apply_site_expansion
            if command.expected_revision is None:
                raise RevisionConflictError('A study revision is required for site expansion review')
            state = self.controller.get_study(command.study_id)
            if command.operation == 'preview_site_expansion' and state.revision != command.expected_revision:
                raise RevisionConflictError('Study changed before site expansion review')
            ids = command.payload.get('candidate_ids')
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise ValueError('Site selections must be a list of candidate IDs')
            base = str(command.payload.get('base_id') or '')
            if command.operation == 'preview_site_expansion':
                result = {'preview': preview_site_expansion(state, ids, base)}
            else:
                result = {'review': apply_site_expansion(self.controller, command.study_id, ids, base,
                    str(command.payload.get('preview_sha256') or ''), command.payload.get('rationale'),
                    str(command.payload.get('actor') or 'desktop-user'), command.expected_revision, command.request_id)}
            return Response(command.request_id, 'applied', self.controller.get_study(command.study_id).revision, result)
        if command.operation == 'molecule_inspection':
            from .services.molecule_inspection import inspection_preview
            state = self.controller.get_study(command.study_id)
            mode = command.payload.get('mode', 'drawing')
            protocol = None
            if mode == 'generated_coordinates':
                from .services.screening import read_protocol_record
                from .protocol_finalization import sha256
                artifact = next((item for item in state.artifacts if item.kind == 'protocol_bundle'), None)
                if not artifact or not artifact.sha256 or sha256(artifact.path) != artifact.sha256:
                    raise ValueError('A verified finalized docking protocol is required for this preview.')
                protocol = read_protocol_record(artifact.path)
            preview = inspection_preview(command.payload.get('entry'), mode, protocol=protocol)
            return Response(command.request_id, 'applied', state.revision, {'preview': preview})
        if command.operation in {"inspect_ligand_library", "ligand_record_preview"}:
            from .services.ligand_library import inspect_ligand_library, ligand_record_preview
            state = self.controller.get_study(command.study_id)
            source = str(command.payload.get("ligand_source", ""))
            if command.operation == "inspect_ligand_library":
                result = {"library": inspect_ligand_library(source, command.payload.get('column_mapping'),
                                                           command.payload.get('sheet'))}
            else:
                result = {"preview": ligand_record_preview(source, command.payload.get("fingerprint"),
                                                          command.payload.get("record_id"),
                                                          command.payload.get('column_mapping'))}
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation in {"inspect_protocol_bundle", "import_protocol_bundle"}:
            from .services.protocol_import import inspect_protocol_bundle, import_protocol_bundle
            allowed = {"protocol_bundle"} if command.operation == "inspect_protocol_bundle" else {"protocol_bundle", "reviewed_sha256"}
            if set(command.payload) - allowed:
                raise ValueError("Saved-protocol import does not allow settings or engine overrides")
            source = str(command.payload.get("protocol_bundle", ""))
            if command.operation == "inspect_protocol_bundle":
                state = self.controller.get_study(command.study_id)
                preview = inspect_protocol_bundle(source)
                return Response(command.request_id, "applied", state.revision, {"protocol": preview})
            if self.workflow_runner is not None:
                self.workflow_runner._assert_no_active_stage()
            elif any(state.active_job for state in self.controller.store.list_studies()):
                raise RuntimeError("A scientific stage is active; wait before importing a protocol")
            state = import_protocol_bundle(
                self.controller, command.study_id, source, command.payload.get("reviewed_sha256"),
                expected_revision=command.expected_revision, request_id=command.request_id,
            )
            return Response(command.request_id, "applied", state.revision, {"study": state.to_dict()})
        if command.operation == "screening_plan":
            if self.workflow_runner is None:
                raise RuntimeError("Screening is not configured in this application host")
            result = self.workflow_runner.screening_plan(
                command.study_id, Path(str(command.payload.get("ligand_source", ""))),
                ligand_selection=command.payload.get("ligand_selection"),
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, {"plan": result})
        if command.operation == "events_after":
            state = self.controller.get_study(command.study_id)
            cursor = int(command.payload.get("sequence", 0))
            events = [record_to_dict(event) for event in state.events if event.sequence > cursor]
            return Response(command.request_id, "applied", state.revision, {"events": events})
        if command.operation == 'prepare_reviewed_receptor':
            if command.expected_revision is None or self.workflow_runner is None:
                raise ValueError('A configured host and current revision are required')
            if command.payload not in ({}, {'retry': True}):
                raise ValueError('Reviewed preparation uses the retained setup, not replacement inputs')
            result = self.workflow_runner.prepare_reviewed_receptor(command.study_id,
                request_id=command.request_id, expected_revision=command.expected_revision,
                retry=command.payload.get('retry', False))
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, result)
        if command.operation in {'preview_receptor_changes', 'prepare_receptor_changes'}:
            if os.name == 'nt':
                raise ValueError('Native Windows receptor-model change acceptance is not established')
            if command.expected_revision is None or self.workflow_runner is None:
                raise ValueError('A configured host and current revision are required')
            if command.operation == 'preview_receptor_changes':
                if set(command.payload) != {'choices'}:
                    raise ValueError('Only exact change choices are accepted for preview')
                preview = self.workflow_runner.preview_receptor_changes(command.study_id, command.payload['choices'],
                    expected_revision=command.expected_revision)
                return Response(command.request_id, 'applied', command.expected_revision, {'preview': preview})
            if set(command.payload) != {'choices', 'preview_sha256', 'actor', 'rationale'}:
                raise ValueError('Exact changes, preview hash, actor and rationale are required')
            result = self.workflow_runner.prepare_reviewed_receptor(command.study_id,
                model_changes=command.payload, request_id=command.request_id, expected_revision=command.expected_revision)
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, result)
        if command.operation == 'review_site_reference':
            if os.name == 'nt' or self.workflow_runner is None:
                raise ValueError('Reviewed incomplete site anchors require the accepted local host')
            for other in self.controller.store.list_studies():
                if other.active_job and (other.study_id != command.study_id
                        or other.active_job.stage != 'pocket_review'
                        or other.active_job.status.value != 'waiting_for_decision'):
                    raise ValueError('Another scientific stage is active during reference review')
            from .services.site_reference_review import stage
            record = stage(self.controller, command.study_id, command.payload,
                           expected_revision=command.expected_revision, request_id=command.request_id)
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, {'review': record})
        if command.operation == 'retry_recorded_stage':
            if command.expected_revision is None or self.workflow_runner is None:
                raise ValueError('A configured host and current revision are required')
            if command.payload:
                raise ValueError('Restart uses only the retained scientific settings')
            result = self.workflow_runner.retry_recorded_stage(
                command.study_id, request_id=command.request_id, expected_revision=command.expected_revision)
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, result)
        if command.operation == "retry_site_exploration":
            if command.expected_revision is None or self.workflow_runner is None:
                raise ValueError('A configured host and current revision are required')
            if command.payload:
                raise ValueError('Site detection retry uses only the retained setup')
            result = self.workflow_runner.retry_site_exploration(
                command.study_id, request_id=command.request_id,
                expected_revision=command.expected_revision)
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, result)
        if command.operation == "start_receptor_preparation":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            if self.workflow_runner is None:
                raise RuntimeError("Receptor preparation is not configured in this application host")
            result = self.workflow_runner.start_preparation(
                command.study_id, command.payload,
                request_id=command.request_id, expected_revision=command.expected_revision,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation == "start_control_validation":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            if self.workflow_runner is None:
                raise RuntimeError("Known-ligand control is not configured in this application host")
            result = self.workflow_runner.start_control_validation(
                command.study_id, command.payload,
                request_id=command.request_id, expected_revision=command.expected_revision,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation == "start_protocol_finalization":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            if self.workflow_runner is None:
                raise RuntimeError("Protocol finalization is not configured in this application host")
            result = self.workflow_runner.start_finalization(
                command.study_id, command.payload,
                request_id=command.request_id, expected_revision=command.expected_revision,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation == "start_screening":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            if self.workflow_runner is None:
                raise RuntimeError("Screening is not configured in this application host")
            result = self.workflow_runner.start_screening(
                command.study_id, command.payload,
                request_id=command.request_id, expected_revision=command.expected_revision,
                parallel_batch_studies=parallel_batch_studies, parallel_batch_cpu=parallel_batch_cpu,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation == "start_pose_interaction":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            if self.workflow_runner is None:
                raise RuntimeError("Pose interaction analysis is not configured in this application host")
            result = self.workflow_runner.start_pose_interaction(
                command.study_id, command.payload, request_id=command.request_id,
                expected_revision=command.expected_revision,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, result)
        if command.operation == "stop_pdb_evidence_search":
            if command.payload:
                raise ValueError('Stopping the PDB search does not accept replacement inputs')
            if self.workflow_runner is None or not self.workflow_runner.stop_pdb_evidence_search(command.study_id):
                raise RuntimeError('No PDB evidence search is currently running')
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, {'stop_requested': True})
        if command.operation == "cancel_active_job":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required to cancel scientific work")
            state = self.controller.get_study(command.study_id)
            job_id = str(command.payload.get("job_id") or "")
            if job_id and (state.active_job is None or state.active_job.id != job_id):
                raise ValueError("The scientific job changed before cancellation; refresh the study")
            if not job_id and state.revision != command.expected_revision:
                raise RevisionConflictError(
                    f"Study {command.study_id} changed from revision {command.expected_revision} to {state.revision}"
                )
            if self.workflow_runner is None or not self.workflow_runner.cancel(command.study_id):
                raise RuntimeError("No cancellable scientific job is active for this study")
            return Response(command.request_id, "applied", state.revision, {"cancellation_requested": True})
        if command.operation in {'restart_study_setup', 'discard_unsaved_study'}:
            if command.expected_revision is None:
                raise RevisionConflictError('A state revision is required to change the unsaved study')
            if command.payload:
                raise ValueError('This command does not accept replacement inputs')
            if self.workflow_runner and self.workflow_runner.has_live_worker(command.study_id):
                raise RuntimeError('Finish or cancel the current calculation first.')
            if command.operation == 'restart_study_setup':
                state = self.controller.restart_study_setup(
                    command.study_id, expected_revision=command.expected_revision, request_id=command.request_id)
            else:
                state = self.controller.discard_unsaved_study(
                    command.study_id, expected_revision=command.expected_revision)
            return Response(command.request_id, 'applied', state.revision, {})
        if command.operation == 'reopen_site_review':
            if command.expected_revision is None:
                raise RevisionConflictError('A state revision is required to reopen site review')
            if command.payload:
                raise ValueError('Reopening site review does not accept replacement inputs')
            self._assert_no_other_active_study(command.study_id)
            decision = self.controller.reopen_site_review(command.study_id,
                expected_revision=command.expected_revision, request_id=command.request_id)
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, 'applied', state.revision, {'decision': record_to_dict(decision)})
        if command.operation == "start_pocket_review":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            raw_candidates = command.payload.get("candidates")
            if not isinstance(raw_candidates, list):
                raise ValueError("Pocket candidates must be a list")
            candidates = [PocketCandidate(**item) for item in raw_candidates]
            self._assert_no_other_active_study(command.study_id)
            decision = self.controller.start_pocket_review(
                command.study_id,
                candidates,
                request_id=command.request_id,
                expected_revision=command.expected_revision,
            )
            state = self.controller.get_study(command.study_id)
            return Response(command.request_id, "applied", state.revision, {"decision": record_to_dict(decision)})
        if command.operation == "resolve_decision":
            if command.expected_revision is None:
                raise RevisionConflictError("A state revision is required for scientific mutations")
            selections = command.payload.get("selections")
            if not isinstance(selections, list):
                raise ValueError("Decision selections must be a list")
            decision_id = str(command.payload.get("decision_id", ""))
            decision = self.controller.get_decision(command.study_id, decision_id)
            approval = self.controller.resolve_decision(
                command.study_id,
                decision_id,
                tuple(map(str, selections)),
                actor=str(command.payload.get("actor") or "desktop-user"),
                rationale=command.payload.get("rationale"),
                policy_id=command.payload.get("policy_id"),
                request_id=command.request_id,
                expected_revision=command.expected_revision,
            )
            continuation = None
            if self.workflow_runner is not None:
                continuation = self.workflow_runner.resume_after_decision(
                    command.study_id, decision, approval,
                )
            state = self.controller.get_study(command.study_id)
            result = {"approval": record_to_dict(approval)}
            if continuation is not None:
                result["continuation"] = continuation
            return Response(command.request_id, "applied", state.revision, result)
        raise ValueError(f"Unsupported application-host operation: {command.operation}")

    def _assert_no_other_active_study(self, requested_study_id: str) -> None:
        for state in self.controller.store.list_studies():
            if state.study_id != requested_study_id and state.active_job:
                raise RuntimeError(
                    f"Study {state.study_id} already owns the active scientific stage: {state.active_job.stage}"
                )

    def _revision_if_available(self, study_id: str) -> int | None:
        try:
            return self.controller.get_study(study_id).revision
        except (FileNotFoundError, ValueError):
            return None


def reconcile_interrupted_jobs(store: JsonStudyStore) -> int:
    """Mark work left running by a previous host as interrupted, never successful."""
    changed = 0
    for path in sorted(store.root.glob("*/application_state.json")):
        study_id = path.parent.name

        def mutation(state):
            nonlocal changed
            running = [job for job in state.jobs if job.status is JobStatus.RUNNING]
            for job in running:
                job.status = JobStatus.INTERRUPTED
                job.finished_at = utc_now()
                job.error = "Application host restarted while this stage was running"
                changed += 1
            if running:
                from .models import CompletionStatus
                state.completion_status = CompletionStatus.INTERRUPTED
                state.current_stage = None

        state = store.load(study_id)
        if any(job.status is JobStatus.RUNNING for job in state.jobs):
            store.update(study_id, mutation)
    return changed


def serve_json_lines(dispatcher: CommandDispatcher, input_stream: IO[str], output_stream: IO[str]) -> None:
    """Reserve stdout for one JSON response per input command."""
    dispatcher.start_batch_worker()
    for line in input_stream:
        try:
            if len(line.encode("utf-8")) > 1_000_000:
                raise ValueError("Application-host command exceeds the 1 MB limit")
            command = Command.from_dict(json.loads(line))
            response = dispatcher.dispatch(command)
        except Exception as exc:
            response = Response("invalid-request", "error", error=str(exc))
        output_stream.write(json.dumps(response.to_dict(), sort_keys=True) + "\n")
        output_stream.flush()
