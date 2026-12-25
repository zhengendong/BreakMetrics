"""Synthetic frames only; no videos, private coordinates or scoring."""
import copy
import json
import unittest
from research.auto_phase import v021_closure as baseline
from research.auto_phase.adapter_v021 import PARAM
from research.auto_phase.v03_evidence_ablation import compare_paired_evidence


class EvidenceAblationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(PARAM.read_text())
        points = [None] * 33
        for idx, y in [(11, 40), (12, 40), (23, 60), (24, 60),
                       (15, 61), (16, 61), (27, 60), (28, 60)]:
            points[idx] = [.3 if idx % 2 else .7, y / 100, 1.]
        self.data = dict(width=100, height=100,
                         frames=[[i * 3000, copy.deepcopy(points)] for i in range(30)])
        self.path = dict(segments=[(0, "E_BACK"), (6, "E_LEFT"),
                                   (12, "P_FRONT"), (18, "P_RIGHT"), (24, "P_BACK")])

    def test_missing_ankle_never_upgrades_low_front_to_supported_in_ablation(self):
        for missing, expected in [([], "uncertain"), ([28], "supported"), ([27, 28], "uncertain")]:
            with self.subTest(missing=missing):
                data = copy.deepcopy(self.data)
                for _, points in data["frames"][12:18]:
                    for idx in missing:
                        points[idx] = None
                result = baseline.close_cycles(data, self.path, self.cfg)
                frozen = copy.deepcopy(result)
                rows = compare_paired_evidence(data, self.path, self.cfg, result)
                self.assertEqual(result, frozen)
                self.assertEqual(rows[0]["baseline"], expected)
                self.assertEqual(rows[0]["experimental"], "uncertain")
                if missing == [28]:
                    self.assertEqual(rows[0]["general_front_observations"], 6)
                    self.assertEqual(rows[0]["paired_front_observations"], 0)

    def test_observable_supported_cycle_preserved(self):
        data = copy.deepcopy(self.data)
        for _, points in data["frames"][12:18]:
            for idx in (27, 28):
                points[idx][1] = .4
        row = compare_paired_evidence(data, self.path, self.cfg)[0]
        self.assertEqual(row["baseline"], "supported")
        self.assertEqual(row["experimental"], "supported")
        self.assertEqual(row["paired_front_observations"], 6)
