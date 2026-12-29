"""Reproducible contract regressions (synthetic fixtures only)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import pipeline, server
from test_pipeline import make_pose, make_segmentation, write_image_pose

class IntegrationContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clip = Path(self.temp.name)
        self.pose = make_pose()
        self.seg = make_segmentation(self.pose)
        write_image_pose(self.clip, self.pose)

    def run_initial(self):
        return pipeline.run_pipeline(self.clip, self.pose, self.clip/'input',
                                     self.clip/'model', segmenter=lambda p,t: copy.deepcopy(self.seg))

    def test_model_mismatch_rejected(self):
        self.seg["modelSha256"] = "wrong"
        with self.assertRaises(ValueError):
            pipeline.validate_segmentation(self.seg, self.pose)

    def test_unobservable_not_evaluated(self):
        self.seg["segments"][1]["evidenceStatus"] = "unobservable"
        man = pipeline.segmentation_to_manifest(self.seg, self.pose)
        self.assertNotIn("s1", [s["segment_id"] for s in man["segments"]])

    def test_revision_tracks_actual_measurement(self):
        a={"reference_version":"r1","results":[{"segment_id":"x","metrics":{"hip":{"value":0.1}}}]}
        b=copy.deepcopy(a);b["results"][0]["metrics"]["hip"]["value"]=0.9
        self.assertNotEqual(pipeline.evaluation_revision(a),pipeline.evaluation_revision(b))

    def test_evaluation_only_never_runs_segmenter_or_pose_extraction(self):
        self.assertEqual(self.run_initial()["stage"],"done")
        before=(self.clip/"segmentation.json").read_bytes()
        image_before=(self.clip/"image_pose.json").read_bytes()
        old=json.loads((self.clip/"evaluation.json").read_text(encoding="utf-8"))
        alt=json.loads(pipeline.REFERENCE_PATH.read_text(encoding="utf-8"))
        alt["reference_version"]="test-version-not-calibrated"
        q=self.clip/"ref.json";q.write_text(json.dumps(alt), encoding="utf-8")
        with patch.dict("os.environ",{"BREAKMETRICS_REFERENCE":str(q)}), \
             patch.object(pipeline,"load_segmenter",side_effect=AssertionError("unexpected segmentation")):
            result=pipeline.run_pipeline(self.clip,self.pose,self.clip/"input",self.clip/"model",evaluation_only=True)
        self.assertEqual(result["stage"],"done")
        self.assertEqual(result["evaluation"]["referenceVersion"],alt["reference_version"])
        self.assertEqual((self.clip/"segmentation.json").read_bytes(),before)
        self.assertEqual((self.clip/"image_pose.json").read_bytes(),image_before)
        new=json.loads((self.clip/"evaluation.json").read_text(encoding="utf-8"))
        self.assertNotEqual(new["evaluation_revision"],old["evaluation_revision"])
        self.assertTrue((self.clip/"history"/f"evaluation-{old['evaluation_revision']}.json").is_file())

    def test_stale_evaluation_blocked_after_failed_rerun(self):
        self.assertEqual(self.run_initial()["stage"],"done")
        (self.clip/"job.json").write_text(json.dumps({"status":"ready","pipeline":{
            "stage":"failed","segmentation":{"status":"failed"},"evaluation":{"status":"none"}}}), encoding="utf-8")
        ev,err=server.Handler.coach_gate(None,self.clip)
        self.assertIsNone(ev)
        self.assertEqual(err[1],409)

    def test_evaluation_rerun_blocked_while_correction_pending(self):
        self.run_initial()
        self.assertFalse(server.evaluation_rerun_blocked(self.clip))
        (self.clip/"anchors.json").write_text(json.dumps({
            "schemaVersion": 2, "status": "pending_reanalysis",
            "corrections": {"s3": {"anchorFrame": 19}}}), encoding="utf-8")
        self.assertTrue(server.evaluation_rerun_blocked(self.clip))

    def test_anchor_cannot_cross_phase_boundary(self):
        self.run_initial()
        e=json.loads((self.clip/"evaluation.json").read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            pipeline.validate_correction(e,{},"s3",15,len(self.pose["frames"]))

    def test_reference_only_preserves_corrected_anchor(self):
        self.run_initial()
        e=json.loads((self.clip/"evaluation.json").read_text(encoding="utf-8"))
        corrected=pipeline.recompute_with_corrections(self.clip,self.pose,e,{"s3":19},self.clip/"input",self.clip/"model")
        (self.clip/"evaluation.json").write_text(json.dumps(corrected), encoding="utf-8")
        result=pipeline.run_pipeline(self.clip,self.pose,self.clip/"input",self.clip/"model",evaluation_only=True)
        self.assertEqual(result["stage"],"done")
        r=next(r for r in json.loads((self.clip/"evaluation.json").read_text(encoding="utf-8"))["results"] if r["segment_id"]=="s3")
        self.assertEqual(r["anchor_frame"],19)
        self.assertTrue(r["anchor_corrected"])

if __name__ == "__main__":
    unittest.main()
