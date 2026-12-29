import copy,json,unittest
from pathlib import Path
from research.evaluate_keyframe import evaluate
from research.extract_heavy_pair import parse_roi
ROOT=Path(__file__).resolve().parents[1]
class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.p=json.loads((ROOT/"standards/flare/action-profile.json").read_text(encoding="utf-8"))
        self.r=json.loads((ROOT/"standards/flare/reference/v0.1.0-pilot.json").read_text(encoding="utf-8"))
        pts=[[.5,.5,1.]for _ in range(33)]
        for k,x,y in [(11,.3,.3),(12,.6,.3),(23,.3,.5),(25,.3,.6),(27,.3,.8),(24,.6,.5),(26,.6,.6),(28,.6,.8)]:pts[k]=[x,y,1.]
        self.a={"width":100,"height":100,"timebase":90000,"frames":[[i*3000,pts]for i in range(10)],"clip_sha256":"example_not_real_video","pose_model":{"sha256":self.p["pose_model"]["weights_sha256"],"running_mode":"VIDEO"}}
        self.b=copy.deepcopy(self.a);self.b["pose_model"]["running_mode"]="IMAGE"
        self.m={"anchor_source":"manual_reviewed","mirror":False,"scale_frames":[0,1,2],"segments":[{"phase":"P_FRONT","start_frame":3,"end_frame":8,"phase_status":"attempted"}]}
    def test_independent_produces_evidence_not_score(self):
        x=evaluate(self.a,self.b,self.m,self.p,self.r);self.assertIsNone(x["score"])
        row=x["results"][0];self.assertEqual(row["phase_status"],"attempted")
        self.assertEqual(row["metrics"]["left_knee_angle"]["crosschecked_video_value"],180.)
        self.assertTrue(row["metrics"]["left_knee_angle"]["crosschecked_frames"])
    def test_source_and_mode_mismatch_refused(self):
        self.b["clip_sha256"]="other"
        with self.assertRaises(ValueError):evaluate(self.a,self.b,self.m,self.p,self.r)
        self.b["clip_sha256"]=self.a["clip_sha256"];self.b["pose_model"]["running_mode"]="VIDEO"
        with self.assertRaises(ValueError):evaluate(self.a,self.b,self.m,self.p,self.r)
    def test_reference_is_descriptive_and_weight_consistent(self):
        self.assertEqual(self.r["model_sha256"],self.p["pose_model"]["weights_sha256"])
        self.assertEqual(self.p["pilot_reference"]["version"],self.r["reference_version"])
        self.assertIn("not_final_thresholds",self.r["status"])
    def test_roi_parse(self):
        self.assertEqual(parse_roi("0.1,0.2,0.8,0.9"),[.1,.2,.8,.9])
        with self.assertRaises(Exception):parse_roi("0.9,0,0.1,1")
if __name__=="__main__":unittest.main()
