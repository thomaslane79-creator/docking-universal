import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docking_universal.services import reference_dock
from docking_universal.services.pose_interactions import PoseReviewRecord


class PocketReferenceScoresTests(unittest.TestCase):
    def test_recovery_uses_lowest_scored_matching_pose(self):
        poses = [PoseReviewRecord(i, i, energy, 11, "conf", 1, True)
                 for i, energy in enumerate((-9.0, -8.0, -7.0), 1)]
        with patch.object(reference_dock, "read_sdf", return_value=["first", "second", "third"]), \
                patch.object(reference_dock, "_reference_rmsd", side_effect=[(3.0, "test"), (1.0, "test")]):
            recovered = reference_dock._compare_recovery(Path("."), poses, None)
        self.assertEqual(recovered["status"], "Recovered below top score")
        self.assertEqual(recovered["score"], -8.0)
        self.assertEqual(recovered["top_pose_rmsd_angstrom"], 3.0)

    def test_panel_docks_unique_references_and_excludes_failed_recoveries_from_range(self):
        from rdkit import Chem
        from rdkit.Chem import AllChem

        def molecule(smiles):
            result = Chem.AddHs(Chem.MolFromSmiles(smiles))
            self.assertEqual(AllChem.EmbedMolecule(result, randomSeed=35), 0)
            return result

        original, second, failed = map(molecule, ("CCO", "CCN", "CCF"))
        box = {f"{kind}_{axis}": value for kind, value in (("size", 20), ("center", 0)) for axis in "xyz"}
        requests = [
            {"label": "Original", "original_ligand": True},
            {"label": "Other PDB, same molecule"},
            {"label": "Second molecule"},
            {"label": "Failed molecule"},
        ]
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            request = {"references": requests, "site_label": "P1", "scoring_function": "Vina",
                       "box": str(output / "locked.conf"),
                       "cluster_scores": [{"cluster_id": 1, "energy_kcal_per_mol": -8.0},
                                          {"cluster_id": 2, "energy_kcal_per_mol": -5.0}]}
            with patch.object(reference_dock, "_verify_study_inputs"), \
                    patch.object(reference_dock, "parse_box_config", return_value=box), \
                    patch.object(reference_dock, "_reference", side_effect=[original, original, second, failed]), \
                    patch.object(reference_dock, "_dock_reference", return_value=(
                        Path("."), [PoseReviewRecord(1, 1, -10.0, 11, "conf", 1, True)]
                    )) as dock, \
                    patch.object(reference_dock, "_compare_recovery", side_effect=[
                        {"status": "Recovered", "score": -9.0},
                        {"status": "Recovered below top score", "score": -7.0},
                        {"status": "Failed recovery", "best_sampled_rmsd_angstrom": 3.0},
                    ]):
                reference_dock.run_reference_panel(request, output, output)
            result = json.loads((output / "comparison.json").read_text())
            report = (output / "comparison.md").read_text()
            self.assertEqual(dock.call_count, 3)
            self.assertIs(dock.call_args_list[0].args[3], original)
            self.assertEqual(result["reference_results"][0]["aliases"], ["Other PDB, same molecule"])
            self.assertEqual(result["reference_range"], {"count": 2, "minimum": -9.0, "maximum": -7.0, "median": -8.0})
            self.assertEqual([row["position"] for row in result["cluster_scores"]],
                             ["Within reference range", "Less favorable than reference range"])
            self.assertIn("Failed recovery", report)
            self.assertGreater((output / "score-range.png").stat().st_size, 0)

    def test_single_reference_and_empty_range_are_distinct(self):
        self.assertEqual(reference_dock._score_position(-8.0, None), "No recovered reference scores")
        self.assertEqual(reference_dock._score_position(-8.0, {"count": 1, "median": -7.0}),
                         "-1.00 kcal/mol vs. reference")
