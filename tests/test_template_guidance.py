import importlib.util
import unittest

from docking_universal.services.template_guidance import _core_mappings


@unittest.skipUnless(importlib.util.find_spec("rdkit"), "scientific RDKit is unavailable")
class TemplateGuidanceTests(unittest.TestCase):
    def test_scaffold_keeps_complete_shared_rings_and_connected_linker(self):
        from rdkit import Chem

        query = Chem.MolFromSmiles("Cc1ccccc1Oc1ccncc1")
        template = Chem.MolFromSmiles("Fc1ccccc1Oc1ccncc1")
        count, mappings = _core_mappings(query, template)
        self.assertEqual(count, 13)
        self.assertTrue(mappings)
        for mapping in mappings:
            self.assertEqual(len(mapping), count)
            self.assertTrue(all(query.GetAtomWithIdx(i).GetAtomicNum() ==
                                template.GetAtomWithIdx(j).GetAtomicNum() for i, j in mapping))

    def test_scaffold_rejects_ring_to_chain_correspondence(self):
        from rdkit import Chem

        query = Chem.MolFromSmiles("c1ccc(Oc2ccncc2)cc1")
        template = Chem.MolFromSmiles("CCCCCCOc1ccncc1")
        with self.assertRaisesRegex(ValueError, "too small"):
            _core_mappings(query, template)

    def test_exact_charge_stereo_and_topology_are_distinct(self):
        from rdkit import Chem
        from docking_universal.services.ligand_similarity import LigandCheck

        compare = LigandCheck(Chem.MolFromSmiles("N[C@H](O)C")).screen
        self.assertEqual(compare(Chem.MolFromSmiles("[NH2:1][C@H](O)C"))["flag"], "Exact match")
        for smiles in ("[NH3+][C@H](O)C", "N[C@@H](O)C"):
            result = compare(Chem.MolFromSmiles(smiles))
            self.assertEqual(result["flag"], "Same normalized connectivity")
            self.assertTrue(result["exclude_from_guidance"])
        result = LigandCheck(Chem.MolFromSmiles("CC=O")).screen(Chem.MolFromSmiles("C=CO"))
        self.assertEqual(result["flag"], "Same heavy-atom connections")
        self.assertFalse(result["exclude_from_guidance"])

    def test_close_analogue_warning_on_either_cutoff(self):
        from unittest.mock import patch
        from rdkit import Chem
        from docking_universal.services.ligand_similarity import LigandCheck

        check = LigandCheck(Chem.MolFromSmiles("Cc1ccccc1Oc1ccncc1"))
        result = check.screen(Chem.MolFromSmiles("Fc1ccccc1Oc1ccncc1"))
        self.assertAlmostEqual(result["shared_fraction"], 13/14)
        self.assertLess(result["tanimoto"], 0.8)
        self.assertEqual(result["flag"], "Very high similarity")
        self.assertFalse(result["exclude_from_guidance"])
        other = Chem.MolFromSmiles("CCC")
        with patch("rdkit.DataStructs.TanimotoSimilarity", return_value=0.8):
            self.assertEqual(check.screen(other)["flag"], "Very high similarity")
        self.assertFalse(check.screen(other)["flag"])

    def test_screen_compares_salt_parent_and_retains_only_verified_matches(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from rdkit import Chem
        from docking_universal.services.ligand_similarity import screen_ligand, warning_text

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            refs = root / "00_inputs"
            refs.mkdir()
            query = root / "query.sdf"
            source = refs / "ABC_experimental.sdf"
            for path, smiles in [(query, "CCN.[Cl-]"), (source, "CCN")]:
                with Chem.SDWriter(str(path)) as writer:
                    writer.write(Chem.MolFromSmiles(smiles))
            artifact = dict(path="00_inputs/ABC_experimental.sdf", sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            protocol = {"control_evidence": {"artifacts": [artifact]}}
            result = screen_ligand(query, root / "protocol.json", protocol, [])
            self.assertEqual(warning_text(result), "Exact match · Input · ABC")
            self.assertEqual(result["checked"], 1)
            source.write_bytes(b"changed")
            result = screen_ligand(query, root / "protocol.json", protocol, [])
            self.assertFalse(warning_text(result))
            self.assertTrue(result["issues"])
