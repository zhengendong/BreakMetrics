import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib import error

from backend import coach


def _evaluation():
    seg = lambda cycle, phase, dev: {
        "attempt": 1, "cycle": cycle, "phase": phase,
        "anchor_frame": 10, "end_frame": 20, "anchor_s": 0.3,
        "window_frames": [10],
        "metrics": {
            "hip_height_shoulder": {
                "crosschecked_video_value": -0.72, "crosschecked_frames": [10],
                "deviation": dev, "outside_distance": 0.14,
                "evidence_status": "multiple",
                "reference": {"target": -0.47, "lower": -0.58, "upper": -0.37,
                              "circular_offsets": False, "dancers": 6, "windows": 9}},
            "left_knee_angle": {
                "crosschecked_video_value": None, "crosschecked_frames": [],
                "deviation": "unavailable", "outside_distance": None,
                "evidence_status": "none", "reference": None},
        }}
    return {"status": "independent_pilot_diagnostic_not_score", "score": None,
            "reference_version": "0.1.0-pilot", "anchor_source": "manual_reviewed",
            "source_sha256": "SECRET-SOURCE-ID", "mirror": False,
            "limitations": ["2D projection only"],
            "results": [seg(2, "P_LEFT", "below"), seg(2, "P_FRONT", "below")]}


class PromptTests(unittest.TestCase):
    def test_prompt_packs_parameters_with_constraints(self):
        messages = coach.build_messages(_evaluation())
        system, user = messages[0]["content"], messages[1]["content"]
        self.assertIn("不得编造", system)
        self.assertIn("不得给总分", system)
        self.assertIn("主要问题 / 可能原因 / 训练建议", system)
        self.assertIn("托马斯", user)
        self.assertIn("正面中低机位", user)
        self.assertIn("跨圈重复偏差", user)
        self.assertIn("证据不足，不判定", user)
        # No source identifiers or video ever enter the prompt.
        self.assertNotIn("SECRET-SOURCE-ID", user)
        self.assertNotIn("source_sha256", user)


class ConfigTests(unittest.TestCase):
    def test_key_saved_masked_and_kept_on_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            out = coach.save_config(runtime, {
                "provider": "deepseek", "baseUrl": "https://api.deepseek.com/v1/",
                "model": "deepseek-chat", "apiKey": "sk-test-12345678"})
            self.assertTrue(out["configured"])
            self.assertEqual(out["keyMasked"], "…5678")
            self.assertNotIn("sk-test", json.dumps(out))
            # Blank key on re-save keeps the stored key.
            out = coach.save_config(runtime, {
                "provider": "deepseek", "baseUrl": "https://api.deepseek.com/v1",
                "model": "deepseek-chat", "apiKey": ""})
            self.assertTrue(out["configured"])
            out = coach.save_config(runtime, {
                "provider": "deepseek", "baseUrl": "https://api.deepseek.com/v1",
                "model": "deepseek-chat", "apiKey": "", "clearKey": True})
            self.assertFalse(out["configured"])

    def test_bad_base_url_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(coach.CoachError):
                coach.save_config(Path(tmp), {
                    "baseUrl": "https://user:pass@example.com/v1",
                    "model": "m", "apiKey": "k"})


class GenerateTests(unittest.TestCase):
    CFG = {"apiKey": "sk-test-12345678",
           "baseUrl": "https://api.example.com/v1", "model": "m1"}

    def test_no_key_guides_configuration(self):
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate({}, [{"role": "user", "content": "x"}])
        self.assertIn("尚未配置", str(ctx.exception))

    def test_request_construction_and_parse(self):
        seen = {}

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req):
            seen["url"] = req.full_url
            seen["auth"] = req.headers.get("Authorization")
            seen["body"] = json.loads(req.data.decode())
            return Resp(json.dumps(
                {"choices": [{"message": {"content": "主要问题：髋下沉"}}]}
            ).encode())

        out = coach.generate(self.CFG, [{"role": "user", "content": "参数"}], opener)
        self.assertEqual(out, "主要问题：髋下沉")
        self.assertEqual(seen["url"], "https://api.example.com/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer sk-test-12345678")
        self.assertEqual(seen["body"]["model"], "m1")

    def test_http_error_sanitized_no_key_leak(self):
        def opener(req):
            raise error.HTTPError(req.full_url, 401, "Unauthorized", {},
                                  io.BytesIO(json.dumps(
                                      {"error": {"message": "invalid key"}}).encode()))
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate(self.CFG, [{"role": "user", "content": "x"}], opener)
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("sk-test", str(ctx.exception))

    def test_timeout_error_reports_timeout_clearly(self):
        def opener(req):
            raise TimeoutError("The read operation timed out")
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate(self.CFG, [{"role": "user", "content": "x"}], opener)
        self.assertIn("超时", str(ctx.exception))
        self.assertNotIn("检查 API 地址", str(ctx.exception))

    def test_urlerror_wrapping_timeout_reports_timeout(self):
        def opener(req):
            raise error.URLError(TimeoutError("timed out"))
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate(self.CFG, [{"role": "user", "content": "x"}], opener)
        self.assertIn("超时", str(ctx.exception))

    def test_reasoning_only_empty_content_explains_reason(self):
        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req):
            return Resp(json.dumps(
                {"choices": [{"message": {"content": "", "reasoning_content": "thinking"}}]}
            ).encode())
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate(self.CFG, [{"role": "user", "content": "x"}], opener)
        self.assertIn("思考过程", str(ctx.exception))


class RepeatedDeviationTests(unittest.TestCase):
    def _segments(self, specs):
        ev = _evaluation()
        base = ev["results"][0]
        results = []
        for cycle, phase, status in specs:
            r = json.loads(json.dumps(base))
            r.update(cycle=cycle, phase=phase, cycle_status=status)
            results.append(r)
        ev["results"] = results
        from backend.analysis import evaluation_view
        return evaluation_view(ev)["segments"]

    def test_same_phase_distinct_complete_cycles_counts(self):
        segs = self._segments([(2, "P_LEFT", "supported"),
                               (3, "P_LEFT", "supported")])
        repeated = coach.repeated_deviations(segs)
        self.assertEqual(len(repeated), 1)
        self.assertEqual(repeated[0]["cycles"], 2)
        self.assertEqual(repeated[0]["phase"], "P_LEFT")

    def test_same_cycle_different_phase_not_repetition(self):
        segs = self._segments([(2, "P_LEFT", "supported"),
                               (2, "P_FRONT", "supported")])
        self.assertEqual(coach.repeated_deviations(segs), [])

    def test_uncertain_cycle_not_counted(self):
        segs = self._segments([(2, "P_LEFT", "supported"),
                               (3, "P_LEFT", "uncertain")])
        self.assertEqual(coach.repeated_deviations(segs), [])

    def test_prompt_carries_evidence_closure_and_versions(self):
        ev = _evaluation()
        ev["segmentation_revision"] = "segrev1"
        ev["evaluation_revision"] = "evalrev1"
        for r in ev["results"]:
            r["cycle_status"] = "supported"
        user = coach.build_messages(ev)[1]["content"]
        self.assertIn("证据帧 11", user)
        self.assertIn("已确认完整圈", user)
        self.assertIn("segrev1", user)
        self.assertIn("evalrev1", user)

    def test_stale_evaluation_blocks_advice(self):
        ev = _evaluation()
        ev["_stale"] = True
        with self.assertRaises(coach.CoachError):
            coach.build_messages(ev)


class CredentialIsolationTests(unittest.TestCase):
    def test_origin_change_does_not_reuse_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            coach.save_config(runtime, {
                "provider": "deepseek",
                "baseUrl": "https://api.deepseek.com/v1",
                "model": "deepseek-chat", "apiKey": "sk-old-key"})
            out = coach.save_config(runtime, {
                "provider": "openai", "baseUrl": "https://api.openai.com/v1",
                "model": "gpt-4o-mini", "apiKey": ""})
            self.assertFalse(out["configured"])
            self.assertIsNone(out["keyMasked"])

    def test_error_detail_never_echoes_key(self):
        cfg = {"apiKey": "sk-secret-123", "baseUrl": "https://x.example/v1",
               "model": "m"}

        def opener(req):
            raise error.HTTPError(
                req.full_url, 401, "Unauthorized", {},
                io.BytesIO(json.dumps({"error": {
                    "message": "bad key sk-secret-123"}}).encode()))
        with self.assertRaises(coach.CoachError) as ctx:
            coach.generate(cfg, [{"role": "user", "content": "x"}], opener)
        self.assertNotIn("sk-secret-123", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
