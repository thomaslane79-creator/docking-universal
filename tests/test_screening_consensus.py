import argparse
import json
from pathlib import Path
import tempfile
import unittest

from docking_universal.services.boltz_consensus import (
    CONSENSUS_FILE, gnina_ligand, promote_boltz, read_consensus,
)
from docking_universal.services.gnina import RANKING_FILE, add_pose_ranking_arguments, resolve_pose_ranking
from docking_universal.services.pose_interactions import build_pose_interaction_plan, read_pose_inventory
from docking_universal.services.reclustering import INPUT_NAMES, input_hashes
from docking_universal.protocol_finalization import sha256
from docking_universal.sdf_io import sdf_writer


class ScreeningConsensusTests(unittest.TestCase):
    def test_screening_default_and_explicit_modes(self):
        parser = argparse.ArgumentParser()
        add_pose_ranking_arguments(parser)
        self.assertEqual(parser.parse_args([]).pose_ranking, "auto")
        self.assertEqual(parser.parse_args(["--gnina-rescore"]).pose_ranking, "gnina")
        self.assertEqual(resolve_pose_ranking("auto", "vina", "summary",
                                             gnina_available=True, boltz_available=True), "gnina")
        self.assertEqual(resolve_pose_ranking("auto", "vina", "summary",
                                             gnina_available=False, boltz_available=False), "engine")
        self.assertEqual(resolve_pose_ranking("auto", "adgpu", "summary",
                                             gnina_available=True, boltz_available=True), "engine")
        self.assertEqual(resolve_pose_ranking("consensus", "vina", "summary",
                                             gnina_available=True, boltz_available=True), "consensus")
        with self.assertRaisesRegex(ValueError, "local Boltz-2"):
            resolve_pose_ranking("consensus", "vina", "summary", gnina_available=True, boltz_available=False)

    @staticmethod
    def molecule(offset=0.):
        from rdkit import Chem
        molecule = Chem.MolFromSmiles("CC")
        conformation = Chem.Conformer(2)
        conformation.SetAtomPosition(0, (offset, 0, 0))
        conformation.SetAtomPosition(1, (offset + 1.5, 0, 0))
        molecule.AddConformer(conformation)
        return molecule

    def test_promotion_preserves_the_budget_and_removes_duplicate_representatives(self):
        molecules = {1: self.molecule(), 2: self.molecule(4.), 3: self.molecule(.1)}
        vina = [{"pose_id": 1, "cnnscore": .6, "smiles": "CC"},
                {"pose_id": 2, "cnnscore": .5, "smiles": "CC"}]
        boltz = [{"pose_id": 3, "cnnscore": .8, "model": 1, "smiles": "CC"}]
        self.assertEqual([p["pose_id"] for p in promote_boltz(vina, boltz, molecules, 1.5)], [3, 2])
        boltz[0]["cnnscore"] = .6
        self.assertEqual(promote_boltz(vina, boltz, molecules, 1.5), vina)

    def test_ligand_typing_preserves_the_separate_receptor_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receptor = root / "model-1.pdbqt"
            receptor.write_text("Retained receptor")
            ligand = gnina_ligand(root / "model-1.sdf", self.molecule(), "pdbqt")
            self.assertTrue(ligand.is_file())
            self.assertNotEqual(ligand, receptor)
            self.assertEqual(receptor.read_text(), "Retained receptor")

    def test_retained_boltz_pose_uses_its_own_receptor_and_unitless_score(self):
        with tempfile.TemporaryDirectory() as temporary:
            analysis = Path(temporary)
            for name in INPUT_NAMES:
                (analysis / name).write_text("\n")
            (analysis / "pose_inventory.csv").write_text(
                "pose_id,cluster_id,energy_kcal_per_mol\n1,1,-5.0\n")
            (analysis / "clustering_manifest.json").write_text('{"pose_count": 1}')
            (analysis / RANKING_FILE).write_text("{}")
            folder = analysis / "boltz-retained"
            folder.mkdir()
            receptor = folder / "model-1.pdb"
            receptor.write_text("ATOM      1  CA  GLY A   1       5.000   0.000   0.000  1.00  0.00           C\nEND\n")
            pose = folder / "model-1.sdf"
            with sdf_writer(pose) as writer:
                writer.write(self.molecule())
            candidate = dict(pose_id=2, cluster_id=2, model=1, cnnscore=.8,
                             ligand_sha256=sha256(pose), receptor_sha256=sha256(receptor))
            (analysis / CONSENSUS_FILE).write_text(json.dumps(dict(
                schema_version=1, status="completed", candidate_folder=folder.name,
                gnina_ranking_sha256=sha256(analysis / RANKING_FILE), source_input_sha256=input_hashes(analysis),
                candidates=[candidate], clusters=[candidate],
            )))
            records = read_pose_inventory(analysis)
            self.assertEqual([r.pose_id for r in records], [1, 2])
            self.assertIsNone(records[1].energy_kcal_per_mol)
            self.assertEqual(records[1].score_label, "GNINA 0.80000")
            plan = build_pose_interaction_plan(analysis, 2, worker_command=("worker",))
            self.assertIn("--cnnscore", plan.command)
            self.assertNotIn("--score", plan.command)
            retained = json.loads((plan.cache / "input_manifest.json").read_text())
            self.assertEqual(Path(retained["receptor"]), receptor.resolve())
            self.assertTrue((plan.cache / "complex.pdb").read_text().startswith("ATOM"))
            receptor.write_text("changed")
            result, error = read_consensus(analysis)
            self.assertIsNone(result)
            self.assertIn("changed", error)
            self.assertEqual([r.pose_id for r in read_pose_inventory(analysis)], [1])


if __name__ == "__main__":
    unittest.main()
