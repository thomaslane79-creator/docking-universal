import argparse
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docking_universal.services.boltz_consensus import (
    CONSENSUS_FILE, gnina_ligand, promote_boltz, read_consensus,
)
from docking_universal.services.gnina import RANKING_FILE, add_pose_ranking_arguments, resolve_pose_ranking
from docking_universal.services.pose_interactions import build_pose_interaction_plan, read_pose_inventory
from docking_universal.services.reclustering import INPUT_NAMES, input_hashes
from docking_universal.protocol_finalization import sha256
from docking_universal.sdf_io import sdf_writer


class ScreeningConsensusTests(unittest.TestCase):
    def test_native_gnina_normalization_rejects_missing_atoms_and_preserves_score_identity(self):
        from docking_universal.services.gnina import normalize_search_output

        carbon = "ATOM      1  C   UNL     1       1.752 110.033 107.484  1.00  0.00     0.034 C "
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            template, source, output = (root / name for name in ("ligand.pdbqt", "raw.pdbqt", "out.pdbqt"))
            template.write_text("REMARK SMILES C\n" + carbon + "\n")
            source.write_text("MODEL 1\nREMARK minimizedAffinity -8\nREMARK CNNscore .9\n"
                              "REMARK CNNaffinity 5\n" + carbon + "\nENDMDL\n")
            normalize_search_output(template, source, output, energy_range=2)
            self.assertIn("REMARK CNNscore 0.9", output.read_text())
            self.assertIn("REMARK SMILES C", output.read_text())
            output.unlink()
            source.write_text(source.read_text().replace("0.034 C", "0.034 N"))
            with self.assertRaisesRegex(ValueError, "does not match"):
                normalize_search_output(template, source, output)
            self.assertFalse(output.exists())

    def test_gnina_keeps_affinity_associated_with_the_scored_pose(self):
        from subprocess import CompletedProcess
        from docking_universal.services.gnina import _score_batch

        scores = (0.22, 0.83, 0.83, 0.22)
        output = ''.join(f'CNNscore: {score}\nCNNaffinity: {affinity}\n'
                         for score, affinity in zip(scores, (5.2, 6.1, 6.1, 5.2)))
        with patch('docking_universal.services.gnina.subprocess.run', return_value=CompletedProcess([], 0, output)):
            self.assertEqual(_score_batch('gnina', 'receptor', ['a', 'b'], io.StringIO(),
                                          include_affinity=True), ([.22, .83], [5.2, 6.1]))
            self.assertEqual(_score_batch('gnina', 'receptor', ['a', 'b'], io.StringIO()), [.22, .83])
        with patch('docking_universal.services.gnina.subprocess.run',
                   return_value=CompletedProcess([], 0, output.replace('6.1\nCNNscore: 0.22', '7.1\nCNNscore: 0.22'))):
            self.assertEqual(_score_batch('gnina', 'receptor', ['a', 'b'], io.StringIO(),
                                          include_affinity=True), ([.22, .83], [None, None]))

    def test_boltz_retains_raw_affinity_units_and_rejects_invalid_results(self):
        from docking_universal.services.boltz_consensus import _affinity_result

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(_affinity_result(folder)['status'], 'unavailable')
            output = folder / 'boltz_results_query/predictions/query/affinity_query.json'
            output.parent.mkdir(parents=True)
            output.write_text('{"affinity_pred_value": -1.25, "affinity_probability_binary": 0.9}')
            self.assertEqual(_affinity_result(folder), {
                'status': 'completed', 'affinity_log10_ic50_um': -1.25,
                'binding_probability': 0.9, 'source_sha256': sha256(output),
            })
            output.write_text('{"affinity_pred_value": -1.25, "affinity_probability_binary": 1.9}')
            self.assertEqual(_affinity_result(folder)['status'], 'unavailable')

    def test_rotamer_comparison_distinguishes_a_restored_side_chain_from_a_valid_change(self):
        from docking_universal.services.rotamer_comparison import compare_side_chains

        def write_protein(path, *, rotated=False, unresolved=False):
            lines = []
            for number in range(1, 8):
                offset = 15. if number > 2 else 0.
                atoms = {'N': (0., 1., 0.), 'CA': (0., 0., 0.), 'C': (-1., 0., 1.),
                         'CB': (1., 0., 0.), 'OG': (1., -.5 if rotated else .5, .866 if rotated else -.866)}
                if unresolved and number == 2:
                    atoms.pop('OG')
                for name, (x, y, z) in atoms.items():
                    lines.append(f'ATOM  {len(lines)+1:5d} {name:^4} SER A{number:4d}    '
                                 f'{x+offset:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {name[0]:>2}')
            path.write_text('\n'.join(lines + ['END', '']))

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            study, predicted, observed, ligand = (root / name for name in ('study.pdb', 'model.pdb', 'obs.pdb', 'lig.sdf'))
            write_protein(study)
            write_protein(predicted, rotated=True)
            write_protein(observed, unresolved=True)
            with sdf_writer(ligand) as writer:
                writer.write(self.molecule())
            changes = compare_side_chains(study, predicted, ligand, observed_sources=((observed, sha256(observed)),))
            self.assertEqual([(r.key, r.modeled) for r in changes], [(('A', '1'), False), (('A', '2'), True)])
            self.assertTrue(changes[0].chi_changes)
            self.assertEqual(changes[1].chi_changes, ())
            self.assertFalse(any(line[12:16].strip() == 'OG' for line in changes[1].study_atoms))
            self.assertTrue(any(line[12:16].strip() == 'OG' for line in changes[1].boltz_atoms))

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
            candidate = dict(pose_id=2, cluster_id=2, model=1, cnnscore=.8, cnnaffinity_pk=6.2,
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
            self.assertEqual(records[1].gnina_affinity_pk, 6.2)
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
