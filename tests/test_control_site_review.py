"""Site-first controls must not skip lookup, review, or site-specific authority."""
import json
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import time
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.error import URLError

from docking_universal.orchestration import ProtocolWorkflowRunner
from docking_universal.protocol_finalization import FinalizationSettings, request_from_study, sha256
from docking_universal.services.control_review import (
    NoControlSiteSelected, read_reviewed_control_inputs, reviewed_control_inputs,
)
from docking_universal.services.finalization import build_site_guided_protocol


class ControlSiteReviewTests(unittest.TestCase):
    def test_reviewed_control_waits_for_slow_persisted_job_without_polling_state(self):
        self.prepare()
        approved = self.approve(['B1'])
        original_save = self.store.save
        delayed = []
        def slow_job_save(state, **kwargs):
            if not delayed and any(job.stage == 'control_validation' and job.request_id == 'slow-control' for job in state.jobs):
                delayed.append(True)
                time.sleep(2.5)
            return original_save(state, **kwargs)
        with patch.object(self.store, 'save', side_effect=slow_job_save):
            result = self.runner.start_control_validation('workflow', {}, request_id='slow-control', expected_revision=approved.revision)
            self.assertTrue(delayed)
            self.assertEqual(result['stage'], 'control_validation')
            self.assertTrue(result['job_id'])
            state = self.wait(lambda value: bool(value.workflow_data.get('latest_control_status')))
            self.assertTrue(any(job.id == result['job_id'] for job in state.jobs))

    def test_host_reopens_site_review_with_current_revision(self):
        from docking_universal.host import CommandDispatcher
        from docking_universal.viewer.messages import Command
        self.prepare()
        approved = self.approve(['B1'])
        dispatcher = CommandDispatcher(self.controller, 'test-session')
        command = Command(study_id='workflow', session_id='test-session', request_id='reopen-host',
                          operation='reopen_site_review', payload={}, expected_revision=approved.revision)
        response = dispatcher.dispatch(command)
        self.assertEqual(response.status, 'applied', response.error)
        self.assertEqual(response.result['decision']['kind'], 'select_pockets')
        self.assertEqual(self.store.load('workflow').selected_pocket_ids, [])
        self.assertEqual(dispatcher.dispatch(command).status, 'replayed')

    def test_reopen_site_review_preserves_history_and_requires_new_approval(self):
        from docking_universal.protocol_finalization import approved_regions_from_study
        self.prepare()
        approved = self.approve(['B1'])
        original = approved.approvals[-1]
        source = Path(approved.workflow_data['preparation_root']) / 'receptor/receptor.log'
        before = source.read_bytes() if source.is_file() else None
        decision = self.controller.reopen_site_review('workflow', expected_revision=approved.revision, request_id='reopen-1')
        reopened = self.store.load('workflow')
        self.assertEqual(reopened.selected_pocket_ids, [])
        self.assertEqual(reopened.approvals[-1], original)
        self.assertEqual(reopened.pending_decisions[0].id, decision.id)
        self.assertEqual(reopened.active_job.stage, 'pocket_review')
        self.assertFalse(decision.automation_eligible)
        with self.assertRaisesRegex(ValueError, 'approved'):
            approved_regions_from_study(reopened)
        replay = self.controller.reopen_site_review('workflow', expected_revision=approved.revision, request_id='reopen-1')
        self.assertEqual(replay.id, decision.id)
        self.controller.resolve_decision('workflow', decision.id, ('L1',), actor='test-user',
                                         expected_revision=reopened.revision)
        changed = self.store.load('workflow')
        self.assertEqual(changed.selected_pocket_ids, ['L1'])
        self.assertEqual(len(changed.approvals), len(approved.approvals) + 1)
        self.assertEqual(changed.approvals[-2], original)
        self.assertEqual(approved_regions_from_study(changed)[0][0]['box_label'], 'L1')
        if before is not None:
            self.assertEqual(source.read_bytes(), before)

    def test_reopen_site_review_refuses_after_downstream_work_or_stale_revision(self):
        from docking_universal.models import Job, JobStatus
        from docking_universal.state import RevisionConflictError
        self.prepare()
        approved = self.approve(['B1'])
        with self.assertRaises(RevisionConflictError):
            self.controller.reopen_site_review('workflow', expected_revision=approved.revision - 1)
        approved.jobs.append(Job(id='old-control', stage='control_validation', status=JobStatus.FAILED))
        self.store.save(approved)
        state = self.store.load('workflow')
        before = self.store.path_for('workflow').read_bytes()
        with self.assertRaisesRegex(ValueError, 'downstream'):
            self.controller.reopen_site_review('workflow', expected_revision=state.revision)
        self.assertEqual(self.store.path_for('workflow').read_bytes(), before)

    def setUp(self):
        from tests.test_protocol_workflow import ProtocolWorkflowTests
        self.fixture = ProtocolWorkflowTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root, self.store, self.controller = self.fixture.root, self.fixture.store, self.fixture.controller
        self.fixture.input.write_text(self.fixture.input.read_text() +
            "ATOM      3  CA  ALA A   2      44.000   0.000   3.000  1.00 10.00           C\n" +
            "HETATM    2  C1  LIG A 101       1.000   2.000   3.000  1.00 10.00           C\n")
        self.executable = self.fixture.executable()
        self.executable.write_text("\n".join(line for line in self.executable.read_text().splitlines()
                                                if "pdb_ligand_site_evidence.json" not in line) + "\n")
        (self.executable.parent / "docking-universal-run.py").write_text(
            "import sys,json,zipfile\nfrom pathlib import Path\n"
            "a=sys.argv[1:]; o=Path(a[a.index('--out')+1]); o.mkdir(parents=True)\n"
            "r=json.loads(Path(a[a.index('--reviewed-control-inputs')+1]).read_text()); assets=r['assets']\n"
            "p={'schema_name':'docking-universal-protocol','protocol_type':'control-validated',"
            "'unknown_docking_allowed':True,'control_status':'approved','engine':r['engine'],"
            "'locked_inputs':{'receptor_sha256':assets['receptor_pdbqt']['sha256'],'box_sha256':assets['box']['sha256']}}\n"
            "with zipfile.ZipFile(o/'control.duprotocol','w') as z:\n"
            " z.writestr('bundle_manifest.json',json.dumps({'protocol':'protocol.json'})); z.writestr('protocol.json',json.dumps(p))\n"
            "(o/'report').mkdir(); (o/'report/control.pdf').write_bytes(b'fixture')\n"
            "(o/'study_manifest.json').write_text(json.dumps({'fixture':True}))\n"
        )
        self.runner = ProtocolWorkflowRunner(self.controller, self.executable)
        self.addCleanup(self.runner.shutdown)
        self.payload = dict(input_structure=str(self.fixture.input), output_directory=str(self.root / "study"),
            ligand_resname="LIG", ligand_chain_id="A", ligand_residue_number="101",
            engine="vina", control_tier="quick", geostd_library=str(self.root))

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = self.store.load("workflow")
            if predicate(state):
                return state
            time.sleep(.02)
        self.fail(str(self.store.load("workflow").workflow_data))

    def fake_lookup(self, source, boxes, output, **_kwargs):
        from docking_universal_pocket_evidence import group_ligand_sites
        output = Path(output)
        output.mkdir(parents=True, exist_ok=True)
        ligand = output / "remote.pdb"
        ligand.write_text("".join(
            f"HETATM{i:5d}  C{i:<2} DRG Z 201    {40 + i:8.3f}{2:8.3f}{3:8.3f}  1.00 20.00           C\n"
            for i in range(1, 7)))
        evidence = {"status": "completed", "pocket_engine": "fpocket", "candidate_entries": ["9XYZ"],
                    "evidence": [{"entry": "9XYZ", "source_ligand_id": "9XYZ/DRG/Z/201", "ligand": "DRG",
                        "ligand_chain": "Z", "ligand_residue": "201", "evidence_class": "exact_sequence_match",
                        "aligned_ligand_pdb": ligand.name, "matched_cavity": None}], "skipped": []}
        evidence["ligand_site_groups"] = group_ligand_sites(evidence, output)
        (output / "pdb_ligand_site_evidence.json").write_text(json.dumps(evidence))
        return evidence

    def prepare(self, *, online=True, lookup=None):
        payload = dict(self.payload, pdb_pocket_evidence="related-structures" if online else "off")
        with patch("docking_universal_pocket_evidence.collect_pocket_evidence", side_effect=lookup or self.fake_lookup) as collect:
            response = self.runner.start_control_validation("workflow", payload, request_id="prepare",
                                                           expected_revision=self.store.load("workflow").revision)
            state = self.wait(lambda value: bool(value.pending_decisions))
            self.assertEqual(response["stage"], "preparation_and_pocket_detection")
        return state, collect

    def approve(self, labels):
        state = self.store.load("workflow")
        self.controller.resolve_decision("workflow", state.pending_decisions[0].id, labels,
            actor="test-user", rationale="Synthetic site-review regression", request_id="approve", expected_revision=state.revision)
        return self.store.load("workflow")

    def test_control_reference_reads_long_component_id_from_mmcif(self):
        from docking_universal.services.control_review import _reference_heavy_atoms
        from tests.test_structure_input import MMCIF

        source = self.root / "reference.cif"
        source.write_text(MMCIF.replace("LIG", "AB123"))
        self.assertEqual(_reference_heavy_atoms(source, ("AB123", "B", "401")), [(1.0, 1.0, 1.0)])
        self.assertEqual(_reference_heavy_atoms(source, ("AB1", "B", "401")), [])

    def test_control_retry_reuses_preflight_input_but_protects_outputs(self):
        from docking_universal.protocol_finalization import sha256

        source = Path(self.payload["input_structure"])
        preparation = Path(self.payload["output_directory"]) / "preparation"
        cache = preparation / ".docking-universal-inputs" / sha256(source)
        cache.mkdir(parents=True)
        (cache / source.name).write_bytes(source.read_bytes())
        revision = self.store.load("workflow").revision
        with patch.object(self.runner, "start_preparation", return_value={}) as start:
            self.runner.start_control_validation(
                "workflow", self.payload, request_id="retry", expected_revision=revision,
            )
            start.assert_called_once()
            (preparation / "result.log").touch()
            with self.assertRaisesRegex(ValueError, "already contains preparation outputs"):
                self.runner.start_control_validation(
                    "workflow", self.payload, request_id="retry-with-output", expected_revision=revision,
                )
            start.assert_called_once()

    def test_bound_control_looks_up_other_sites_and_pauses_before_search(self):
        self.payload["maximum_ca_rmsd_angstrom"] = 2.5
        state, lookup = self.prepare()
        self.assertEqual(state.workflow_data["study_setup"]["pathway"], "control")
        self.assertEqual(state.workflow_data["study_setup"]["site_mode"], "ligand")
        self.assertFalse(state.workflow_data["study_setup"]["predict_pockets_with_ligand"])
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(lookup.call_args.kwargs["maximum_ca_rmsd_angstrom"], 2.5)
        self.assertEqual(state.workflow_data["study_setup"]["maximum_ca_rmsd_angstrom"], 2.5)
        self.assertEqual(Path(lookup.call_args.args[0]).resolve(), self.fixture.input.resolve())
        self.assertEqual({row["label"] for row in state.workflow_data["pocket_candidates"]}, {"B1", "L1"})
        self.assertFalse(state.selected_pocket_ids)
        self.assertFalse(any(job.stage == "control_validation" for job in state.jobs))
        self.assertFalse((self.root / "study/control").exists())

    def test_offline_control_does_not_query_and_still_reviews_sites(self):
        state, lookup = self.prepare(online=False)
        lookup.assert_not_called()
        self.assertEqual(state.workflow_data["study_setup"]["pdb_pocket_evidence"], "off")
        self.assertTrue(state.pending_decisions)

    def test_native_ligand_only_handoff_builds_only_exact_unscored_input_site(self):
        text = '\n'.join(line for line in self.executable.read_text().splitlines()
                         if '_pocket1.conf' not in line)
        text += '\nprintf \'{"site_mode":"ligand","status":"prepared"}\\n\' > "$root/native-preparation.json"\n'
        self.executable.write_text(text)
        state, lookup = self.prepare(online=False)
        lookup.assert_not_called()
        candidates = state.workflow_data['pocket_candidates']
        self.assertEqual([row['id'] for row in candidates], ['B1'])
        self.assertEqual(candidates[0]['evidence']['source'], 'input_bound_ligand')
        self.assertIn('not independent supporting evidence', candidates[0]['evidence']['evidence_role'])
        self.assertFalse(state.selected_pocket_ids)
        self.assertFalse(any(job.stage == 'control_validation' for job in state.jobs))

    def test_control_can_predict_additional_pockets_even_with_lookup_off(self):
        self.payload["predict_pockets_with_ligand"] = True
        self.payload["pocket_engine"] = "p2rank"
        state, lookup = self.prepare(online=False)
        lookup.assert_not_called()
        self.assertTrue(state.workflow_data["study_setup"]["predict_pockets_with_ligand"])
        self.assertEqual(state.workflow_data["study_setup"]["pathway"], "control")
        self.assertEqual(state.workflow_data["study_setup"]["site_mode"], "ligand")
        self.assertEqual(state.workflow_data["study_setup"]["pocket_engine"], "p2rank")
        # Native detector fixture supplies P1; B1 remains an unscored exact-input site.
        self.assertIn("B1", [row["id"] for row in state.workflow_data["pocket_candidates"]])
        candidates = state.workflow_data['pocket_candidates']
        source_ids = {row['id'] for row in candidates}
        source_ids.update(identity for row in candidates
                          for identity in (row.get('evidence', {}).get('site_group') or {}).get('member_ids', []))
        self.assertIn('P1', source_ids)
        # Prediction still ran and its source is retained. A proposal covering
        # the same complete experimental ligand need not be a second option.
        if len(candidates) == 1:
            self.assertIn('P1', candidates[0]['evidence']['site_group']['member_ids'])
            self.assertIn('B1', candidates[0]['evidence']['site_group']['member_ids'])
        self.assertFalse(any(job.stage == "control_validation" for job in state.jobs))

    def test_downloaded_inputs_in_existing_study_folder_are_allowed(self):
        inputs = self.root / 'study/inputs'
        inputs.mkdir(parents=True)
        sentinel = inputs / 'downloaded.cif'
        sentinel.write_text('retained original input')
        self.prepare(online=False)
        self.assertEqual(sentinel.read_text(), 'retained original input')

    def test_existing_preparation_is_not_overwritten(self):
        existing = self.root / 'study/preparation'
        existing.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'already contains'):
            self.runner.start_control_validation('workflow', self.payload,
                request_id='prepare', expected_revision=self.store.load('workflow').revision)

    def test_failed_lookup_preserves_preparation_and_reports_unavailable(self):
        state, _ = self.prepare(lookup=URLError("connection unavailable"))
        self.assertEqual(state.workflow_data["pdb_pocket_evidence"]["status"], "unavailable")
        self.assertTrue(Path(state.workflow_data["preparation_root"]).is_dir())
        self.assertFalse(state.workflow_data.get("latest_control_status"))

    def test_control_cannot_start_before_site_approval(self):
        state, _ = self.prepare()
        from docking_universal.application import ActiveStageError
        with self.assertRaises((ValueError, ActiveStageError)):
            self.runner.start_control_validation("workflow", {}, request_id="control", expected_revision=state.revision)

    def test_multiple_selected_sites_do_not_share_control_authority(self):
        self.prepare()
        state = self.approve(["B1", "L1"])
        preview = reviewed_control_inputs(state)
        self.assertEqual(preview["tested_box_label"], "B1")
        self.assertEqual(preview["untested_box_labels"], ["L1"])
        prep_log = Path(state.workflow_data["preparation_root"]) / "run.log"
        before = sha256(prep_log)
        self.runner.start_control_validation("workflow", {}, request_id="control", expected_revision=state.revision)
        state = self.wait(lambda value: bool(value.workflow_data.get("latest_control_status")))
        self.assertEqual(state.workflow_data["latest_control_status"], "approved")
        self.assertFalse(any(item.kind == "protocol_bundle" for item in state.artifacts))
        self.assertTrue(any(item.kind == "control_protocol_bundle" for item in state.artifacts))
        self.assertFalse(state.workflow_data["control_site_review"]["all_selected_sites_validated"])
        self.assertEqual(state.scientific_authority.value, 'exploratory_no_control')
        self.assertEqual(before, sha256(prep_log))
        request = request_from_study(state, FinalizationSettings(), self.root / "final", exploratory_use_approved=True)
        record = build_site_guided_protocol(state, request, libexec=self.executable.parent)
        self.assertEqual(len(record["docking_regions"]), 2)
        self.assertEqual(record["protocol_type"], "site-guided-exploratory")
        self.assertFalse(record["unknown_docking_allowed"])
        self.assertEqual(record["related_site_control"]["untested_box_labels"], ["L1"])

    def test_one_selected_tested_site_can_receive_its_own_control_bundle(self):
        self.prepare()
        state = self.approve(["B1"])
        self.runner.start_control_validation("workflow", {}, request_id="control", expected_revision=state.revision)
        state = self.wait(lambda value: bool(value.workflow_data.get("latest_control_status")))
        self.assertTrue(any(item.kind == "protocol_bundle" for item in state.artifacts))
        self.assertTrue(state.workflow_data["control_site_review"]["all_selected_sites_validated"])
        self.assertEqual(state.scientific_authority.value, 'control_approved')

    def test_failed_control_retry_keeps_partial_attempt_and_approved_site(self):
        self.prepare()
        state = self.approve(['B1'])
        script = self.executable.parent / 'docking-universal-run.py'
        successful_script = script.read_text()
        script.write_text('import sys\nfrom pathlib import Path\n'
                          'a=sys.argv; out=Path(a[a.index("--out")+1]); out.mkdir(parents=True)\n'
                          '(out / "partial.txt").write_text("retained")\nsys.exit(1)\n')
        self.runner.start_control_validation('workflow', {}, request_id='failed-control', expected_revision=state.revision)
        failed = self.wait(lambda s: s.workflow_data.get('latest_control_status') == 'failed' and not s.active_job)
        old_output = Path(failed.workflow_data['latest_control_output'])
        old_review = failed.workflow_data['control_site_review'].copy()
        self.assertEqual((old_output / 'partial.txt').read_text(), 'retained')
        script.write_text(successful_script)
        self.runner.start_control_validation('workflow', {'retry': True}, request_id='retry-control', expected_revision=failed.revision)
        done = self.wait(lambda s: s.workflow_data.get('latest_control_status') == 'approved')
        self.assertEqual((old_output / 'partial.txt').read_text(), 'retained')
        self.assertIn(old_review, done.workflow_data['control_site_review_history'])
        self.assertIn('.docking-universal-control-attempts', done.workflow_data['latest_control_output'])
        self.assertEqual(done.selected_pocket_ids, state.selected_pocket_ids)
        self.assertTrue(any(item.kind == 'protocol_bundle' for item in done.artifacts))

    def test_unapproved_completed_control_can_be_retried_without_overwriting(self):
        self.prepare()
        state = self.approve(['B1'])
        script = self.executable.parent / 'docking-universal-run.py'
        successful_script = script.read_text()
        script.write_text('import sys\nfrom pathlib import Path\n'
                          'a=sys.argv; out=Path(a[a.index("--out")+1]); out.mkdir(parents=True)\n'
                          '(out / "prior-result.txt").write_text("retained")\n')
        self.runner.start_control_validation('workflow', {}, request_id='first-control', expected_revision=state.revision)
        first = self.wait(lambda s: s.workflow_data.get('latest_control_status') == 'not_approved' and not s.active_job)
        old_output = Path(first.workflow_data['latest_control_output'])
        script.write_text(successful_script)
        self.runner.start_control_validation('workflow', {'retry': True}, request_id='retry-control', expected_revision=first.revision)
        done = self.wait(lambda s: s.workflow_data.get('latest_control_status') == 'approved')
        self.assertEqual((old_output / 'prior-result.txt').read_text(), 'retained')
        self.assertIn('.docking-universal-control-attempts', done.workflow_data['latest_control_output'])
        self.assertEqual(done.selected_pocket_ids, state.selected_pocket_ids)

    def test_remote_site_only_cannot_test_the_other_experimental_ligand(self):
        self.prepare()
        state = self.approve(["L1"])
        with self.assertRaises(NoControlSiteSelected):
            reviewed_control_inputs(state)
        request = request_from_study(state, FinalizationSettings(), self.root / "final", exploratory_use_approved=True)
        self.assertEqual(request.regions[0]["box_label"], "L1")

    def test_selected_box_changes_are_rejected_before_control(self):
        self.prepare()
        state = self.approve(["B1", "L1"])
        contract = reviewed_control_inputs(state)
        Path(contract["assets"]["box"]["path"]).write_text("changed")
        with self.assertRaises(ValueError):
            reviewed_control_inputs(state)

    def test_reference_retained_as_cofactor_cannot_be_redocked_against_itself(self):
        self.prepare(online=False)
        state = self.approve(['B1'])
        artifact = next(a for a in state.artifacts if a.kind == 'prepared_receptor')
        Path(artifact.path).write_text(
            'HETATM    2  C1  LIG A 101       1.000   2.000   3.000  1.00 10.00     0.125 C\n')
        state.artifacts = [replace(a, sha256=sha256(Path(artifact.path)))
                           if a.id == artifact.id else a for a in state.artifacts]
        self.store.save(state)
        with self.assertRaisesRegex(ValueError, 'reference LIG:A:101 is still present'):
            self.runner.start_control_validation('workflow', {}, request_id='bad-control',
                expected_revision=state.revision)
        self.assertFalse(any(j.stage == 'control_validation' for j in self.store.load('workflow').jobs))
        self.assertFalse((self.root / 'study/control').exists())

    def test_native_boundary_rejects_reference_even_with_matching_receptor_hash(self):
        self.prepare(online=False)
        contract = reviewed_control_inputs(self.approve(['B1']))
        receptor = Path(contract['assets']['receptor_pdbqt']['path'])
        receptor.write_text('HETATM    2  C1  LIG A 101       1.000   2.000   3.000  1.00 10.00     0.125 C\n')
        contract['assets']['receptor_pdbqt']['sha256'] = sha256(receptor)
        path = self.root / 'retained-reference-contract.json'
        path.write_text(json.dumps(contract))
        with self.assertRaisesRegex(ValueError, 'reference LIG:A:101 is still present'):
            read_reviewed_control_inputs(path)
        receptor.write_text(receptor.read_text().replace('LIG A 101', 'LIG B 101'))
        contract['assets']['receptor_pdbqt']['sha256'] = sha256(receptor)
        path.write_text(json.dumps(contract))
        read_reviewed_control_inputs(path)  # Another exact instance is not this reference.

    def test_native_boundary_rechecks_contract_and_retained_files(self):
        self.prepare()
        contract = reviewed_control_inputs(self.approve(["B1", "L1"]))
        path = self.root / "contract.json"
        path.write_text(json.dumps(contract))
        expected = sha256(path)
        read_reviewed_control_inputs(path, expected_sha256=expected)
        path.write_text(path.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "record changed"):
            read_reviewed_control_inputs(path, expected_sha256=expected)
        path.write_text(json.dumps(contract))
        Path(contract["assets"]["receptor_pdbqt"]["path"]).write_text("changed")
        with self.assertRaisesRegex(ValueError, "receptor_pdbqt"):
            read_reviewed_control_inputs(path)

    def test_native_control_uses_reviewed_inputs_without_repreparation_or_search(self):
        from rdkit import Chem
        from rdkit.Chem import AllChem
        molecule = Chem.AddHs(Chem.MolFromSmiles("C1CCCCCCCCCCC1"))
        AllChem.EmbedMolecule(molecule, randomSeed=73)
        molecule = Chem.RemoveHs(molecule)
        for index, atom in enumerate(molecule.GetAtoms(), 1):
            info = Chem.AtomPDBResidueInfo()
            info.SetName(f" C{index:<2}")
            info.SetResidueName("LIG")
            info.SetChainId("A")
            info.SetResidueNumber(101)
            info.SetIsHeteroAtom(True)
            atom.SetMonomerInfo(info)
        self.fixture.input.write_text("ATOM      1  CA  GLY A   1      -6.000   0.000   0.000  1.00 10.00           C\n"
                                      + Chem.MolToPDBBlock(molecule))
        template = self.root / "template.sdf"
        with Chem.SDWriter(str(template)) as writer:
            writer.write(molecule)
        self.prepare(online=False)
        contract = reviewed_control_inputs(self.approve(["B1"]))
        record = self.root / "reviewed.json"
        record.write_text(json.dumps(contract))
        native = Path(__file__).resolve().parents[1] / "libexec/docking-universal-control"
        spy_output = self.root / "native-calibration-args.json"
        spy = self.root / "spy-cli"
        spy.write_text(f"#!{sys.executable}\nimport json,sys\nfrom pathlib import Path\n"
                       "assert sys.argv[1]=='calibrate', 'Preparation or another scientific stage was unexpectedly invoked'\n"
                       f"Path({str(spy_output)!r}).write_text(json.dumps(sys.argv[1:]))\n")
        spy.chmod(0o755)
        prep_log = Path(contract['preparation_root']) / 'run.log'
        before = sha256(prep_log)
        output = self.root / "native-control"
        process = subprocess.run(["bash", str(native), "--complex", str(self.fixture.input),
            "--ligand-id", "LIG:A:101", "--ligand-template", str(template),
            "--reviewed-inputs", str(record), "--reviewed-inputs-sha256", sha256(record),
            "--no-visuals", "--non-interactive", "--out", str(output)],
            env=dict(os.environ, DOCKING_UNIVERSAL_CLI=str(spy), DOCKING_UNIVERSAL_PYTHON=sys.executable,
                     DOCKING_UNIVERSAL_LOG_MODE="file"),
            capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr +
                         ((output / 'run.log').read_text() if (output / 'run.log').exists() else ''))
        command = json.loads(spy_output.read_text())
        self.assertEqual(command[command.index('--receptor-pdbqt') + 1], contract['assets']['receptor_pdbqt']['path'])
        self.assertEqual(command[command.index('--box') + 1], contract['assets']['box']['path'])
        self.assertFalse(list((output / '01_preparation').glob('*_receptor_prep')))
        self.assertEqual(before, sha256(prep_log))


if __name__ == "__main__":
    unittest.main()
