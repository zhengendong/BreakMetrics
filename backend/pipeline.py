"""Automatic pipeline: pose -> segmentation -> evaluation (pluggable).

The bundled v0.2.1 inference model is the default. The segmenter remains
an explicit plug-in point, never faked:

- ``BREAKMETRICS_SEGMENTER=module:function`` -- callable
  ``segment(pose: dict, template_path: Path | None) -> dict`` returning a
  segmentation.json document (contract below).
- ``BREAKMETRICS_SEGMENTATION_TEMPLATE=/path/to/template`` -- optional
  versioned KNN template/statistics file handed to the segmenter.

Without a configured segmenter the pipeline stops after pose extraction
with status ``not_configured`` ("自动切分模型未安装/未配置"); the skeleton
stays previewable and frame metrics stay available. A later-stage failure
never deletes earlier artifacts.

segmentation.json contract (confirmed with Dot, 2026-12-24):
  schemaVersion, segmentationVersion, sourceSha256, modelSha256,
  templateVersion, parameterVersion, timebase, mirror, frameCount,
  segments[{attemptId, cycleId, segmentId, phase, startFrame,
    endFrameExclusive, anchorFrame, startTick, endTick, anchorSource,
    anchorConfidence, evidenceStatus, cycleStatus}],
  cycles[{attemptId, cycleId, startFrame, closureFrame, status, reasons}],
  episodes[{attemptId, startFrame, endFrameExclusive, terminalState}]
phase: IDLE/E_BACK/E_LEFT/P_FRONT/P_RIGHT/P_BACK/P_LEFT/UNKNOWN
cycleStatus: supported/uncertain/rejected/incomplete/not_applicable
Confidence is evidence strength, never a dancer score; P10-P90 stays
descriptive and the total score stays null.
"""
from __future__ import annotations

import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
from uuid import uuid4

from .analysis import segment_id_of

SCHEMA_VERSION = 1
PHASES = ("IDLE", "E_BACK", "E_LEFT", "P_FRONT", "P_RIGHT", "P_BACK",
          "P_LEFT", "UNKNOWN")
EVAL_PHASES = ("E_BACK", "E_LEFT", "P_FRONT", "P_RIGHT", "P_BACK", "P_LEFT")
CYCLE_STATUSES = ("supported", "uncertain", "rejected", "incomplete",
                  "not_applicable")
# Segments whose phase evidence may be described by the evaluation engine.
# rejected/incomplete cycles are shown in the UI with reasons but never
# evaluated as if they were complete cycles.
CREDIBLE_CYCLE_STATUSES = ("supported", "uncertain")
ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = ROOT / "standards" / "flare" / "action-profile.json"
REFERENCE_PATH = ROOT / "standards" / "flare" / "reference" / "v0.1.0-pilot.json"
NOT_CONFIGURED_MESSAGE = "自动切分模型未安装/未配置"


class NotConfigured(Exception):
    """No segmenter/template installed; explicit state, not a failure."""


class PendingReanalysis(Exception):
    """Correction stored but metrics cannot be recomputed right now."""


def _save(path: Path, data) -> None:
    tmp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False,
                              separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def archive_existing(clip_dir: Path, name: str, revision_key: str) -> None:
    """Keep the previous revision on disk before replacing an artifact."""
    path = clip_dir / name
    if not path.is_file():
        return
    try:
        old = _load(path)
        revision = old.get(revision_key) or _revision(old)
    except (OSError, ValueError):
        return
    history = clip_dir / "history"
    history.mkdir(exist_ok=True)
    target = history / f"{path.stem}-{revision}.json"
    if not target.exists():
        target.write_bytes(path.read_bytes())


def _revision(payload) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def segmentation_revision(seg: dict) -> str:
    return _revision({k: v for k, v in seg.items() if k != "revision"})


def evaluation_revision(evaluation: dict) -> str:
    # Include the actual measurements and dependency provenance, not only anchors.
    return _revision({k: v for k, v in evaluation.items()
                      if k != "evaluation_revision"})


# ---------------------------------------------------------------- segmenter

def load_segmenter(env=None):
    """Resolve the configured segmenter or raise NotConfigured."""
    use_default = env is None
    env = os.environ if env is None else env
    spec = (env.get("BREAKMETRICS_SEGMENTER") or "").strip()
    template = (env.get("BREAKMETRICS_SEGMENTATION_TEMPLATE") or "").strip()
    # An explicit template takes precedence. A custom segmenter may not need
    # the built-in model. A legacy local manifest remains a fallback.
    bundled = ROOT / "models" / "segmentation" / "v0.2.1.npz"
    legacy = ROOT / "runtime" / "templates" / "v0.2.1" / "manifest.json"
    template_path = Path(template) if template else None
    if template_path is None and use_default and not spec:
        template_path = bundled if bundled.is_file() else (legacy if legacy.is_file() else None)
    if not spec and template_path is not None:
        spec = "research.auto_phase.adapter_v021:segment"
    if not spec:
        raise NotConfigured(NOT_CONFIGURED_MESSAGE)
    if template_path is not None and not template_path.is_file():
        raise NotConfigured(NOT_CONFIGURED_MESSAGE + "（模板文件不存在）")
    module_name, _, func_name = spec.partition(":")
    if not module_name or not func_name:
        raise ValueError("BREAKMETRICS_SEGMENTER 须为 module:function 形式")
    module = importlib.import_module(module_name)
    func = getattr(module, func_name, None)
    if not callable(func):
        raise ValueError(f"切分入口 {spec} 不可调用")
    return func, template_path


def segmenter_runtime(env=None) -> dict:
    """Whether segmentation can run *now*, independent of any job state.

    A job recorded ``not_configured`` before a model was installed keeps
    that historical stage; this is the current-runtime counterpart the
    workbench needs to tell the two apart.
    """
    try:
        load_segmenter(env)
    except NotConfigured as e:
        return {"available": False, "message": str(e)}
    except Exception as e:  # configured but broken: not available either
        return {"available": False,
                "message": f"自动切分模型不可用：{e}"[:300]}
    return {"available": True, "message": None}


# ---------------------------------------------------------------- contract

def validate_segmentation(seg, pose: dict) -> dict:
    """Validate a segmentation document against the pose timeline."""
    if not isinstance(seg, dict):
        raise ValueError("segmentation 必须是对象")
    if seg.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError(f"segmentation schemaVersion 须为 {SCHEMA_VERSION}")
    for field in ("segmentationVersion", "sourceSha256", "modelSha256",
                  "templateVersion", "parameterVersion", "timebase",
                  "mirror", "frameCount", "segments", "cycles", "episodes"):
        if field not in seg:
            raise ValueError(f"segmentation 缺少字段 {field}")
    if type(seg["mirror"]) is not bool:
        raise ValueError("segmentation.mirror 须为布尔值")
    frames = pose["frames"]
    if seg["frameCount"] != len(frames):
        raise ValueError("segmentation.frameCount 与骨架帧数不一致")
    if seg["modelSha256"] != pose.get("pose_model", {}).get("sha256"):
        raise ValueError("segmentation.modelSha256 与骨架模型不一致")
    if seg["timebase"] != pose["timebase"]:
        raise ValueError("segmentation.timebase 与骨架不一致")
    if pose.get("clip_sha256") and seg["sourceSha256"] != pose["clip_sha256"]:
        raise ValueError("segmentation.sourceSha256 与源视频不一致")
    ticks = [t for t, _ in frames]
    end_tick = pose.get("endTick", ticks[-1] if ticks else 0)
    if not isinstance(seg["segments"], list):
        raise ValueError("segmentation.segments 须为数组")
    seen_ids = set()
    prev_end = 0
    for s in seg["segments"]:
        if not isinstance(s, dict):
            raise ValueError("segment 必须是对象")
        for field in ("attemptId", "cycleId", "segmentId", "phase",
                      "startFrame", "endFrameExclusive", "anchorFrame",
                      "startTick", "endTick", "anchorSource",
                      "anchorConfidence", "evidenceStatus", "cycleStatus"):
            if field not in s:
                raise ValueError(f"segment 缺少字段 {field}")
        if s["phase"] not in PHASES:
            raise ValueError(f"segment.phase 不合法：{s['phase']}")
        if s["cycleStatus"] not in CYCLE_STATUSES:
            raise ValueError(f"segment.cycleStatus 不合法：{s['cycleStatus']}")
        if not isinstance(s["segmentId"], str) or not s["segmentId"]:
            raise ValueError("segment.segmentId 须为非空字符串")
        if s["segmentId"] in seen_ids:
            raise ValueError(f"segmentId 重复：{s['segmentId']}")
        seen_ids.add(s["segmentId"])
        start, end = s["startFrame"], s["endFrameExclusive"]
        if not (type(start) is int and type(end) is int
                and 0 <= start < end <= len(frames)):
            raise ValueError(f"segment {s['segmentId']} 帧范围不合法")
        if start < prev_end:
            raise ValueError("segments 须按帧序排列且不重叠")
        prev_end = end
        if s["startTick"] != ticks[start]:
            raise ValueError(f"segment {s['segmentId']} startTick 与 PTS 不一致")
        expected_end = ticks[end] if end < len(frames) else end_tick
        if s["endTick"] != expected_end:
            raise ValueError(f"segment {s['segmentId']} endTick 与 PTS 不一致")
        anchor = s["anchorFrame"]
        if s["phase"] in EVAL_PHASES:
            if type(anchor) is not int or not start <= anchor < end:
                raise ValueError(f"segment {s['segmentId']} anchorFrame 不在段内")
        elif anchor is not None and not (type(anchor) is int
                                         and start <= anchor < end):
            raise ValueError(f"segment {s['segmentId']} anchorFrame 不在段内")
        conf = s["anchorConfidence"]
        if conf is not None and not (isinstance(conf, (int, float))
                                     and 0 <= conf <= 1):
            raise ValueError("anchorConfidence 须为 null 或 0–1（未校准时 null）")
    for c in seg["cycles"]:
        for field in ("startFrame", "closureFrame", "status", "reasons"):
            if field not in c:
                raise ValueError(f"cycle 缺少字段 {field}")
        if c["status"] not in CYCLE_STATUSES:
            raise ValueError(f"cycle.status 不合法：{c['status']}")
        if c["closureFrame"] is not None and not (
                type(c["closureFrame"]) is int
                and 0 <= c["closureFrame"] <= len(frames)):
            raise ValueError("cycle.closureFrame 不合法")
    for e in seg["episodes"]:
        for field in ("startFrame", "endFrameExclusive", "terminalState"):
            if field not in e:
                raise ValueError(f"episode 缺少字段 {field}")
        if not (0 <= e["startFrame"] < e["endFrameExclusive"] <= len(frames)):
            raise ValueError("episode 帧范围不合法")
    return seg


def segmentation_to_manifest(seg: dict, pose: dict):
    """Convert credible phase evidence to an evaluate_keyframe manifest.

    Returns None when no segment has credible evidence; the caller then
    reports that honestly instead of fabricating an evaluation.
    """
    credible = [s for s in seg["segments"]
                if s["phase"] in EVAL_PHASES
                and s["cycleStatus"] in CREDIBLE_CYCLE_STATUSES
                and s["evidenceStatus"] not in ("unobservable", "not_applicable")
                and type(s["anchorFrame"]) is int
                and s["anchorFrame"] < s["endFrameExclusive"]]
    if not credible:
        return None
    # automatic_validated is only honoured when the segmenter document
    # itself declares validation; otherwise it stays experimental.
    validated = seg.get("validated") is True
    anchor_source = ("automatic_validated" if validated
                     else "automatic_experimental")
    scale_frames = seg.get("scaleFrames") or [s["anchorFrame"] for s in credible]
    if len(scale_frames) < 3:
        detected = [i for i, (_, pts) in enumerate(pose["frames"]) if pts]
        step = max(1, len(detected) // 12) if detected else 1
        scale_frames = sorted(set(scale_frames) | set(detected[::step][:12]))
    return {
        "anchor_source": anchor_source,
        "mirror": seg["mirror"],
        "scale_frames": scale_frames,
        "segmentation_revision": segmentation_revision(seg),
        "segments": [{
            "segment_id": s["segmentId"],
            "attempt": s["attemptId"], "cycle": s["cycleId"],
            "phase": s["phase"],
            "segment_start_frame": s["startFrame"],
            "start_frame": s["anchorFrame"],
            "end_frame": s["endFrameExclusive"],
            "phase_status": s["evidenceStatus"] or "observed_candidate",
            "cycle_status": s["cycleStatus"],
            "anchor_source": anchor_source,
            "anchor_confidence": s["anchorConfidence"],
        } for s in credible],
    }


# ---------------------------------------------------------------- evaluation

def _ensure_image_pose(clip_dir: Path, pose: dict, source: Path, model: Path):
    """Return the IMAGE comparison pose, extracting it if needed."""
    path = clip_dir / "image_pose.json"
    if path.is_file():
        image = _load(path)
        if (image.get("clip_sha256") == pose.get("clip_sha256")
                and image.get("pose_model", {}).get("sha256") == pose.get("pose_model", {}).get("sha256")
                and image.get("pose_model", {}).get("running_mode") == "IMAGE"
                and image.get("roi") == pose.get("roi")
                and (image["width"], image["height"], image["timebase"]) ==
                    (pose["width"], pose["height"], pose["timebase"])
                and [f[0] for f in image["frames"]] == [f[0] for f in pose["frames"]]
                and (os.environ.get("BREAKMETRICS_OFFLINE_POSE") != "required"
                     or image.get("network_isolation") == "linux-seccomp-deny-network-v1")):
            return image
    if not source.is_file():
        raise PendingReanalysis("缺少源视频，无法补跑 IMAGE 对照提取")
    if not model.is_file():
        raise PendingReanalysis("MediaPipe 模型文件未安装，无法补跑 IMAGE 对照提取")
    if os.environ.get("BREAKMETRICS_OFFLINE_POSE") == "required":
        from .offline_pose import extract_image_pose
    else:
        from .pose import extract_image_pose
    image = extract_image_pose(source, pose, model, pose.get("roi"))
    _save(path, image)
    return image


def _run_evaluate(pose: dict, image: dict, manifest: dict) -> dict:
    # Evaluation version is independent of segmentation version.
    spec = os.environ.get("BREAKMETRICS_EVALUATOR", "research.evaluate_keyframe:evaluate")
    module, sep, name = spec.partition(":")
    if not sep:
        raise ValueError("BREAKMETRICS_EVALUATOR 须为 module:function")
    engine_module = importlib.import_module(module)
    evaluate = getattr(engine_module, name)
    profile_path = Path(os.environ.get("BREAKMETRICS_PROFILE", str(PROFILE_PATH)))
    reference_path = Path(os.environ.get("BREAKMETRICS_REFERENCE", str(REFERENCE_PATH)))
    profile = _load(profile_path)
    reference = _load(reference_path)
    if reference.get("profile_version") and reference["profile_version"] != profile.get("profile_version", profile.get("version")):
        raise ValueError("动作档案和参考区间版本不一致")
    evaluation = evaluate(pose, image, manifest, profile, reference)
    # Window contract stays exactly the v0.1 pilot's forward window;
    # any change needs a new profile/reference calibration.
    evaluation["dependencies"] = {
        "engine": spec,
        "engineVersion": os.environ.get("BREAKMETRICS_EVALUATOR_VERSION", "keyframe-pilot-v0.1.0"),
        "engineSourceSha256": hashlib.sha256(Path(engine_module.__file__).read_bytes()).hexdigest(),
        "profileVersion": profile.get("profile_version"),
        "profileSha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "referenceSha256": hashlib.sha256(reference_path.read_bytes()).hexdigest(),
        "videoPoseRevision": _revision(pose),
        "imagePoseRevision": _revision(image),
        "windowVersion": "forward-pilot-v0.1",
    }
    evaluation["metric_catalog"] = profile["metric_catalog"]
    evaluation["evaluation_revision"] = evaluation_revision(evaluation)
    return evaluation


def run_pipeline(clip_dir: Path, pose: dict, source: Path, model: Path,
                 on_stage=None, segmenter=None, evaluation_only=False) -> dict:
    """Segmentation -> evaluation after pose extraction.

    Returns the pipeline status dict stored on the job. Existing
    segmentation/evaluation artifacts survive any later-stage failure.
    """
    notify = on_stage or (lambda stage, snapshot=None: None)
    runtime = ({"available": True, "message": None} if segmenter is not None
               else segmenter_runtime())
    status = {"stage": "evaluating" if evaluation_only else "segmenting",
              "modelAvailable": runtime["available"],
              "modelMessage": runtime["message"],
              "staleNotConfigured": False,
              "segmentation": {"status": "pending", "message": None},
              "evaluation": {"status": "pending", "message": None,
                             "revision": None, "referenceVersion": None}}
    # Full snapshot, never a bare stage: inheriting the previous job's
    # segmentation/evaluation dicts is how a rerun displayed the old
    # not_configured while already evaluating.
    notify(status["stage"], copy.deepcopy(status))
    try:
        if evaluation_only:
            if not (clip_dir / "segmentation.json").is_file():
                raise ValueError("尚无可复用的自动切分")
            seg = _load(clip_dir / "segmentation.json")
        elif segmenter is None:
            func, template_path = load_segmenter()
            seg = func(pose, template_path)
        else:
            seg = segmenter(pose, None)
    except NotConfigured as e:
        status["stage"] = "not_configured"
        status["modelAvailable"] = False
        status["modelMessage"] = str(e)
        status["segmentation"] = {"status": "not_configured",
                                  "message": str(e)}
        status["evaluation"] = {"status": "none",
                                "message": "无自动切分，未生成阶段评价",
                                "revision": None, "referenceVersion": None}
        return status
    except Exception as e:  # segmenter installed but broken: say so
        status["stage"] = "failed"
        status["segmentation"] = {"status": "failed",
                                  "message": f"自动切分失败：{e}"[:300]}
        status["evaluation"] = {"status": "none", "message": "切分失败，未生成评价",
                                "revision": None, "referenceVersion": None}
        return status
    try:
        seg = validate_segmentation(seg, pose)
    except ValueError as e:
        status["stage"] = "failed"
        status["segmentation"] = {"status": "failed",
                                  "message": f"切分结果不符合契约：{e}"[:300]}
        status["evaluation"] = {"status": "none", "message": "切分结果无效，未生成评价",
                                "revision": None, "referenceVersion": None}
        return status
    seg = {**seg, "revision": segmentation_revision(seg)}
    if not evaluation_only:
        archive_existing(clip_dir, "segmentation.json", "revision")
        _save(clip_dir / "segmentation.json", seg)
    status["segmentation"] = {
        "status": "ready", "message": None,
        "version": seg.get("segmentationVersion"),
        "templateVersion": seg.get("templateVersion"),
        "revision": seg["revision"],
        "validated": seg.get("validated") is True,
    }
    manifest = segmentation_to_manifest(seg, pose)
    if manifest is None:
        status["stage"] = "done"
        status["evaluation"] = {"status": "none",
                                "message": "切分完成，但无可信阶段证据，未生成评价",
                                "revision": None, "referenceVersion": None}
        return status
    if evaluation_only:
        previous = _load(clip_dir / "evaluation.json") if (clip_dir / "evaluation.json").is_file() else {}
        if previous.get("segmentation_revision") == seg["revision"]:
            corrected = {r.get("segment_id"): r for r in previous.get("results", [])
                         if r.get("anchor_corrected")}
            for item in manifest["segments"]:
                prior = corrected.get(item["segment_id"])
                if prior and item["segment_start_frame"] <= prior["anchor_frame"] < item["end_frame"]:
                    item.update(start_frame=prior["anchor_frame"],
                                anchor_source="manual_corrected",
                                anchor_corrected=True,
                                original_anchor_frame=prior.get("original_anchor_frame"))
    status["stage"] = "evaluating"
    status["evaluation"] = {"status": "pending",
                            "message": "阶段评价处理中",
                            "revision": None, "referenceVersion": None}
    notify("evaluating", copy.deepcopy(status))
    try:
        image = _ensure_image_pose(clip_dir, pose, source, model)
        evaluation = _run_evaluate(pose, image, manifest)
    except Exception as e:
        # Keep any previous evaluation.json untouched; it is now stale
        # relative to the new segmentation and analysis reports say so.
        status["stage"] = "failed"
        status["evaluation"] = {"status": "failed",
                                "message": f"阶段评价失败：{e}"[:300],
                                "revision": None, "referenceVersion": None}
        return status
    archive_existing(clip_dir, "evaluation.json", "evaluation_revision")
    _save(clip_dir / "evaluation.json", evaluation)
    status["stage"] = "done"
    status["evaluation"] = {"status": "ready", "message": None,
                            "revision": evaluation["evaluation_revision"],
                            "referenceVersion": evaluation.get("reference_version")}
    return status


def derive_pipeline(clip_dir: Path, stored=None, runtime=None) -> dict:
    """Pipeline status for display; synthesises one for legacy clips.

    The stored stage is the job's history; ``modelAvailable`` is the
    runtime now. A historical ``not_configured`` with a model since
    installed is ``staleNotConfigured`` -- an old job awaiting reanalysis,
    not a missing model -- and its message says so instead of repeating
    the original not-installed text.
    """
    has_seg = (clip_dir / "segmentation.json").is_file()
    has_eval = (clip_dir / "evaluation.json").is_file()
    if stored:
        status = copy.deepcopy(stored)
    else:
        status = {
            "stage": "done" if has_eval else "not_configured",
            "segmentation": {
                "status": "ready" if has_seg else "none",
                "message": None if has_seg else "无自动切分记录（历史片段）",
            },
            "evaluation": {
                "status": "ready" if has_eval else "none",
                "message": None if has_eval else "尚无阶段评价",
                "revision": None, "referenceVersion": None,
            },
        }
    runtime = runtime if runtime is not None else segmenter_runtime()
    status["modelAvailable"] = runtime["available"]
    status["modelMessage"] = runtime["message"]
    stale = status.get("stage") == "not_configured" and runtime["available"]
    status["staleNotConfigured"] = stale
    if stale:
        status.setdefault("segmentation", {})["message"] = (
            "旧任务状态未更新，模型已就绪，请重新分析" if has_seg
            else "旧任务尚未切分，模型已就绪，请重新分析")
    elif status.get("stage") == "evaluating" and has_seg:
        # This run's segmentation already landed; never inherit an old
        # not_configured into the evaluating display.
        seg = status.setdefault("segmentation", {})
        if seg.get("status") != "ready":
            seg.update(status="ready", message=None)
        evaluation = status.setdefault("evaluation", {})
        if evaluation.get("status") in (None, "none", "not_configured"):
            evaluation.update(status="pending", message="阶段评价处理中")
    return status


# ------------------------------------------------------- anchor correction

def effective_segments(evaluation: dict, corrections: dict) -> list:
    """Evaluation segments with stable ids and corrected anchors applied."""
    out = []
    occurrences = {}
    for r in evaluation.get("results", []):
        key = (r.get("attempt"), r.get("cycle"), r.get("phase"))
        occurrences[key] = occurrences.get(key, 0) + 1
        seg_id = r.get("segment_id") or segment_id_of(r, occurrences[key])
        corrected = corrections.get(seg_id)
        out.append({
            "segmentId": seg_id,
            "attempt": r.get("attempt"), "cycle": r.get("cycle"),
            "phase": r.get("phase"),
            "startFrame": r.get("segment_start_frame", r.get("anchor_frame")),
            "originalAnchorFrame": r.get("original_anchor_frame")
                                   or r.get("anchor_frame"),
            "anchorFrame": corrected if corrected is not None
                           else r.get("anchor_frame"),
            "endFrame": r.get("end_frame"),
            "corrected": corrected is not None,
            "cycleStatus": r.get("cycle_status"),
            "anchorConfidence": r.get("anchor_confidence"),
        })
    return out


def validate_correction(evaluation: dict, corrections: dict,
                        segment_id: str, frame, frame_count: int) -> None:
    """Order/boundary/neighbour validation for one anchor correction."""
    segs = effective_segments(evaluation, corrections)
    idx = next((i for i, s in enumerate(segs)
                if s["segmentId"] == segment_id), None)
    if idx is None:
        raise ValueError("找不到该阶段段（segment_id 不匹配，可能来自旧算法版本）")
    if type(frame) is not int or not 0 <= frame < frame_count:
        raise ValueError("锚点帧超出片段范围")
    seg = segs[idx]
    prev_anchor = segs[idx - 1]["anchorFrame"] if idx else -1
    next_anchor = (segs[idx + 1]["anchorFrame"] if idx + 1 < len(segs)
                   else frame_count)
    if frame <= prev_anchor:
        raise ValueError("锚点不能越过上一段锚点（顺序校验）")
    if frame >= next_anchor:
        raise ValueError("锚点不能越过下一段锚点（顺序校验）")
    if not seg["startFrame"] <= frame < seg["endFrame"]:
        raise ValueError("锚点必须位于本段范围内（不改变阶段边界）")


def recompute_with_corrections(clip_dir: Path, pose: dict, evaluation: dict,
                               corrections: dict, source: Path,
                               model: Path) -> dict:
    """Re-run window metrics with corrected anchors; keep originals.

    Raises PendingReanalysis when the IMAGE comparison pose cannot be
    obtained (no source video / no model): the caller then marks the
    evaluation 待重新分析 and blocks advice from the stale values.
    """
    segs = effective_segments(evaluation, corrections)
    if not segs:
        raise PendingReanalysis("尚无阶段评价，无法重算")
    manifest = {
        "anchor_source": evaluation.get("anchor_source")
                         if evaluation.get("anchor_source") in (
                             "manual_reviewed", "automatic_validated",
                             "automatic_experimental")
                         else "manual_reviewed",
        "mirror": bool(evaluation.get("mirror")),
        "scale_frames": [],
        "scale_px": evaluation.get("scale_px"),
        "segmentation_revision": evaluation.get("segmentation_revision"),
        "segments": [{
            "segment_id": s["segmentId"],
            "attempt": s["attempt"], "cycle": s["cycle"],
            "phase": s["phase"],
            "segment_start_frame": min(s["startFrame"], s["anchorFrame"]),
            "start_frame": s["anchorFrame"], "end_frame": s["endFrame"],
            "phase_status": "manual_corrected" if s["corrected"]
                            else "observed_candidate",
            "cycle_status": s["cycleStatus"],
            "anchor_confidence": s["anchorConfidence"],
            "anchor_source": "manual_corrected" if s["corrected"] else None,
            "anchor_corrected": s["corrected"],
            "original_anchor_frame": s["originalAnchorFrame"]
                                     if s["corrected"] else None,
        } for s in segs],
    }
    image = _ensure_image_pose(clip_dir, pose, source, model)
    # Legacy poses may lack clip_sha256; the evaluation recorded it.
    pose = dict(pose)
    pose.setdefault("clip_sha256", evaluation.get("source_sha256"))
    new = _run_evaluate(pose, image, manifest)
    if corrections:
        new["limitations"] = list(new.get("limitations", [])) + [
            "含人工修正锚点：相关窗口已按修正帧重算，原始自动结果保留在修订历史中。"]
    return new
