import unittest
from research.phase_dtw import dtw,ALIGN,aggregate,phase_grid,features,exact_anchor,SETTINGS

def grid(signal):
    return [{"features":{key:v for key in ALIGN},"tick":i,"source_frames":[i,i]} for i,v in enumerate(signal)]

class PhaseDtwTests(unittest.TestCase):
    def test_identical_signal_straight_path(self):
        g=grid([i*8 for i in range(21)])
        out=dtw(g,g)
        self.assertTrue(out["accepted"])
        self.assertEqual(out["cost"],0)
        self.assertEqual(out["path"],[(i,i) for i in range(21)])
    def test_shifted_signal_warp_is_bounded(self):
        g=grid([0]*8+[100]*5+[0]*8)
        h=grid([0]*10+[100]*5+[0]*6)
        out=dtw(g,h)
        self.assertTrue(out["accepted"])
        self.assertGreater(out["max_progress_shift"],0)
        self.assertLessEqual(out["max_progress_shift"],SETTINGS["band_grid_fraction"]+1e-8)
        self.assertLess(out["cost"],out["diagonal_cost"])
        self.assertEqual(out["path"][0],(0,0))
        self.assertEqual(out["path"][-1],(20,20))
        for a,b in zip(out["path"],out["path"][1:]):
            self.assertIn((b[0]-a[0],b[1]-a[1]),[(1,0),(0,1),(1,1)])
    def test_missing_is_not_zero_or_accepted(self):
        a=grid([None]*21);b=grid([90]*21)
        out=dtw(a,b)
        self.assertFalse(out["accepted"])
        self.assertEqual(out["reliable_fraction"],0)
    def test_canonical_mirror_swaps_and_reflects(self):
        pts=[[.5,.5,1] for _ in range(33)]
        pts[23]=[.4,.6,1];pts[24]=[.6,.6,1];pts[27]=[.2,.7,1];pts[28]=[.8,.2,1]
        d={"width":100,"height":100,"frames":[[0,pts]]}
        p=features(d,0,False,20);q=features(d,0,True,20)
        self.assertAlmostEqual(p["landmark.28.x"],-q["landmark.27.x"])
        self.assertAlmostEqual(p["landmark.28.y"],q["landmark.27.y"])
    def test_missing_original_frames_do_not_interpolate(self):
        pts=[[.5,.5,1] for _ in range(33)];pts[23]=[.3,.5,1];pts[24]=[.6,.5,1];pts[27]=[.2,.7,1];pts[28]=[.8,.7,1]
        d={"width":100,"height":100,"frames":[[0,pts],[3000,None],[6000,pts]]}
        g=phase_grid(d,0,2,False,20,{})
        self.assertIsNone(g[10]["features"]["leg_open_angle"])
        self.assertIsNone(g[5]["features"]["leg_open_angle"])
        self.assertIsNotNone(g[0]["features"]["leg_open_angle"])
    def test_dancer_not_cycle_weighted(self):
        a=grid([10]*21);b=grid([100]*21)
        def seg(g,d):return {"grid":g,"dancer_id":d}
        def identity():return {"path":[(i,i) for i in range(21)],"shared_feature_counts":[5]*21}
        aligned=[(seg(a,"A"),identity()) for _ in range(5)]+[(seg(b,"B"),identity())]
        ref=aggregate(aligned,a)[0]["features"][ALIGN[0]]
        self.assertEqual(ref["target"],55)
        self.assertEqual(ref["segment_count"],6)
        self.assertEqual(ref["dancer_count"],2)
        self.assertEqual(exact_anchor(aligned)[ALIGN[0]]["target"],55)
        self.assertIsNone(aggregate(aligned[:-1],a)[0]["features"][ALIGN[0]]["observed_lower"])

if __name__=="__main__":unittest.main()
