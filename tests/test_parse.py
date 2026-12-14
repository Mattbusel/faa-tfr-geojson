import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


class ParseDetail(unittest.TestCase):
    def test_polygon_areas_with_limits_and_times(self):
        notam, areas = build.parse_detail((FIX / "detail_6_2991.xml").read_text(encoding="utf-8-sig"))
        self.assertEqual(notam["far_part"], "91.141")
        self.assertGreaterEqual(len(areas), 2)
        a = areas[0]
        self.assertEqual(a["area"], "Area A")
        self.assertEqual(a["floor_ft"], 0)
        self.assertEqual(a["floor_ref"], "AGL")
        self.assertEqual(a["ceiling_ft"], 17999)
        self.assertTrue(a["effective_utc"].endswith("Z"))
        self.assertTrue(a["polygons"], "area has geometry")
        ring = a["polygons"][0][0]
        self.assertEqual(ring[0], ring[-1], "ring is closed")
        for lon, lat in ring:
            self.assertTrue(-90 < lon < -70 and 20 < lat < 35, (lon, lat))

    def test_text_only_tfr_has_no_geometry_but_keeps_text(self):
        notam, areas = build.parse_detail((FIX / "detail_6_1205.xml").read_text(encoding="utf-8-sig"))
        self.assertTrue(notam["text"])
        self.assertFalse(any(a["polygons"] for a in areas))

    def test_circle_is_closed_and_sized(self):
        ring = build.circle(40.0, -75.0, 3 * build.NM_M)
        self.assertEqual(ring[0], ring[-1])
        lat_span = max(p[1] for p in ring) - min(p[1] for p in ring)
        self.assertAlmostEqual(lat_span, 0.1, delta=0.002)  # 6 NM = 0.1 degree of latitude

    def test_coord(self):
        self.assertEqual(build.coord("26.5N"), 26.5)
        self.assertEqual(build.coord("080.25W"), -80.25)
        self.assertIsNone(build.coord("junk"))


if __name__ == "__main__":
    unittest.main()
