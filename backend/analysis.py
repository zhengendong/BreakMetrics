"""Stable report contract plus descriptive evaluation payload.

The evaluation payload is the offline engine output
(research.evaluate_keyframe) reshaped for display: per phase segment,
per metric measured value vs the descriptive P10-P90 reference band.
It never carries a score; unavailable stays unavailable.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "standards" / "flare" / "action-profile.json"

PHASE_LABELS = {
    "E_BACK": "起步·后侧准备",
    "E_LEFT": "起步·左侧扫腿提腿",
    "P_FRONT": "前侧·送腰展腿",
    "P_RIGHT": "右侧·提腿扫腿转胯",
    "P_BACK": "后侧·提胯",
    "P_LEFT": "左侧·扫腿提腿",
}
# Core joint/metric set shown in both panel layers （阶段参数 / 当前帧参数）;
# the rest stay available under 全部指标 in the stage layer.
CORE_METRICS = [
    "left_knee_angle", "right_knee_angle",
    "left_hip_angle", "right_hip_angle",
    "left_elbow_angle", "right_elbow_angle",
    "leg_open_angle", "hip_height_shoulder",
    "ankle_height_difference", "left_ankle_height", "right_ankle_height",
    "trunk_tilt", "shoulder_hip_angle",
]


def _catalog():
    try:
        return json.loads(PROFILE.read_text(encoding="utf-8"))["metric_catalog"]
    except (OSError, ValueError, KeyError):
        return {}


def empty_report(clip_id: str) -> dict:
    return {
        "schemaVersion": 1,
        "clipId": clip_id,
        "action": "flare",
        "rubricVersion": None,
        "stages": {
            phase: {"status": "unconfigured", "score": None, "suggestions": []}
            for phase in ("entry", "connection")
        },
        "evaluation": None,
    }


def _metric_view(key, obs, catalog):
    ref = obs.get("reference") or {}
    return {
        "key": key,
        "label": catalog.get(key, {}).get("label", key),
        "unit": catalog.get(key, {}).get("unit", ""),
        "core": key in CORE_METRICS,
        "value": obs.get("crosschecked_video_value"),
        # Circular metrics: band is stored as offset from target, so the
        # plottable value is the wrapped offset, not the raw angle.
        "displayValue": (None if obs.get("crosschecked_video_value") is None or not ref
                         else ((obs["crosschecked_video_value"] - ref["target"] + 180) % 360 - 180)
                         if ref.get("circular_offsets") else obs["crosschecked_video_value"]),
        "deviation": obs.get("deviation", "unavailable"),
        "outsideDistance": obs.get("outside_distance"),
        "evidenceStatus": obs.get("evidence_status"),
        "evidenceFrames": obs.get("crosschecked_frames") or [],
        "reference": None if not ref else {
            "target": ref["target"], "lower": ref["lower"], "upper": ref["upper"],
            "circularOffsets": ref.get("circular_offsets", False),
            "dancers": ref.get("dancers"), "windows": ref.get("windows"),
        },
    }


def evaluation_view(evaluation: dict) -> dict:
    catalog = _catalog()
    segments = []
    for seg in evaluation.get("results", []):
        metrics = [
            _metric_view(k, v, catalog)
            for k, v in seg.get("metrics", {}).items()
            if not k.startswith("landmark.")
        ]
        metrics.sort(key=lambda m: (not m["core"],
                                    CORE_METRICS.index(m["key"]) if m["core"] else 0,
                                    m["label"]))
        counts = {d: sum(1 for m in metrics if m["deviation"] == d)
                  for d in ("inside", "below", "above", "unavailable")}
        segments.append({
            "attempt": seg.get("attempt"), "cycle": seg.get("cycle"),
            "phase": seg["phase"],
            "phaseLabel": PHASE_LABELS.get(seg["phase"], seg["phase"]),
            "stage": "entry" if seg["phase"].startswith("E_") or seg.get("cycle") == 1
                     else "connection",
            "anchorFrame": seg["anchor_frame"], "endFrame": seg["end_frame"],
            # Anchor provenance: automatic segmentation is the target path;
            # manual_reviewed is the current transition, manual_corrected a
            # user override. Confidence is null until the algorithm emits it.
            "anchorSource": seg.get("anchor_source") or evaluation.get("anchor_source"),
            "anchorConfidence": seg.get("anchor_confidence"),
            "anchorCorrected": False,
            "anchorSeconds": seg.get("anchor_s"),
            "windowFrames": seg.get("window_frames") or [],
            "counts": counts, "metrics": metrics,
        })
    return {
        "status": evaluation.get("status"),
        "referenceVersion": evaluation.get("reference_version"),
        "anchorSource": evaluation.get("anchor_source"),
        "mirror": evaluation.get("mirror"),
        "limitations": evaluation.get("limitations", []),
        "segments": segments,
    }


def report(clip_id: str, evaluation, corrections=None) -> dict:
    out = empty_report(clip_id)
    if not evaluation:
        return out
    view = evaluation_view(evaluation)
    for idx, frame in (corrections or {}).items():
        if 0 <= idx < len(view["segments"]):
            seg = view["segments"][idx]
            seg["anchorFrame"] = frame
            seg["anchorSource"] = "manual_corrected"
            seg["anchorCorrected"] = True
    out["evaluation"] = view
    out["rubricVersion"] = view["referenceVersion"]
    for stage in ("entry", "connection"):
        segs = [s for s in view["segments"] if s["stage"] == stage]
        judged = sum(s["counts"]["inside"] + s["counts"]["below"] + s["counts"]["above"]
                     for s in segs)
        out["stages"][stage] = {
            "status": "ready" if judged else "insufficient_data",
            "score": None,
            "suggestions": [],
        }
    return out


def frame_metrics(pose: dict, evaluation: dict) -> dict:
    """Per-frame core metrics for the 当前帧参数 layer.

    Same metric definitions as the stage layer: research.keyframe_window
    .raw_features with the evaluation's fixed scale and mirror mapping,
    visibility >= 0.5 gating. A frame with no skeleton or low-confidence
    points yields None per metric -- never interpolated, never borrowed
    from neighbouring frames. Single-frame values are reference only;
    the stage-window median remains the primary reading.
    """
    from research.keyframe_window import raw_features
    from research.phase_dtw import CORE

    keys = []
    for seg in evaluation.get("results", []):
        for k in seg.get("metrics", {}):
            if not k.startswith("landmark.") and k not in keys:
                keys.append(k)
    scale = evaluation.get("scale_px")
    mirror = bool(evaluation.get("mirror"))
    frames = []
    for i, (tick, pts) in enumerate(pose["frames"]):
        visible = 0
        if pts:
            visible = sum(1 for k in CORE
                          if pts[k] and pts[k][2] >= 0.5)
        feats = raw_features(pose, i, mirror, scale) if pts else {}
        frames.append({
            "frame": i,
            "hasPose": bool(pts),
            "coreVisible": visible,
            "coreTotal": len(CORE),
            "metrics": {k: feats.get(k) for k in keys},
        })
    return {
        "scalePx": scale,
        "mirror": mirror,
        "visibilityGate": 0.5,
        "note": "单帧实测，仅供参考，以阶段汇总为准；无骨骼/低置信帧不插值。",
        "frames": frames,
    }
