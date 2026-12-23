import unittest
from research.keyframe_window import key_window,central,range_summary,observe_window,interpolate_short_gaps,raw_features

class KeyWindowTest(unittest.TestCase):
    def test_phase_window_does_not_cross_next_anchor(self):
        ticks=[i*3000 for i in range(20)]
        w=key_window(ticks,3,9,90000)
        self.assertEqual(w,[3,4,5])
        self.assertTrue(all(3<=i<9 for i in w))
    def test_short_gap_interpolates_only_between_observations(self):
        ticks=[i*3000 for i in range(5)]
        out=interpolate_short_gaps({0:150.,1:None,2:160.,3:None,4:None},ticks,90000,"left_knee_angle",15)
        self.assertEqual(out,{1:155.})
        self.assertEqual(interpolate_short_gaps({0:10.,1:None,2:90.},ticks,90000,"left_knee_angle",10),{})
    def test_single_good_frame_kept_other_metric_unavailable(self):
        ticks=[0,3000,6000]
        a={0:{"left_knee_angle":None},1:{"left_knee_angle":172.},2:{"left_knee_angle":None}}
        b={0:{"left_knee_angle":None},1:{"left_knee_angle":174.},2:{"left_knee_angle":None}}
        p={"metric_catalog":{"left_knee_angle":{"unit":"deg"}}}
        r=observe_window(a,b,[0,1,2],ticks,90000,"left_knee_angle",p)
        self.assertEqual(r["evidence_status"],"single_crosschecked_frame")
        self.assertEqual(r["crosschecked_video_value"],172.)
        self.assertEqual(observe_window(a,b,[0,1,2],ticks,90000,"right_knee_angle",p)["evidence_status"],"unavailable")
    def test_dancer_balance_and_missing_range(self):
        x=range_summary({"a":[160,160,160],"b":[180]},"left_knee_angle")
        self.assertEqual(x["target"],170)
        self.assertEqual(x["dancer_count"],2)
        self.assertEqual(x["window_count"],4)
        self.assertIsNone(range_summary({"a":[160,160]},"left_knee_angle")["observed_upper"])
    def test_circular_median_not_zero(self):
        self.assertAlmostEqual(abs(central([179.,-179.],"hip_axis_angle")),180)
        x=range_summary({"a":[179.],"b":[-179.]},"hip_axis_angle")
        self.assertEqual(x["lower_offset"],-1.)
        self.assertEqual(x["upper_offset"],1.)
    def test_metric_specific_mask(self):
        pts=[[.5,.5,1.]for i in range(33)]
        for k,x,y in [(23,.3,.5),(25,.3,.6),(27,.3,.8),(24,.6,.5),(26,.6,.6),(28,.6,.8)]:
            pts[k]=[x,y,1.]
        d={"frames":[[0,pts]],"width":100,"height":100}
        q=raw_features(d,0,False,None,[27])
        self.assertIsNone(q["left_knee_angle"])
        self.assertEqual(q["right_knee_angle"],180.)

if __name__=="__main__":unittest.main()
