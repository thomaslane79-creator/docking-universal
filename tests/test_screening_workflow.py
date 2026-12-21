import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from docking_universal.application import StudyController
from docking_universal.host import CommandDispatcher
from docking_universal.models import ArtifactRecord
from docking_universal.state import JsonStudyStore
from docking_universal.viewer.messages import Command
from docking_universal_bundle import create_bundle


class ScreeningWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.store = JsonStudyStore(self.root / "runs")
        self.controller = StudyController(self.store)
        self.controller.create_study("screen", "Screen study")
        receptor = self.root / "receptor.pdbqt"
        receptor_pdb = self.root / "receptor.pdb"
        box = self.root / "box.conf"
        receptor.write_text("RECEPTOR\n")
        receptor_pdb.write_text("ATOM\n")
        box.write_text(
            "center_x = 1\ncenter_y = 2\ncenter_z = 3\n"
            "size_x = 20\nsize_y = 20\nsize_z = 20\n"
        )
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        protocol = self.root / "protocol.json"
        protocol.write_text(json.dumps({
            "schema_name": "docking-universal-protocol", "schema_version": 1,
            "protocol_type": "site-guided-exploratory",
            "screening_authority": "user-confirmed-exploratory-use",
            "exploratory_screening_allowed": True,
            "target": "Target", "engine": "vina",
            "parameters": {
                "conformers_per_state": 2, "seeds": [101, 102],
                "macrocycle_treatment": "flexible_meeko",
            },
            "locked_inputs": {
                "receptor": str(receptor), "receptor_sha256": digest(receptor),
                "receptor_pdb": str(receptor_pdb),
                "box": str(box), "box_sha256": digest(box),
                "boxes": [{"site_number": 1, "box": str(box), "box_sha256": digest(box)}],
            },
            "receptor_preparation": {},
        }))
        self.bundle = create_bundle(protocol, self.root, self.root / "target.duprotocol")
        state = self.store.load("screen")
        state.artifacts.append(ArtifactRecord(
            "bundle", "protocol_bundle", str(self.bundle), digest(self.bundle),
        ))
        self.store.save(state)
        self.ligands = self.root / "ligands.sdf"
        self.ligands.write_text("ligand\n$$$$\n")
        executable_dir = self.root / "bin"
        executable_dir.mkdir()
        self.preparation = executable_dir / "docking-universal-prepare"
        self.preparation.write_text("#!/bin/sh\nexit 0\n")
        self.preparation.chmod(0o755)
        screen = executable_dir / "docking-universal-run.py"
        screen.write_text(
            "#!/usr/bin/env python3\n"
            "import json,sys,os\nfrom pathlib import Path\n"
            "args=sys.argv[1:]; out=Path(args[args.index('--out')+1]); "
            "(out/'report').mkdir(parents=True); (out/'compounds/ligand').mkdir(parents=True); "
            "(out/'launch_args.json').write_text(json.dumps(args)); "
            "(out/'launch_cpu.json').write_text(json.dumps(os.environ.get('DOCKING_UNIVERSAL_CPU'))); "
            "(out/'study_manifest.json').write_text('{}\\n'); "
            "(out/'report/study_summary.json').write_text('{}\\n'); "
            "(out/'report/screen.pdf').write_bytes(b'%PDF-1.4\\n%%EOF\\n'); "
            "(out/'compounds/ligand/screen_manifest.json').write_text('{}\\n'); "
            "(out/'compounds/ligand/all_scores.csv').write_text('affinity\\n-7.0\\n')\n"
        )
        screen.chmod(0o755)
        pose_worker = executable_dir / "docking-universal-pose-interactions.py"
        pose_worker.write_text(
            "#!/usr/bin/env python3\n"
            "import argparse,json\nfrom pathlib import Path\n"
            "p=argparse.ArgumentParser(); p.add_argument('--cache',type=Path); p.add_argument('--pose-id',type=int); "
            "p.add_argument('--cluster-id',type=int); p.add_argument('--score'); p.add_argument('--renderer-policy'); a=p.parse_args(); "
            "(a.cache/'plip').mkdir(parents=True,exist_ok=True); "
            "(a.cache/'plip/report.xml').write_text('<report />\\n'); "
            "(a.cache/'interaction_diagram.png').write_bytes(b'png'); "
            "(a.cache/'interaction_manifest.json').write_text(json.dumps({'pose_id':a.pose_id,'cluster_id':a.cluster_id,'renderer_policy':a.renderer_policy,'network_used':False}))\n"
        )
        pose_worker.chmod(0o755)
        self.dispatcher = CommandDispatcher(self.controller, "session", self.preparation)

    def tearDown(self):
        self.dispatcher.shutdown()
        self.temporary.cleanup()

    def wait_for(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.store.load("screen")
            if predicate(state):
                return state
            time.sleep(0.02)
        self.fail("Timed out waiting for screening workflow")

    def test_plan_and_tracked_screening_register_outputs_in_the_same_study(self):
        plan_response = self.dispatcher.dispatch(Command(
            "screen", "session", "plan", "screening_plan",
            {"ligand_source": str(self.ligands)},
        ))
        self.assertEqual(plan_response.status, "applied")
        plan = plan_response.result["plan"]
        self.assertEqual(plan["total_docking_jobs"], 4)
        self.assertTrue(plan["exploratory_authorization_required"])

        unauthorized = self.dispatcher.dispatch(Command(
            "screen", "session", "unauthorized", "start_screening",
            {"ligand_source": str(self.ligands), "output_directory": str(self.root / "screen-out")},
            plan_response.revision,
        ))
        self.assertEqual(unauthorized.status, "rejected")

        started = self.dispatcher.dispatch(Command(
            "screen", "session", "screen-once", "start_screening",
            {
                "ligand_source": str(self.ligands),
                "output_directory": str(self.root / "screen-out"),
                "analysis": "representatives", "representatives": 3,
                "cluster_rmsd": 2.0, "exploratory_use_approved": True,
            },
            plan_response.revision,
        ))
        self.assertEqual(started.status, "applied")
        state = self.wait_for(lambda item: any(
            artifact.kind == "screening_report" for artifact in item.artifacts
        ))
        kinds = {artifact.kind for artifact in state.artifacts}
        self.assertTrue({
            "protocol_bundle", "screening_study_manifest", "screening_report",
            "screening_summary", "screening_compound_manifest", "screening_scores",
        } <= kinds)
        self.assertEqual(state.workflow_data["latest_screening_status"], "completed")
        self.assertEqual(state.jobs[-1].stage, "screening")
        self.assertEqual(state.jobs[-1].status.value, "completed")
        args = json.loads((self.root / "screen-out/launch_args.json").read_text())
        self.assertEqual(args[args.index("--cluster-rmsd") + 1], "2.0")

    def test_batch_pairs_keep_their_protocol_and_stop_separately(self):
        from rdkit import Chem
        from docking_universal.services.ligand_library import inspect_ligand_library
        from docking_universal.services.screening import read_protocol_record

        self.controller.create_study("second", "Second receptor")
        other_protocol = json.loads((self.root / "protocol.json").read_text())
        other_protocol["target"] = "Second target"
        other_protocol["parameters"]["seeds"] = [999]
        other_receptor = self.root / "second-receptor.pdbqt"
        other_receptor.write_text("SECOND RECEPTOR\n")
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        other_protocol["locked_inputs"].update(receptor=str(other_receptor), receptor_sha256=digest(other_receptor))
        protocol_path = self.root / "second.json"
        protocol_path.write_text(json.dumps(other_protocol))
        other_bundle = create_bundle(protocol_path, self.root, self.root / "second.duprotocol")
        other_state = self.store.load("second")
        other_state.artifacts.append(ArtifactRecord("second", "protocol_bundle", str(other_bundle), digest(other_bundle)))
        self.store.save(other_state)
        writer = Chem.SDWriter(str(self.ligands))
        for name, smiles in (("Ethanol", "CCO"), ("Isopropanol", "CC(C)O")):
            molecule = Chem.MolFromSmiles(smiles)
            molecule.SetProp("_Name", name)
            writer.write(molecule)
        writer.close()
        library = inspect_ligand_library(self.ligands)
        selection = {"fingerprint": library["fingerprint"], "record_ids": [record["record_id"] for record in library["records"]]}
        payload = {"study_ids": ["screen", "second"], "ligand_source": str(self.ligands),
                   "ligand_selection": selection, "output_directory": str(self.root),
                   "protocol_choices": {"screen": digest(self.bundle), "second": digest(other_bundle)}}
        worker = self.preparation.parent / "docking-universal-run.py"
        worker.write_text(worker.read_text() + """
if (out.parents[2] / 'parallel-check').exists():
    import time
    while not (out.parent / 'release').exists():
        time.sleep(0.03)
elif out.parent.name == 'receptor-001':
    import time
    (out/'screening_progress.json').write_text(json.dumps({
        'schema_version': 1, 'phase': 'docking', 'message': 'Fixture is docking',
    }))
    time.sleep(60)
""")

        def request(operation, request_id, data=None):
            return self.dispatcher.dispatch(Command("screen", "session", request_id, operation, data or {}))

        with patch("docking_universal.services.gnina.find_gnina", return_value=None):
            stale = dict(payload, protocol_choices=dict(payload['protocol_choices'], second='stale'))
            self.assertIn('selected protocol', request('batch_screening_plan', 'stale-choice', stale).error)
            plan = request("batch_screening_plan", "plan", payload).result["plan"]
            self.assertEqual(plan["job_count"], 4)
            approved = dict(payload, review_sha256=plan["review_sha256"])
            self.assertEqual(request("batch_screening_enqueue", "no-approval", approved).status, "rejected")
            approved["exploratory_use_approved"] = True
            self.assertEqual(request("batch_screening_enqueue", "enqueue", approved).status, "applied")
            self.assertEqual(request("batch_screening_enqueue", "enqueue", approved).status, "replayed")
            queue = self.dispatcher.batch_queue
            rows = queue.status()["rows"]
            self.assertEqual(len(rows), 4)
            first, waiting, third, fourth = rows
            queue.tick()
            self.wait_for(lambda state: state.active_job and "Fixture is docking" in (state.active_job.progress_message or ""))
            self.assertEqual(queue.status()["rows"][0]["total"], 4)
            self.assertEqual(request("batch_screening_stop", "stop-waiting", {"job_id": waiting["id"]}).status, "applied")
            self.assertEqual(request("batch_screening_stop", "stop-active", {"job_id": first["id"]}).status, "applied")
            self.wait_for(lambda state: not state.active_job)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                queue.tick()
                results = queue.status()["rows"]
                if all(row["status"] in {"cancelled", "completed", "failed", "interrupted"} for row in results):
                    break
                time.sleep(0.03)
            self.assertEqual([row["status"] for row in results],
                             ["cancelled", "cancelled", "completed", "completed"])
            self.assertFalse(Path(waiting["output"]).exists())
            self.assertTrue((Path(first["output"]) / "launch_args.json").is_file())
            for row, protocol in ((first, self.bundle), (third, other_bundle), (fourth, other_bundle)):
                args = json.loads((Path(row["output"]) / "launch_args.json").read_text())
                self.assertEqual(Path(args[args.index("--protocol") + 1]), protocol)
                review = Path(args[args.index("--ligand-selection") + 1])
                self.assertEqual(json.loads(review.read_text())["record_ids"], [row["compound_id"]])
            self.assertEqual(read_protocol_record(self.bundle)["parameters"]["seeds"], [101, 102])
            self.assertEqual(read_protocol_record(other_bundle)["parameters"]["seeds"], [999])
            self.assertEqual(digest(other_bundle), other_state.artifacts[-1].sha256)

            (self.root / "parallel-check").touch()
            self.assertEqual(request("batch_screening_enqueue", "parallel-enqueue", approved).status, "applied")
            enabled = request("batch_screening_parallelism", "enable-parallel", {"parallel_cpu": True})
            self.assertTrue(enabled.result["queue"]["parallel_cpu"])
            queue.tick()
            queue.tick()
            queue.tick()
            first, waiting, third, fourth = queue.status()["rows"][-4:]
            self.assertEqual([row["status"] for row in (first, waiting, third, fourth)],
                             ["running", "queued", "running", "queued"],
                             [row.get("error") for row in (first, waiting, third, fourth)])
            self.assertNotEqual(first["study_id"], third["study_id"])
            self.assertEqual(request("batch_screening_stop", "stop-parallel-waiting", {"job_id": waiting["id"]}).status,
                             "applied")
            self.assertEqual(request("batch_screening_stop", "stop-parallel-running", {"job_id": first["id"]}).status,
                             "applied")
            self.wait_for(lambda state: not state.active_job)
            deadline = time.monotonic() + 5
            while True:
                queue.tick()
                stopped, _, continuing, _ = queue.status()["rows"][-4:]
                if stopped["status"] != "stopping" or time.monotonic() >= deadline:
                    break
                time.sleep(0.03)
            self.assertEqual(stopped["status"], "cancelled")
            self.assertEqual((continuing["status"], continuing["job_id"]), ("running", third["job_id"]))
            self.assertEqual(Path(third["output"]).parent.name, "receptor-002")
            (Path(third["output"]).parent / "release").touch()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                queue.tick()
                if queue.status()["rows"][-1]["status"] == "completed":
                    break
                time.sleep(0.03)
            self.assertEqual([row["status"] for row in queue.status()["rows"][-4:]],
                             ["cancelled", "cancelled", "completed", "completed"])
            for row in (third, fourth):
                self.assertEqual(json.loads((Path(row["output"]) / "launch_cpu.json").read_text()), "1")

    def test_batch_retry_keeps_history_and_reuses_the_reviewed_inputs(self):
        from rdkit import Chem
        from docking_universal.services.ligand_library import inspect_ligand_library

        with Chem.SDWriter(str(self.ligands)) as writer:
            writer.write(Chem.MolFromSmiles("CCO"))
        library = inspect_ligand_library(self.ligands)
        selection = {"fingerprint": library["fingerprint"], "record_ids": [library["records"][0]["record_id"]]}
        payload = {"study_ids": ["screen"], "ligand_source": str(self.ligands),
                   "ligand_selection": selection, "output_directory": str(self.root)}

        def request(operation, request_id, data):
            return self.dispatcher.dispatch(Command("screen", "session", request_id, operation, data))

        with patch("docking_universal.services.gnina.find_gnina", return_value=None):
            plan = request("batch_screening_plan", "plan", payload).result["plan"]
            approved = dict(payload, review_sha256=plan["review_sha256"], exploratory_use_approved=True)
            self.assertEqual(request("batch_screening_enqueue", "enqueue", approved).status, "applied")
        queue = self.dispatcher.batch_queue
        original_batch = queue.batches[0]
        original = original_batch["jobs"][0]
        job_id = {"job_id": original["id"]}
        self.assertEqual(request("batch_screening_retry", "retry-queued", job_id).status, "rejected")
        self.assertEqual(request("batch_screening_stop", "stop", job_id).status, "applied")
        original_state = dict(original)
        Path(original["output"]).mkdir(parents=True)
        retained = Path(original["output"]) / "retained.txt"
        retained.write_text("first attempt")

        self.assertEqual(request("batch_screening_retry", "retry-stopped", job_id).result["attempt"], 2)
        self.assertEqual(request("batch_screening_retry", "retry-stopped", job_id).status, "replayed")
        self.assertIn("already in the queue", request("batch_screening_retry", "duplicate", job_id).error)
        retry_batch = queue.batches[1]
        failed = retry_batch["jobs"][0]
        for key in ("receptors", "source", "selection", "exploratory_use_approved"):
            self.assertEqual(retry_batch[key], original_batch[key])
        Path(failed["output"]).mkdir(parents=True)
        queue.tick()
        self.assertEqual(failed["status"], "failed")
        self.assertIn("output folder already exists", failed["error"])
        failed_state = dict(failed)
        self.assertEqual(request("batch_screening_retry", "retry-failed", {"job_id": failed["id"]}).result["attempt"], 3)

        reopened = CommandDispatcher(self.controller, "reopened", self.preparation).batch_queue
        replay = reopened.retry(failed["id"], "retry-failed")
        self.assertEqual(replay["id"], queue.batches[2]["jobs"][0]["id"])
        self.assertEqual(len(reopened.batches), 3)
        self.assertEqual(replay["retry_of"], failed["id"])
        self.assertEqual(replay["original_job_id"], original["id"])
        self.assertEqual(len({original["output"], failed["output"], replay["output"]}), 3)
        self.assertEqual(original, original_state)
        self.assertEqual(failed, failed_state)
        self.assertEqual(retained.read_text(), "first attempt")

        request("batch_screening_stop", "stop-retry", {"job_id": replay["id"]})
        with self.bundle.open("ab") as handle:
            handle.write(b"modified after approval")
        rejected = request("batch_screening_retry", "retry-modified", job_id)
        self.assertEqual(rejected.status, "rejected")
        self.assertIn("approved receptor protocol changed", rejected.error)
        self.assertEqual(len(queue.batches), 3)

    def test_batch_new_protocol_drafts_preserve_saved_and_public_coordinates(self):
        source = self.root / 'retained.pdb'
        source.write_text(''.join(
            f'ATOM  {index:5d}  CA  ALA A{index:4d}    {index:8.3f}{0:8.3f}{0:8.3f}{1:6.2f}{20:6.2f}           C\n'
            for index in range(1, 25)) + 'END\n')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        state = self.store.load('screen')
        state.artifacts.append(ArtifactRecord('source', 'source_receptor_structure', str(source), digest))
        self.store.save(state)

        def request(operation, request_id, payload):
            return self.dispatcher.dispatch(Command('screen', 'session', request_id, operation, payload))

        with patch('docking_universal_pocket_evidence.sequence_search', return_value=['1STP_1', '1STP_2', '1SWB_1']) as search:
            result = request('batch_screening_search_receptors', 'search', {'study_id': 'screen'})
            self.assertEqual(result.result['entries'], ['1STP', '1SWB'])
            self.assertEqual(search.call_args.args[0], 'A' * 24)
        result = request('batch_screening_create_receptor', 'fresh', {'source_study_id': 'screen'})
        self.assertEqual(result.status, 'applied', result.error)
        draft = self.store.load(result.result['study_id'])
        path = Path(draft.workflow_data['restart_setup_draft']['input_pdb'])
        self.assertEqual(path.read_bytes(), source.read_bytes())
        self.assertNotEqual(path, source)
        self.assertEqual(self.store.load('screen').artifacts, state.artifacts)
        self.assertFalse(draft.artifacts or draft.approvals or draft.jobs)
        with self.assertRaisesRegex(ValueError, 'finalized, approved protocol'):
            self.dispatcher.batch_queue._protocol(draft)
        with patch('docking_universal.services.batch_receptors.download_pdb_entry', return_value=source) as download:
            public = request('batch_screening_create_receptor', 'remote', {'pdb_id': '1SWB'})
            self.assertEqual(public.status, 'applied', public.error)
            self.assertEqual(download.call_args.args[0], '1SWB')
        inventory = {item['id']: item for item in self.dispatcher.batch_queue.sources()}
        self.assertEqual(inventory['screen']['chains'], ['A'])
        self.assertEqual(inventory[draft.study_id]['protocol_sha256'], '')

    def test_reopened_batch_waits_and_rejects_changed_approved_inputs(self):
        from rdkit import Chem
        from docking_universal.services.ligand_library import inspect_ligand_library

        with Chem.SDWriter(str(self.ligands)) as writer:
            writer.write(Chem.MolFromSmiles("CCO"))
        library = inspect_ligand_library(self.ligands)
        selection = {"fingerprint": library["fingerprint"], "record_ids": [library["records"][0]["record_id"]]}
        payload = {"study_ids": ["screen"], "ligand_source": str(self.ligands),
                   "ligand_selection": selection, "output_directory": str(self.root)}
        plan = self.dispatcher.batch_queue.plan(payload)
        batch = self.dispatcher.batch_queue.enqueue(
            dict(payload, review_sha256=plan["review_sha256"], exploratory_use_approved=True), "batch-request")
        self.dispatcher.shutdown()
        self.dispatcher = CommandDispatcher(self.controller, "reopened", self.preparation)
        queue = self.dispatcher.batch_queue
        self.assertTrue(queue.status()["paused"])
        queue.tick()
        self.assertFalse(self.store.load("screen").jobs)
        state = self.store.load("screen")
        state.artifacts = []
        self.store.save(state)
        queue.paused = False
        queue.tick()
        row, = queue.status()["rows"]
        self.assertEqual(row["status"], "failed")
        self.assertIn("finalized, approved protocol", row["error"])
        self.assertFalse(Path(batch["output"]).exists())
        self.assertFalse(self.store.load("screen").jobs)

    def test_failed_screening_restarts_with_same_inputs_and_preserves_partial_output(self):
        worker = self.preparation.parent / 'docking-universal-run.py'
        successful = worker.read_text()
        worker.write_text('import sys\nfrom pathlib import Path\n'
                          'a=sys.argv; p=Path(a[a.index("--out")+1]); p.mkdir(parents=True)\n'
                          '(p / "partial.txt").write_text("retained")\nsys.exit(1)\n')
        state = self.store.load('screen')
        started = self.dispatcher.dispatch(Command('screen', 'session', 'failed-screen', 'start_screening',
            {'ligand_source': str(self.ligands), 'output_directory': str(self.root / 'screen-out'),
             'cluster_rmsd': 2.0, 'exploratory_use_approved': True}, state.revision))
        self.assertEqual(started.status, 'applied', started.error)
        failed = self.wait_for(lambda s: s.workflow_data.get('latest_screening_status') == 'failed' and not s.active_job)
        original = self.ligands.read_text()
        self.ligands.write_text(original + 'changed\n')
        rejected = self.dispatcher.dispatch(Command('screen', 'session', 'changed-retry', 'retry_recorded_stage', {}, failed.revision))
        self.assertEqual(rejected.status, 'rejected')
        self.assertIn('changed', rejected.error)
        self.ligands.write_text(original)
        worker.write_text(successful)
        retried = self.dispatcher.dispatch(Command('screen', 'session', 'retry-screen', 'retry_recorded_stage', {}, failed.revision))
        self.assertEqual(retried.status, 'applied', retried.error)
        done = self.wait_for(lambda s: s.workflow_data.get('latest_screening_status') == 'completed')
        self.assertEqual((self.root / 'screen-out/partial.txt').read_text(), 'retained')
        output = Path(done.workflow_data['latest_screening_output'])
        self.assertIn('.docking-universal-restart-attempts', str(output))
        args = json.loads((output / 'launch_args.json').read_text())
        self.assertEqual(args[args.index('--cluster-rmsd') + 1], '2.0')

    def test_selected_library_snapshot_is_passed_to_the_worker_and_stale_input_is_rejected(self):
        from rdkit import Chem
        from docking_universal.services.ligand_library import inspect_ligand_library
        with Chem.SDWriter(str(self.ligands)) as writer:
            writer.write(Chem.MolFromSmiles('CCO'))
            writer.write(Chem.MolFromSmiles('CCN'))
        library = inspect_ligand_library(self.ligands)
        selection = {'fingerprint': library['fingerprint'], 'record_ids': [library['records'][1]['record_id']]}
        response = self.dispatcher.dispatch(Command(
            'screen', 'session', 'selected-run', 'start_screening',
            {'ligand_source': str(self.ligands), 'ligand_selection': selection,
             'output_directory': str(self.root / 'selected-out'), 'exploratory_use_approved': True},
            self.store.load('screen').revision))
        self.assertEqual(response.status, 'applied', response.error)
        self.wait_for(lambda state: state.workflow_data.get('latest_screening_status') == 'completed')
        args = json.loads((self.root / 'selected-out/launch_args.json').read_text())
        selected_path = Path(args[args.index('--ligand-selection') + 1])
        self.assertEqual(json.loads(selected_path.read_text()), selection)
        self.ligands.write_text(self.ligands.read_text() + '\n')
        rejected = self.dispatcher.dispatch(Command(
            'screen', 'session', 'stale-run', 'start_screening',
            {'ligand_source': str(self.ligands), 'ligand_selection': selection,
             'output_directory': str(self.root / 'never-started'), 'exploratory_use_approved': True},
            self.store.load('screen').revision))
        self.assertEqual(rejected.status, 'rejected')
        self.assertIn('changed after review', rejected.error)
        self.assertFalse((self.root / 'never-started').exists())

    def test_host_screening_defaults_to_one_point_five_angstrom(self):
        response = self.dispatcher.dispatch(Command(
            "screen", "session", "screen-default", "start_screening",
            {"ligand_source": str(self.ligands), "output_directory": str(self.root / "default-out"),
             "exploratory_use_approved": True},
            self.store.load("screen").revision,
        ))
        self.assertEqual(response.status, "applied")
        self.wait_for(lambda state: state.workflow_data.get("latest_screening_status") == "completed")
        args = json.loads((self.root / "default-out/launch_args.json").read_text())
        self.assertEqual(args[args.index("--cluster-rmsd") + 1], "1.5")

    def test_screening_cpu_override_is_child_only_and_default_inherits(self):
        original_bundle = self.bundle.read_bytes()
        with patch.dict(os.environ, {'DOCKING_UNIVERSAL_CPU': '10'}):
            for index, cpu in enumerate((None, 0, 8, 12)):
                output = self.root / f'cpu-{index}'
                payload = {'ligand_source': str(self.ligands), 'output_directory': str(output),
                           'exploratory_use_approved': True}
                if cpu is not None:
                    payload['cpu'] = cpu
                response = self.dispatcher.dispatch(Command(
                    'screen', 'session', f'cpu-{index}', 'start_screening', payload,
                    self.store.load('screen').revision))
                self.assertEqual(response.status, 'applied', response.error)
                self.wait_for(lambda state: state.jobs[-1].request_id == f'cpu-{index}'
                              and state.workflow_data.get('latest_screening_status') == 'completed'
                              and state.jobs[-1].status.value == 'completed')
                self.assertEqual(json.loads((output / 'launch_cpu.json').read_text()),
                                 '10' if cpu is None else str(cpu))
                self.assertEqual(os.environ['DOCKING_UNIVERSAL_CPU'], '10')
        self.assertEqual(self.bundle.read_bytes(), original_bundle)

    def test_invalid_screening_cpu_is_rejected_before_output_or_job(self):
        original = self.store.path_for('screen').read_bytes()
        for index, cpu in enumerate((-1, 1.5, True, '12', 1025)):
            output = self.root / f'bad-cpu-{index}'
            response = self.dispatcher.dispatch(Command(
                'screen', 'session', f'bad-cpu-{index}', 'start_screening',
                {'ligand_source': str(self.ligands), 'output_directory': str(output),
                 'exploratory_use_approved': True, 'cpu': cpu},
                self.store.load('screen').revision))
            self.assertEqual(response.status, 'rejected')
            self.assertIn('CPU threads', str(response.error))
            self.assertFalse(output.exists())
            self.assertEqual(self.store.path_for('screen').read_bytes(), original)

    def test_exact_pose_request_runs_serialized_worker_and_registers_result(self):
        from rdkit import Chem
        from rdkit.Chem import AllChem

        analysis = self.root / "screen-out/compounds/ligand/pose_analysis"
        analysis.mkdir(parents=True)
        molecule = Chem.AddHs(Chem.MolFromSmiles("CCO"))
        AllChem.EmbedMolecule(molecule, randomSeed=5)
        writer = Chem.SDWriter(str(analysis / "all_poses.sdf"))
        writer.write(molecule)
        writer.close()
        (analysis / "receptor.pdb").write_text(
            "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
        )
        (analysis / "pose_inventory.csv").write_text(
            "pose_id,cluster_id,selected_cluster,seed,conformer,model,energy_kcal_per_mol,source\n"
            "1,3,no,101,state_1,2,-7.4,retained.pdbqt\n"
        )
        revision = self.store.load("screen").revision
        original_save = self.store.save
        delayed = []
        def slow_save(state, **kwargs):
            if not delayed and any(job.stage == 'pose_interaction' for job in state.jobs):
                delayed.append(True)
                time.sleep(2.5)
            return original_save(state, **kwargs)
        with patch.object(self.store, 'save', side_effect=slow_save):
            response = self.dispatcher.dispatch(Command(
                "screen", "session", "pose-1", "start_pose_interaction",
                {"analysis_root": str(analysis), "pose_id": 1}, revision,
            ))
        self.assertTrue(delayed)
        self.assertEqual(response.status, "applied")
        state = self.wait_for(lambda item: any(
            artifact.kind == "pose_interaction_diagram" for artifact in item.artifacts
        ))
        artifact = next(item for item in state.artifacts if item.kind == "pose_interaction_diagram")
        self.assertEqual(artifact.metadata["pose_id"], 1)
        self.assertEqual(artifact.metadata["renderer_policy"], "approved-poseedit-local-v1")
        self.assertEqual(state.jobs[-1].stage, "pose_interaction")


if __name__ == "__main__":
    unittest.main()
