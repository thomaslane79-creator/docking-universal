import unittest
from pathlib import Path

from rdkit import Chem

from docking_universal.ligand_parent import (
    docking_parent, pdbqt_heavy_atom_count, verify_state_scaffold,
)


class LigandParentTests(unittest.TestCase):
    def test_phosphate_salt_is_removed_without_cleaving_a_bonded_group(self):
        molecule = Chem.MolFromSmiles('CCOP(=O)(O)O.OP(=O)(O)O.OP(=O)(O)O')
        molecule.SetProp('_Name', 'ligand salt')
        parent, audit = docking_parent(molecule)
        self.assertEqual(parent.GetProp('_Name'), 'ligand salt')
        self.assertEqual(Chem.MolToSmiles(parent), 'CCOP(=O)(O)O')
        self.assertEqual(audit['input_heavy_atoms'], 17)
        self.assertEqual(audit['parent_heavy_atoms'], 7)
        self.assertEqual(len(audit['removed_fragments']), 2)
        self.assertEqual(len(Chem.GetMolFrags(molecule)), 3)

    def test_pyronaridine_with_four_disconnected_phosphates(self):
        # The bundled SDF is the parent. Reconstruct a salt record in memory
        # and compare its result to the unmodified reference compound.
        fixture = (Path(__file__).resolve().parents[1] / "examples" / "tutorials"
                   / "03_receptor_recovery" / "inputs" / "pyronaridine_pubchem_107771.sdf")
        reference = Chem.SDMolSupplier(str(fixture))[0]
        sample = reference
        phosphate = Chem.MolFromSmiles("OP(=O)(O)O")
        for _ in range(4):
            sample = Chem.CombineMols(sample, phosphate)
        parent, audit = docking_parent(sample)
        self.assertEqual(len(audit["removed_fragments"]), 4)
        self.assertEqual(audit["parent_heavy_atoms"], reference.GetNumHeavyAtoms())
        self.assertEqual(Chem.MolToSmiles(parent), Chem.MolToSmiles(reference))
        self.assertEqual(len(Chem.GetMolFrags(sample)), 5)

    def test_unrecognized_second_component_requires_review(self):
        with self.assertRaisesRegex(ValueError, 'Separate the components'):
            docking_parent(Chem.MolFromSmiles('CCO.c1ccccc1.[Cl-]'))

    def test_map_recovery_from_reordered_state_and_mismatch_guard(self):
        parent = Chem.MolFromSmiles('[CH3:1][CH2:2][OH:3]')
        state = Chem.MolFromSmiles('O[CH2:2]C')
        verify_state_scaffold(parent, state, 1)
        self.assertEqual([a.GetAtomMapNum() for a in state.GetAtoms()], [3, 2, 1])
        with self.assertRaisesRegex(ValueError, '2 heavy atoms.*3'):
            verify_state_scaffold(parent, Chem.MolFromSmiles('CC'), 2)
        with self.assertRaisesRegex(ValueError, 'connectivity'):
            verify_state_scaffold(parent, Chem.MolFromSmiles('COC'), 2)

    def test_pdbqt_glue_and_hydrogens_do_not_count_as_heavy_atoms(self):
        def line(kind):
            return f'{"ATOM  ":<77}{kind}'
        self.assertEqual(pdbqt_heavy_atom_count('\n'.join(map(line, ('C', 'OA', 'HD', 'G0', 'CG0')))), 3)
