import json
import tempfile
import unittest
from pathlib import Path

from docking_universal.services.structure_input import normalize_structure_input


MMCIF = """data_TEST
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_entity_id
_atom_site.label_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.pdbx_formal_charge
_atom_site.auth_seq_id
_atom_site.auth_comp_id
_atom_site.auth_asym_id
_atom_site.auth_atom_id
_atom_site.pdbx_PDB_model_num
ATOM 1 C CA . ALA A 1 1 ? 0 0 0 1 10 ? 1 ALA A CA 1
HETATM 2 C C1 . LIG B 2 . ? 1 1 1 1 20 ? 401 LIG B C1 1
loop_
_pdbx_struct_assembly.id
_pdbx_struct_assembly.details
_pdbx_struct_assembly.oligomeric_details
_pdbx_struct_assembly.oligomeric_count
1 'author_defined_assembly' monomeric 1
loop_
_pdbx_struct_assembly_gen.assembly_id
_pdbx_struct_assembly_gen.oper_expression
_pdbx_struct_assembly_gen.asym_id_list
1 1 A
"""


class StructureInputTests(unittest.TestCase):
    def test_mmcif_is_retained_and_pdb_is_explicit_derivative(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entry.cif"
            source.write_text(MMCIF)
            result = normalize_structure_input(source, root / "normalized")
            self.assertEqual(result.source_path.read_bytes(), source.read_bytes())
            self.assertNotEqual(result.source_path, source.resolve())
            self.assertEqual(result.engine_pdb_path.name, "entry.pdb")
            self.assertEqual(result.source_format, "mmcif")
            self.assertTrue(result.derived_for_legacy_engine)
            self.assertTrue(result.engine_pdb_path.is_file())
            self.assertEqual(result.assemblies[0]["oligomeric_details"], "monomeric")
            metadata = json.loads(result.metadata_path.read_text())
            self.assertEqual(metadata["source_path"], str(result.source_path))
            self.assertIn("do not establish why", metadata["interpretation_limit"])
            ligand = metadata["deposited_metadata"]["deposited_hetero_atoms"][0]
            self.assertEqual(ligand["label_comp_id"], "LIG")
            self.assertEqual(ligand["occupancy"], "1")

    def test_long_reference_alias_is_confined_to_the_legacy_projection(self):
        from docking_universal.native_control import selected_ligand_lines
        from docking_universal.receptor_filter import filter_receptor_pdb
        from docking_universal.services.control_review import _reference_heavy_atoms

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entry.cif"
            source.write_text(MMCIF.replace("LIG", "AB123"))
            reference = ("AB123", "B", "401")
            result = normalize_structure_input(source, root / "normalized", bound_reference=reference)
            self.assertEqual(result.source_path.read_bytes(), source.read_bytes())
            alias = result.legacy_ligand_alias
            self.assertEqual(len(alias), 3)
            metadata = json.loads(result.metadata_path.read_text())
            self.assertEqual(metadata["legacy_reference_alias"]["deposited_identity"], list(reference))
            self.assertEqual(metadata["legacy_reference_alias"]["pdb_component_id"], alias)
            self.assertEqual(_reference_heavy_atoms(result.source_path, reference), [(1., 1., 1.)])
            ligand = selected_ligand_lines(result.engine_pdb_path, f"{alias}:B:401")
            self.assertEqual(len(ligand), 1)
            receptor = root / "receptor.pdb"
            filter_receptor_pdb(result.engine_pdb_path, receptor,
                                bound_reference={"resname": alias, "chain": "B", "number": "401"})
            self.assertNotIn(alias, receptor.read_text())

    def test_pdb_remains_its_own_engine_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entry.pdb"
            source.write_text(
                "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
            )
            result = normalize_structure_input(source, root / "normalized")
            self.assertEqual(result.engine_pdb_path, source.resolve())
            self.assertFalse(result.derived_for_legacy_engine)

    def test_source_organism_categories_are_retained_for_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "entry.cif"
            source.write_text(MMCIF + """
_entry.id TEST
_struct.title 'Protein structure'
loop_
_entity_src_gen.entity_id
_entity_src_gen.pdbx_gene_src_scientific_name
_entity_src_gen.pdbx_host_org_scientific_name
1 'Homo sapiens' 'Escherichia coli'
""")
            result = normalize_structure_input(source, root / "normalized")
            metadata = json.loads(result.metadata_path.read_text())["deposited_metadata"]
            self.assertEqual(metadata["entry"]["id"], ["TEST"])
            self.assertEqual(metadata["entity_src_gen"]["pdbx_gene_src_scientific_name"], ["Homo sapiens"])
            self.assertEqual(metadata["entity_src_gen"]["pdbx_host_org_scientific_name"], ["Escherichia coli"])


if __name__ == "__main__":
    unittest.main()
