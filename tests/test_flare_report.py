import unittest
from research.flare_report import make_report,duration_range
D={"width":1280,"height":720,"timebase":1000,"frames":[[0,None],[40,None],[153,None],[193,None]]}
class ReportTests(unittest.TestCase):
    def test_blank_bones_never_become_grade_or_zero_angle(self):
        r=make_report(D,[{"phase":"entry","frames":[1,4]}])
        s=r["parts"][0]
        self.assertIsNone(r["totalScore"])
        self.assertIsNone(s["grades"]["E1"])
        self.assertIsNone(s["anglesMedianDeg"]["knee_l_deg"])
        self.assertEqual(s["longestGapFrames"]["knee_l_deg"],4)
    def test_visible_stop_requires_confirmed_failure_to_grade_zero(self):
        review={"phase":"connection","sequence":1,"frames":[1,3],"outcome":"visible_stop_intent_unknown",
                "grades":{"C1":{"grade":0,"reason":"stopped","reviewer":"r1","evidence":[1,3]}}}
        with self.assertRaisesRegex(ValueError,"not confirmed"):make_report(D,[review])
        review["outcome"]="confirmed_failed"
        self.assertEqual(make_report(D,[review])["parts"][0]["grades"]["C1"]["source"],"manual")
        review["grades"]["C1"]["evidence"]=[3,4]
        with self.assertRaisesRegex(ValueError,"outside"):make_report(D,[review])
    def test_duration_interval_with_variable_pts(self):
        rows=[{"timeMs":t} for t,_ in D["frames"]]
        self.assertEqual(duration_range(rows,[1,2],[3,4]),[113,193])
        self.assertIsNone(duration_range(rows,[1,3],[3,4]))
