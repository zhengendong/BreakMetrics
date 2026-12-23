import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "standards" / "flare" / "action-profile.json"

class TestFlareDraftProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(PROFILE.read_text(encoding="utf-8"))

    def test_landmarks_and_mask(self):
        self.assertEqual([p["id"] for p in self.d["landmarks"]], list(range(33)))
        self.assertEqual({p["id"] for p in self.d["landmarks"] if not p["masked"]},
                         set(range(11,17)) | set(range(23,33)))

    def test_heavy_model_contract(self):
        from backend.pose import MODEL_WEIGHTS
        m = self.d["pose_model"]
        self.assertEqual(m["name"], "MediaPipe Pose Landmarker Heavy")
        self.assertEqual(MODEL_WEIGHTS[m["weights_sha256"]], m["name"])
        self.assertEqual(set(m["core_landmark_ids"]), set(range(11,17)) | set(range(23,29)))
        self.assertEqual(set(m["supplemental_landmark_ids"]), {29,30,31,32})
        for phase in self.d["phases"].values():
            for k in phase["trajectory_template"]["feature_ids"]:
                if k.startswith("landmark."):
                    self.assertIn(int(k.split(".")[1]), m["core_landmark_ids"])

    def test_cycles_share_front_and_right(self):
        c = self.d["cycle"]
        self.assertEqual(c["entry"]["sequence"], ["E_BACK","E_LEFT","P_FRONT","P_RIGHT"])
        self.assertEqual(c["continuous"]["sequence"], ["P_BACK","P_LEFT","P_FRONT","P_RIGHT"])
        self.assertEqual(set(c["entry"]["sequence"]) & set(c["continuous"]["sequence"]), {"P_FRONT","P_RIGHT"})
        self.assertEqual(c["entry"]["completion_next_anchor"], "P_BACK")
        self.assertEqual(c["continuous"]["completion_next_anchor"], "P_BACK")
        self.assertEqual(set(self.d["phases"]), set(c["entry"]["sequence"]+c["continuous"]["sequence"]))

    def test_parameters_unset(self):
        def check(ref):
            self.assertEqual(ref["status"], "uncalibrated")
            for k in ["target","lower","upper","calibration_id"]:
                self.assertIsNone(ref[k])
            self.assertEqual(ref["sample_count"], 0)
            self.assertEqual(ref["dancer_count"], 0)
        for phase in self.d["phases"].values():
            self.assertEqual([p["id"] for p in phase["landmark_reference"]], list(range(33)))
            for p, source in zip(phase["landmark_reference"],self.d["landmarks"]):
                self.assertEqual(p["masked"],source["masked"])
                if p["masked"]:
                    self.assertIsNone(p["anchor_xy"])
                else:
                    for axis in ("x","y"):
                        check(p["anchor_xy"][axis])
            for metric_id, ref in phase["metric_reference"].items():
                self.assertIn(metric_id,self.d["metric_catalog"])
                check(ref)
            for event in phase["event_reference"]["events"].values():
                check(event["time_fraction"])
                check(event["time_s_from_anchor"])
            for k in ("reference_matrix","lower_matrix","upper_matrix","phase_grid"):
                self.assertIsNone(phase["trajectory_template"][k])
            check(phase["trajectory_template"]["distance_reference"])
            self.assertIsNone(phase["anchor_detector"]["algorithm"])
        for ref in self.d["cycle"]["cycle_duration_reference"].values():
            check(ref)

    def test_metric_dependencies_active_and_defined(self):
        enabled = {p["id"] for p in self.d["landmarks"] if not p["masked"]}
        used = set()
        for phase in self.d["phases"].values():
            used.update(phase["metric_reference"])
            for k in phase["trajectory_template"]["feature_ids"]:
                if k.startswith("landmark."):
                    self.assertIn(int(k.split(".")[1]),enabled)
                else:
                    self.assertIn(k,phase["metric_reference"])
                    self.assertEqual(self.d["metric_catalog"][k]["statistic"],"anchor")
        self.assertEqual(used,set(self.d["metric_catalog"]))
        for metric in self.d["metric_catalog"].values():
            self.assertLessEqual(set(metric["landmarks"]),enabled)
            for k in ("unit","formula","statistic","coordinate_space"):
                self.assertTrue(metric[k])

    def test_no_scoring_enabled(self):
        self.assertEqual(self.d["status"],"uncalibrated")
        for layer in ("rule","template_matching","aggregate","llm"):
            self.assertFalse(self.d["evaluation"][layer]["enabled"])
        self.assertIsNone(self.d["evaluation"]["aggregate"]["score"])
        self.assertEqual(self.d["calibration"]["sample_manifest"],[])
        self.assertTrue(all(v is None for k,v in self.d["evaluation"]["rule"].items() if k not in ("enabled","comparison_modes_supported")))
        for phase in self.d["phases"].values():
            policies = phase["rule_configuration"]["metric_policies"]
            self.assertEqual(set(policies),set(phase["metric_reference"]))
            self.assertTrue(all(v is None for p in policies.values() for v in p.values()))

if __name__ == "__main__":
    unittest.main()
