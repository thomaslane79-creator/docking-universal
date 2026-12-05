import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock
from pathlib import Path

from docking_universal.application import StudyController
from docking_universal.host import CommandDispatcher, reconcile_interrupted_jobs, serve_json_lines
from docking_universal.models import ArtifactRecord, CompletionStatus, Job, JobStatus, PocketCandidate
from docking_universal.state import JsonStudyStore
from docking_universal.viewer.messages import Command


def command(session, request, operation, revision=None, payload=None):
    return Command(
        study_id="host-study", session_id=session, request_id=request,
        operation=operation, expected_revision=revision, payload=payload or {},
    )


class ApplicationHostTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = JsonStudyStore(Path(self.temporary.name))
        self.controller = StudyController(self.store)
        self.controller.create_study("host-study", "Host study")
        self.dispatcher = CommandDispatcher(self.controller, "session-1")
        self.candidates = [{
            "id": "P1", "label": "Pocket 1", "rank": 1,
            "box_artifact_id": "box-1", "summary": "Geometric hypothesis", "evidence": {},
        }]

    def tearDown(self):
        self.temporary.cleanup()

    def test_stale_session_and_revision_are_rejected(self):
        wrong = command("old-session", "one", "snapshot")
        self.assertEqual(self.dispatcher.dispatch(wrong).status, "rejected")
        stale = command("session-1", "two", "start_pocket_review", 0, {"candidates": self.candidates})
        response = self.dispatcher.dispatch(stale)
        self.assertEqual(response.status, "rejected")
        self.assertIn("changed from revision", response.error)

    def test_restart_keeps_the_study_and_archives_the_previous_setup(self):
        source = Path(self.temporary.name) / 'target.cif'
        source.write_text('data_target\n')
        state = self.store.load('host-study')
        state.workflow_data['study_setup'] = {
            'input_structure': str(source), 'pocket_engine': 'p2rank',
            'pdb_pocket_evidence': 'off', 'working_directory': str(source.parent / 'previous'),
        }
        state.jobs.append(Job('review', 'pocket_review', JobStatus.WAITING_FOR_DECISION))
        state.selected_pocket_ids = ['P1']
        self.store.save(state)
        revision = state.revision
        request = command('session-1', 'restart', 'restart_study_setup', revision)
        result = self.dispatcher.dispatch(request)
        self.assertEqual(result.status, 'applied')
        fresh = self.store.load('host-study')
        self.assertEqual(fresh.completion_status, CompletionStatus.DRAFT)
        self.assertEqual(fresh.name, state.name)
        self.assertEqual(fresh.revision, revision + 1)
        self.assertEqual(fresh.jobs, [])
        self.assertEqual(fresh.selected_pocket_ids, [])
        draft = fresh.workflow_data['restart_setup_draft']
        self.assertEqual(draft['input_pdb'], str(source))
        self.assertEqual(draft['pocket_engine_choice'], 'p2rank')
        self.assertNotIn('working_directory', draft)
        archived = self.store.path_for('host-study').parent / 'previous-setup-attempts' / f'revision-{revision}.json'
        self.assertEqual(json.loads(archived.read_text())['selected_pocket_ids'], ['P1'])
        self.assertEqual(CommandDispatcher(self.controller, 'session-1').dispatch(request).revision, fresh.revision)
        self.assertTrue(source.is_file())

    def test_restart_and_removal_respect_active_work_and_saved_protocols(self):
        state = self.store.load('host-study')
        state.workflow_data['study_setup'] = {'input_structure': 'target.cif'}
        state.jobs.append(Job('prep', 'site_exploration', JobStatus.RUNNING))
        self.store.save(state)
        for operation in ('restart_study_setup', 'discard_unsaved_study'):
            result = self.dispatcher.dispatch(command('session-1', operation, operation, state.revision))
            self.assertIn('current calculation', result.error)
        state.jobs[0].status = JobStatus.COMPLETED
        state.artifacts.append(ArtifactRecord('bundle', 'protocol_bundle', 'saved.duprotocol'))
        self.store.save(state)
        for operation in ('restart_study_setup', 'discard_unsaved_study'):
            result = self.dispatcher.dispatch(command('session-1', operation, operation, state.revision))
            self.assertIn('saved protocol', result.error)

    def test_remove_unsaved_study_keeps_its_files_and_record(self):
        source = Path(self.temporary.name) / 'target.cif'
        source.write_text('data_target\n')
        state = self.store.load('host-study')
        state.workflow_data['study_setup'] = {'input_structure': str(source)}
        self.store.save(state)
        result = self.dispatcher.dispatch(command('session-1', 'discard', 'discard_unsaved_study', state.revision))
        self.assertEqual(result.status, 'applied')
        self.assertEqual(self.store.list_studies(), [])
        self.assertEqual(self.store.load('host-study').workflow_data['study_setup']['input_structure'], str(source))
        self.assertEqual(source.read_text(), 'data_target\n')

    def test_concurrent_launch_attempts_create_one_stage(self):
        revision = self.store.load("host-study").revision
        commands = [
            command("session-1", f"start-{index}", "start_pocket_review", revision, {"candidates": self.candidates})
            for index in range(2)
        ]
        responses = []
        threads = [threading.Thread(target=lambda item=item: responses.append(self.dispatcher.dispatch(item))) for item in commands]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        self.assertEqual([item.status for item in responses].count("applied"), 1)
        self.assertEqual(len(self.store.load("host-study").jobs), 1)

    def test_duplicate_approval_request_creates_one_approval_after_restart(self):
        initial = self.store.load("host-study").revision
        started = self.dispatcher.dispatch(command(
            "session-1", "start", "start_pocket_review", initial, {"candidates": self.candidates},
        ))
        decision_id = started.result["decision"]["id"]
        approve = command(
            "session-1", "approve-once", "resolve_decision", started.revision,
            {"decision_id": decision_id, "selections": ["P1"], "actor": "scientist"},
        )
        first = self.dispatcher.dispatch(approve)
        self.assertEqual(first.status, "applied")
        replayed = CommandDispatcher(StudyController(self.store), "session-1").dispatch(approve)
        self.assertEqual(replayed.status, "applied")
        self.assertEqual(len(self.store.load("host-study").approvals), 1)

    def test_reconcile_never_calls_abandoned_process_successful(self):
        state = self.store.load("host-study")
        state.jobs.append(Job("job-1", "docking", JobStatus.RUNNING))
        state.completion_status = CompletionStatus.RUNNING
        state.current_stage = "docking"
        self.store.save(state)
        self.assertEqual(reconcile_interrupted_jobs(self.store), 1)
        recovered = self.store.load("host-study")
        self.assertEqual(recovered.jobs[0].status, JobStatus.INTERRUPTED)
        self.assertEqual(recovered.completion_status, CompletionStatus.INTERRUPTED)

    def test_json_lines_returns_framed_response_and_rejects_unknown_fields(self):
        request = command("session-1", "snapshot", "snapshot").to_dict()
        source = io.StringIO(json.dumps(request) + "\n" + json.dumps({**request, "python": "bad"}) + "\n")
        target = io.StringIO()
        serve_json_lines(self.dispatcher, source, target)
        responses = [json.loads(line) for line in target.getvalue().splitlines()]
        self.assertEqual(responses[0]["status"], "applied")
        self.assertEqual(responses[1]["status"], "error")

    def test_host_process_owns_workspace_and_uses_only_framed_stdout(self):
        script = Path(__file__).parents[1] / "libexec" / "docking-universal-application-host.py"
        root = Path(self.temporary.name) / "process-host"
        process = subprocess.Popen(
            [sys.executable, str(script), "--state-root", str(root), "--session-id", "process-session"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "libexec")},
        )
        try:
            ready = json.loads(process.stdout.readline())
            self.assertEqual(ready["type"], "ready")
            second = subprocess.run(
                [sys.executable, str(script), "--state-root", str(root)],
                text=True, capture_output=True, timeout=3,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "libexec")},
            )
            self.assertEqual(second.returncode, 2)
            self.assertEqual(json.loads(second.stderr)["type"], "fatal")
            create = Command(
                "new-study", "process-session", "create", "create_study", {"name": "New study"},
            )
            process.stdin.write(json.dumps(create.to_dict()) + "\n")
            process.stdin.flush()
            response = json.loads(process.stdout.readline())
            self.assertEqual(response["status"], "applied")
            self.assertEqual(response["result"]["study"]["name"], "New study")
        finally:
            process.stdin.close()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()

    def test_create_request_is_idempotent_after_host_restart(self):
        new_store = JsonStudyStore(Path(self.temporary.name) / "create-replay")
        request = Command("created", "session-1", "create-once", "create_study", {"name": "Created"})
        first = CommandDispatcher(StudyController(new_store), "session-1").dispatch(request)
        second = CommandDispatcher(StudyController(new_store), "session-1").dispatch(request)
        self.assertEqual(first.status, "applied")
        self.assertEqual(second.status, "applied")
        self.assertEqual(new_store.load("created").revision, 1)

    def test_remove_study_hides_it_without_deleting_retained_state(self):
        retained_path = self.store.path_for("host-study")
        response = self.dispatcher.dispatch(command(
            "session-1", "remove", "remove_study",
        ))
        self.assertEqual(response.status, "applied")
        self.assertTrue(response.result["external_outputs_preserved"])
        self.assertTrue(retained_path.is_file())
        self.assertEqual(self.store.list_studies(), [])
        self.assertIn(
            "removed_from_library_at",
            self.store.load("host-study").workflow_data,
        )

    def test_remove_study_waiting_for_pocket_decision(self):
        self.controller.start_pocket_review("host-study", [
            PocketCandidate(**self.candidates[0])
        ])
        response = self.dispatcher.dispatch(command(
            "session-1", "remove", "remove_study", payload={"override_stale_job": True},
        ))
        self.assertEqual(response.status, "applied")
        self.assertEqual(self.store.list_studies(), [])
        self.assertTrue(self.store.load("host-study").pending_decisions)

        self.controller.create_study("fresh", "Fresh study")
        self.dispatcher._assert_no_other_active_study("fresh")
        from docking_universal.orchestration import ProtocolWorkflowRunner
        runner = ProtocolWorkflowRunner(self.controller, Path("unused-prepare"))
        runner._assert_no_active_stage()

    def test_remove_study_rejects_running_and_queued_calculations(self):
        for status in (JobStatus.RUNNING, JobStatus.QUEUED):
            with self.subTest(status=status):
                state = self.store.load("host-study")
                state.jobs = [Job("work", "preparation", status)]
                self.store.save(state)
                response = self.dispatcher.dispatch(command(
                    "session-1", f"remove-{status.value}", "remove_study",
                ))
                self.assertEqual(response.status, "rejected")
                self.assertEqual(len(self.store.list_studies()), 1)

    def test_override_removes_broken_job_record_but_rejects_live_worker(self):
        state = self.store.load("host-study")
        state.jobs = [Job("broken", "preparation", JobStatus.RUNNING)]
        self.store.save(state)
        runner = self.dispatcher.workflow_runner = Mock()
        runner.has_live_worker.return_value = True
        blocked = self.dispatcher.dispatch(command(
            "session-1", "live", "remove_study", payload={"override_stale_job": True},
        ))
        self.assertEqual(blocked.status, "rejected")
        runner.has_live_worker.return_value = False
        removed = self.dispatcher.dispatch(command(
            "session-1", "broken", "remove_study", payload={"override_stale_job": True},
        ))
        self.assertEqual(removed.status, "applied")
        self.assertEqual(self.store.list_studies(), [])


if __name__ == "__main__":
    unittest.main()
