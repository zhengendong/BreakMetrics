"""Experimental closure-evidence ablation, NOT the default inference engine.

Hold the v0.2.1 phase path and all adaptive-duration decisions fixed.
For a baseline supported cycle, abstain if the two-ankle proxy and hip
proxy have no jointly observable front-phase sample. The baseline closure
result is not mutated. This is a diagnostic comparison, not a replacement
for the full closure decoder or a quality score.
"""
import numpy as np
from . import v021_closure as baseline


def compare_paired_evidence(data, path, cfg, result=None):
    if result is None:
        result = baseline.close_cycles(data, path, cfg)
    visible, ankle, hip = baseline.pose_evidence(data, cfg["visibility"])
    spans = list(path["segments"]) + [(len(data["frames"]), "END")]
    rows = []
    for cycle in result["cycles"]:
        front = [(int(a), int(b)) for (a, phase), (b, _) in zip(spans, spans[1:])
                 if phase == "P_FRONT" and cycle["start_frame"] <= a < cycle["closure_frame"]]
        count = 0
        if len(front) == 1:
            lo, hi = front[0]
            count = int((visible[lo:hi] & np.isfinite(ankle[lo:hi]) &
                         np.isfinite(hip[lo:hi])).sum())
        before = cycle["status"]
        after = before
        reasons = list(cycle["reasons"])
        if before == "supported" and count < cfg["minimum_phase_observations"]:
            after = "uncertain"
            reasons.append("front_paired_proxy_unobservable")
        rows.append(dict(closure=cycle["closure_frame"], baseline=before,
                         experimental=after, paired_front_observations=count,
                         general_front_observations=cycle["front_observations"],
                         reasons=reasons))
    return rows
