#!/usr/bin/env python3
"""End-to-end regression tests for reusable protocol finalization.

These tests deliberately start after receptor preparation.  Finalization must
consume the approved retained artifacts; it must never run scientific
preparation a second time.
"""

import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from docking_universal.protocol_finalization import (
    FinalizationSettings,
    ProtocolFinalizationRequest,
    ProtocolRecordInputs,
    build_protocol_record,
    build_site_guided_report_manifest,
    publish_final_outputs,
    selected_region_records,
)
from docking_universal_bundle import create_bundle, extract_bundle, sha256
from docking_universal.services.finalization import finalize_site_guided_protocol, _all_candidate_regions


ROOT = Path(__file__).resolve().parents[1]
SCREEN = ROOT / "libexec" / "docking-universal-screen.py"
REPORT_SCRIPT = ROOT / "libexec" / "docking-universal-pdf-report.py"
LIGAND = ROOT / "examples" / "tutorials" / "01_bound_ligand" / "inputs" / "rilpivirine_pubchem.sdf"


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_script("docking_universal_pdf_report_integration", REPORT_SCRIPT)


class ProtocolFinalizationIntegrationTests(unittest.TestCase):
    def test_control_diagram_grouping_requires_same_verified_cluster(self):
        clusters = [dict(cluster_id=3, best_energy_kcal_per_mol=-9, rmsd_angstrom=.5),
                    dict(cluster_id=4, best_energy_kcal_per_mol=-8, rmsd_angstrom=1.2)]
        self.assertTrue(REPORT.control_diagrams_share_cluster(clusters, {'lowest_rmsd_angstrom': .5}))
        clusters[1]['rmsd_angstrom'] = .2
        self.assertFalse(REPORT.control_diagrams_share_cluster(clusters, {'lowest_rmsd_angstrom': .2}))
        self.assertFalse(REPORT.control_diagrams_share_cluster(clusters, {'lowest_rmsd_angstrom': .1}))

    def test_control_diagrams_reject_legacy_style(self):
        with tempfile.TemporaryDirectory() as temporary:
            diagram = Path(temporary) / 'control.png'
            diagram.write_bytes(b'image')
            manifest = diagram.with_suffix('.manifest.json')
            manifest.write_text(json.dumps({'schema_name': 'docking-universal-sdf-plip2d'}))
            self.assertFalse(REPORT.approved_interaction_diagram(diagram))
            manifest.write_text(json.dumps({'schema_name': 'docking-universal-poseedit-render',
                                            'renderer_policy': 'approved-poseedit-local-v1'}))
            self.assertTrue(REPORT.approved_interaction_diagram(diagram))

    def test_unselected_ligand_site_evidence_is_retained_for_report(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temporary:
            box = Path(temporary) / 'candidate.conf'
            box.write_text('center_x = 0\ncenter_y = 0\ncenter_z = 0\nsize_x = 20\nsize_y = 20\nsize_z = 20\n')
            group = {'members': [{'label': 'P2', 'pocket_prediction': {'score': 8}}],
                     'ligands': [{'observation': {'ligand': 'ID8'}}]}
            candidate = {'label': 'B1', 'box_artifact_id': 'box1',
                         'evidence': {'source': 'input_bound_ligand', 'site_group': group}}
            state = SimpleNamespace(artifacts=[SimpleNamespace(id='box1', path=str(box))],
                                    workflow_data={'pocket_candidates': [candidate]})
            records = _all_candidate_regions(state)
            self.assertEqual(records[0]['site_group'], group)
            self.assertIsNot(records[0]['site_group'], group)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.study = self.root / "study"
        self.preparation = self.study / "preparation" / "target_receptor_prep"
        self.receptor_dir = self.preparation / "receptor"
        self.cavity = self.preparation / "cavity"
        self.report_dir = self.study / "report"
        self.receptor_dir.mkdir(parents=True)
        self.cavity.mkdir(parents=True)
        self.report_dir.mkdir(parents=True)
        self.source = self.study / "target.pdb"
        self.receptor_pdb = self.receptor_dir / "target.pdb"
        self.receptor_pdbqt = self.receptor_dir / "target.pdbqt"
        pdb = "ATOM      1  CA  GLY A   1       0.000   0.000   0.000  1.00 10.00           C\nEND\n"
        self.source.write_text(pdb)
        self.receptor_pdb.write_text(pdb)
        self.receptor_pdbqt.write_text("ATOM      1  C   GLY A   1       0.000   0.000   0.000  0.00  C\n")
        self.boxes = [self._box(1, 1), self._box(2, 11)]
        self.regions = selected_region_records(self.boxes, [
            {"label": "P1", "path": self.boxes[0]},
            {"label": "P2", "path": self.boxes[1]},
        ])
        self.settings = FinalizationSettings(
            engine="vina", ph=7.4, conformers=3, seed_count=2,
            base_seed=41001, exhaustiveness=16, num_modes=15, energy_range=8,
        )
        self.protocol = self._protocol(self.regions)

    def tearDown(self):
        self.temporary.cleanup()

    def test_ad4_protocol_locks_its_own_method_and_actual_grid(self):
        from docking_universal.ad4_gpu import PINNED_ENGINE_SHA256
        from docking_universal_bundle import reconcile_protocol_engine
        self.settings = FinalizationSettings(engine='adgpu', conformers=1, seed_count=1)
        self.protocol = self._protocol(self.regions)
        self.assertEqual(self.protocol['parameters']['ad4']['lga_runs'], 20)
        self.assertFalse(set(('exhaustiveness','num_modes','energy_range_kcal_per_mol')) & set(self.protocol['parameters']))
        self.assertEqual(self.protocol['engine_implementation']['sha256'], PINNED_ENGINE_SHA256)
        self.assertEqual(self.protocol['docking_regions'][0]['ad4_grid']['actual_size'], [20.25,22.5,24.0])
        self.assertEqual(reconcile_protocol_engine(self.protocol), 'adgpu')
        with self.assertRaises(ValueError): reconcile_protocol_engine(self.protocol, 'vina')
        self.protocol['engine_implementation']['sha256'] = 'unvalidated-build'
        with self.assertRaises(ValueError): reconcile_protocol_engine(self.protocol)

    def test_real_ad4_protocol_report_states_the_actual_method_not_na_vina_fields(self):
        self.settings = FinalizationSettings(engine='adgpu')
        self.protocol = self._protocol(self.regions)
        pdf = self._write_real_report()
        text = self._normalized_pdf_strings(pdf)
        for phrase in ('AutoDock-GPU', 'AD4', 'Genetic runs per repeat', 'Heuristic evaluation cap', 'actual AD4 grid'):
            self.assertIn(phrase, text)
        self.assertNotIn('Scoring function', text)  # belongs beside results, not protocol options
        self.assertNotIn('Exhaustiveness', text)
        self.assertIn('not Vina energies', text)
        self.assertIn('no screening ligands have been docked', text)
        self.assertNotIn('Ligand docking results', text)
        for excluded in ('Population / max generations', 'Local iterations', 'Saved poses', 'Input limits'):
            self.assertNotIn(excluded, text)

    def test_real_vina_protocol_report_has_only_vina_controls_and_no_results(self):
        text = self._normalized_pdf_strings(self._write_real_report())
        for phrase in ('AutoDock Vina', 'Exhaustiveness', 'Modes per job', 'Energy range',
                       'Starting shapes per chemical state', 'Independent repeats per shape',
                       'Vina estimated binding energies', 'no screening ligands have been docked'):
            self.assertIn(phrase, text)
        for excluded in ('Genetic runs per repeat', 'Heuristic evaluation cap', 'actual AD4 grid',
                         'Ligand docking results', 'Best docking score', 'Population / max generations'):
            self.assertNotIn(excluded, text)

    def test_protocol_only_reports_use_selected_prediction_not_first_box(self):
        for engine in ('vina', 'adgpu'):
            with self.subTest(engine=engine):
                self.settings = FinalizationSettings(engine=engine)
                self._write_cavity_diagnostics()
                self.protocol = self._protocol([self.regions[1]])
                text = self._normalized_pdf_strings(self._write_real_report())
                self.assertIn('Selected fpocket score 0.7', text)
                self.assertNotIn('Selected fpocket score 0.8', text)
                self.assertIn('Box P2', text)

    def _box(self, number, center):
        path = self.cavity / f"target_pocket{number}.conf"
        path.write_text(
            f"center_x = {center}\ncenter_y = 2\ncenter_z = 3\n"
            "size_x = 20\nsize_y = 22\nsize_z = 24\n"
        )
        return path

    def _protocol(self, regions):
        return build_protocol_record(ProtocolRecordInputs(
            protocol_type="site-guided-exploratory",
            target="target",
            site_anchor="target_pocket1",
            evidence_basis="fpocket cavity analysis and user-reviewed docking boxes",
            created_utc="2026-09-12T12:00:00+00:00",
            engine=self.settings.engine,
            software={"docking_universal": "0.7.0", "python": "3.9.23"},
            region_definition="fpocket",
            fpocket_selection="reviewed",
            pocket_evidence={"mode": "off", "status": "not_requested"},
            selected_residues=[],
            engine_selection={"selected_engine": self.settings.engine, "reason": "user selected"},
            parameters=self.settings.protocol_parameters(),
            receptor_pdbqt=self.receptor_pdbqt,
            receptor_pdb=self.receptor_pdb,
            regions=regions,
            selectable_boxes=[
                {"box_label": "P1", "box_name": self.boxes[0].name, "box": str(self.boxes[0])},
                {"box_label": "P2", "box_name": self.boxes[1].name, "box": str(self.boxes[1])},
            ],
            docking_box=regions[0]["geometry"],
            receptor_preparation={"user_approved_component_removal": False},
            receptor_preparation_summary="Strict Meeko receptor preparation succeeded",
            cavity_score_threshold_used=0.1,
            pocket_review_scene=None,
            bundle_file_name="target.duprotocol",
        ))

    def _manifest(self):
        return build_site_guided_report_manifest(
            self.protocol,
            self.source,
            "0.7.0",
            {
                "docking_universal": "0.7.0", "python": "3.9.23",
                "meeko": "0.7.1", "pdbfixer": "1.11", "fpocket": "4.2",
                "rdkit": "2023.09.6", "molscrub": "0.2.2",
                "openbabel": "3.1.1", "plip": "2.4.0",
                "engine_version": "recorded when screening runs",
            },
        )

    def _write_cavity_diagnostics(self):
        (self.cavity / "pocket_selection_diagnostics.tsv").write_text(
            "rank_order\tpocket_file\tdecision\tscore\n"
            "1\tpocket1_atm.pdb\tselected\t0.8\n"
            "2\tpocket2_atm.pdb\tselected\t0.7\n"
        )
        (self.cavity / "pocket_diagnostics.tsv").write_text(
            "pocket_file\talpha_sphere_count\tretained_atom_count\n"
            "pocket1_atm.pdb\t20\t12\n"
            "pocket2_atm.pdb\t18\t10\n"
        )

    def _write_real_report(self):
        self._write_cavity_diagnostics()
        (self.report_dir / "study_summary.json").write_text(
            json.dumps(self._manifest(), indent=2) + "\n"
        )
        output = self.report_dir / "target_site-guided-report.pdf"
        # Uncompressed page streams make the content assertion below independent
        # of optional PDF-reading packages while still using the real renderer.
        import reportlab.rl_config
        old_compression = reportlab.rl_config.pageCompression
        reportlab.rl_config.pageCompression = 0
        try:
            with patch.object(sys, "argv", [str(REPORT_SCRIPT), str(self.study), "--out", str(output)]):
                with redirect_stdout(io.StringIO()):
                    REPORT.main()
        finally:
            reportlab.rl_config.pageCompression = old_compression
        return output

    @staticmethod
    def _normalized_pdf_strings(path):
        data = path.read_bytes().decode("latin-1", errors="ignore")
        strings = re.findall(r"\(((?:\\.|[^\\)])*)\)\s*Tj", data)
        text = " ".join(strings)
        text = text.replace("\\(", "(").replace("\\)", ")").replace("\\n", " ")
        return " ".join(text.split())

    def test_complete_record_matches_the_pre_extraction_cli_contract(self):
        expected = {
            "schema_name": "docking-universal-protocol", "schema_version": 1,
            "schema_status": "stable_v1", "protocol_type": "site-guided-exploratory",
            "target": "target", "site_anchor": "target_pocket1",
            "evidence_basis": "fpocket cavity analysis and user-reviewed docking boxes",
            "screening_authority": "user-confirmed-exploratory-use",
            "created_utc": "2026-09-12T12:00:00+00:00", "control_status": "not_performed",
            "unknown_docking_allowed": False, "exploratory_screening_allowed": True,
            "engine": "vina", "software": {"docking_universal": "0.7.0", "python": "3.9.23"},
            "region_definition": "fpocket", "fpocket_selection": "reviewed",
            "pdb_pocket_evidence": {"mode": "off", "status": "not_requested"},
            "selected_residues": [],
            "engine_selection": {"selected_engine": "vina", "reason": "user selected"},
            "parameters": self.settings.protocol_parameters(),
            "locked_inputs": {
                "receptor": str(self.receptor_pdbqt), "receptor_sha256": sha256(self.receptor_pdbqt),
                "receptor_pdb": str(self.receptor_pdb), "box": self.regions[0]["box"],
                "box_sha256": sha256(self.boxes[0]), "boxes": self.regions,
            },
            "docking_regions": self.regions,
            "selectable_docking_boxes": [
                {"box_label": "P1", "box_name": self.boxes[0].name, "box": str(self.boxes[0])},
                {"box_label": "P2", "box_name": self.boxes[1].name, "box": str(self.boxes[1])},
            ],
            "docking_box": self.regions[0]["geometry"],
            "receptor_preparation": {"user_approved_component_removal": False},
            "receptor_preparation_summary": "Strict Meeko receptor preparation succeeded",
            "cavity_score_threshold_used": 0.1, "pocket_review_scene": None,
            "bundle_file_name": "target.duprotocol",
            "scientific_scope": {
                "purpose": "reusable exploratory site definition",
                "does_not_establish": [
                    "pose-recovery validation", "binding affinity accuracy", "biological activity",
                ],
            },
        }
        self.assertEqual(self.protocol, expected)

    def test_mmcif_protocol_is_written_before_report_generation(self):
        source_dir = self.preparation / "source"
        source_dir.mkdir()
        (source_dir / "structure.cif").write_text("""data_TEST
_entry.id TEST
_entity.id 1
_entity.pdbx_description 'Test protein'
_entity_poly.entity_id 1
_entity_poly.type 'polypeptide(L)'
_entity_poly.pdbx_strand_id A
_entity_src_gen.entity_id 1
_entity_src_gen.pdbx_gene_src_scientific_name 'Homo sapiens'
_entity_src_gen.pdbx_host_org_scientific_name 'Escherichia coli'
""")
        (source_dir / "structure-input.json").write_text(json.dumps({
            "source_format": "mmcif",
            "assemblies": [{"id": "1", "oligomeric_details": "dimeric"}],
            "deposited_metadata": {},
        }))
        request = ProtocolFinalizationRequest(
            study_id="test", target="target", preparation_root=self.preparation,
            source_structure=self.source, receptor_pdb=self.receptor_pdb,
            receptor_pdbqt=self.receptor_pdbqt, regions=tuple(self.regions),
            settings=self.settings, approval_id="approved", evidence_revision=1,
            output_directory=self.study, exploratory_use_approved=True,
        )

        def run(command):
            if "docking-universal-pdf-report.py" in command[1]:
                protocol_path = self.study / "target_site-guided-exploratory_vina_protocol.json"
                retained = json.loads(protocol_path.read_text())
                self.assertEqual(retained["coordinate_source"]["evidence"]["assemblies"][0]["id"], "1")
                self.assertEqual(retained["target_identity"]["proteins"][0]["source_species"], ["Homo sapiens"])
                summary = json.loads((self.report_dir / "study_summary.json").read_text())
                self.assertEqual(summary["target_identity"], retained["target_identity"])
                Path(command[command.index("--out") + 1]).write_bytes(b"%PDF-1.4\n%%EOF\n")

        def bundle_writer(_protocol, _root, output):
            output.write_bytes(b"bundle")
            return output

        with patch("docking_universal.services.finalization.build_site_guided_protocol", return_value=self.protocol):
            outputs = finalize_site_guided_protocol(
                object(), request, libexec=ROOT / "libexec",
                command_runner=run, bundle_writer=bundle_writer,
            )
        self.assertTrue(outputs.report.is_file())

    def test_protein_identity_is_visible_in_real_pdf_and_survives_bundle_round_trip(self):
        identity = {"structure_id": "TEST", "proteins": [{"entity_id": "1",
                    "name": "Test protein & partner", "chains": ["A"],
                    "source_species": ["Homo sapiens"], "expression_hosts": ["Escherichia coli"]}]}
        self.protocol["target_identity"] = identity
        report = self._write_real_report()
        text = self._normalized_pdf_strings(report)
        self.assertIn("Target: Test protein & partner", text)
        self.assertIn("Source species: Homo sapiens", text)
        self.assertNotIn("Source species: Escherichia coli", text)
        outputs = publish_final_outputs(
            self.study / "identity_protocol.json", self.protocol, report,
            self.study / "identity.duprotocol", self.study, create_bundle,
        )
        extracted = extract_bundle(outputs.bundle)
        self.assertEqual(json.loads(extracted.read_text())["target_identity"], identity)

    def test_numeric_pocket_scores_survive_bundle_without_original_preparation(self):
        self._write_cavity_diagnostics()
        protocol = self._protocol(self.regions)
        self.assertEqual(protocol['docking_regions'][0]['pocket_prediction']['score'],.8)
        self.assertEqual(protocol['docking_regions'][1]['pocket_prediction']['score'],.7)
        protocol['pocket_detection'] = {'engine':'fpocket'}
        path=self.study/'score_protocol.json';path.write_text(json.dumps(protocol))
        bundle=create_bundle(path,self.study,self.study/'scores.duprotocol',additional_roots=[self.cavity])
        extracted=extract_bundle(bundle)
        packaged=json.loads(extracted.read_text())
        for box in self.boxes: box.unlink()
        (self.cavity/'pocket_selection_diagnostics.tsv').unlink()
        report=load_script('portable_score_report',REPORT_SCRIPT)
        cavity=report.inherited_protocol_cavity_record(packaged,extracted)
        self.assertEqual(cavity['selected']['rank_score'],.8)
        with zipfile.ZipFile(bundle) as archive:
            self.assertTrue(any('pocket_selection_diagnostics.tsv' in name for name in archive.namelist()))

    def test_finalization_uses_retained_preparation_without_running_it_again(self):
        report = self.report_dir / "report.pdf"
        report.write_bytes(b"%PDF-1.4\n%%EOF\n")
        protocol_path = self.study / "target_protocol.json"
        # Publication is deliberately process-free: no preparation executable,
        # scientific engine, or report process may be launched at this boundary.
        with patch.object(subprocess, "run", side_effect=AssertionError("unexpected process")):
            outputs = publish_final_outputs(
                protocol_path, self.protocol, report, self.study / "target.duprotocol",
                self.study, create_bundle,
            )
        self.assertEqual(sha256(self.receptor_pdbqt), self.protocol["locked_inputs"]["receptor_sha256"])
        self.assertTrue(outputs.bundle.is_file())

    def test_missing_report_stops_before_bundle_publication(self):
        bundle_writer_calls = []

        def bundle_writer(*args):
            bundle_writer_calls.append(args)
            return self.study / "unexpected.duprotocol"

        with self.assertRaisesRegex(FileNotFoundError, "report was not created"):
            publish_final_outputs(
                self.study / "target_protocol.json", self.protocol,
                self.report_dir / "missing.pdf", self.study / "target.duprotocol",
                self.study, bundle_writer,
            )
        self.assertEqual(bundle_writer_calls, [])
        self.assertEqual(list(self.study.glob("*.duprotocol")), [])

    def test_real_report_and_bundle_are_valid_final_artifacts(self):
        report = self._write_real_report()
        outputs = publish_final_outputs(
            self.study / "target_protocol.json", self.protocol, report,
            self.study / "target.duprotocol", self.study, create_bundle,
        )
        pdf = outputs.report.read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"%%EOF", pdf[-1024:])
        extracted = extract_bundle(outputs.bundle)
        self.assertEqual(json.loads(extracted.read_text())["schema_status"], "stable_v1")
        with zipfile.ZipFile(outputs.bundle) as archive:
            names = set(archive.namelist())
        self.assertIn("bundle_manifest.json", names)
        self.assertTrue(any(name.endswith("protocol.json") for name in names))

    def test_report_reference_figures_survive_bundle_round_trip(self):
        import hashlib
        figures = self.study / 'reference_figures_source'
        figures.mkdir()
        references = {}
        for key in ('docking_box_overview', 'selected_docking_boxes', 'candidate_site_overview',
                    'candidate_site_overview_metadata', 'control_top_2d', 'control_top_3d'):
            path = figures / (key + '.png')
            path.write_bytes(('fixture-' + key).encode())
            references[key] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        record = dict(self.protocol, report_reference_figures=references)
        source = self.study / 'with_references.json'
        source.write_text(json.dumps(record))
        bundle = create_bundle(source, self.study, self.study / 'with_references.duprotocol')
        extracted = extract_bundle(bundle)
        packaged = json.loads(extracted.read_text())['report_reference_figures']
        for key in references:
            image = extracted.parent / packaged[key]['path']
            self.assertEqual(hashlib.sha256(image.read_bytes()).hexdigest(), packaged[key]['sha256'])

    def test_screen_report_includes_experimental_reference_without_cluster_table(self):
        import hashlib
        import reportlab.platypus
        from PIL import Image
        from PIL.PngImagePlugin import PngInfo
        from docking_universal.pose_visuals import PAIRED_CONTACT_PALETTE
        from docking_universal.poseedit_renderer import LAYOUT_REVISION
        from docking_universal.report_figure_style import (
            DOCKING_REGION_STYLE, renderer_fingerprint, write_figure_style,
        )
        refs = {}
        for key in ('docking_box_overview', 'selected_docking_boxes', 'control_experimental_2d', 'control_experimental_3d'):
            path = self.study / (key + '.png')
            info = PngInfo()
            if key == 'control_experimental_3d':
                info.add_text('du_contact_palette', PAIRED_CONTACT_PALETTE)
                info.add_text('du_renderer_sha256', renderer_fingerprint("contact_scene"))
            Image.new('RGB', (40, 40), 'white').save(path, pnginfo=info)
            refs[key] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            if key == 'selected_docking_boxes':
                write_figure_style(path, DOCKING_REGION_STYLE)
                metadata = path.with_suffix('.metadata.json')
                refs[key + '_metadata'] = {
                    'path': str(metadata), 'sha256': hashlib.sha256(metadata.read_bytes()).hexdigest()}
        xml = self.study / 'control_experimental_plip_xml.xml'
        xml.write_text('<report><bindingsite><interactions><hydrogen_bonds><hydrogen_bond/>'
                       '</hydrogen_bonds></interactions></bindingsite></report>')
        refs['control_experimental_plip_xml'] = {'path': str(xml), 'sha256': hashlib.sha256(xml.read_bytes()).hexdigest()}
        metadata = self.study / "control_experimental_2d_metadata.json"
        metadata.write_text(json.dumps({"schema_name": "docking-universal-poseedit-render",
                                        "renderer_policy": "approved-poseedit-local-v1",
                                        "layout_revision": LAYOUT_REVISION,
                                        "renderer_sha256": renderer_fingerprint("diagram"),
                                        "plip_xml": "/old-machine/report.xml",
                                        "crop": {"height": 40, "diagramOnlyHeight": 40}}))
        refs["control_experimental_2d_metadata"] = {"path": str(metadata), "sha256": hashlib.sha256(metadata.read_bytes()).hexdigest()}
        protocol = dict(self.protocol, report_reference_figures=refs, related_site_control={
            'tested_box_label': 'B1', 'untested_box_labels': ['P1'], 'status': 'approved',
            'result_summary': {'ligand': 'ID8', 'lowest_energy_kcal_per_mol': -8.749,
                'lowest_energy_pose_rmsd_angstrom': .6068, 'lowest_rmsd_angstrom': .5199,
                'clusters': [{'cluster_id': '1'}]}})
        path = self.study / 'reused_protocol.json'
        path.write_text(json.dumps(protocol))
        (self.report_dir / 'study_summary.json').write_text(json.dumps({
            'workflow': 'screen', 'study_status': 'EXPLORATORY_NO_CONTROL',
            'protocol_type': 'site-guided-exploratory', 'approved_protocol': str(path),
            'compounds': [], 'compound_count': 0}))
        story = []
        with patch.object(sys, 'argv', ['pdf-report', str(self.study)]), \
             patch.object(REPORT.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')), \
             patch.object(REPORT, 'has_retained_docking_results', return_value=True), \
             patch.object(REPORT, 'require_complete_used_versions'), \
             patch.object(reportlab.platypus.SimpleDocTemplate, 'build', side_effect=lambda items: story.extend(items)):
            REPORT.main()
        def paragraphs(items):
            for item in items:
                if hasattr(item, 'getPlainText'):
                    yield item.getPlainText()
                if hasattr(item, '_content'):
                    yield from paragraphs(item._content)
        text = '\n'.join(paragraphs(story))
        self.assertIn('Docking-region reference', text)
        self.assertIn('Experimental ligand interactions', text)
        self.assertIn('Figure 2. Docking-region reference.', text)
        self.assertIn('Figure 1. Experimental ligand interactions.', text)
        self.assertIn('The shared key identifies displayed residues and interaction types.', text)
        self.assertTrue((self.report_dir / 'control_pose_reference.metadata.json').is_file())
        self.assertNotIn('Control cluster results', text)

    def test_selected_box_legend_uses_merged_pocket_identity(self):
        protocol = {'docking_regions': [
            {'box_label': 'P1'},
            {'box_label': 'B1', 'site_source': 'input_bound_ligand',
             'site_group': {'members': [{'label': 'P2', 'pocket_prediction': {'score': 35.82}},
                                        {'label': 'P11', 'pocket_prediction': {'score': 1.7}}]}}]}
        legend = REPORT.selected_box_legend(protocol)
        self.assertEqual(legend[0][0::2], ('red', 'P1'))
        self.assertEqual(legend[1][0::2], ('blue', 'P2'))

    def test_bundle_retains_both_receptor_state_sensitivity_variants(self):
        hie = self.receptor_dir / "target-HIE.pdbqt"
        hid = self.receptor_dir / "target-HID.pdbqt"
        hie.write_text("RECEPTOR HIE\n")
        hid.write_text("RECEPTOR HID\n")
        protocol = json.loads(json.dumps(self.protocol))
        protocol["receptor_state_sensitivity"] = {
            "status": "prepared_for_box_review",
            "affected_boxes": ["P1"],
            "variants": {
                "HIE": {
                    "receptor_pdbqt": str(hie),
                    "receptor_pdbqt_sha256": sha256(hie),
                },
                "HID": {
                    "receptor_pdbqt": str(hid),
                    "receptor_pdbqt_sha256": sha256(hid),
                },
            },
        }
        report = self.report_dir / "sensitivity.pdf"
        report.write_bytes(b"%PDF-1.4\n%%EOF\n")

        outputs = publish_final_outputs(
            self.study / "sensitivity_protocol.json", protocol, report,
            self.study / "sensitivity.duprotocol", self.study, create_bundle,
        )
        extracted = extract_bundle(outputs.bundle)
        bundled = json.loads(extracted.read_text())
        variants = bundled["receptor_state_sensitivity"]["variants"]
        for state_name in ("HIE", "HID"):
            relative = variants[state_name]["receptor_pdbqt"]
            retained = extracted.parent / relative
            self.assertTrue(retained.is_file())
            self.assertEqual(sha256(retained), variants[state_name]["receptor_pdbqt_sha256"])

    def test_generated_bundle_passes_the_real_screening_checker(self):
        report = self.report_dir / "report.pdf"
        report.write_bytes(b"%PDF-1.4\n%%EOF\n")
        outputs = publish_final_outputs(
            self.study / "target_protocol.json", self.protocol, report,
            self.study / "target.duprotocol", self.study, create_bundle,
        )
        completed = subprocess.run([
            sys.executable, str(SCREEN), "--protocol", str(outputs.bundle),
            "--ligand", str(LIGAND), "--out", str(self.root / "screen"),
            "--check-only", "--non-interactive", "--accept-exploratory-protocol",
        ], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Input check: PASS", completed.stdout)
        self.assertIn("Docking sites: 2", completed.stdout)

    def test_multisite_bundle_round_trip_preserves_order_geometry_and_hashes(self):
        report = self.report_dir / "report.pdf"
        report.write_bytes(b"%PDF-1.4\n%%EOF\n")
        outputs = publish_final_outputs(
            self.study / "target_protocol.json", self.protocol, report,
            self.study / "target.duprotocol", self.study, create_bundle,
        )
        extracted = extract_bundle(outputs.bundle)
        record = json.loads(extracted.read_text())
        regions = record["locked_inputs"]["boxes"]
        self.assertEqual([item["box_label"] for item in regions], ["P1", "P2"])
        self.assertEqual([item["geometry"]["center_x"] for item in regions], ["1", "11"])
        for region in regions:
            retained = extracted.parent / region["box"]
            self.assertTrue(retained.is_file())
            self.assertEqual(sha256(retained), region["box_sha256"])

    def test_failed_bundle_is_retryable_and_never_mutates_approved_inputs(self):
        report = self.report_dir / "report.pdf"
        report.write_bytes(b"%PDF-1.4\n%%EOF\n")
        before = {path: sha256(path) for path in [self.receptor_pdb, self.receptor_pdbqt, *self.boxes]}
        calls = []

        def fail_bundle(*args):
            calls.append(args)
            raise RuntimeError("simulated bundle interruption")

        with self.assertRaisesRegex(RuntimeError, "simulated bundle interruption"):
            publish_final_outputs(
                self.study / "target_protocol.json", self.protocol, report,
                self.study / "target.duprotocol", self.study, fail_bundle,
            )
        self.assertTrue(report.is_file())
        self.assertEqual(len(calls), 1)
        self.assertEqual(before, {path: sha256(path) for path in before})

        outputs = publish_final_outputs(
            self.study / "target_protocol.json", self.protocol, report,
            self.study / "target.duprotocol", self.study, create_bundle,
        )
        self.assertTrue(outputs.bundle.is_file())
        self.assertEqual(before, {path: sha256(path) for path in before})
        self.assertEqual(
            [path.resolve() for path in sorted(self.study.glob("*.duprotocol"))],
            [outputs.bundle.resolve()],
        )

    def test_stale_or_changed_approved_artifacts_block_finalization(self):
        request = ProtocolFinalizationRequest(
            "study", "target", self.preparation, self.source,
            self.receptor_pdb, self.receptor_pdbqt, tuple(self.regions),
            self.settings, "approval-1", 4, self.study, True,
            source_structure_sha256=sha256(self.source),
            receptor_pdb_sha256=sha256(self.receptor_pdb),
            receptor_pdbqt_sha256=sha256(self.receptor_pdbqt),
        )
        request.validate()
        self.receptor_pdbqt.write_text(self.receptor_pdbqt.read_text() + "REMARK changed\n")
        with self.assertRaisesRegex(ValueError, "changed or is missing"):
            request.validate()

    def test_report_contract_preserves_headings_warnings_and_figure_inventory(self):
        report = self._write_real_report()
        text = self._normalized_pdf_strings(report)
        for expected in (
            "Reusable Exploratory Protocol Report",
            "Configured docking protocol",
            "Exploratory pocket configuration",
            "not evaluated by a bound-ligand pose-recovery control",
            "Reproducibility, software, and references",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("Ligand docking results", text)
        figure_manifest = json.loads((self.report_dir / "report_figure_manifest.json").read_text())
        self.assertEqual(figure_manifest["schema_name"], "docking-universal-report-figures")
        figure_paths = [Path(value) for value in figure_manifest["outputs"]]
        self.assertEqual(
            [path.name for path in figure_paths],
            [
                "cavity_panel_A_selection.png",
                "cavity_panel_B_structure.png",
                "cavity_selected_box.png",
                "cavity_panels_AB.png",
            ],
        )
        self.assertTrue(all(path.is_file() and path.stat().st_size > 0 for path in figure_paths))
        summary = json.loads((self.report_dir / "study_summary.json").read_text())
        self.assertEqual(summary["selected_docking_regions"], self.regions)
        self.assertEqual(summary["configured_docking_parameters"], self.settings.protocol_parameters())


if __name__ == "__main__":
    unittest.main()
