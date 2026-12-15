import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bambu-printing/scripts'))
import model


class ModelTest(unittest.TestCase):
    def test_rim_not_flange_and_preserve_depth(self):
        with TemporaryDirectory() as folder:
            src = Path(folder) / 'ring.stl'
            out = src.with_name('sized.stl')
            trimesh.creation.annulus(r_min=10, r_max=15, height=4).export(src)
            original = src.read_bytes()
            mesh = model.load(src, 'mm', [0, 0, 0])
            result = model.prepare(mesh, out, 'opening-x', 76.2, 2, 1)
            self.assertAlmostEqual(result.extents[0], 114.3, places=4)
            self.assertAlmostEqual(result.extents[2], 4)
            self.assertEqual(src.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                model.prepare(mesh, src, 'height', 10)

    def test_one_tip_contact_and_rotated_height(self):
        with TemporaryDirectory() as folder:
            src = Path(folder) / 'tips.stl'
            parts = [trimesh.creation.box([2, 2, 3]).apply_translation(p)
                     for p in [(0, 0, 0), (5, 0, 1)]]
            trimesh.util.concatenate(parts).export(src)
            mesh = model.load(src, 'mm', [0, 0, 0])
            report = model.inspect(mesh, [0.2, 1.2])
            self.assertEqual(report['components'], 2)
            self.assertEqual(report['sections'][0.2], [[[0, 0], [2, 2]]])
            self.assertEqual(len(report['sections'][1.2]), 2)
            rotated = model.load(src, 'mm', [0, 90, 0])
            result = model.prepare(rotated, src.with_name('tall.stl'), 'height', 76.2)
            self.assertAlmostEqual(result.extents[2], 76.2, places=4)
            self.assertAlmostEqual(result.extents[0], 76.2 * 4 / 7, places=4)
