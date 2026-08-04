from pathlib import Path
import sys
import unittest


PORT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT_ROOT / "visualsphysics_51"))

from vtk_legacy import load_point_data, load_polydata


EXTERNALS = Path(__file__).resolve().parents[3]
CASE = EXTERNALS / "DualSPHysics/examples/main/01_DamBreak"
OUTPUT = CASE / "CaseDambreak_5s_visco001_out"


class LegacyVTKReaderTests(unittest.TestCase):
    def test_initial_surface(self):
        points, faces = load_polydata(OUTPUT / "surface/Surface_0000.vtk")
        self.assertEqual(len(points), 16076)
        self.assertEqual(len(faces), 32148)
        self.assertTrue(all(len(face) == 3 for face in faces))

    def test_impact_surface(self):
        points, faces = load_polydata(OUTPUT / "surface/Surface_0100.vtk")
        self.assertEqual(len(points), 43956)
        self.assertEqual(len(faces), 87924)

    def test_static_box_surface(self):
        points, faces = load_polydata(
            OUTPUT / "CaseDambreak_5s_visco001_Box_Dp.vtk"
        )
        self.assertEqual(len(points), 8)
        self.assertEqual(len(faces), 5)
        self.assertTrue(all(len(face) == 4 for face in faces))

    def test_diffuse_point_attributes(self):
        foam = Path("/tmp/visualsphysics_foam_test/Foam_0060.vtk")
        if not foam.exists():
            self.skipTest("foam integration fixture has not been generated")
        points, arrays = load_point_data(foam)
        self.assertEqual(len(points), 215)
        self.assertEqual(set(arrays), {"Velocity", "Size", "ParticleType"})
        self.assertEqual(set(arrays["ParticleType"]), {0, 1, 2})


if __name__ == "__main__":
    unittest.main()
