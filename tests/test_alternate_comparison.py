"""Compare two conformations using a shared backbone and distinct coordinates."""
from pathlib import Path
import tempfile
import unittest

from docking_universal.services.alternate_comparison import preview_alternate_comparison
from tests.test_receptor_model_review import atom


class AlternateComparisonTests(unittest.TestCase):
    def test_models_and_box_plan_follow_the_selected_residue(self):
        def region(name, center):
            return {'box_label': name, 'geometry': {
                'center_x': center, 'center_y': 0, 'center_z': 0,
                'size_x': 2, 'size_y': 2, 'size_z': 2,
            }}

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'receptor.pdb'
            path.write_text(atom(1, 'N', xyz=(8, 0, 0))
                            + atom(2, 'CB', altloc='A', xyz=(3, 0, 0))
                            + atom(3, 'CB', altloc='B', xyz=(1, 0, 0)))
            target = dict(resname='ASN', chain='A', number='10', insertion_code='')
            plan = preview_alternate_comparison(path, target, 'A', {}, context={}, regions=[
                region('P1', 0), region('P2', 20), region('P3', 8),
            ])
            self.assertEqual([row['states'] for row in plan['boxes']],
                             [['A', 'B'], ['A'], ['A', 'B']])
            self.assertEqual(plan['affected_boxes'], ['P1', 'P3'])
            for alt, x in (('A', 3), ('B', 1)):
                lines = plan['models'][alt]['derivative'].decode().splitlines()
                self.assertEqual([int(line[6:11]) for line in lines], [1, 2 if alt == 'A' else 3])
                self.assertTrue(all(line[16] == ' ' for line in lines))
                self.assertEqual(float(lines[1][30:38]), x)
            with self.assertRaisesRegex(ValueError, 'primary location'):
                preview_alternate_comparison(path, target, 'C', {}, context={}, regions=[])
