"""Report-only maps must preserve the fixed receptor and disclose model changes."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docking_universal import receptor_surfaces as maps
from docking_universal.figure_theme import Surface
from docking_universal.figure_drawing import rgb


PDB = "ATOM      1  CA  ALA A  13      23.655   4.852  11.146  1.00 44.60           C\n"
PQR = PDB[:54] + "  0.0000 1.9080"
OXT = "ATOM      2  OXT ALA A  13      27.286  -9.443  -2.041 -1.0000 1.6612"


class ReceptorSurfaceTests(unittest.TestCase):
    def test_uses_only_verified_receptor_without_ligand_or_prediction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receptor = root / 'example.pdb'
            receptor.write_bytes(PDB.encode())
            record = {'receptor_pdb': receptor.name,
                      'receptor_pdb_sha256': hashlib.sha256(PDB.encode()).hexdigest()}
            for protocol, summary in (({'locked_inputs': record}, {}), (None, {'configured_locked_inputs': record})):
                self.assertEqual(maps.verified_receptor(protocol, root / 'protocol.json', root, summary),
                                 PDB.encode())
            receptor.write_text('REMARK changed')
            with self.assertRaisesRegex(ValueError, 'changed'):
                maps.verified_receptor({'locked_inputs': record}, None, root, {})
            with self.assertRaisesRegex(ValueError, 'verifiable'):
                maps.verified_receptor({}, None, root, {})

    def test_terminal_oxygen_is_disclosed_and_other_model_changes_fail(self):
        initial = maps._coordinates([PDB])
        prepared = maps._coordinates([PQR, OXT], pqr=True)
        record = maps._check_copy(initial, prepared)
        self.assertEqual(record['terminal_oxygens'], ['ALA A13'])
        self.assertIn('ALA A13', maps.surface_caption(record, True))
        self.assertEqual(record['heavy_atoms_verified'], 1)
        for altered in ([OXT], [PQR, OXT.replace(" OXT", " CB ")],
                        [PQR.replace("23.655", "23.656"), OXT]):
            with self.assertRaises(ValueError):
                maps._check_copy(initial, maps._coordinates(altered, pqr=True))

    def test_unsupported_or_unparameterized_inputs_fail_closed(self):
        for lines in ([PDB.replace("ALA", "UNK")], [PDB.replace("ATOM  ", "HETATM")],
                      [PDB, PDB], [PDB.replace(" ALA", "BALA")]):
            with self.assertRaises(ValueError):
                maps._coordinates(lines)
        for lines in ([PQR], [PQR, OXT.replace('1.6612', '0.0000')],
                      [PQR, OXT.replace('-1.0000', '-0.5500')]):
            with self.assertRaises(ValueError):
                maps._coordinates(lines, pqr=True)
        with self.assertRaises(ValueError):
            maps._solver_input([(0, 0, 0), (202, 0, 0)])

    def test_modes_use_one_fixed_camera_and_the_same_hydropathy_index(self):
        self.assertEqual(len(maps.HYDROPATHY), 20)
        self.assertEqual(maps.hydropathy_color(0), list(rgb(Surface.hydropathy[1])))
        for combined in (True, False):
            script = maps.surface_scene(Path("potential.dx"), combined)
            self.assertEqual(script.count("zoom protein_map"), 1)
            self.assertEqual(script.count("orient camera_ref"), 1)
            self.assertIn('disable esp_scale', script)
            self.assertIn("png potential.png", script)
            if combined:
                self.assertNotEqual(Surface.potential[1], Surface.hydrophobic)
                self.assertEqual(script.count('png '), 3)
                positive = next(line.split('resn ')[1] for line in script.splitlines()
                                if line.startswith('color white, ') and 'resn ' in line)
                self.assertEqual(set(positive.split('+')), {r for r, score in maps.HYDROPATHY.items() if score > 0})
                caption = maps.surface_caption({'terminal_oxygens': []}, True)
                self.assertIn('White marks hydrophobic', caption)
                self.assertIn('gray at zero', caption)
            else:
                self.assertEqual(script.count('png '), 2)
                self.assertIn("color kd_ARG", script)

    def test_edge_antialiasing_preserves_both_shading_passes_and_excludes_background(self):
        from PIL import Image
        from docking_universal.receptor_surface_figure import surface_materials

        with tempfile.TemporaryDirectory() as folder:
            field, white, mask = (Path(folder) / name for name in ('field.png', 'white.png', 'mask.png'))
            # A residue at the left silhouette, next to a sharp red/blue transition.
            potential = Image.new('RGB', (100, 100), 'white')
            potential.paste('blue', (10, 10, 90, 90))
            potential.paste('red', (70, 10, 90, 90))
            potential.save(field)
            Image.new('RGB', potential.size, (234, 234, 234)).save(white)
            coverage = Image.new('L', potential.size)
            coverage.paste(255, (10, 10, 50, 90))
            coverage.save(mask)
            result = surface_materials(field, white, mask, 6.)
            self.assertEqual(result.getpixel((0, 0)), (234, 234, 234))
            self.assertEqual(result.getpixel((59, 36)), (0, 0, 255))
            self.assertEqual(result.getpixel((60, 36)), (255, 0, 0))
            self.assertTrue(0 < result.getpixel((40, 36))[0] < 234)
            with self.assertRaisesRegex(ValueError, "span"):
                surface_materials(field, white, mask, 0)
            Image.new('L', (100, 99)).save(mask)
            with self.assertRaisesRegex(ValueError, "viewports"):
                surface_materials(field, white, mask, 6.)

    def test_missing_solver_does_not_silently_use_an_alternate_map(self):
        with patch.dict(maps.os.environ, {"DOCKING_UNIVERSAL_APBS": "/missing/du-test-apbs"}):
            with self.assertRaisesRegex(ValueError, 'APBS'):
                maps._executable("apbs")

    def test_cached_grid_is_bound_to_receptor_and_replaced_if_its_bytes_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, cache = root / "input.pdb", root / "maps"
            source.write_text(PDB)
            digest = hashlib.sha256(source.read_bytes()).hexdigest()

            def solve(data, work):
                self.assertEqual(data, source.read_bytes())
                (work / "receptor.pqr").write_text(PQR)
                (work / "potential.dx").write_text("verified map")
                return {"version": maps.MAP_VERSION, "receptor_sha256": digest,
                        "pqr_sha256": maps._sha(work / "receptor.pqr"),
                        "grid_sha256": maps._sha(work / "potential.dx")}

            with patch.object(maps, "calculate_receptor_map", side_effect=solve) as calculate:
                first = maps.build_receptor_map(source, digest, cache)
                self.assertEqual(first, maps.build_receptor_map(source, digest, cache))
                calculate.assert_called_once()
                self.assertIsNone(maps.retained_receptor_map(cache, "0" * 64))
                Path(first["grid"]).write_text("tampered")
                self.assertIsNone(maps.retained_receptor_map(cache, digest))
                next_map = maps.build_receptor_map(source, digest, cache)
                self.assertNotEqual(first["grid"], next_map["grid"])
                self.assertEqual(maps.retained_receptor_map(cache, digest), next_map)
                source.write_text(PDB.replace("23.655", "23.656"))
                with self.assertRaisesRegex(ValueError, "no longer matches"):
                    maps.build_receptor_map(source, digest, cache)
