import unittest
from research.pose_audit import compute, summary

class AuditTests(unittest.TestCase):
    def test_aspect_correct_and_missing_are_not_faked(self):
        p=[None]*33
        p[23]=[.4,.4,.9];p[25]=[.5,.5,.9];p[27]=[.6,.4,.9];p[15]=[.2,.8,.49]
        rows=compute(dict(width=200,height=100,timebase=1000,frames=[(0,p),(40,None),(150,p)]))
        self.assertAlmostEqual(rows[0]["knee_l_deg"],126.87,places=2)
        self.assertIsNone(rows[0]["wrist_l_px"])
        self.assertIsNone(rows[1]["knee_l_deg"])
        self.assertEqual(summary(rows)["knee_l_deg"],2)
        self.assertEqual(rows[2]["timeMs"],150)

    def test_reject_duplicate_plane_timestamp(self):
        with self.assertRaises(ValueError):
            compute(dict(width=200,height=100,timebase=1000,frames=[(0,None),(0,None)]))
