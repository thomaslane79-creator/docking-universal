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
