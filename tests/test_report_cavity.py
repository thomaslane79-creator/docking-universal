import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "libexec" / "docking-universal-pdf-report.py"
SPEC = importlib.util.spec_from_file_location("docking_universal_pdf_report", SCRIPT)
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)


class CavityReportTests(unittest.TestCase):
    def test_explicit_compound_display_name_is_used_in_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            (study / 'report').mkdir()
            (study / 'report' / 'compound_display_names.json').write_text(json.dumps({'names': {'107771': 'pyronaridine'}}))
            compound = {'compound_id': '107771', 'compound_name': '107771'}
            self.assertEqual(REPORT.report_compound_name(study, compound, {}), 'pyronaridine')
            self.assertEqual(REPORT.report_compound_name(study, {'compound_id': '2', 'user_display_name': '123'}, {}), '123')

    def test_exploratory_protocol_discovery_rejects_study_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            (study / "report").mkdir()
            (study / "study_manifest.json").write_text(json.dumps({
                "schema_name": "docking-universal-study", "schema_version": 1,
            }))
            self.assertIsNone(REPORT.discover_exploratory_protocol(study))

            protocol = study / "site-guided.protocol.json"
            protocol.write_text(json.dumps({
                "schema_name": "docking-universal-protocol", "schema_version": 1,
            }))
            self.assertEqual(REPORT.discover_exploratory_protocol(study), protocol)

    def test_selectable_box_inventory_is_only_for_preselection_report(self):
        self.assertTrue(REPORT.includes_selectable_box_inventory({
            "report_purpose": "pocket-review",
        }))
        self.assertFalse(REPORT.includes_selectable_box_inventory({
            "report_purpose": "protocol",
        }))
        self.assertFalse(REPORT.includes_selectable_box_inventory({}))

    def test_pdb_ligand_labels_include_source_and_collapse_symmetry_copies(self):
        members = [
            {"entry": "2r5p", "ligand": "MK1", "ligand_chain": "B"},
            {"entry": "2r5p", "ligand": "MK1", "ligand_chain": "D"},
            {"entry": "2r5q", "ligand": "1UN", "ligand_chain": "B"},
        ]
        self.assertEqual(
            REPORT.format_pdb_ligand_pairs(members),
            "2R5P/MK1, 2R5Q/1UN",
        )

    def test_full_pdb_inventory_retains_partial_and_unassigned_ligand_matches(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            protocol_path = study / 'locked' / 'protocol.json'
            protocol_path.parent.mkdir()
            record = protocol_path.parent / 'pdb_ligand_site_evidence.json'
            exact = {'entry': '1abc', 'ligand': 'LIG', 'evidence_class': 'exact_sequence_match'}
            homolog = {'entry': '2def', 'ligand': 'INH', 'evidence_class': 'close_structural_homolog'}
            buffer = {'entry': '3ghi', 'ligand': 'MG', 'evidence_class': 'same_protein'}
            groups = [{'pocket_recovery': {'best_matching_pocket': 1}, 'members': [exact, exact]}]
            record.write_text(json.dumps({
                'schema_name': 'docking-universal-pocket-evidence',
                'status': 'partial', 'ligand_site_groups': groups,
                'evidence': [exact, homolog, buffer],
            }))
            metadata = {'status': 'completed', 'record': record.name,
                        'record_sha256': hashlib.sha256(record.read_bytes()).hexdigest(),
                        'ligand_site_groups': groups}
            protocol = {'pdb_pocket_evidence': metadata}
            evidence = REPORT.retained_pdb_evidence(
                {'pdb_pocket_evidence': {'status': 'not_requested'}}, protocol, study, protocol_path)
            self.assertEqual(evidence['status'], 'partial')
            self.assertEqual(REPORT.pdb_structure_inventory(evidence), [
                ['1ABC', 'LIG', 'Exact sequence match', 'P1'],
                ['2DEF', 'INH', 'Close structural homolog', 'Unassigned'],
            ])
            record.write_text(record.read_text() + ' ')
            unverified = REPORT.retained_pdb_evidence({}, protocol, study, protocol_path)
            self.assertNotIn('evidence', unverified)

    def test_pdb_ligand_evidence_defines_exact_and_partial_matches(self):
        members = [
            {"entry": "1abc", "ligand": "LIG", "evidence_class": "same_protein"},
            {"entry": "2def", "ligand": "INH", "evidence_class": "exact_sequence_match"},
            {"entry": "3ghi", "ligand": "SUB", "evidence_class": "close_structural_homolog"},
        ]
        text = REPORT.format_pdb_ligand_evidence(members)
        self.assertIn("Same protein identifier: 1ABC/LIG", text)
        self.assertIn("Exact sequence matches: 2DEF/INH", text)
        self.assertIn("Close structural homologs: 3GHI/SUB", text)

    def test_unique_pdb_ligand_source_count_collapses_symmetry_copies(self):
        members = [
            {"entry": "2r5p", "ligand": "MK1", "ligand_chain": "B"},
            {"entry": "2r5p", "ligand": "MK1", "ligand_chain": "D"},
            {"entry": "2r5q", "ligand": "1UN", "ligand_chain": "B"},
        ]
        self.assertEqual(REPORT.unique_pdb_ligand_source_count(members), 2)

    def test_evidence_table_merges_spatial_groups_that_match_the_same_candidate(self):
        a = {"entry": "2R5P", "ligand": "MK1", "matched_cavity": 1,
             "evidence_class": "exact_sequence_match"}
        b = {"entry": "4U7Q", "ligand": "3EM", "matched_cavity": 1,
             "evidence_class": "close_structural_homolog"}
        groups = [
            {"fpocket_recovery": {"best_matching_pocket": 1}, "members": [a, b]},
            {"fpocket_recovery": {"best_matching_pocket": 1}, "members": [b]},
            {"site_identity": {"canonical_label": "L1"}, "members": []},
        ]
        rows = REPORT.evidence_by_candidate(groups)
        self.assertEqual(list(rows), ["P1", "L1"])
        self.assertEqual(rows["P1"]["members"], [a, b, b])
        self.assertEqual(REPORT.multi_site_source_pairs(groups), set())
        text = REPORT.format_pdb_ligand_evidence(rows["P1"]["members"])
        self.assertEqual(text.count("4U7Q/3EM"), 1)

    def test_evidence_table_counts_sources_for_each_region(self):
        direct = {'entry': '4CPH', 'ligand': 'LH4', 'matched_cavity': 2}
        grouped = {'entry': '6AUE', 'ligand': 'OL3'}
        unassigned = {'entry': '1STP', 'ligand': 'BTN'}
        ligand_only = {'entry': '3WZO', 'ligand': 'PGE'}
        evidence = {'evidence': [direct, grouped, unassigned], 'ligand_site_groups': [
            {'pocket_recovery': {'best_matching_pocket': 2}, 'members': [direct, grouped]},
            {'site_identity': {'canonical_label': 'L1'}, 'members': [ligand_only, ligand_only]},
        ]}
        regions = [{
            'box_label': 'B1', 'site_source': 'input_bound_ligand',
            'site_group': {'members': [{'label': 'P1', 'pocket_prediction': {'pocket_file': 'pocket1_atm.pdb'}}],
                           'ligands': [{'observation': {'ligand': 'BTN A:300'}}]},
        }]
        self.assertEqual(REPORT.pocket_evidence_table_data(evidence, regions), [
            {'label': 'P1', 'deposited': ['BTN A:300'], 'direct': 0, 'entry_count': 0, 'single_source': None},
            {'label': 'P2', 'deposited': [], 'direct': 1, 'entry_count': 2, 'single_source': None},
            {'label': 'L1', 'deposited': [], 'direct': 0, 'entry_count': 1, 'single_source': '3WZO / PGE'},
        ])
        self.assertEqual(REPORT.pdb_structure_inventory(evidence)[0][-1], 'Unassigned')
        self.assertEqual(REPORT.pdb_structure_inventory(evidence)[2][-1], 'P2 (direct)')
        self.assertEqual(REPORT.pdb_structure_inventory(evidence)[3][-1], 'P2')

    def test_box_sizing_note_uses_retained_p2rank_geometry(self):
        region = {'box_label': 'P2', 'geometry': {'size_x': 26., 'size_y': 27.052, 'size_z': 26.}}
        detection = {
            'box_sizing': {'P2': {'basis': 'p2rank_surface_atoms'}},
            'box_policy': {'minimum_size_angstrom': 26., 'surface_atom_margin_angstrom': 1.},
        }
        note = REPORT.docking_box_sizing_note(region, detection)
        self.assertIn('26 Å per axis', note)
        self.assertIn('1 Å on each side', note)
        self.assertIn('Only the Y axis exceeds the minimum', note)
        self.assertEqual(REPORT.docking_box_sizing_note(region, {}), '')
        self.assertIn('deposited ligand heavy atoms', REPORT.docking_box_sizing_note(
            {'site_source': 'input_bound_ligand'}, detection))

    def test_experimental_ligand_label_uses_only_the_matching_component_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            diagram = root / 'diagram.png'
            ligand = root / 'BTN_experimental.sdf'
            diagram.with_suffix('.manifest.json').write_text(json.dumps({'ligand': str(ligand)}))
            metadata = ligand.with_suffix('.manifest.json')
            metadata.write_text(json.dumps({'ligand_id': 'BTN:A:300', 'ccd': {'id': 'BTN', 'name': 'BIOTIN'}}))
            pair = {'diagram': diagram}
            self.assertEqual(REPORT.experimental_ligand_label(pair, {}, None), 'Biotin (BTN)')
            metadata.write_text(json.dumps({'ligand_id': 'BTN:A:300', 'ccd': {'id': 'OTHER', 'name': 'OTHER'}}))
            self.assertEqual(REPORT.experimental_ligand_label(pair, {}, None), 'BTN')

    def test_repeated_source_in_different_sites_is_position_disambiguated(self):
        groups = [
            {"site_identity": {"canonical_label": "L1"}, "members": [
                {"entry": "4ig0", "ligand": "1FG", "ligand_chain": "A", "ligand_residue": "601"},
            ]},
            {"site_identity": {"canonical_label": "P1"}, "members": [
                {"entry": "4ig0", "ligand": "1FG", "ligand_chain": "A", "ligand_residue": "602"},
            ]},
        ]
        repeated = REPORT.multi_site_source_pairs(groups)
        self.assertEqual(repeated, {("4IG0", "1FG")})
        text = REPORT.format_pdb_ligand_evidence([
            {"entry": "4ig0", "ligand": "1FG", "ligand_chain": "A", "ligand_residue": "601",
             "evidence_class": "same_protein"},
        ], repeated)
        self.assertIn("4IG0/1FG (chain A, residue 601)", text)

    def test_adfr_note_allows_explicit_exploratory_approval(self):
        styles = __import__("reportlab.lib.styles", fromlist=["getSampleStyleSheet"]).getSampleStyleSheet()
        note = REPORT.adfr_fallback_report_note(
            {"adfr_fallback_log": "retained.log"}, Path("."), styles
        )
        text = note[0].text
        self.assertIn("not control-validated", text)
        self.assertIn("explicitly approved by the user for exploratory screening", text)
        self.assertNotIn("required before the protocol can be approved", text)

    def test_removal_note_names_removed_components(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "user_approved_component_removal.tsv"
            manifest.write_text("chain\tresidue_number\tinsertion_code\tresidue_name\tatom_count\nA\t67\t\tCSO\t8\n")
            styles = __import__("reportlab.lib.styles", fromlist=["getSampleStyleSheet"]).getSampleStyleSheet()
            note = REPORT.user_approved_removal_report_note({
                "user_approved_component_removal_log": "retained.log",
                "user_approved_component_removal_manifest": str(manifest),
            }, Path(temporary), styles)
            self.assertIn("1 other residue/component was removed", note[0]._content[0].getPlainText())

    def test_removal_note_flags_standard_amino_acids_as_high_severity(self):
        styles = __import__("reportlab.lib.styles", fromlist=["getSampleStyleSheet"]).getSampleStyleSheet()
        note = REPORT.user_approved_removal_report_note({
            "user_approved_component_removal": True,
            "user_approved_removed_components": [
                {"chain": "A", "residue_number": "305", "residue_name": "SER", "atom_count": "5"},
            ],
        }, Path("."), styles)
        self.assertIn("1 standard amino-acid residue was removed", note[0]._content[0].getPlainText())
        self.assertIn("High-severity structural warning", note[0]._content[0].getPlainText())

    def test_protocol_record_propagates_removal_without_original_files(self):
        protocol = {"receptor_preparation": {
            "user_approved_component_removal": True,
            "user_approved_removed_components": [
                {"chain": "A", "residue_number": "305", "residue_name": "SER", "atom_count": "5"},
            ],
        }}
        with tempfile.TemporaryDirectory() as temporary:
            record = REPORT.receptor_preparation_record(Path(temporary), protocol=protocol)
        self.assertTrue(record["user_approved_component_removal"])
        self.assertEqual(record["user_approved_removed_components"][0]["residue_name"], "SER")

    def test_removal_route_takes_precedence_over_failed_adfr_log(self):
        with tempfile.TemporaryDirectory() as temporary:
            receptor = Path(temporary) / "preparation" / "target" / "receptor"
            receptor.mkdir(parents=True)
            (receptor / "receptor_adfr_fallback.log").write_text("fallback failed\n")
            (receptor / "receptor_user_approved_removal.log").write_text("Files written\n")
            record = REPORT.receptor_preparation_record(Path(temporary))
            self.assertTrue(record["path"].startswith("user-approved removal"))

    def test_control_only_study_is_not_misclassified_as_ligand_docking(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            self.assertFalse(REPORT.has_retained_docking_results(study))
            empty = study / "compounds" / "control_name" / "pose_analysis" / "cluster_summary.csv"
            empty.parent.mkdir(parents=True)
            empty.touch()
            self.assertFalse(REPORT.has_retained_docking_results(study))
            empty.write_text("energy_rank,cluster_id\n1,1\n")
            self.assertTrue(REPORT.has_retained_docking_results(study))

    def test_package_version_uses_source_or_installed_version_file(self):
        expected = (SCRIPT.parent.parent / "VERSION").read_text().strip()
        self.assertEqual(REPORT.package_version(), expected)
        original_file = REPORT.__file__
        try:
            with tempfile.TemporaryDirectory() as temporary:
                installed_dir = Path(temporary)
                REPORT.__file__ = str(installed_dir / "docking-universal-pdf-report.py")
                (installed_dir / "VERSION").write_text(expected + "\n")
                self.assertEqual(REPORT.package_version(), expected)
        finally:
            REPORT.__file__ = original_file

    def test_scientific_version_comparison(self):
        recorded = {key: "1.0" for key in ("docking_universal", "python", "rdkit", "molscrub", "meeko", "pdbfixer", "engine_version")}
        comparison = REPORT.compare_scientific_versions(recorded, dict(recorded))
        self.assertEqual(comparison["overall"], "SAME")
        changed = dict(recorded, meeko="2.0")
        comparison = REPORT.compare_scientific_versions(recorded, changed)
        self.assertEqual(comparison["overall"], "NOT THE SAME")
        self.assertEqual(next(row for row in comparison["entries"] if row["software"] == "Meeko")["status"], "DIFFERENT")

    def test_quickvinaw_has_distinct_report_identity(self):
        self.assertEqual(REPORT.engine_display_name("qvinaw"), "QuickVina-W")
        recorded = {key: "1.0" for key in ("docking_universal", "python", "rdkit", "molscrub", "meeko", "pdbfixer", "engine_version")}
        comparison = REPORT.compare_scientific_versions(recorded, dict(recorded), "QuickVina-W")
        engines = [row for row in comparison["entries"] if row["software"] == "QuickVina-W"]
        self.assertEqual(len(engines), 1)
        self.assertEqual(engines[0]["status"], "SAME")

    def test_retained_versions_do_not_use_later_report_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            report = study / "report"
            report.mkdir()
            summary = {"docking_universal_version": "0.4.0"}
            (report / "study_summary.json").write_text(json.dumps(summary) + "\n")
            (report / "software_versions_and_references.json").write_text(json.dumps({
                "control_to_new_run_version_check": {
                    "entries": [
                        {"software": "Docking Universal", "new_run_version": "0.6.0"},
                        {"software": "Meeko", "new_run_version": "0.7.1"},
                    ],
                },
            }) + "\n")
            retained = REPORT.retained_scientific_versions(
                study, summary, {"engine_version": "AutoDock Vina v1.2.7"}
            )
            self.assertEqual(retained["docking_universal"], "0.4.0")
            self.assertEqual(retained["meeko"], "not recorded")
            self.assertEqual(retained["engine_version"], "AutoDock Vina v1.2.7")

    def test_compatible_legacy_comparison_can_supply_retained_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            report = study / "report"
            report.mkdir()
            summary = {"docking_universal_version": "0.6.0"}
            (report / "study_summary.json").write_text(json.dumps(summary) + "\n")
            (report / "software_versions_and_references.json").write_text(json.dumps({
                "control_to_new_run_version_check": {
                    "entries": [
                        {"software": "Docking Universal", "new_run_version": "0.6.0"},
                        {"software": "Meeko", "new_run_version": "0.7.1"},
                    ],
                },
            }) + "\n")
            retained = REPORT.retained_scientific_versions(study, summary, {})
            self.assertEqual(retained["docking_universal"], "0.6.0")
            self.assertEqual(retained["meeko"], "0.7.1")

    def test_compatible_legacy_software_table_can_migrate_exploratory_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            report = study / "report"
            report.mkdir()
            summary = {"docking_universal_version": "0.6.0"}
            (report / "study_summary.json").write_text(json.dumps(summary) + "\n")
            (report / "software_versions_and_references.json").write_text(json.dumps({
                "control_to_new_run_version_check": None,
                "software": [
                    {"software": "Docking Universal", "version": "0.6.0"},
                    {"software": "fpocket", "version": "4.2.2"},
                    {"software": "Meeko", "version": "0.7.1"},
                ],
            }) + "\n")
            retained = REPORT.retained_scientific_versions(study, summary, {})
            self.assertEqual(retained["fpocket"], "4.2.2")
            self.assertEqual(retained["meeko"], "0.7.1")

    def test_retained_artifacts_recover_openbabel_and_plip_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            report = study / "report"
            interactions = study / "compounds" / "ligand" / "pose_analysis" / "cluster_001" / "interactions"
            report.mkdir(parents=True)
            interactions.mkdir(parents=True)
            summary = {"docking_universal_version": "0.6.0"}
            (report / "study_summary.json").write_text(json.dumps(summary) + "\n")
            (interactions / "complex_protonated.pdb").write_text(
                "HEADER    RETAINED COMPLEX\nAUTHOR    GENERATED BY OPEN BABEL 3.1.0\n"
            )
            (interactions / "report.xml").write_text(
                "<?xml version='1.0'?><report><plipversion>2.3.1</plipversion></report>\n"
            )
            retained = REPORT.retained_scientific_versions(study, summary, {})
            self.assertEqual(retained["openbabel"], "3.1.0")
            self.assertEqual(retained["plip"], "2.3.1")

    def test_report_rejects_missing_version_for_used_software(self):
        provenance = {
            "software": [
                {"software": "Open Babel", "version": "3.1.0"},
                {"software": "PLIP", "version": "not recorded"},
            ],
            "control_to_new_run_version_check": None,
        }
        with self.assertRaisesRegex(SystemExit, "PLIP: not recorded"):
            REPORT.require_complete_used_versions(provenance)

    def test_report_accepts_complete_versions_for_used_software(self):
        provenance = {
            "software": [
                {"software": "Open Babel", "version": "3.1.0"},
                {"software": "PLIP", "version": "2.3.1"},
            ],
            "control_to_new_run_version_check": {
                "entries": [{
                    "software": "Meeko",
                    "control_version": "0.7.1",
                    "new_run_version": "0.7.1",
                }],
            },
        }
        REPORT.require_complete_used_versions(provenance)

    def test_receptor_preparation_record_distinguishes_pdbfixer_use(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            receptor = study / "preparation" / "target_receptor_prep" / "receptor"
            receptor.mkdir(parents=True)
            self.assertFalse(REPORT.receptor_preparation_record(study)["pdbfixer_used"])
            (receptor / "pdbfixer_audit.json").write_text('{"status": "completed"}\n')
            (receptor / "receptor_after_pdbfixer.log").write_text("success\n")
            record = REPORT.receptor_preparation_record(study)
            self.assertTrue(record["pdbfixer_used"])
            self.assertIn("PDBFixer", record["path"])
            self.assertEqual(record["changes"]["status"], "completed")

    def test_receptor_preparation_record_distinguishes_legacy_linked_component_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            receptor = study / "preparation" / "target_receptor_prep" / "receptor"
            receptor.mkdir(parents=True)
            (receptor / "receptor_adfr_fallback.log").write_text("legacy preparation succeeded\n")
            record = REPORT.receptor_preparation_record(study)
            self.assertIn("ADFRsuite", record["path"])
            self.assertTrue(record["adfr_fallback_log"].endswith("receptor_adfr_fallback.log"))

    def test_primary_adfr_is_not_reported_as_strict_meeko(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            receptor = study / "preparation/target_receptor_prep/receptor"
            receptor.mkdir(parents=True)
            (receptor / "ccd_modification_audit.json").write_text(json.dumps({
                "preparation_route": "adfr_primary",
            }))
            record = REPORT.receptor_preparation_record(study)
            self.assertIn("ADFRsuite", record["path"])
            self.assertIn("primary", record["path"])
            self.assertNotIn("Meeko", record["path"])
            self.assertFalse(record["pdbfixer_used"])
            self.assertIsNone(record["adfr_fallback_log"])

    def test_failed_adfr_log_does_not_claim_successful_preparation(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            receptor = study / "preparation/target_receptor_prep/receptor"
            receptor.mkdir(parents=True)
            (receptor / "receptor_adfr_fallback.log").write_text("legacy command exited zero\n")
            (receptor / "preparation_intervention.json").write_text(json.dumps({
                "adfr_fallback": {"status": "validation_failed", "reason": "ADFR reported missing Gasteiger parameters"},
            }))
            record = REPORT.receptor_preparation_record(study)
            self.assertIn("preparation stopped", record["path"])
            self.assertIn("missing Gasteiger parameters", record["path"])
            self.assertNotIn("fallback after Meeko", record["path"])

    def test_primary_adfr_methods_do_not_assign_receptor_work_to_meeko(self):
        with tempfile.TemporaryDirectory() as temporary:
            for has_docking in (False, True):
                with self.subTest(has_docking=has_docking):
                    provenance = {
                        "study": temporary, "receptor_preparation": {"preparation_route": "adfr_primary"},
                        "methods": {"docking_scores_and_poses": "AutoDock Vina"},
                        "software": [{"software": name} for name in ("Meeko", "ADFRsuite")],
                        "references": [{"citation": name} for name in ("Meeko:", "AutoDockFR:")],
                    }
                    record = REPORT.retain_used_report_methods(provenance, None, has_docking)
                    roles = {item["software"]: item["role"] for item in record["software"]}
                    self.assertEqual(roles["ADFRsuite"], "Primary receptor parameterization")
                    if has_docking:
                        self.assertEqual(roles["Meeko"], "Ligand parameterization")
                    else:
                        self.assertNotIn("Meeko", roles)

    def test_receptor_preparation_record_recovers_external_preparation_route(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            prepared = temporary / "prepared" / "target_receptor_prep" / "receptor"
            prepared.mkdir(parents=True)
            receptor = prepared / "target.pdbqt"
            receptor.write_text("REMARK prepared receptor\n")
            (prepared / "receptor_disulfide_retry.log").write_text("CYX retry succeeded\n")
            study = temporary / "study"
            manifest = study / "compounds" / "ligand" / "seed_1" / "docking" / "run_manifest.tsv"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(f"receptor\t{receptor}\n")
            record = REPORT.receptor_preparation_record(study)
            self.assertIn("CYX disulfide-template retry", record["path"])
            self.assertTrue(record["disulfide_retry_log"].endswith("receptor_disulfide_retry.log"))

    def test_receptor_preparation_record_includes_ccd_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            receptor = study / "preparation" / "target_receptor_prep" / "receptor"
            receptor.mkdir(parents=True)
            (receptor / "ccd_modification_audit.json").write_text(json.dumps({
                "modified_polymer_residue_count": 1,
                "residues": [{"residue": "A:67", "component": "CSO"}],
            }) + "\n")
            record = REPORT.receptor_preparation_record(study)
            self.assertEqual(record["ccd_modifications"]["modified_polymer_residue_count"], 1)
            self.assertTrue(record["ccd_modification_audit"].endswith("ccd_modification_audit.json"))

    def test_pubchem_source_suffix_is_not_part_of_compound_name(self):
        self.assertEqual(
            REPORT.display_compound_name("Rilpivirine Pubchem", "rilpivirine_pubchem.sdf"),
            "Rilpivirine",
        )
        self.assertEqual(
            REPORT.display_compound_name("6451164", "rilpivirine_pubchem_6451164.sdf"),
            "Rilpivirine",
        )

    def test_protocol_lookup_filename_prefers_recorded_bundle_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            summary = {"approved_protocol_file_name": "1HVR_XK2_2026-08-21.duprotocol"}
            self.assertEqual(
                REPORT.protocol_lookup_filename(
                    study, None, study / "protocol.json", summary
                ),
                "1HVR_XK2_2026-08-21.duprotocol",
            )

    def test_standalone_control_discovers_its_approved_protocol(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            protocol = study / "control" / "04_redocking" / "vina" / "repeatability" / "protocol.json"
            protocol.parent.mkdir(parents=True)
            protocol.write_text(json.dumps({
                "unknown_docking_allowed": True,
                "acceptance": {
                    "requires_both": True,
                    "sampling_pass": True,
                    "ranking_pass": True,
                    "seed_requirement_pass": True,
                    "independent_seed_count": 5,
                },
                "variant_count": 15,
            }) + "\n")
            self.assertEqual(REPORT.discover_control(study), study / "control")

    def test_multi_ligand_results_are_read_for_every_compound(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            compounds = [
                {"compound_id": "ligand_a", "compound_name": "Ligand A", "status": "COMPLETED", "selected_representatives": 2},
                {"compound_id": "ligand_b", "compound_name": "Ligand B", "status": "COMPLETED", "selected_representatives": 3},
            ]
            for compound_id, score, cluster_id, count in (
                ("ligand_a", "-8.1", "4", 2),
                ("ligand_b", "-9.7", "7", 3),
            ):
                analysis = study / "compounds" / compound_id / "pose_analysis"
                analysis.mkdir(parents=True)
                rows = ["energy_rank,cluster_id,best_energy_kcal_per_mol,pose_count,seed_support,conformer_support"]
                rows.extend(f"{rank},{cluster_id},{score},38,5,3" for rank in range(1, count + 1))
                (analysis / "cluster_summary.csv").write_text("\n".join(rows) + "\n")
            records = REPORT.compound_result_records(
                study, compounds, ["Ligand A", "Ligand B"]
            )
            self.assertEqual([record["name"] for record in records], ["Ligand A", "Ligand B"])
            self.assertEqual(records[0]["best_energy_kcal_per_mol"], "-8.1")
            self.assertEqual(records[0]["cluster_count"], 2)
            self.assertEqual(records[1]["best_energy_kcal_per_mol"], "-9.7")
            self.assertEqual(records[1]["top_cluster"], "7")
            self.assertEqual(records[1]["cluster_count"], 3)
            self.assertEqual(records[1]["top_cluster_population"], "38")
            self.assertEqual(records[1]["top_cluster_seed_support"], "5")
            summary_rows = REPORT.single_compound_summary_rows(records[1])
            self.assertIn(["Ligand docked", "Ligand B"], summary_rows)
            self.assertNotIn("Independent-seed support", str(summary_rows))
            self.assertNotIn("Conformer support", str(summary_rows))
            self.assertNotIn("Selected representatives", str(summary_rows))
            self.assertEqual(records[1]["top_cluster_seed_support"], "5")
            self.assertEqual(records[1]["selected_representatives"], "3")
            self.assertTrue(any(row[0] == "Distinct pose clusters" for row in summary_rows))
            self.assertNotIn("Scientific status", [row[0] for row in summary_rows])
            self.assertNotIn("Protocol source", [row[0] for row in summary_rows])

    def test_multi_site_results_are_retained_separately_and_summarized(self):
        with tempfile.TemporaryDirectory() as temporary:
            study = Path(temporary)
            compound = {
                "compound_id": "ligand_a", "compound_name": "Ligand A",
                "status": "COMPLETED", "selected_representatives": 3,
            }
            for site, score, cluster in (("site_10", "-9.1", "5"), ("site_2", "-7.4", "2")):
                analysis = study / "compounds" / "ligand_a" / site / "pose_analysis"
                analysis.mkdir(parents=True)
                (analysis / "cluster_summary.csv").write_text(
                    "energy_rank,cluster_id,best_energy_kcal_per_mol,pose_count,seed_support,conformer_support\n"
                    f"1,{cluster},{score},12,4,3\n"
                )
            result = REPORT.compound_result_records(study, [compound], ["Ligand A"])[0]
            self.assertEqual(result["docking_site_count"], 2)
            self.assertEqual(result["best_energy_kcal_per_mol"], "-9.1")
            self.assertEqual(result["best_site"], "site_10")
            self.assertEqual([site["site"] for site in result["sites"]], ["site_2", "site_10"])
            self.assertEqual([site["asset_id"] for site in result["sites"]], [
                "ligand_a_site_2", "ligand_a_site_10",
            ])
            self.assertIn(["Docking sites evaluated", 2], REPORT.single_compound_summary_rows(result))

    def test_fpocket_descriptors_and_box_volume_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            cavity = Path(temporary)
            (cavity / "target_info.txt").write_text(
                "Pocket 5 :\n\tDruggability Score : \t0.321\n\tVolume : \t456.789\n"
            )
            config = cavity / "target_pocket5.conf"
            config.write_text(
                "# source_protein = local.pdb\nsize_x = 20\nsize_y = 21\nsize_z = 22\n"
            )
            descriptors = REPORT.read_fpocket_descriptors(cavity)
            self.assertEqual(descriptors["pocket5_atm.pdb"]["druggability_score"], 0.321)
            self.assertEqual(descriptors["pocket5_atm.pdb"]["volume_angstrom3"], 456.789)
            self.assertEqual(REPORT.read_box_dimensions(config), [20.0, 21.0, 22.0])


if __name__ == "__main__":
    unittest.main()
