"""BreakMetrics local-only single-user HTTP service.

Pipeline: import -> Heavy VIDEO pose (skeleton previewable as soon as
pose.json exists) -> automatic segmentation (pluggable, see
backend.pipeline) -> IMAGE cross-check + reference evaluation. Later
stages failing or being unconfigured never hides the skeleton or
deletes earlier artifacts; job.pipeline.stage says where things stand
(extracting/segmenting/evaluating/done/failed/not_configured).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import threading
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from .pose import process
from .analysis import report as analysis_report, frame_metrics, segment_id_of
from . import coach, pipeline

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
MAX_BYTES = 150 * 1024 * 1024
ID = re.compile(r"[a-f0-9]{32}")
TAG = {"起步", "接圈"}


def save(path, data):
    tmp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False,
                              separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_if(path):
    return load(path) if path.is_file() else None


def display_job(job_path):
    """Job for display: pipeline annotated with current model runtime,
    so a historical not_configured is not read as a missing model."""
    job = load(job_path)
    if job.get("pipeline"):
        job["pipeline"] = pipeline.derive_pipeline(
            job_path.parent, job["pipeline"])
    return job


# ------------------------------------------------------------ anchor store

def load_anchors(clip_dir: Path, evaluation) -> dict:
    """Normalised anchor-correction store (schema v2, stable segment_id).

    Legacy flat {index: frame} files are migrated against the current
    evaluation order and treated as pending (they were display-only).
    """
    raw = load_if(clip_dir / "anchors.json")
    empty = {"schemaVersion": 2, "revision": 0, "status": "none",
             "corrections": {}, "history": []}
    if not isinstance(raw, dict) or not raw:
        return empty
    if raw.get("schemaVersion") == 2:
        return {**empty, **raw}
    corrections = {}
    results = (evaluation or {}).get("results", [])
    occurrences = {}
    ids = []
    for r in results:
        key = (r.get("attempt"), r.get("cycle"), r.get("phase"))
        occurrences[key] = occurrences.get(key, 0) + 1
        ids.append(r.get("segment_id") or segment_id_of(r, occurrences[key]))
    for k, v in raw.items():
        if str(k).isdigit() and int(k) < len(ids) and type(v) is int:
            r = results[int(k)]
            corrections[ids[int(k)]] = {
                "anchorFrame": v, "originalAnchorFrame": r.get("anchor_frame"),
                "phase": r.get("phase"), "cycle": r.get("cycle"),
                "attempt": r.get("attempt"), "migratedFromIndex": int(k)}
    if not corrections:
        return empty
    return {**empty, "revision": 1, "status": "pending_reanalysis",
            "corrections": corrections,
            "history": [{"revision": 1, "status": "pending_reanalysis",
                         "note": "旧版索引修正已迁移为 segment_id，待重新分析"}]}


def correction_meta(anchors: dict) -> dict:
    return {"revision": anchors.get("revision", 0),
            "status": anchors.get("status", "none"),
            "history": (anchors.get("history") or [])[-20:]}


def pending_corrections(anchors: dict) -> dict:
    if anchors.get("status") != "pending_reanalysis":
        return {}
    return {seg_id: c["anchorFrame"]
            for seg_id, c in (anchors.get("corrections") or {}).items()}


def evaluation_rerun_blocked(clip_dir: Path) -> bool:
    """Evaluation-only rerun must not bypass pending anchor corrections."""
    return bool(pending_corrections(
        load_anchors(clip_dir, load_if(clip_dir / "evaluation.json"))))


def stale_reason(clip_dir: Path, evaluation, anchors: dict):
    if anchors.get("status") == "pending_reanalysis":
        return None  # report() derives it from the pending corrections
    job = load_if(clip_dir / "job.json") or {}
    current = job.get("pipeline") or {}
    if evaluation and (job.get("status") == "processing" or
            (current and current.get("evaluation", {}).get("status") != "ready")):
        return "本次评价尚未完成或失败；当前显示的是历史评价，不可用于建议。"
    seg = load_if(clip_dir / "segmentation.json")
    if (seg and evaluation and evaluation.get("segmentation_revision")
            and seg.get("revision")
            and evaluation["segmentation_revision"] != seg["revision"]):
        return "自动切分已更新，阶段评价待重新分析；下方为上一版切分的结果。"
    return None


class Store:
    def __init__(self, root, model):
        self.root = root
        self.model = model
        self.root.mkdir(parents=True, exist_ok=True)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.lock = threading.Lock()
        for p in self.root.glob("*/job.json"):
            try:
                job = load(p)
                if job.get("status") in ("queued", "processing"):
                    job.update(status="failed", error="处理已停止，请重新导入")
                    save(p, job)
            except (OSError, ValueError):
                pass

    def _state(self, p, name, roi, status, **extra):
        job = {"id": p.name, "name": name, "status": status, "roi": roi}
        previous = load_if(p / "job.json") or {}
        for key in ("frames", "detected", "pipeline"):
            if key in previous and key not in extra:
                job[key] = previous[key]
        job.update(extra)
        save(p / "job.json", job)
        return job

    def run(self, p, name, roi):
        pipe = {"stage": "extracting",
                "segmentation": {"status": "pending", "message": None},
                "evaluation": {"status": "pending", "message": None,
                               "revision": None, "referenceVersion": None}}
        try:
            self._state(p, name, roi, "processing", processed=0, total=None,
                        pipeline=pipe)
            pose_process = process
            if os.environ.get("BREAKMETRICS_OFFLINE_POSE") == "required":
                from .offline_pose import process as pose_process
            data = pose_process(p / "input", p / "play.tmp.mp4", self.model, roi,
                           lambda count, total: self._state(
                               p, name, roi, "processing", processed=count,
                               total=total, pipeline=pipe))
            (p / "play.tmp.mp4").replace(p / "play.mp4")
            save(p / "pose.json", data)
        except Exception as e:
            (p / "play.tmp.mp4").unlink(missing_ok=True)
            msg = str(e) if isinstance(e, ValueError) else \
                "视频处理失败，请检查编码格式与模型依赖。"
            print("processing failed:", type(e).__name__, str(e)[:250],
                  flush=True)
            pipe["stage"] = "failed"
            self._state(p, name, roi, "failed", error=msg, pipeline=pipe)
            return
        self._state(p, name, roi, "processing", frames=len(data["frames"]),
                    detected=data["detected"], pipeline=pipe)
        self._pipeline(p, name, roi, data)

    def _pipeline(self, p, name, roi, pose, evaluation_only=False):
        def on_stage(stage, snapshot=None):
            if snapshot is not None:
                pipe = snapshot
            else:
                job = load_if(p / "job.json") or {}
                pipe = job.get("pipeline") or {}
                pipe["stage"] = stage
            self._state(p, name, roi, "processing", pipeline=pipe)
        try:
            pipe = pipeline.run_pipeline(p, pose, p / "input", self.model,
                                         on_stage=on_stage, evaluation_only=evaluation_only)
        except Exception as e:  # run_pipeline handles its own stages
            print("pipeline failed:", type(e).__name__, str(e)[:250],
                  flush=True)
            pipe = {"stage": "failed",
                    "segmentation": {"status": "failed",
                                     "message": "自动流水线异常，骨架结果保留"},
                    "evaluation": {"status": "none", "message": None,
                                   "revision": None, "referenceVersion": None}}
        self._state(p, name, roi, "ready", pipeline=pipe)

    def reanalyze(self, p, name, roi, evaluation_only=False):
        pose = load(p / "pose.json")
        self._pipeline(p, name, roi, pose, evaluation_only=evaluation_only)

    def recompute_anchors(self, p, name, roi):
        """Recompute evaluation windows after an anchor correction."""
        job = load_if(p / "job.json") or {}
        pipe = job.get("pipeline") or pipeline.derive_pipeline(p)
        pipe = {**pipe, "stage": "evaluating",
                "evaluation": {**(pipe.get("evaluation") or {}),
                               "status": "pending_reanalysis",
                               "message": "锚点修正后重新计算评价窗口…"}}
        self._state(p, name, roi, "processing", pipeline=pipe)
        evaluation = load_if(p / "evaluation.json")
        anchors = load_anchors(p, evaluation)
        corrections = {seg_id: c["anchorFrame"] for seg_id, c
                       in (anchors.get("corrections") or {}).items()}
        try:
            pose = load(p / "pose.json")
            new = pipeline.recompute_with_corrections(
                p, pose, evaluation, corrections, p / "input", self.model)
        except Exception as e:
            message = str(e) if isinstance(
                e, pipeline.PendingReanalysis) else f"重算失败：{e}"
            print("anchor recompute pending:", type(e).__name__,
                  str(e)[:250], flush=True)
            anchors["status"] = "pending_reanalysis"
            save(p / "anchors.json", anchors)
            pipe["stage"] = "done"
            pipe["evaluation"] = {**pipe["evaluation"],
                                  "status": "pending_reanalysis",
                                  "message": f"待重新分析：{message}"[:300]}
            self._state(p, name, roi, "ready", pipeline=pipe)
            return
        pipeline.archive_existing(p, "evaluation.json", "evaluation_revision")
        save(p / "evaluation.json", new)
        anchors["status"] = "ready"
        anchors["corrections"] = {}
        anchors.setdefault("history", []).append({
            "revision": anchors.get("revision"),
            "status": "ready",
            "evaluationRevision": new.get("evaluation_revision"),
            "at": datetime.now(timezone.utc).isoformat()})
        save(p / "anchors.json", anchors)
        pipe["stage"] = "done"
        pipe["evaluation"] = {"status": "ready", "message": None,
                              "revision": new.get("evaluation_revision"),
                              "referenceVersion": new.get("reference_version")}
        self._state(p, name, roi, "ready", pipeline=pipe)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def policy(self):
        port = self.server.server_port
        ok = {f"127.0.0.1:{port}", f"localhost:{port}"} | self.server.preview_hosts
        if self.headers.get("Host") not in ok:
            self.reply({"error": "仅允许本机访问"}, 403)
            return False
        if self.headers.get("Origin") and self.headers["Origin"] not in \
                {"http://" + p for p in ok}:
            self.reply({"error": "不接受跨站请求"}, 403)
            return False
        return True

    def headers_for(self, t, n, status=200, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", t)
        self.send_header("Content-Length", str(n))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "media-src 'self' blob:; img-src 'self' data:; "
                         "frame-ancestors 'none'")
        for k, v in extra:
            self.send_header(k, str(v))
        self.end_headers()

    def reply(self, d, status=200):
        raw = json.dumps(d, ensure_ascii=False).encode()
        self.headers_for("application/json; charset=utf-8", len(raw), status)
        self.wfile.write(raw)

    def file(self, p, mime):
        n = p.stat().st_size
        start, end, code = 0, n - 1, 200
        extra = [("Accept-Ranges", "bytes")]
        rng = self.headers.get("Range")
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", rng or "")
        if rng:
            if not match or not any(match.groups()):
                self.headers_for(mime, 0, 416, [("Content-Range", f"bytes */{n}")])
                return
            a, b = match.groups()
            if a:
                start = int(a)
                end = min(n - 1, int(b)) if b else n - 1
            else:
                start = max(0, n - int(b))
            if start > end or start >= n:
                self.headers_for(mime, 0, 416, [("Content-Range", f"bytes */{n}")])
                return
            code = 206
            extra.append(("Content-Range", f"bytes {start}-{end}/{n}"))
        count = end - start + 1
        self.headers_for(mime, count, code, extra)
        try:
            with p.open("rb") as f:
                f.seek(start)
                while count > 0:
                    block = f.read(min(count, 262144))
                    if not block:
                        break
                    self.wfile.write(block)
                    count -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def coach_clip(self, path):
        m = re.fullmatch(r"/api/clips/([a-f0-9]{32})/ai-coach/(prompt|generate)", path)
        if m:
            p = self.server.store.root / m[1]
            if (p / "job.json").is_file():
                return p, m[2]
        return None, None

    def job(self, path):
        m = re.fullmatch(
            r"/api/clips/([a-f0-9]{32})"
            r"(?:/(pose|video|markers|crop|analysis|anchors|frame-metrics|"
            r"segmentation|reanalyze))?", path)
        if m:
            p = self.server.store.root / m[1]
            if (p / "job.json").is_file():
                return p, m[2]
        return None, None

    def coach_gate(self, p):
        """Return (evaluation, error_reply) -- advice only from current data."""
        job = load(p / "job.json")
        if job.get("status") == "processing":
            return None, ({"error": "评价仍在处理中，完成后才能生成建议"}, 409)
        evaluation = load_if(p / "evaluation.json")
        if not evaluation or not evaluation.get("results"):
            return None, ({"error": "尚无阶段评价参数，无法生成建议"}, 409)
        anchors = load_anchors(p, evaluation)
        if anchors.get("status") == "pending_reanalysis":
            return None, ({"error": "锚点已修正但指标待重新分析，"
                                    "旧数值不可用于生成建议"}, 409)
        if stale_reason(p, evaluation, anchors):
            return None, ({"error": "切分已更新，评价待重新分析，"
                                    "旧数值不可用于生成建议"}, 409)
        return evaluation, None

    def do_GET(self):
        if not self.policy():
            return
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self.reply({"ok": True})
        if path == "/api/ai-coach/config":
            # Masked view only; the key itself never leaves the machine.
            return self.reply(coach.public_config(
                coach.load_config(self.server.store.root)))
        cp, cpart = self.coach_clip(path)
        if cp and cpart == "prompt":
            evaluation, err = self.coach_gate(cp)
            if err:
                return self.reply(*err)
            try:
                return self.reply(coach.prompt_preview(evaluation))
            except coach.CoachError as e:
                return self.reply({"error": str(e)}, 409)
        if path == "/api/clips":
            jobs = sorted(self.server.store.root.glob("*/job.json"),
                          key=lambda p: p.stat().st_mtime, reverse=True)
            return self.reply([display_job(x) for x in jobs[:100]])
        p, part = self.job(path)
        if p:
            job = load(p / "job.json")
            if part is None:
                return self.reply(display_job(p / "job.json"))
            if part == "markers":
                return self.reply(load(p / "markers.json")
                                  if (p / "markers.json").exists() else [])
            # Skeleton/video/analysis are available as soon as pose.json
            # exists, even while segmentation/evaluation still run.
            if not (p / "pose.json").is_file():
                return self.reply({"error": "骨架尚未生成"}, 409)
            if part == "analysis":
                evaluation = load_if(p / "evaluation.json")
                segmentation = load_if(p / "segmentation.json")
                anchors = load_anchors(p, evaluation)
                pipe = pipeline.derive_pipeline(p, job.get("pipeline"))
                return self.reply(analysis_report(
                    p.name, evaluation, pending_corrections(anchors),
                    pipeline=pipe, segmentation=segmentation,
                    correction_meta=correction_meta(anchors),
                    stale_reason=stale_reason(p, evaluation, anchors)))
            if part == "segmentation":
                segmentation = load_if(p / "segmentation.json")
                if segmentation:
                    return self.reply(segmentation)
                pipe = pipeline.derive_pipeline(p, job.get("pipeline"))
                return self.reply({
                    "status": pipe["segmentation"]["status"],
                    "message": pipe["segmentation"].get("message")
                               or pipeline.NOT_CONFIGURED_MESSAGE,
                    "segments": [], "cycles": [], "episodes": []})
            if part == "frame-metrics":
                # Available for every imported clip, evaluation or not.
                evaluation = load_if(p / "evaluation.json")
                anchors = load_anchors(p, evaluation)
                if (job.get("status") == "processing" or pending_corrections(anchors)
                        or stale_reason(p, evaluation, anchors)):
                    evaluation = None
                return self.reply(frame_metrics(load(p / "pose.json"), evaluation))
            if part == "pose":
                return self.file(p / "pose.json", "application/json")
            if part == "video":
                return self.file(p / "play.mp4", "video/mp4")
        if path == "/":
            return self.file(DIST / "index.html", "text/html; charset=utf-8") \
                if (DIST / "index.html").exists() \
                else self.reply({"error": "先构建前端"}, 503)
        if re.fullmatch(r"/assets/[\w.-]+", path):
            f = DIST / path.lstrip("/")
            if f.is_file():
                return self.file(f, mimetypes.guess_type(f)[0]
                                 or "application/octet-stream")
        self.reply({"error": "找不到资源"}, 404)

    def receive_length(self, limit):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if not 0 < n <= limit:
            raise ValueError("文件为空或超过大小限制")
        return n

    def read_json(self):
        return json.loads(self.rfile.read(self.receive_length(16000)))

    def do_POST(self):
        if not self.policy():
            return
        path = urlsplit(self.path).path
        try:
            if path == "/api/ai-coach/config":
                try:
                    return self.reply(coach.save_config(
                        self.server.store.root, self.read_json()))
                except coach.CoachError as e:
                    return self.reply({"error": str(e)}, 400)
            cp, cpart = self.coach_clip(path)
            if cp and cpart == "generate":
                evaluation, err = self.coach_gate(cp)
                if err:
                    return self.reply(*err)
                cfg = coach.load_config(self.server.store.root)
                try:
                    advice = coach.generate(cfg, coach.build_messages(evaluation))
                except coach.CoachError as e:
                    status = 409 if "尚未配置" in str(e) else 502
                    return self.reply({"error": str(e)}, status)
                return self.reply({
                    "advice": advice, "model": cfg.get("model"),
                    "evaluationRevision": evaluation.get("evaluation_revision")})
            if path == "/api/clips":
                if not self.headers.get("Content-Type", "").startswith(
                        "application/octet-stream"):
                    self.close_connection = True
                    return self.reply({"error": "需要视频文件"}, 415)
                n = self.receive_length(MAX_BYTES)
                name = unquote(self.headers.get("X-Filename", "视频"))[:180] \
                    .replace("\\", "/").rsplit("/", 1)[-1]
                p = self.server.store.root / uuid4().hex
                p.mkdir()
                try:
                    with (p / "input").open("wb") as f:
                        while n:
                            b = self.rfile.read(min(n, 262144))
                            if not b:
                                raise ValueError("视频传输中断")
                            f.write(b)
                            n -= len(b)
                except Exception:
                    shutil.rmtree(p)
                    raise
                save(p / "job.json", dict(id=p.name, name=name,
                                          status="queued", roi=None))
                self.server.store.worker.submit(
                    self.server.store.run, p, name, None)
                return self.reply({"id": p.name}, 202)
            p, part = self.job(path)
            if p and part == "crop":
                roi = self.read_json()
                if not (isinstance(roi, list) and len(roi) == 4
                        and all(type(v) in (int, float) and 0 <= v <= 1
                                for v in roi)
                        and roi[2] - roi[0] >= .06 and roi[3] - roi[1] >= .06):
                    raise ValueError("分析区域不合法")
                with self.server.store.lock:
                    original = load(p / "job.json")
                    if original["status"] != "ready":
                        return self.reply({"error": "请先等待处理完成"}, 409)
                    target = self.server.store.root / uuid4().hex
                    target.mkdir()
                    shutil.copyfile(p / "input", target / "input")
                    name = original["name"] + " · 选区"
                    save(target / "job.json", dict(
                        id=target.name, name=name, status="queued", roi=roi))
                    self.server.store.worker.submit(
                        self.server.store.run, target, name, roi)
                    return self.reply({"id": target.name}, 202)
            if p and part == "reanalyze":
                data = self.read_json()
                mode = data.get("mode", "all") if isinstance(data, dict) else None
                if mode not in ("all", "evaluation"):
                    raise ValueError("重跑模式不合法")
                with self.server.store.lock:
                    job = load(p / "job.json")
                    if job["status"] == "processing":
                        return self.reply({"error": "正在处理中"}, 409)
                    if not (p / "pose.json").is_file():
                        return self.reply({"error": "骨架尚未生成"}, 409)
                    if mode == "evaluation" and not (p / "segmentation.json").is_file():
                        return self.reply({"error": "尚无可复用的自动切分"}, 409)
                    if mode == "evaluation" and evaluation_rerun_blocked(p):
                        return self.reply(
                            {"error": "锚点修正待重新分析，请先完成修正重算或恢复原始锚点"}, 409)
                    self.server.store._state(p, job["name"], job.get("roi"),
                                             "processing")
                    self.server.store.worker.submit(
                        self.server.store.reanalyze, p, job["name"],
                        job.get("roi"), mode == "evaluation")
                    return self.reply({"id": p.name}, 202)
            if p and part == "markers":
                data = self.read_json()
                count = load(p / "job.json").get("frames", 0)
                if not isinstance(data, list) or len(data) > 100:
                    raise ValueError("标记数据不合法")
                out = []
                for m in data:
                    if not isinstance(m, dict) or m.get("label") not in TAG \
                            or type(m.get("frame")) is not int \
                            or not 0 <= m["frame"] < count:
                        raise ValueError("标记帧不合法")
                    tag = {"frame": m["frame"], "label": m["label"]}
                    if tag not in out:
                        out.append(tag)
                out.sort(key=lambda x: x["frame"])
                save(p / "markers.json", out)
                return self.reply(out)
            if p and part == "anchors":
                # Manual anchor correction: validated against order /
                # boundary / neighbours, stored by stable segment_id
                # with its own revision, then recomputed in the worker.
                # The original automatic result is archived, never
                # overwritten in place.
                data = self.read_json()
                if not isinstance(data, dict) \
                        or not isinstance(data.get("segmentId"), str) \
                        or not (data.get("anchorFrame") is None
                                or type(data.get("anchorFrame")) is int):
                    raise ValueError("锚点修正不合法：须提供 segmentId 与 anchorFrame")
                job = load(p / "job.json")
                if job["status"] == "processing":
                    return self.reply({"error": "正在处理中，请稍后再修正"}, 409)
                evaluation = load_if(p / "evaluation.json")
                if not evaluation or not evaluation.get("results"):
                    return self.reply({"error": "尚无阶段评价，无法修正锚点"}, 409)
                pose = load(p / "pose.json")
                anchors = load_anchors(p, evaluation)
                corrections = {seg_id: c["anchorFrame"] for seg_id, c
                               in (anchors.get("corrections") or {}).items()}
                segment_id = data["segmentId"]
                frame = data.get("anchorFrame")
                segs = pipeline.effective_segments(evaluation, corrections)
                seg = next((s for s in segs
                            if s["segmentId"] == segment_id), None)
                if seg is None:
                    return self.reply(
                        {"error": "找不到该阶段段（segment_id 不匹配，"
                                  "可能来自旧算法版本）"}, 409)
                if frame is None or frame == seg["originalAnchorFrame"]:
                    corrections.pop(segment_id, None)
                    anchors.get("corrections", {}).pop(segment_id, None)
                else:
                    try:
                        pipeline.validate_correction(
                            evaluation, corrections, segment_id, frame,
                            len(pose["frames"]))
                    except ValueError as e:
                        return self.reply({"error": str(e)}, 400)
                    corrections[segment_id] = frame
                    anchors.setdefault("corrections", {})[segment_id] = {
                        "anchorFrame": frame,
                        "originalAnchorFrame": seg["originalAnchorFrame"],
                        "phase": seg["phase"], "cycle": seg["cycle"],
                        "attempt": seg["attempt"]}
                restored = not corrections and not any(
                    r.get("anchor_corrected")
                    for r in evaluation.get("results", []))
                anchors["revision"] = anchors.get("revision", 0) + 1
                anchors.setdefault("history", []).append({
                    "revision": anchors["revision"],
                    "segmentId": segment_id,
                    "from": seg["anchorFrame"], "to": frame,
                    "status": "ready" if restored else "pending_reanalysis",
                    "at": datetime.now(timezone.utc).isoformat()})
                if restored:
                    # Back to the original anchors: the stored evaluation
                    # already matches, nothing to recompute.
                    anchors["status"] = "ready"
                    save(p / "anchors.json", anchors)
                    pipe = job.get("pipeline") or pipeline.derive_pipeline(p)
                    pipe = {**pipe, "stage": "done",
                            "evaluation": {**(pipe.get("evaluation") or {}),
                                           "status": "ready",
                                           "message": None}}
                    self.server.store._state(p, job["name"], job.get("roi"),
                                             "ready", pipeline=pipe)
                    return self.reply({"revision": anchors["revision"],
                                       "status": "ready"})
                anchors["status"] = "pending_reanalysis"
                save(p / "anchors.json", anchors)
                self.server.store._state(p, job["name"], job.get("roi"),
                                         "processing")
                self.server.store.worker.submit(
                    self.server.store.recompute_anchors, p, job["name"],
                    job.get("roi"))
                return self.reply({"revision": anchors["revision"],
                                   "status": "pending_reanalysis"}, 202)
            return self.reply({"error": "找不到资源"}, 404)
        except (ValueError, TypeError, OverflowError):
            self.close_connection = True
            return self.reply(
                {"error": "请求无效；视频须小于 150 MB，选区和标记须有效。"}, 400)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--preview-port", type=int,
                   help="Optional loopback preview proxy port")
    a.add_argument("--data", type=Path, default=ROOT / "runtime")
    a.add_argument("--model", type=Path,
                   default=ROOT / "models" / "pose_landmarker_heavy.task")
    cfg = a.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", cfg.port), Handler) as http:
        http.preview_hosts = {f"{h}:{cfg.preview_port}"
                              for h in ("localhost", "127.0.0.1")} \
            if cfg.preview_port else set()
        http.store = Store(cfg.data, cfg.model)
        print(f"BreakMetrics: http://127.0.0.1:{http.server_port}", flush=True)
        http.serve_forever()


if __name__ == "__main__":
    main()
