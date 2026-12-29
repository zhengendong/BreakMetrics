import copy
import json
import tempfile
import unittest
from pathlib import Path

from backend import pipeline

ROOT = Path(__file__).resolve().parents[1]
HEAVY = json.loads((ROOT / "standards/flare/action-profile.json")
                   .read_text(encoding="utf-8"))["pose_model"]["weights_sha256"]


def make_pose(n=40):
    frames = []
    for i in range(n):
        pts = [[0.5, 0.5, 1.0] for _ in range(33)]
        bend = 0.02 * (i % 7)
        for k, x, y in [(11, .3, .3), (12, .6, .3), (13, .25, .45),
                        (14, .65, .45), (15, .2, .6), (16, .7, .6),
                        (23, .35, .55), (24, .55, .55),
                        (25, .3 + bend, .75), (26, .6, .75),
                        (27, .25, .95), (28, .65, .95)]:
            pts[k] = [x, y, 1.0]
        frames.append([i * 3000, pts])
    return {"timebase": 90000, "width": 640, "height": 360,
            "endTick": n * 3000, "frames": frames, "detected": n,
            "roi": None, "clip_sha256": "source-hash",
            "pose_model": {"name": "MediaPipe Pose Landmarker Heavy",
                           "sha256": HEAVY, "running_mode": "VIDEO",
                           "roi_mode": "full_frame"}}


def make_segmentation(pose, validated=False):
    ticks = [t for t, _ in pose["frames"]]
    raw = [("IDLE", 0, 5, None, 1, "not_applicable"),
           ("E_BACK", 5, 12, 6, 1, "supported"),
           ("E_LEFT", 12, 16, 13, 1, "supported"),
           ("P_FRONT", 16, 22, 17, 1, "supported"),
           ("P_RIGHT", 22, 28, 23, 1, "supported"),
           ("P_BACK", 28, 34, 29, 1, "supported"),
           ("P_LEFT", 34, 40, 35, 2, "incomplete")]
    segments = [{
        "attemptId": 1, "cycleId": cycle, "segmentId": f"s{i}",
        "phase": phase, "startFrame": start, "endFrameExclusive": end,
        "anchorFrame": anchor, "startTick": ticks[start],
        "endTick": ticks[end] if end < len(ticks) else pose["endTick"],
        "anchorSource": "automatic_validated", "anchorConfidence": None,
        "evidenceStatus": "observed", "cycleStatus": status,
    } for i, (phase, start, end, anchor, cycle, status) in enumerate(raw)]
    return {"schemaVersion": 1, "segmentationVersion": "test-0.1",
            "sourceSha256": "source-hash", "modelSha256": HEAVY,
            "templateVersion": "tpl-1", "parameterVersion": "par-1",
            "timebase": 90000, "mirror": False, "frameCount": len(ticks),
            "validated": validated, "segments": segments,
            "cycles": [
                {"attemptId": 1, "cycleId": 1, "startFrame": 5,
                 "closureFrame": 34, "status": "supported", "reasons": []},
                {"attemptId": 1, "cycleId": 2, "startFrame": 34,
                 "closureFrame": None, "status": "incomplete",
                 "reasons": ["未闭合"]}],
            "episodes": [{"attemptId": 1, "startFrame": 5,
                          "endFrameExclusive": 40,
                          "terminalState": "incomplete"}]}


def write_image_pose(clip_dir, pose):
    image = copy.deepcopy(pose)
    image["pose_model"] = {**pose["pose_model"], "running_mode": "IMAGE"}
    (clip_dir / "image_pose.json").write_text(json.dumps(image), encoding="utf-8")


class SegmenterConfigTests(unittest.TestCase):
    def test_not_configured_is_explicit(self):
        with self.assertRaises(pipeline.NotConfigured) as ctx:
            pipeline.load_segmenter({})
        self.assertIn("自动切分模型未安装/未配置", str(ctx.exception))

    def test_missing_template_is_not_configured(self):
        with self.assertRaises(pipeline.NotConfigured):
            pipeline.load_segmenter({
                "BREAKMETRICS_SEGMENTER": "os:getcwd",
                "BREAKMETRICS_SEGMENTATION_TEMPLATE": "/nonexistent/tpl.json"})

    def test_runtime_availability_is_separate_from_job_history(self):
        runtime = pipeline.segmenter_runtime({})
        self.assertFalse(runtime["available"])
        self.assertIn("未安装/未配置", runtime["message"])


class StaleJobStateTests(unittest.TestCase):
    """Old not_configured job after the model lands (Dot P1, 2026-12-25)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clip = Path(self.tmp.name)
        self.stored = {
            "stage": "not_configured",
            "segmentation": {"status": "not_configured",
                             "message": pipeline.NOT_CONFIGURED_MESSAGE},
            "evaluation": {"status": "none",
                           "message": "无自动切分，未生成阶段评价",
                           "revision": None, "referenceVersion": None}}

    def tearDown(self):
        self.tmp.cleanup()

    def test_old_job_with_model_now_available_is_stale_not_missing(self):
        status = pipeline.derive_pipeline(
            self.clip, self.stored,
            runtime={"available": True, "message": None})
        self.assertTrue(status["modelAvailable"])
        self.assertTrue(status["staleNotConfigured"])
        self.assertIn("旧任务尚未切分，模型已就绪，请重新分析",
                      status["segmentation"]["message"])
        self.assertNotIn("未安装", status["segmentation"]["message"])
        # Stored history is not mutated by display derivation.
        self.assertEqual(self.stored["segmentation"]["message"],
                         pipeline.NOT_CONFIGURED_MESSAGE)

    def test_old_job_without_model_stays_not_configured(self):
        status = pipeline.derive_pipeline(
            self.clip, self.stored,
            runtime={"available": False,
                     "message": pipeline.NOT_CONFIGURED_MESSAGE})
        self.assertFalse(status["staleNotConfigured"])
        self.assertEqual(status["segmentation"]["message"],
                         pipeline.NOT_CONFIGURED_MESSAGE)

    def test_evaluating_never_inherits_old_not_configured(self):
        (self.clip / "segmentation.json").write_text("{}", encoding="utf-8")
        stored = {**self.stored, "stage": "evaluating"}
        status = pipeline.derive_pipeline(
            self.clip, stored,
            runtime={"available": True, "message": None})
        self.assertEqual(status["segmentation"]["status"], "ready")
        self.assertIsNone(status["segmentation"]["message"])
        self.assertEqual(status["evaluation"]["status"], "pending")

    def test_rerun_stage_snapshots_carry_current_state(self):
        pose = make_pose()
        write_image_pose(self.clip, pose)
        seg = make_segmentation(pose)
        snapshots = []
        status = pipeline.run_pipeline(
            self.clip, pose, self.clip / "input", self.clip / "model.task",
            on_stage=lambda stage, snap: snapshots.append((stage, snap)),
            segmenter=lambda p, t: copy.deepcopy(seg))
        self.assertEqual(status["stage"], "done")
        by_stage = dict(snapshots)
        self.assertEqual(by_stage["segmenting"]["segmentation"]["status"],
                         "pending")
        evaluating = by_stage["evaluating"]
        self.assertEqual(evaluating["segmentation"]["status"], "ready")
        self.assertEqual(evaluating["evaluation"]["status"], "pending")
        self.assertFalse(evaluating["staleNotConfigured"])


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.pose = make_pose()
        self.seg = make_segmentation(self.pose)

    def test_valid_contract_passes(self):
        pipeline.validate_segmentation(self.seg, self.pose)

    def test_tick_mismatch_and_overlap_rejected(self):
        bad = copy.deepcopy(self.seg)
        bad["segments"][1]["startTick"] += 1
        with self.assertRaises(ValueError):
            pipeline.validate_segmentation(bad, self.pose)
        bad = copy.deepcopy(self.seg)
        bad["segments"][2]["startFrame"] = 11
        bad["segments"][2]["startTick"] = self.pose["frames"][11][0]
        with self.assertRaises(ValueError):
            pipeline.validate_segmentation(bad, self.pose)

    def test_source_mismatch_rejected(self):
        bad = copy.deepcopy(self.seg)
        bad["sourceSha256"] = "other"
        with self.assertRaises(ValueError):
            pipeline.validate_segmentation(bad, self.pose)

    def test_manifest_gates_uncredible_and_never_fakes_validated(self):
        manifest = pipeline.segmentation_to_manifest(self.seg, self.pose)
        phases = [s["phase"] for s in manifest["segments"]]
        self.assertNotIn("IDLE", phases)
        self.assertNotIn("P_LEFT", phases)  # incomplete cycle not evaluated
        self.assertEqual(manifest["anchor_source"], "automatic_experimental")
        validated = make_segmentation(self.pose, validated=True)
        manifest = pipeline.segmentation_to_manifest(validated, self.pose)
        self.assertEqual(manifest["anchor_source"], "automatic_validated")

    def test_no_credible_segments_no_manifest(self):
        seg = copy.deepcopy(self.seg)
        for s in seg["segments"]:
            s["cycleStatus"] = "rejected"
        self.assertIsNone(pipeline.segmentation_to_manifest(seg, self.pose))


class PipelineRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clip = Path(self.tmp.name)
        self.pose = make_pose()
        write_image_pose(self.clip, self.pose)

    def tearDown(self):
        self.tmp.cleanup()

    def run_pipe(self, segmenter):
        return pipeline.run_pipeline(self.clip, self.pose,
                                     self.clip / "input",
                                     self.clip / "model.task",
                                     segmenter=segmenter)

    def test_not_configured_keeps_existing_artifacts(self):
        (self.clip / "evaluation.json").write_text('{"keep": true}', encoding="utf-8")
        status = pipeline.run_pipeline(self.clip, self.pose,
                                       self.clip / "input",
                                       self.clip / "model.task")
        # No env segmenter in the test environment.
        if status["stage"] == "not_configured":
            self.assertIn("未安装/未配置",
                          status["segmentation"]["message"])
            self.assertEqual(json.loads(
                (self.clip / "evaluation.json").read_text(encoding="utf-8")), {"keep": True})
            self.assertFalse((self.clip / "segmentation.json").exists())

    def test_full_pipeline_writes_segmentation_and_evaluation(self):
        seg = make_segmentation(self.pose)
        status = self.run_pipe(lambda pose, tpl: copy.deepcopy(seg))
        self.assertEqual(status["stage"], "done")
        self.assertEqual(status["segmentation"]["status"], "ready")
        self.assertEqual(status["evaluation"]["status"], "ready")
        evaluation = json.loads((self.clip / "evaluation.json").read_text(encoding="utf-8"))
        self.assertIsNone(evaluation["score"])
        self.assertEqual(evaluation["anchor_source"],
                         "automatic_experimental")
        self.assertTrue(evaluation["segmentation_revision"])
        self.assertTrue(evaluation["evaluation_revision"])
        self.assertEqual(evaluation["reference_version"], "0.1.0-pilot")
        ids = [r["segment_id"] for r in evaluation["results"]]
        self.assertIn("s1", ids)
        self.assertNotIn("s6", ids)  # incomplete cycle excluded

    def test_segmenter_failure_keeps_pose_artifacts(self):
        (self.clip / "evaluation.json").write_text('{"keep": true}', encoding="utf-8")

        def boom(pose, tpl):
            raise RuntimeError("template corrupt")
        status = self.run_pipe(boom)
        self.assertEqual(status["stage"], "failed")
        self.assertEqual(json.loads(
            (self.clip / "evaluation.json").read_text(encoding="utf-8")), {"keep": True})

    def test_invalid_segmentation_rejected_not_written(self):
        status = self.run_pipe(lambda pose, tpl: {"schemaVersion": 99})
        self.assertEqual(status["stage"], "failed")
        self.assertFalse((self.clip / "segmentation.json").exists())


class AnchorCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clip = Path(self.tmp.name)
        self.pose = make_pose()
        write_image_pose(self.clip, self.pose)
        seg = make_segmentation(self.pose)
        pipeline.run_pipeline(self.clip, self.pose, self.clip / "input",
                              self.clip / "model.task",
                              segmenter=lambda p, t: copy.deepcopy(seg))
        self.evaluation = json.loads(
            (self.clip / "evaluation.json").read_text(encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_validation_order_boundary_unknown(self):
        ev, n = self.evaluation, len(self.pose["frames"])
        pipeline.validate_correction(ev, {}, "s3", 19, n)  # P_FRONT 17->19 ok
        with self.assertRaises(ValueError):  # crosses previous anchor
            pipeline.validate_correction(ev, {}, "s3", 13, n)
        with self.assertRaises(ValueError):  # crosses next anchor
            pipeline.validate_correction(ev, {}, "s3", 23, n)
        with self.assertRaises(ValueError):  # unknown segment id
            pipeline.validate_correction(ev, {}, "nope", 19, n)
        with self.assertRaises(ValueError):  # out of range
            pipeline.validate_correction(ev, {}, "s3", n, n)

    def test_recompute_changes_window_and_preserves_original(self):
        before = next(r for r in self.evaluation["results"]
                      if r["segment_id"] == "s3")
        new = pipeline.recompute_with_corrections(
            self.clip, self.pose, self.evaluation, {"s3": 19},
            self.clip / "input", self.clip / "model.task")
        after = next(r for r in new["results"] if r["segment_id"] == "s3")
        self.assertEqual(after["anchor_frame"], 19)
        self.assertEqual(after["original_anchor_frame"], 17)
        self.assertTrue(after["anchor_corrected"])
        self.assertNotEqual(after["window_frames"], before["window_frames"])
        self.assertNotEqual(new["evaluation_revision"],
                            self.evaluation["evaluation_revision"])
        # A corrected anchor never moves the previous stage boundary.
        prev = next(r for r in new["results"] if r["segment_id"] == "s2")
        self.assertEqual(prev["end_frame"], 16)

    def test_pending_when_image_unavailable(self):
        (self.clip / "image_pose.json").unlink()
        with self.assertRaises(pipeline.PendingReanalysis):
            pipeline.recompute_with_corrections(
                self.clip, self.pose, self.evaluation, {"s3": 19},
                self.clip / "input", self.clip / "model.task")


if __name__ == "__main__":
    unittest.main()
