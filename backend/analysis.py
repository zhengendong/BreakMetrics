"""Stable report contract plus descriptive evaluation payload.

The evaluation payload is the offline engine output
(research.evaluate_keyframe) reshaped for display: per phase segment,
per metric measured value vs the descriptive P10-P90 reference band.
It never carries a score; unavailable stays unavailable. The backend is
the only computation source: the frontend never counts cycles or judges.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "standards" / "flare" / "action-profile.json"

PHASE_LABELS = {
    "IDLE": "未判定·静止/准备",
    "UNKNOWN": "未判定·证据不足",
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


def segment_id_of(result: dict, occurrence: int = 1) -> str:
    """Deterministic stable id for legacy results without segment_id.

    Corrections are stored against this id (plus phase/cycle checks), so
    a different algorithm version cannot silently shift a correction
    onto another segment the way an array index would.
    """
    return (f"a{result.get('attempt') or 1}-c{result.get('cycle') or 0}-"
            f"{result.get('phase')}-{occurrence}")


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
        "score": None,
        "stages": {
            phase: {"status": "unconfigured", "score": None, "suggestions": []}
            for phase in ("entry", "connection")
        },
        "pipeline": None,
        "segmentation": None,
        "cycles": {"candidateCycles": 0, "confirmedCycles": 0, "items": []},
        "corrections": {"revision": 0, "status": "none", "history": []},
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
        # plottable value is the wrapped offset relative to the median,
        # not the raw angle. The UI labels it as an offset.
        "displayValue": (None if obs.get("crosschecked_video_value") is None or not ref
                         else ((obs["crosschecked_video_value"] - ref["target"] + 180) % 360 - 180)
                         if ref.get("circular_offsets") else obs["crosschecked_video_value"]),
        "circular": bool(ref.get("circular_offsets")),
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
    catalog = evaluation.get("metric_catalog") or _catalog()
    segments = []
    occurrences = {}
    for seg in evaluation.get("results", []):
        key = (seg.get("attempt"), seg.get("cycle"), seg.get("phase"))
        occurrences[key] = occurrences.get(key, 0) + 1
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
            "segmentId": seg.get("segment_id") or segment_id_of(seg, occurrences[key]),
            "attempt": seg.get("attempt"), "cycle": seg.get("cycle"),
            "phase": seg["phase"],
            "phaseLabel": PHASE_LABELS.get(seg["phase"], seg["phase"]),
            "stage": "entry" if seg["phase"].startswith("E_") or seg.get("cycle") == 1
                     else "connection",
            "startFrame": seg.get("segment_start_frame", seg["anchor_frame"]),
            "anchorFrame": seg["anchor_frame"], "endFrame": seg["end_frame"],
            "endFrameExclusive": seg["end_frame"],
            "originalAnchorFrame": seg.get("original_anchor_frame"),
            # Anchor provenance: automatic segmentation is the target path
            # (experimental until validated); manual_reviewed is the
            # transition, manual_corrected a user override that triggered
            # a recompute. Confidence is null until calibrated.
            "anchorSource": seg.get("anchor_source") or evaluation.get("anchor_source"),
            "anchorConfidence": seg.get("anchor_confidence"),
            "anchorCorrected": bool(seg.get("anchor_corrected")),
            "anchorSeconds": seg.get("anchor_s"),
            "windowFrames": seg.get("window_frames") or [],
            "cycleStatus": seg.get("cycle_status"),
            "evidenceStatus": seg.get("phase_status"),
            "counts": counts, "metrics": metrics,
        })
    return {
        "status": evaluation.get("status"),
        "referenceVersion": evaluation.get("reference_version"),
        "engineVersion": (evaluation.get("dependencies") or {}).get("engineVersion"),
        "profileVersion": (evaluation.get("dependencies") or {}).get("profileVersion"),
        "windowVersion": (evaluation.get("dependencies") or {}).get("windowVersion"),
        "anchorSource": evaluation.get("anchor_source"),
        "mirror": evaluation.get("mirror"),
        "limitations": evaluation.get("limitations", []),
        "segmentationRevision": evaluation.get("segmentation_revision"),
        "evaluationRevision": evaluation.get("evaluation_revision"),
        "score": None,
        "stale": False,
        "staleReason": None,
        "segments": segments,
    }


def segmentation_view(segmentation) -> dict | None:
    if not segmentation:
        return None
    return {
        "schemaVersion": segmentation.get("schemaVersion"),
        "segmentationVersion": segmentation.get("segmentationVersion"),
        "templateVersion": segmentation.get("templateVersion"),
        "parameterVersion": segmentation.get("parameterVersion"),
        "revision": segmentation.get("revision"),
        "validated": segmentation.get("validated") is True,
        "mirror": segmentation.get("mirror"),
        "segments": [{
            "segmentId": s.get("segmentId"),
            "attempt": s.get("attemptId"), "cycle": s.get("cycleId"),
            "phase": s.get("phase"),
            "phaseLabel": PHASE_LABELS.get(s.get("phase"), s.get("phase")),
            "startFrame": s.get("startFrame"),
            "endFrameExclusive": s.get("endFrameExclusive"),
            "anchorFrame": s.get("anchorFrame"),
            "startTick": s.get("startTick"), "endTick": s.get("endTick"),
            "anchorSource": s.get("anchorSource"),
            "anchorConfidence": s.get("anchorConfidence"),
            "evidenceStatus": s.get("evidenceStatus"),
            "cycleStatus": s.get("cycleStatus"),
        } for s in segmentation.get("segments", [])],
        "cycles": segmentation.get("cycles", []),
        "episodes": segmentation.get("episodes", []),
    }


def cycles_summary(segmentation, evaluation) -> dict:
    """Candidate vs confirmed-complete cycles; never conflated."""
    if segmentation and segmentation.get("cycles"):
        items = [{
            "attempt": c.get("attemptId"), "cycle": c.get("cycleId"),
            "startFrame": c.get("startFrame"),
            "closureFrame": c.get("closureFrame"),
            "status": c.get("status"), "reasons": c.get("reasons") or [],
        } for c in segmentation["cycles"]]
    elif evaluation:
        grouped = {}
        for r in evaluation.get("results", []):
            key = (r.get("attempt"), r.get("cycle"))
            item = grouped.setdefault(key, {
                "attempt": r.get("attempt"), "cycle": r.get("cycle"),
                "startFrame": r.get("anchor_frame"), "closureFrame": None,
                # Legacy manual_reviewed segments carry no cycle status;
                # a human reviewed them, so they are not candidates.
                "status": r.get("cycle_status") or "supported",
                "reasons": [] if r.get("cycle_status") else ["人工辅助标注"],
            })
            item["startFrame"] = min(item["startFrame"], r.get("anchor_frame"))
        items = [grouped[k] for k in sorted(grouped, key=lambda k: (k[0] or 0, k[1] or 0))]
    else:
        items = []
    return {
        "candidateCycles": len(items),
        "confirmedCycles": sum(1 for c in items if c["status"] == "supported"),
        "items": items,
    }


def report(clip_id: str, evaluation, corrections=None, pipeline=None,
           segmentation=None, correction_meta=None, stale_reason=None) -> dict:
    """Assemble the analysis report.

    ``corrections`` maps stable segment_id -> corrected anchor frame for
    corrections that could not be recomputed yet; those segments show
    the corrected anchor but the whole evaluation is flagged stale
    （待重新分析） so old metric values are never passed off as current.
    Recomputed corrections arrive inside ``evaluation`` itself.
    """
    out = empty_report(clip_id)
    out["pipeline"] = pipeline
    out["segmentation"] = segmentation_view(segmentation)
    out["cycles"] = cycles_summary(segmentation, evaluation)
    if correction_meta:
        out["corrections"] = correction_meta
    if not evaluation:
        return out
    view = evaluation_view(evaluation)
    by_id = {s["segmentId"]: s for s in view["segments"]}
    pending = {}
    for key, frame in (corrections or {}).items():
        if isinstance(key, int):  # legacy index form
            if 0 <= key < len(view["segments"]):
                pending[view["segments"][key]["segmentId"]] = frame
        elif key in by_id:
            pending[key] = frame
    for seg_id, frame in pending.items():
        seg = by_id[seg_id]
        seg["originalAnchorFrame"] = seg["anchorFrame"]
        seg["anchorFrame"] = frame
        seg["anchorSource"] = "manual_corrected"
        seg["anchorCorrected"] = True
    if pending:
        view["stale"] = True
        view["staleReason"] = ("锚点已修正但指标尚未重算（待重新分析），"
                               "下方数值为修正前结果，不可用于生成建议。")
    elif stale_reason:
        view["stale"] = True
        view["staleReason"] = stale_reason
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


def frame_metrics(pose: dict, evaluation: dict | None = None) -> dict:
    """Per-frame core metrics for the 当前帧参数 layer.

    Works with or without a stage evaluation: a freshly imported clip
    still gets per-frame measurements (no reference band until an
    evaluation exists). Same metric definitions as the stage layer:
    research.keyframe_window.raw_features, visibility >= 0.5 gating.
    A frame with no skeleton or low-confidence points yields None per
    metric -- never interpolated, never borrowed from neighbours.
    Single-frame values are reference only; the stage-window median
    remains the primary reading, and a single frame outside the band
    is not by itself a form error.
    """
    from research.keyframe_window import raw_features
    from research.phase_dtw import CORE

    catalog = (evaluation or {}).get("metric_catalog") or _catalog()
    if evaluation:
        keys = []
        for seg in evaluation.get("results", []):
            for k in seg.get("metrics", {}):
                if not k.startswith("landmark.") and k not in keys:
                    keys.append(k)
        scale = evaluation.get("scale_px")
        mirror = bool(evaluation.get("mirror"))
        mirror_known = True
        status = "ready"
    else:
        keys = list(CORE_METRICS)
        # Robust torso scale for display metrics only: median shoulder-hip
        # length over detected frames, outliers beyond +-25% dropped.
        # (estimate_scale's strict stability gate is for evaluation.)
        from research.phase_dtw import mid
        from research.pose_audit import point
        from statistics import median as _median
        import math as _math
        lengths = []
        for _, pts in pose["frames"]:
            if not pts:
                continue
            s = mid(point(pts, 11, pose["width"], pose["height"], .5),
                    point(pts, 12, pose["width"], pose["height"], .5))
            q = mid(point(pts, 23, pose["width"], pose["height"], .5),
                    point(pts, 24, pose["width"], pose["height"], .5))
            if s and q:
                lengths.append(_math.dist(s, q))
        scale = None
        if len(lengths) >= 3:
            med = _median(lengths)
            kept = [x for x in lengths if abs(x - med) <= .25 * med]
            if len(kept) >= 3 and med > 5:
                scale = _median(kept)
        mirror = False
        mirror_known = False
        status = "no_evaluation"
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
        "status": status,
        "scalePx": scale,
        "mirror": mirror,
        "mirrorKnown": mirror_known,
        "visibilityGate": 0.5,
        "metricMeta": [{"key": k,
                        "label": catalog.get(k, {}).get("label", k),
                        "unit": catalog.get(k, {}).get("unit", ""),
                        "core": k in CORE_METRICS} for k in keys],
        "note": ("单帧实测，仅供参考，以阶段汇总为准；单帧偏出参考分布"
                 "不等同动作错误。无骨骼/低置信帧不插值。"),
        "frames": frames,
    }
