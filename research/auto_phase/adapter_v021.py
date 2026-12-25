"""Experimental v0.2.1 adapter for segmentation.json schema 1.

Load the published inference feature banks (.npz), or an explicitly selected
legacy donor manifest. This preserves the frozen decoder/closure logic.
"""
from pathlib import Path
import hashlib
import json
import numpy as np
from . import v01_rebuilt, v021_closure

HEAVY = "64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b"
PARAM = Path(__file__).parent / "parameters" / "v0.2.1.json"

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def load_feature_model(path):
    # Only numeric/string arrays; no pickle, raw source references, or metadata.
    raw = Path(path).read_bytes()
    import io
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        if int(data["schema_version"]) != 1 or str(data["feature_version"]) != "v01-50d":
            raise ValueError("不支持的自动切分模型格式")
        if str(data["pose_model_sha256"]) != HEAVY:
            raise ValueError("自动切分模型非指定 Heavy 权重")
        n = int(data["bank_count"])
        if not (2 <= n <= 128):
            raise ValueError("自动切分模型参考组数量无效")
        expected = {"schema_version", "feature_version", "pose_model_sha256", "bank_count"}
        expected.update(k for i in range(n) for k in (f"x{i}", f"y{i}"))
        if set(data.files) != expected:
            raise ValueError("自动切分模型字段无效")
        donors = []
        for i in range(n):
            x, y = data[f"x{i}"], data[f"y{i}"]
            if (x.ndim != 2 or x.shape[1] != 50 or x.shape[0] == 0
                    or y.shape != (len(x),) or x.dtype != np.float64
                    or y.dtype.kind not in "iu" or np.any((y < 0) | (y > 6))
                    or np.isinf(x).any()):
                raise ValueError("自动切分模型特征无效")
            donors.append((x, y))
    return donors, "knn-open-v0.2.1-" + hashlib.sha256(raw).hexdigest()[:12]

def load_donors(template_path):
    if template_path is None:
        from backend.pipeline import NotConfigured
        raise NotConfigured("自动切分模型未安装/未配置（缺少私有训练模板）")
    p = Path(template_path)
    if p.suffix.lower() == ".npz":
        return load_feature_model(p)
    items = read(p)
    if not isinstance(items, list) or len(items) < 2:
        raise ValueError("需要至少两名已标注的训练舞者")
    sha = hashlib.sha256(p.read_bytes())
    donors = []
    for t in items:
        q = p.parent / t["pose_path"]
        raw = q.read_bytes()
        sha.update(hashlib.sha256(raw).digest())
        data = json.loads(raw)
        if data.get("pose_model", {}).get("sha256") != HEAVY:
            raise ValueError("训练模板非指定 Heavy 权重")
        donors.append((v01_rebuilt.features(data, t["mirror"]), v01_rebuilt.assign(t, len(data["frames"]))))
    return donors, "knn-private-v0.2.1-" + sha.hexdigest()[:12]

def map_contract(pose, path, closure, cfg, template_version):
    n = len(pose["frames"])
    ticks = [r[0] for r in pose["frames"]]
    visible, _, _ = v021_closure.pose_evidence(pose, cfg["visibility"])
    episodes, cycles, spans = [], [], []
    for ai, ep in enumerate(closure["episodes"], 1):
        a, b = int(ep["start_frame"]), int(ep["end_frame"])
        episodes.append(dict(attemptId=ai,startFrame=a,endFrameExclusive=b,terminalState=ep["terminal_state"]))
        group = [c for c in closure["cycles"] if a <= c["start_frame"] < b]
        for ci, c in enumerate(group, 1):
            s,e=int(c["start_frame"]),int(c["closure_frame"])
            cycles.append(dict(attemptId=ai,cycleId=ci,startFrame=s,closureFrame=e,status=c["status"],reasons=c["reasons"]))
            spans.append((s,e,ai,ci,c["status"]))
        t = int(group[-1]["closure_frame"]) if group else a
        if t < b:
            ci=len(group)+1
            cycles.append(dict(attemptId=ai,cycleId=ci,startFrame=t,closureFrame=None,status="incomplete",reasons=["no_confirmed_closure"]))
            spans.append((t,b,ai,ci,"incomplete"))
    segments=[]
    for j,(s,ph) in enumerate(path["segments"]):
        s=int(s); e=int(path["segments"][j+1][0]) if j+1<len(path["segments"]) else n
        span=next((x for x in spans if x[0]<=s<x[1]),None)
        ai,ci,status=(span[2],span[3],span[4]) if span else (None,None,"not_applicable")
        observed=[i for i in range(s,e) if visible[i]]
        mid=(s+e-1)/2
        anchor=min(observed,key=lambda i:abs(i-mid)) if observed else int(mid)
        idle=ph=="IDLE"
        segments.append(dict(attemptId=None if idle else ai,cycleId=None if idle else ci,
            segmentId=f"a{ai or 0}-c{ci or 0}-{ph}-{s}",phase=ph,startFrame=s,endFrameExclusive=e,
            anchorFrame=None if idle else anchor,startTick=ticks[s],endTick=ticks[e] if e<n else pose["endTick"],
            anchorSource="automatic_experimental",anchorConfidence=None,
            evidenceStatus="not_applicable" if idle else ("observed_candidate" if observed else "unobservable"),
            cycleStatus="not_applicable" if idle else status))
    scale_frames=[i for i in np.flatnonzero(visible)]
    step=max(1,len(scale_frames)//12)
    return dict(schemaVersion=1,segmentationVersion="auto-phase-v0.2.1-adapter.1",
       sourceSha256=pose["clip_sha256"],modelSha256=HEAVY,templateVersion=template_version,
       parameterVersion="v0.2.1-"+hashlib.sha256(PARAM.read_bytes()).hexdigest()[:12],
       timebase=pose["timebase"],mirror=bool(path["mirror"]),frameCount=n,validated=False,
       scaleFrames=[int(i) for i in scale_frames[::step][:12]],segments=segments,cycles=cycles,episodes=episodes)

def segment(pose, template_path):
    if pose.get("pose_model",{}).get("sha256")!=HEAVY or pose.get("pose_model",{}).get("running_mode")!="VIDEO":
        raise ValueError("需要指定 Heavy VIDEO 骨架")
    if not pose.get("clip_sha256") or pose.get("timebase")!=90000 or not pose.get("frames"):
        raise ValueError("缺少源视频哈希、90kHz时间轴或骨架帧")
    donors,version=load_donors(template_path)
    cfg=read(PARAM)
    path=v021_closure.phase_path(pose,donors)
    closure=v021_closure.close_cycles(pose,path,cfg)
    return map_contract(pose,path,closure,cfg,version)
