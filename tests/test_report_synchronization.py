import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docking_universal.pocket_metadata import annotate_regions, region_prediction
from docking_universal.reporting import compound_overview_rows

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name,ROOT/path)
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


REPORT = load('synchronized_pdf','libexec/docking-universal-pdf-report.py')
RUN = load('synchronized_run','libexec/docking-universal-run.py')


class ReportSynchronizationTests(unittest.TestCase):
    def test_report_headings_keep_their_content_across_spacers(self):
        from reportlab.platypus import PageBreak, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet

        styles = getSampleStyleSheet()
        styles['Heading2'].keepWithNext = True
        heading = Paragraph('Candidate pockets', styles['Heading2'])
        content = Paragraph('Pocket scores and receptor overview', styles['BodyText'])
        margin, gap, trailing = (Spacer(1, 5) for _ in range(3))
        break_heading = Paragraph('New section', styles['Heading2'])
        page_break = PageBreak()
        REPORT.keep_report_headings([margin, heading, gap, content, break_heading, trailing, page_break])
        self.assertTrue(heading.getKeepWithNext())
        self.assertTrue(gap.getKeepWithNext())
        self.assertFalse(margin.getKeepWithNext())
        self.assertFalse(break_heading.getKeepWithNext())
        self.assertFalse(trailing.getKeepWithNext())

    def test_report_heading_moves_with_the_first_figure(self):
        from io import BytesIO
        from reportlab.graphics.shapes import Drawing
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

        page_by_item = {}

        class RecordingDoc(SimpleDocTemplate):
            def afterFlowable(self, item):
                if item is heading or item is figure or item is caption:
                    page_by_item[item] = self.page

        styles = getSampleStyleSheet()
        styles['Heading2'].keepWithNext = True
        heading = Paragraph('Docking site 2', styles['Heading2'])
        figure = Drawing(100, 60)
        caption = Paragraph('First figure for the site', styles['BodyText'])
        doc = RecordingDoc(BytesIO(), pagesize=(220, 200), leftMargin=20,
                           rightMargin=20, topMargin=20, bottomMargin=20)
        doc.build(REPORT.keep_report_headings([
            Spacer(1, 96), heading, Spacer(1, 4), KeepTogether([figure, caption]),
        ]))
        self.assertEqual(page_by_item, {heading: 2, figure: 2, caption: 2})

    def test_public_region_labels_preserve_pocket_matches_and_ligand_only_ids(self):
        from docking_universal.pocket_metadata import candidate_display_labels, region_display_labels

        bound = {'box_label': 'B1', 'site_source': 'input_bound_ligand'}
        group = {'members': [{'id': 'P1', 'label': 'P1', 'pocket_prediction': {'score': 12}},
                             {'id': 'B1'}], 'member_ids': ['P1', 'B1']}
        matched = dict(bound, site_group=group)
        self.assertEqual(region_display_labels([bound]), {'B1': 'L1'})
        self.assertEqual(region_display_labels([matched]), {'B1': 'P1'})
        self.assertEqual(candidate_display_labels([{'id': 'B1'}]), {'B1': 'L1'})
        self.assertEqual(candidate_display_labels([{'id': 'B1', 'evidence': {'site_group': group}}]), {'B1': 'P1'})
        self.assertEqual(candidate_display_labels([{'id': 'B1'}, {'id': 'L1'}]), {'B1': 'L2', 'L1': 'L1'})
        self.assertEqual(bound['box_label'], 'B1')

    def test_screening_authority_comes_from_the_protocol_type(self):
        for kind in ('site-guided-exploratory', 'ligand-guided-exploratory'):
            with self.subTest(kind=kind):
                text = REPORT.screening_protocol_scope({'protocol_type': kind}, kind, {},
                                                       include_control_appendix=False)
                self.assertIn('explicitly selected exploratory protocol', text)
                self.assertIn('pose-recovery performance for this target was not evaluated', text)
        text = REPORT.screening_protocol_scope(
            {'control_status': 'approved', 'unknown_docking_allowed': True}, '', {},
            include_control_appendix=False)
        self.assertIn('approved target-matched protocol', text)
        text = REPORT.screening_protocol_scope(
            {'protocol_type': 'site-guided-exploratory'}, 'site-guided-exploratory',
            {'tested_box_label': 'B1'}, include_control_appendix=False)
        self.assertIn('known-ligand control covers only L1', text)
        self.assertIn('other selected sites', text)

    def test_control_only_pdf_keeps_redocking_section_without_inventing_new_compounds(self):
        try:
            import reportlab.platypus
        except ImportError:
            self.skipTest('ReportLab unavailable in this runtime')
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'report').mkdir()
            (root / 'report/study_summary.json').write_text(json.dumps(
                {'workflow': 'control', 'compounds': [], 'compound_count': 0}))
            control = root / 'control'
            clusters = control / 'report/control_pose_analysis/cluster_summary.csv'
            clusters.parent.mkdir(parents=True)
            clusters.write_text('energy_rank,cluster_id\n1,2\n')
            (control / 'protocol.json').write_text(json.dumps({'engine': 'vina',
                'control_status': 'approved', 'unknown_docking_allowed': True,
                'pocket_detection': {'engine': 'none'},
                'docking_regions': [{'site_source': 'input_bound_ligand', 'geometry': {}}],
                'parameters': {'seeds': [1, 2, 3, 4, 5]},
                'pdb_pocket_evidence': {'status': 'partial', 'ligand_site_groups': [
                    {'site_identity': {'canonical_label': 'L1'}, 'members': [
                        {'entry': '1ABC', 'ligand': 'INH', 'evidence_class': 'exact_sequence_match'},
                    ]},
                ]}}))
            story = []
            with patch.object(sys, 'argv', ['pdf-report', str(root), '--control', str(control)]), \
                 patch.object(REPORT.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')), \
                 patch.object(REPORT, 'require_complete_used_versions'), \
                 patch.object(REPORT, 'reproducibility_summary', wraps=REPORT.reproducibility_summary) as methods, \
                 patch.object(reportlab.platypus.SimpleDocTemplate, 'build', side_effect=lambda items: story.extend(items)):
                REPORT.main()
            text = '\n'.join(item.getPlainText() for item in story if hasattr(item, 'getPlainText'))
            self.assertIn('Experimental control redocking results', text)
            self.assertIn('Related-structure ligand evidence', text)
            self.assertIn('Matching PDB structures', text)
            self.assertTrue(any(str(getattr(item, '_cellvalues', '')).count('1ABC') for item in story))
            self.assertNotIn('No docking or interaction analysis was performed', text)
            self.assertNotIn('Ligand docking results', text)
            self.assertTrue(methods.call_args.args[2])

    def test_retained_control_is_not_mistaken_for_no_docking_or_a_prospective_screen(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            control = root / 'control'
            clusters = control / 'report/control_pose_analysis/cluster_summary.csv'
            clusters.parent.mkdir(parents=True)
            self.assertFalse(REPORT.has_retained_control_results(control))
            clusters.write_text('energy_rank,cluster_id\n')
            self.assertFalse(REPORT.has_retained_control_results(control))
            clusters.write_text('energy_rank,cluster_id\n1,2\n')
            self.assertTrue(REPORT.has_retained_control_results(control))
            self.assertFalse(REPORT.has_retained_docking_results(root))
            self.assertFalse(REPORT.has_retained_control_results(None))

    def test_control_uses_retained_detector_version_even_without_a_control_software_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            protocol = {'engine': 'qvinaw', 'control_status': 'failed',
                        'pocket_detection': {'engine': 'p2rank', 'engine_version': '2.5.1'},
                        'docking_regions': [{'box_label': 'B1', 'site_source': 'input_bound_ligand', 'geometry': {}}]}
            provenance = REPORT.reproducibility_record(protocol, Path(directory), None)
            detector = next(row for row in provenance['software'] if row['software'] == 'P2Rank')
            self.assertEqual(detector['version'], '2.5.1')
            REPORT.require_complete_used_versions({'software': [detector]})

    def test_detector_version_is_the_retained_operation_not_later_runtime_or_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'report').mkdir()
            (root / 'report/study_summary.json').write_text(json.dumps({'scientific_software': {'p2rank': 'later'}}))
            protocol = {'pocket_detection': {'engine': 'p2rank', 'engine_version': '2.5.1'},
                        'software': {'p2rank': 'not recorded'}}
            provenance = REPORT.reproducibility_record(protocol, root, None)
            detector = next(row for row in provenance['software'] if row['software'] == 'P2Rank')
            self.assertEqual(detector['version'], '2.5.1')

    def test_absent_detector_version_still_fails_complete_provenance_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            protocol = {'pocket_detection': {'engine': 'p2rank', 'engine_version': 'not recorded'}}
            provenance = REPORT.reproducibility_record(protocol, Path(directory), None)
            detector = next(row for row in provenance['software'] if row['software'] == 'P2Rank')
            with self.assertRaisesRegex(SystemExit, 'P2Rank: not recorded'):
                REPORT.require_complete_used_versions({'software': [detector]})

    def test_ligand_only_site_table_has_no_prediction_measurement_or_fpocket_descriptor(self):
        region = {'box_label': 'B1', 'site_source': 'input_bound_ligand', 'geometry': {}}
        cavity = REPORT.inherited_protocol_cavity_record(
            {'pocket_detection': {'engine': 'none'}, 'docking_regions': [region]})
        rows = REPORT.pocket_prediction_rows(cavity)
        self.assertEqual(rows, [['Pocket prediction', 'Not requested; exact input-ligand site']])
        self.assertNotIn('fpocket', str(rows))
        self.assertNotIn('score', str(rows))

    def test_site_report_distinguishes_performed_control_from_untested_exploratory_selection(self):
        self.assertIsNone(REPORT.site_control_statement({'control_status': 'not_performed'}))
        statement = REPORT.site_control_statement({'control_status': 'failed', 'unknown_docking_allowed': False})
        self.assertIn('was performed but was not approved', statement)
        statement = REPORT.site_control_statement({'control_status': 'approved', 'unknown_docking_allowed': True})
        self.assertIn('passed for the tested receptor, site, engine and settings', statement)
        self.assertIn('does not establish affinity', statement)

    def test_predictor_specific_rows_preserve_scores_without_cross_detector_descriptors(self):
        cavity = {'pocket_engine': 'p2rank', 'pocket_engine_name': 'P2Rank',
                  'selected': {'rank_score': 2.49, 'probability': .069}}
        self.assertEqual(REPORT.pocket_prediction_rows(cavity),
                         [['Selected P2Rank score', 2.49], ['Selected P2Rank probability', .069]])
        cavity.update(pocket_engine='fpocket', pocket_engine_name='fpocket')
        rows = REPORT.pocket_prediction_rows(cavity, threshold_text='.1', descriptor={'druggability_score': .6})
        self.assertIn(['fpocket eligibility threshold used', '.1'], rows)
        self.assertIn(['Selected-pocket druggability descriptor', .6], rows)

    def test_ligand_only_report_records_no_detector_without_inventing_fpocket(self):
        with tempfile.TemporaryDirectory() as directory:
            protocol = {'pocket_detection': {'engine': 'none', 'site_definition': 'input_bound_ligand'}}
            provenance = REPORT.reproducibility_record(protocol, Path(directory), None)
            definition = next(row for row in provenance['software']
                              if row['role'] == 'Docking-region definition')
            self.assertEqual(definition['software'], 'Exact input-ligand site')
            self.assertEqual(definition['version'], 'Pocket prediction not requested')
            self.assertFalse(any(row['role'] == 'Pocket prediction'
                                 for row in provenance['software']))
            self.assertIn('Not requested', provenance['methods']['cavity_detection'])
            used = REPORT.retain_used_report_methods(provenance, None, has_docking=True)
            self.assertIn(definition, used['software'])
            self.assertFalse(any('Fpocket:' in row['citation'] or 'P2Rank:' in row['citation']
                                 for row in used['references']))

    def test_other_structure_ligand_site_is_not_mislabeled_as_the_input_ligand(self):
        with tempfile.TemporaryDirectory() as directory:
            protocol = {'pocket_detection': {'engine': 'none', 'site_definition': 'input_bound_ligand'},
                        'docking_regions': [{'box_label': 'L1', 'site_source': 'aligned_ligand',
                                             'definition_origin': 'same-protein-ligands', 'geometry': {}}]}
            provenance = REPORT.reproducibility_record(protocol, Path(directory), None)
            definition = next(row for row in provenance['software'] if row['role'] == 'Docking-region definition')
            self.assertEqual(definition['software'], 'User-selected ligand-defined docking region')
            cavity = REPORT.inherited_protocol_cavity_record(protocol)
            self.assertEqual(REPORT.pocket_prediction_rows(cavity),
                             [['Pocket prediction', 'Not requested; ligand-defined docking region']])
            self.assertNotIn('Exact input', provenance['methods']['cavity_detection'])

    def test_mixed_or_unrecorded_ligand_sites_do_not_imply_exact_input_only(self):
        with tempfile.TemporaryDirectory() as directory:
            for regions in ([], [{'site_source': 'input_bound_ligand'}, {'site_source': 'aligned_ligand'}]):
                provenance = REPORT.reproducibility_record(
                    {'pocket_detection': {'engine': 'none'}, 'docking_regions': regions}, Path(directory), None)
                definition = next(row for row in provenance['software'] if row['role'] == 'Docking-region definition')
                self.assertEqual(definition['software'], 'User-selected ligand-defined docking region')

    def test_retained_cavity_methods_use_the_recorded_predictor_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cavity = root / 'preparation/target_receptor_prep/cavity'
            cavity.mkdir(parents=True)
            self.fixture(cavity)
            provenance = REPORT.reproducibility_record(
                {'pocket_detection': {'engine': 'p2rank'}, 'software': {'p2rank': '2.5.1'}}, root, None)
            self.assertIn('P2Rank pocket detection', provenance['methods']['cavity_detection'])

    def test_unrecognized_detector_is_reported_without_legacy_detector_substitution(self):
        with tempfile.TemporaryDirectory() as directory:
            provenance = REPORT.reproducibility_record(
                {'pocket_detection': {'engine': 'custom-detector'}}, Path(directory), None)
            detector = next(row for row in provenance['software']
                            if row['role'] == 'Pocket prediction')
            self.assertEqual(detector['software'], 'custom-detector')
            self.assertEqual(detector['version'], 'not recorded')

    def test_missing_legacy_detector_record_preserves_historical_fpocket_default(self):
        with tempfile.TemporaryDirectory() as directory:
            provenance = REPORT.reproducibility_record(
                {'software': {'fpocket': 'legacy-version'}}, Path(directory), None)
            detector = next(row for row in provenance['software']
                            if row['role'] == 'Pocket prediction')
            self.assertEqual(detector['software'], 'fpocket')
            self.assertEqual(detector['version'], 'legacy-version')

    def test_protocol_only_report_recovers_related_control_interaction_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            protocol_root = root / 'protocol'
            control_root = root / 'control'
            interactions = control_root / 'reference' / 'interactions'
            interactions.mkdir(parents=True)
            (interactions / 'complex.pdb').write_text('AUTHOR    GENERATED BY OPEN BABEL 3.1.0\n')
            (interactions / 'report.xml').write_text('<report><plipversion>2.3.1</plipversion></report>')
            protocol = {'pocket_detection': {'engine': 'p2rank'}, 'software': {'p2rank': '2.5.1'}}
            provenance = REPORT.reproducibility_record(protocol, protocol_root, control_root)
            versions = {row['software']: row['version'] for row in provenance['software']}
            self.assertEqual(versions['Open Babel'], '3.1.0')
            self.assertEqual(versions['PLIP'], '2.3.1')

            analysis = protocol_root / 'compounds' / 'test' / 'pose_analysis'
            analysis.mkdir(parents=True)
            (analysis / 'cluster_summary.csv').write_text('cluster_id\n1\n')
            screened = REPORT.reproducibility_record(protocol, protocol_root, control_root)
            versions = {row['software']: row['version'] for row in screened['software']}
            self.assertNotEqual(versions['Open Babel'], '3.1.0')

    def test_reused_detector_version_comes_from_locked_protocol_not_screening_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'report').mkdir()
            (root / 'report/study_summary.json').write_text(json.dumps({
                'scientific_software': {'p2rank': 'not recorded', 'rdkit': 'current-screen-version'}}))
            protocol = {'pocket_detection': {'engine': 'p2rank'},
                        'software': {'p2rank': '2.5.1', 'rdkit': 'old-preparation-version'}}
            provenance = REPORT.reproducibility_record(protocol, root, None)
            versions = {row['software']: row['version'] for row in provenance['software']}
            self.assertEqual(versions['P2Rank'], '2.5.1')
            self.assertEqual(versions['RDKit'], 'current-screen-version')

    def fixture(self, root, number=1):
        box=root/f'target_pocket{number}.conf';box.write_text('center_x = 1\n')
        table=root/'pocket_selection_diagnostics.tsv'
        table.write_text('rank_order\tpocket_file\tscore\tprobability\tpocket_engine\n'
            '1\tpocket1_atm.pdb\t2.49\t0.069\tp2rank\n'
            '4\tpocket4_atm.pdb\t1.11\t0.008\tp2rank\n')
        return {'box':str(box),'box_name':box.name,'box_label':f'P{number}',
                'box_sha256':hashlib.sha256(box.read_bytes()).hexdigest(),'geometry':{}}

    def test_selected_score_not_top_score_and_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);region=self.fixture(root,4)
            self.assertEqual(region_prediction(region,detector='p2rank')['score'],1.11)
            Path(region['box']).write_text('changed')
            self.assertEqual(region_prediction(region,detector='p2rank'),{})

    def test_preparation_only_report_resolves_locked_box_without_run_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cavity=root/'preparation/target_receptor_prep/cavity'
            cavity.mkdir(parents=True);region=self.fixture(cavity,4)
            self.fixture(cavity,1)
            report=root/'report';report.mkdir()
            summary={'configured_locked_inputs':{'box':region['box']},
                     'selected_docking_regions':[region]}
            path=report/'study_summary.json';path.write_text(json.dumps(summary))
            record=REPORT.discover_cavity_record(root)
            self.assertEqual(record['config'],'target_pocket4.conf')
            self.assertEqual(record['selected']['score'],'1.11')
            summary['report_purpose']='pocket-review';path.write_text(json.dumps(summary))
            record=REPORT.discover_cavity_record(root)
            self.assertEqual(record['selected']['score'],'2.49')

    def test_ligand_defined_report_never_borrows_first_prediction(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cavity=root/'preparation/target_receptor_prep/cavity'
            cavity.mkdir(parents=True);region=self.fixture(cavity)
            region.update(box=str(cavity/'target_evidence_L1.conf'),box_label='L1')
            report=root/'report';report.mkdir()
            (report/'study_summary.json').write_text(json.dumps({
                'selected_docking_regions':[region]}))
            record=REPORT.discover_cavity_record(root)
            self.assertEqual(record['selected']['rank_score'],'Not applicable (ligand-defined region)')

    def test_input_bound_ligand_region_never_inherits_a_prediction_score(self):
        region = {'box_label':'B1', 'box_name':'target_bound_ligand.conf', 'box':'missing.conf',
                  'site_source':'input_bound_ligand', 'geometry':{}}
        self.assertEqual(region_prediction(region, detector='p2rank'), {})
        record = REPORT.inherited_protocol_cavity_record({'pocket_detection':{'engine':'p2rank'},
                                                         'docking_regions':[region]})
        self.assertEqual(record['selected']['rank_score'], 'Not applicable (ligand-defined region)')

    def test_portable_protocol_preserves_detector_without_local_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);report=root/'report';report.mkdir()
            (report/'study_summary.json').write_text(json.dumps({
                'docking_universal_version':'0.7.0',
                'scientific_software':{'p2rank':'2.5.1','python':'3.9.23'}}))
            protocol={'pocket_detection':{'engine':'p2rank'}}
            provenance=REPORT.reproducibility_record(protocol,root,None)
            detector=next(item for item in provenance['software']
                          if item['role']=='Pocket prediction')
            self.assertEqual(detector['software'],'P2Rank')
            self.assertEqual(detector['version'],'2.5.1')

    def test_prediction_is_portable_and_does_not_mutate_approved_regions(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);region=self.fixture(root)
            annotated=annotate_regions([region],detector='p2rank')[0]
            self.assertNotIn('pocket_prediction',region)
            Path(region['box']).unlink()
            (root/'pocket_selection_diagnostics.tsv').unlink()
            self.assertEqual(region_prediction(annotated,detector='p2rank')['score'],2.49)
            self.assertEqual(region_prediction(annotated,detector='p2rank')['probability'],.069)
            self.assertEqual(region_prediction(annotated,detector='fpocket'),{})

    def test_fpocket_output_order_is_not_the_source_pocket_number(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);region=self.fixture(root)
            (root/'pocket_selection_diagnostics.tsv').write_text(
                'rank_order\tpocket_file\tscore\tpocket_engine\n1\tpocket5_atm.pdb\t0.8\tfpocket\n')
            result=region_prediction(region,detector='fpocket')
            self.assertEqual(result['pocket_file'],'pocket5_atm.pdb')
            self.assertEqual(result['score'],.8)

    def test_non_finite_scores_are_not_reported_as_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);region=self.fixture(root)
            table=root/'pocket_selection_diagnostics.tsv'
            table.write_text(table.read_text().replace('2.49','nan'))
            self.assertEqual(region_prediction(region,detector='p2rank'),{})

    def test_consolidated_and_ligand_boxes_do_not_acquire_prediction_scores(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);region=self.fixture(root)
            for name,label in [('target_consolidated_P1-P2.conf','P1/P2'),('target_evidence_L1.conf','L1')]:
                candidate={**region,'box_name':name,'box_label':label}
                self.assertEqual(region_prediction(candidate),{})

    def test_reused_legacy_protocol_recovers_only_verified_original_box(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);original=self.fixture(root)
            portable={**original,'box':'assets/target_pocket1.conf'}
            protocol={'pocket_detection':{'engine':'p2rank'},'docking_regions':[portable],
                      'selectable_docking_boxes':[original]}
            result=REPORT.inherited_protocol_cavity_record(protocol,root/'protocol.json')
            self.assertEqual(result['selected']['rank_score'],2.49)
            self.assertEqual(result['selected']['probability'],.069)
            Path(original['box']).unlink()
            result=REPORT.inherited_protocol_cavity_record(protocol,root/'protocol.json')
            self.assertEqual(result['selected']['rank_score'],'Not retained in this protocol')
            self.assertNotIn('protocol-selection report',str(result))

    def test_virtual_screen_warnings_stay_with_the_right_ligand(self):
        from docking_universal.services.ligand_similarity import report_rows
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compounds = []
            for key, flag in [("first", "Exact match"), ("second", "Very high similarity"), ("third", "")]:
                compounds.append(dict(compound_id=key, compound_name=key))
                folder = root / "compounds" / key
                folder.mkdir(parents=True)
                hits = [{"site": "P2", "flag": flag, "ligand": "1ABC · XYZ", "tanimoto": .87}] if flag else []
                (folder / "screen_manifest.json").write_text(json.dumps({"ligand_similarity": {"matches": hits}}))
            manifest = dict(study_name="Fixture", study_status="EXPLORATORY_NO_CONTROL",
                            workflow="screen", configured_engine="vina", completion_status="COMPLETED")
            with patch.object(RUN.subprocess, "run", side_effect=FileNotFoundError):
                report = RUN.write_reports(root, manifest, compounds)
            for name in ("index.html", "study_report.md", "compound_summary.csv"):
                text = (report / name).read_text()
                self.assertIn("Exact match · P2 · 1ABC", text)
                self.assertIn("Very high similarity · P2 · 1ABC", text)
            summary = json.loads((report / "study_summary.json").read_text())
            self.assertIn("Exact match · P2 · 1ABC", summary["compounds"][0]["ligand_warning"])
            self.assertIn("Very high similarity", summary["compounds"][1]["ligand_warning"])
            self.assertEqual([r[0] for r in report_rows(summary["compounds"])], ["first", "second"])

    def test_pdf_html_markdown_share_headers_and_keep_diagnostics_in_csv(self):
        for engine,score_name in [('vina','Vina'),('qvinaw','Vina'),('adgpu','AD4')]:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as directory:
                root=Path(directory);compound=root/'compounds/c';analysis=compound/'pose_analysis'
                analysis.mkdir(parents=True)
                (analysis/'cluster_summary.csv').write_text(
                    'energy_rank,cluster_id,best_energy_kcal_per_mol,pose_count,seed_support,selected\n'
                    '2,1,-5.98,9,1,yes\n1,3,-6.02,2,1,yes\n')
                (compound/'screen_manifest.json').write_text(json.dumps({'engine':engine}))
                manifest={'study_name':'Report test','study_status':'EXPLORATORY_NO_CONTROL',
                    'workflow':'screen','configured_engine':engine,'completion_status':'COMPLETED',
                    'configured_docking_parameters':{'ph':7.4,'conformers_per_state':1,'seeds':[1],
                        'ad4':{'lga_runs':20,'heuristic_cap':12000000}}}
                # No docking, visual regeneration or PDF authoring in this
                # lightweight text-table contract check.
                with patch.object(RUN.subprocess,'run',side_effect=FileNotFoundError('PDF disabled in unit fixture')):
                    RUN.write_reports(root,manifest,[{'compound_id':'c','compound_name':'Compound <1>'}])
                html=(root/'report/index.html').read_text();md=(root/'report/study_report.md').read_text()
                self.assertIn('Best docking score</th><th>Scoring function',html)
                self.assertIn(f'<td>-6.02 kcal/mol</td><td>{score_name}</td>',html)
                self.assertIn(f'-6.02 kcal/mol | {score_name}',md)
                self.assertIn('Compound &lt;1&gt;',html)
                self.assertNotIn('Representatives',md)
                self.assertNotIn('Seed support',md)
                self.assertNotIn('best_cluster_seed_support',html)
                with (root/'report/compound_summary.csv').open() as handle:
                    rows=list(csv.DictReader(handle))
                self.assertEqual(rows[0]['best_cluster_seed_support'],'1')
                self.assertEqual(rows[0]['selected_representatives'],'2')
                self.assertEqual(rows[0]['top_cluster_id'],'3')
                self.assertEqual(compound_overview_rows([{'name':'Compound','best_energy_kcal_per_mol':-6.02}],engine)[0][1:3],
                                 ['Best docking score','Scoring function'])

    def test_reports_distinguish_published_and_locally_calculated_affinities(self):
        from docking_universal.affinity_reference import PUBLICATION_URL

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compound = root / "compounds" / "c"
            compound.mkdir(parents=True)
            manifest = dict(study_name="Affinity example", study_status="EXPLORATORY_NO_CONTROL",
                            workflow="screen", configured_engine="vina", completion_status="COMPLETED")
            site = dict(site=1, method="consensus", status="completed",
                        representatives=[dict(rank=1, pose=3, source="vina", cnnscore=.72, cnnaffinity_pk=6.23)],
                        boltz_affinity=dict(status="completed", affinity_log10_ic50_um=-.45))
            (compound / "screen_manifest.json").write_text(json.dumps({"site_pose_rankings": [site]}))
            with patch.object(RUN.subprocess, "run", side_effect=FileNotFoundError):
                report = RUN.write_reports(root, manifest, [dict(compound_id="c", compound_name="Ligand C")])
            for name in ("index.html", "study_report.md"):
                text = (report / name).read_text()
                self.assertIn(PUBLICATION_URL, text)
                self.assertIn("43 experimental pKi measurements", text)
                self.assertIn("rescored the authors", text)
                self.assertIn("6.23", text)
                self.assertIn("6.45", text)
                self.assertIn("10.1186/s13321-025-00973-x", text)
                self.assertIn("redocking", text)


if __name__=='__main__':unittest.main()


FIGURES = load('synchronized_figures', 'libexec/docking-universal-report-figures.py')

class PocketFigureReceptorTests(unittest.TestCase):
    def test_control_uses_pocket_diagnostics_next_to_its_locked_box(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            study = root / 'control'
            report = study / 'report'
            report.mkdir(parents=True)
            cavity = root / 'preparation' / 'cavity'
            cavity.mkdir(parents=True)
            diagnostics = cavity / 'pocket_selection_diagnostics.tsv'
            diagnostics.write_text('pocket_engine\np2rank\n')
            box = cavity / 'input_ligand.conf'
            box.touch()
            (report / 'study_summary.json').write_text(json.dumps({
                'workflow': 'control',
                'selected_docking_regions': [{'box': str(box), 'box_label': 'B1'}],
            }))
            self.assertEqual(FIGURES.cavity_artifacts(study)[0], diagnostics)

    def test_full_report_redocking_box_appears_only_for_different_search_regions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            control = root / 'control'
            control.mkdir()
            screen_protocol = root / 'screen.json'
            control_protocol = control / 'protocol.json'
            locked = {'receptor_pdb_sha256': 'same-receptor'}
            b1, p2 = {'box_sha256': 'control-box'}, {'box_sha256': 'second-box'}
            control_protocol.write_text(json.dumps({'locked_inputs': locked, 'docking_regions': [b1]}))
            summary = {'approved_protocol': str(screen_protocol)}
            with patch.object(FIGURES, 'render_locked_screening_regions', return_value=True) as render:
                screen_protocol.write_text(json.dumps({'locked_inputs': locked, 'docking_regions': [b1]}))
                self.assertEqual(FIGURES.render_distinct_control_regions(summary, control, root, 'pymol'), [])
                render.assert_not_called()
                screen_protocol.write_text(json.dumps({'locked_inputs': locked, 'docking_regions': [b1, p2]}))
                expected = root / 'control_tested_docking_regions.png'
                self.assertEqual(FIGURES.render_distinct_control_regions(summary, control, root, 'pymol'), [str(expected)])
                render.assert_called_once_with({'approved_protocol': str(control_protocol)}, expected, 'pymol',
                                               skip_retained=False)

    def test_screening_region_renders_from_verified_box_without_predictor(self):
        import hashlib
        import json
        from unittest import mock

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receptor = root / 'receptor.pdb'
            receptor.write_text('END\n')
            config = root / 'box.conf'
            config.write_text('center_x=11\ncenter_y=2\ncenter_z=3\nsize_x=12\nsize_y=13\nsize_z=14\n')
            protocol = root / 'protocol.json'
            protocol.write_text(json.dumps({
                'locked_inputs': {'receptor_pdb': receptor.name,
                                  'receptor_pdb_sha256': hashlib.sha256(receptor.read_bytes()).hexdigest()},
                'docking_regions': [{'box': config.name,
                                     'box_sha256': hashlib.sha256(config.read_bytes()).hexdigest(),
                                     'box_label': 'B1'}],
                'pocket_detection': {'engine': 'none'},
            }))
            summary = {'approved_protocol': str(protocol)}
            output = root / 'approved.png'
            with mock.patch.object(FIGURES, 'render_ligand_only_selected_boxes', return_value=True) as render:
                self.assertTrue(FIGURES.render_locked_screening_regions(summary, output, 'pymol'))
                actual_receptor, regions, _, _ = render.call_args.args
                self.assertEqual(actual_receptor, receptor)
                self.assertEqual(regions[0]['geometry']['center_x'], 11)
                self.assertEqual(regions[0]['geometry']['size_z'], 14)
                config.write_text('center_x=99\n')
                self.assertFalse(FIGURES.render_locked_screening_regions(summary, output, 'pymol'))
                render.assert_called_once()

    def test_reexport_rebuilds_pocket_layout_from_verified_panels(self):
        from PIL import Image
        from docking_universal.report_figure_layout import recompose_pocket_overview
        from docking_universal.report_figure_style import POCKET_OVERVIEW_STYLE, read_figure_style

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plot, structure, combined, refreshed = (root / name for name in (
                'plot.png', 'structure.png', 'combined.png', 'refreshed.png'))
            Image.new('RGB', (80, 60), 'red').save(plot)
            Image.new('RGB', (80, 60), 'blue').save(structure)
            FIGURES.combine_evidence_panels(plot, structure, combined, [], [1, 2], ligand_rings=True)
            metadata = combined.with_suffix('.metadata.json')
            combined.unlink()
            self.assertTrue(recompose_pocket_overview(plot, structure, metadata, refreshed))
            self.assertEqual(read_figure_style(refreshed, POCKET_OVERVIEW_STYLE)['visible_pockets'], [1, 2])
            receipt = metadata.read_text()
            metadata.write_text(receipt.replace(POCKET_OVERVIEW_STYLE, 'ligand_evidence_v3'))
            self.assertFalse(recompose_pocket_overview(plot, structure, metadata, refreshed))
            metadata.write_text(receipt)
            Image.new('RGB', (80, 60), 'green').save(structure)
            self.assertFalse(recompose_pocket_overview(plot, structure, metadata, refreshed))

    def test_pocket_panel_layout_uses_cropped_artwork_aspect_ratios(self):
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            panels = [root / name for name in ("plot.png", "structure.png")]
            for path, box, color in zip(
                panels, ((10, 50, 209, 149), (70, 20, 149, 119)), ("red", "blue")
            ):
                picture = Image.new("RGB", (240, 200), "white")
                ImageDraw.Draw(picture).rectangle(box, fill=color)
                picture.save(path)
            output = root / "combined.png"
            FIGURES.combine_evidence_panels(*panels, output, [])
            with Image.open(output) as image:
                self.assertAlmostEqual(image.width / image.height, (5.6 * 2.8 * 1.085 + .44) / 6.68, places=2)
                self.assertEqual(image.convert("RGB").getpixel((300, 400)), (255, 0, 0))
                self.assertEqual(image.convert("RGB").getpixel((2920, 400)), (255, 255, 255))
                self.assertEqual(image.convert("RGB").getpixel((3100, 400)), (0, 0, 255))

    def test_structure_panel_fits_wide_and_tall_artwork_without_crop(self):
        from PIL import Image, ImageChops
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plot, structure, output = [root / name for name in ('plot.png', 'structure.png', 'figure.png')]
            Image.new('RGB', (200, 160), 'red').save(plot)
            for dimensions in ((400, 50), (50, 400)):
                with self.subTest(dimensions=dimensions):
                    Image.new('RGB', dimensions, 'blue').save(structure)
                    FIGURES.combine_evidence_panels(plot, structure, output, [])
                    with Image.open(output) as figure:
                        red, green, blue = figure.convert('RGB').split()
                        blue_artwork = ImageChops.subtract(blue, ImageChops.lighter(red, green))
                        bounds = blue_artwork.point(lambda value: 255 if value > 128 else 0).getbbox()
                        self.assertIsNotNone(bounds)
                        self.assertAlmostEqual((bounds[2] - bounds[0]) / (bounds[3] - bounds[1]),
                                               dimensions[0] / dimensions[1], delta=.15)
                        self.assertLess(figure.width / figure.height, 3)
                        self.assertGreater(bounds[1], 0)
                        self.assertLess(bounds[2], figure.width)
                        self.assertLess(bounds[3], figure.height)

    def test_split_preparation_uses_receptor_recorded_by_protocol(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cavity = root / "site-review" / "cavity"
            cavity.mkdir(parents=True)
            diagnostics = cavity / "pocket_selection_diagnostics.tsv"
            diagnostics.touch()
            receptor = root / "prepared" / "receptor" / "target.pdb"
            receptor.parent.mkdir(parents=True)
            receptor.touch()
            self.assertEqual(FIGURES.cavity_receptor(diagnostics, receptor), receptor)
            self.assertIsNone(FIGURES.cavity_receptor(diagnostics))

            adjacent = cavity.parent / "receptor" / "other.pdb"
            adjacent.parent.mkdir()
            adjacent.touch()
            self.assertEqual(FIGURES.cavity_receptor(diagnostics, receptor), receptor)
            self.assertEqual(FIGURES.cavity_receptor(diagnostics), adjacent)


class ReportMissingRMSDTests(unittest.TestCase):
    def test_all_top20_ranks_survive_unmappable_third_cluster_without_recoloring_fourth(self):
        if not all(importlib.util.find_spec(name) for name in ('rdkit', 'matplotlib')):
            self.skipTest('RDKit and Matplotlib required for real geometry/plot checks')
        from rdkit import Chem
        from rdkit.Geometry import Point3D
        import matplotlib.pyplot as plt
        from matplotlib.colors import to_rgba
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = ['energy_rank,cluster_id,best_energy_kcal_per_mol,pose_count']
            for rank in range(1, 22):
                rows.append(f'{rank},{rank},{-10 + rank / 10},1')
                cluster = root / f'cluster_{rank:03d}'
                cluster.mkdir()
                mol = Chem.MolFromSmiles('CCN' if rank == 3 else 'CCO')
                conf = Chem.Conformer(mol.GetNumAtoms())
                for i in range(mol.GetNumAtoms()):
                    conf.SetAtomPosition(i, Point3D(i * 1.5, rank / 10, 0))
                mol.AddConformer(conf)
                writer = Chem.SDWriter(str(cluster / 'representative.sdf'))
                writer.write(mol); writer.close()
            (root / 'cluster_summary.csv').write_text('\n'.join(rows) + '\n')
            output = root / 'plot.png'
            with patch.object(plt, 'close'):
                self.assertTrue(FIGURES.plot_clusters(root, output))
                fig = plt.gcf()
                self.assertEqual(len(fig.axes), 2)
                # Rank 3 is still gold in the explicitly unvalued strip.
                self.assertEqual(tuple(fig.axes[1].collections[0].get_facecolors()[0][:3]), to_rgba(FIGURES.TOP_COLORS[2])[:3])
                # Rank 4 must remain gray instead of inheriting rank 3's color.
                self.assertEqual(tuple(fig.axes[0].collections[0].get_facecolors()[2][:3]), to_rgba('#b8c0c8')[:3])
                self.assertEqual(fig.axes[1].get_ylabel(), 'RMSD\nunavailable')
            plt.close('all')
            with output.with_suffix('.csv').open() as handle:
                plotted = list(csv.DictReader(handle))
            self.assertEqual([int(r['energy_rank']) for r in plotted], list(range(1, 21)))
            self.assertEqual(plotted[2]['cluster_id'], '3')
            self.assertEqual(plotted[2]['rmsd_angstrom'], 'NA')
            self.assertEqual(plotted[2]['rmsd_status'], 'unavailable')
            self.assertEqual(float(plotted[0]['rmsd_angstrom']), 0)

    def test_zero_added_atoms_does_not_hide_recorded_alternate_location_policy(self):
        if not importlib.util.find_spec('reportlab'):
            self.skipTest('ReportLab required')
        from reportlab.lib.styles import getSampleStyleSheet
        record = {'pdbfixer_used': True, 'pdbfixer_audit': 'retained.json', 'changes': {
            'missing_heavy_atoms_added': 0, 'missing_terminal_atoms_detected_not_added': 0,
            'policy': {'alternate_locations': 'PDBFixer selected one location'}}}
        notes = REPORT.pdbfixer_report_note(record, Path('.'), getSampleStyleSheet())
        text = '\n'.join(p.getPlainText() for p in notes if hasattr(p, 'getPlainText'))
        self.assertIn('PDBFixer selected one location', text)
        self.assertNotIn('no structural changes', text)

    def test_missing_policy_does_not_invent_unchanged_coordinates(self):
        if not importlib.util.find_spec('reportlab'):
            self.skipTest('ReportLab required')
        from reportlab.lib.styles import getSampleStyleSheet
        record = {'pdbfixer_used': True, 'pdbfixer_audit': 'retained.json', 'changes': {}}
        notes = REPORT.pdbfixer_report_note(record, Path('.'), getSampleStyleSheet())
        text = '\n'.join(p.getPlainText() for p in notes if hasattr(p, 'getPlainText'))
        self.assertIn('alternate-location handling was not recorded', text)
        self.assertNotIn('no structural changes', text)
