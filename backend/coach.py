"""AI coach advice: prompt packing + OpenAI-compatible chat call.

The model only interprets already-measured structured parameters; it
never measures, judges, or scores. The prompt carries structured
numbers only -- no video, no source identifiers. The API key lives in
runtime/ (git-ignored) or environment variables, is never returned in
plaintext, and never enters the repository.
"""
import json
import os
from pathlib import Path
from urllib import error, request
from urllib.parse import urlsplit

from .analysis import evaluation_view

CONFIG_NAME = "ai-coach-config.json"
ENV_KEY = "BREAKMETRICS_AI_API_KEY"
ENV_BASE = "BREAKMETRICS_AI_BASE_URL"
ENV_MODEL = "BREAKMETRICS_AI_MODEL"
TIMEOUT_S = 180

SYSTEM_PROMPT = (
    "你是 Breaking 托马斯（Thomas Flare）训练教练助手。你只能解读用户给出的"
    "已测结构化参数：这些参数由本地骨骼测量算法算出，参考区间是标准示范者"
    "分布的 P10–P90 描述性区间，不是合格线。\n"
    "硬约束：\n"
    "1. 只依据给定数值说话，不得编造任何未给出的数值、帧号或观察；"
    "证据不足（unavailable）的指标不得当作动作错误。\n"
    "2. 不得给总分、等级或扣分；偏出参考区间只表示与示范分布有偏差。\n"
    "3. 引用具体阶段（起步/接圈第几圈/方位）和具体数值支撑每条判断。\n"
    "4. 建议必须具体可执行：练什么、怎么练、注意什么；优先处理同一方位在多个"
    "完整圈重复出现的偏差，单次偏出、候选圈或未闭合段只作提醒，不得当作跨圈重复。\n"
    "5. 中文输出，分三部分：主要问题 / 可能原因 / 训练建议。"
    "可能原因要标明是推测，并给出可自查的验证方法。"
)


class CoachError(Exception):
    """User-facing coach failure; message must never contain the key."""


def _mask(key):
    if not key:
        return None
    return "…" + key[-4:] if len(key) > 4 else "…"


def load_config(runtime: Path) -> dict:
    cfg = {}
    path = runtime / CONFIG_NAME
    if path.is_file():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cfg = {}
    env = {ENV_KEY: "apiKey", ENV_BASE: "baseUrl", ENV_MODEL: "model"}
    source = "file" if cfg.get("apiKey") else "none"
    for var, field in env.items():
        if os.environ.get(var):
            cfg[field] = os.environ[var]
            source = "env"
    cfg["_source"] = source
    return cfg


def public_config(cfg: dict) -> dict:
    return {
        "configured": bool(cfg.get("apiKey") and cfg.get("baseUrl") and cfg.get("model")),
        "provider": cfg.get("provider") or "custom",
        "baseUrl": cfg.get("baseUrl") or "",
        "model": cfg.get("model") or "",
        "keyMasked": _mask(cfg.get("apiKey")),
        "source": cfg.get("_source", "none"),
    }


def save_config(runtime: Path, data: dict) -> dict:
    if not isinstance(data, dict):
        raise CoachError("配置不合法")
    current = load_config(runtime)
    base = str(data.get("baseUrl") or "").strip().rstrip("/")
    model = str(data.get("model") or "").strip()
    provider = str(data.get("provider") or "custom").strip()[:40]
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username:
        raise CoachError("API 地址不合法：需要 http(s) 地址，且不能内嵌账号密码")
    if not model or len(model) > 120:
        raise CoachError("请填写模型名")
    key = str(data.get("apiKey") or "").strip()
    if data.get("clearKey"):
        key = ""
    elif not key:
        # Blank key field keeps the previously saved key (never echoed
        # back) -- but only for the same API origin. Switching provider
        # address must never silently reuse another provider's credential.
        old = urlsplit(str(current.get("baseUrl") or ""))
        if (old.scheme, old.netloc) == (parts.scheme, parts.netloc):
            key = current.get("apiKey") or ""
        else:
            key = ""
    out = {"provider": provider, "baseUrl": base, "model": model, "apiKey": key}
    runtime.mkdir(parents=True, exist_ok=True)
    path = runtime / CONFIG_NAME
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return public_config(load_config(runtime))


def _fmt(value, unit):
    if value is None:
        return "证据不足"
    text = f"{value:.1f}" if abs(value) >= 10 else f"{value:.2f}"
    return text + (unit or "")


def _metric_line(m):
    ref = m["reference"]
    if m["deviation"] == "unavailable" or m["value"] is None or not ref:
        return f"  - {m['label']}：证据不足，不判定"
    if ref["circularOffsets"]:
        band = f"参考偏移 {ref['lower']:.0f}°~{ref['upper']:.0f}°（相对中位 {ref['target']:.0f}°）"
        value = _fmt(m["displayValue"], "°偏移")
    else:
        band = f"参考 {_fmt(ref['lower'], m['unit'])}~{_fmt(ref['upper'], m['unit'])}，中位 {_fmt(ref['target'], m['unit'])}"
        value = _fmt(m["value"], m["unit"])
    state = {"inside": "区间内", "below": "低于参考区间", "above": "高于参考区间"}[m["deviation"]]
    extra = ""
    if m["deviation"] != "inside" and m["outsideDistance"]:
        extra = f"，偏出 {_fmt(m['outsideDistance'], m['unit'])}"
    if m["evidenceFrames"]:
        extra += "，证据帧 " + "/".join(str(f + 1) for f in m["evidenceFrames"][:5])
    return f"  - {m['label']}：实测 {value}，{band}，{state}{extra}"


def repeated_deviations(segments):
    """Same phase + same core metric + same direction, across distinct
    complete cycles. Different phases of one cycle, and uncertain /
    rejected / incomplete candidate cycles, never count as repetition.
    Legacy manual segments carry no cycleStatus and count as reviewed.
    """
    tally = {}
    for seg in segments:
        if seg.get("cycleStatus") not in (None, "supported"):
            continue
        if seg.get("cycle") is None:
            continue
        for m in seg["metrics"]:
            if m["core"] and m["deviation"] in ("below", "above"):
                key = (seg["phase"], seg["phaseLabel"], m["key"],
                       m["label"], m["deviation"])
                tally.setdefault(key, set()).add(
                    (seg.get("attempt"), seg["cycle"]))
    out = [
        {"phase": phase, "phaseLabel": phase_label, "key": metric_key,
         "label": label, "direction": "低于" if d == "below" else "高于",
         "cycles": len(cycles),
         "cycleList": sorted(c for _, c in cycles if c is not None)}
        for (phase, phase_label, metric_key, label, d), cycles
        in tally.items() if len(cycles) >= 2
    ]
    return sorted(out, key=lambda r: -r["cycles"])


def build_messages(evaluation: dict) -> list:
    if evaluation.get("_stale") or evaluation.get("stale"):
        raise CoachError("锚点已修正但指标待重新分析，旧数值不可用于生成建议")
    view = evaluation_view(evaluation)
    segments = view["segments"]
    if not segments:
        raise CoachError("尚无阶段评价参数，无法生成建议")
    lines = [
        "动作：托马斯（Thomas Flare）",
        "拍摄机位：正面中低机位（工作台拍摄规范）；2D 投影测量，不等于真实三维角度",
        f"参考分布版本：{view['referenceVersion'] or '未记录'}"
        "（标准示范者 P10–P90 描述性区间，非合格线）",
        f"数据版本：切分修订 {view['segmentationRevision'] or '未记录'}，"
        f"评价修订 {view['evaluationRevision'] or '未记录'}，"
        f"锚点来源 {view['anchorSource'] or '未记录'}",
        f"阶段段数：{len(segments)}（起步 + 接圈各圈的后/左/前/右方位段）",
        "",
        "跨圈重复偏差（同一方位、同一核心指标、同方向，在 ≥2 个完整圈重复）：",
    ]
    repeated = repeated_deviations(segments)
    if repeated:
        lines += [f"- {r['phaseLabel']}的{r['label']}在第"
                  f"{'/'.join(str(c) for c in r['cycleList'])}圈"
                  f"{r['direction']}参考区间（{r['cycles']} 个完整圈）"
                  for r in repeated]
    else:
        lines.append("- 无")
    lines += ["", "逐段核心指标（实测为阶段窗口中位数）："]
    for seg in segments:
        stage = "起步" if seg["stage"] == "entry" else "接圈"
        cycle = f"第{seg['cycle']}圈" if seg["cycle"] else ""
        counts = seg["counts"]
        closure = {"supported": "已确认完整圈", "uncertain": "候选圈·证据不足",
                   "rejected": "候选圈·已拒绝", "incomplete": "未闭合",
                   "not_applicable": "不适用"}.get(seg["cycleStatus"],
                                                    "闭合状态未记录")
        lines.append(
            f"【尝试{seg['attempt'] or 1} · {stage}{cycle} · {seg['phaseLabel']}"
            f" · {closure} · 锚点帧{seg['anchorFrame'] + 1}】"
            f"可判 {counts['inside'] + counts['below'] + counts['above']} 项，"
            f"其中偏出 {counts['below'] + counts['above']} 项，"
            f"证据不足 {counts['unavailable']} 项")
        core_metrics = [m for m in seg["metrics"] if m["core"]]
        unavailable_labels = []
        for m in core_metrics:
            if m["deviation"] == "unavailable" or m["value"] is None or not m["reference"]:
                unavailable_labels.append(m["label"])
            else:
                lines.append(_metric_line(m))
        if unavailable_labels:
            lines.append("  - 以下核心指标证据不足，不判定：" + "、".join(unavailable_labels))
        extra = [m for m in seg["metrics"]
                 if not m["core"] and m["deviation"] in ("below", "above")]
        if extra:
            lines.append("  其他偏出指标：")
            lines += [_metric_line(m) for m in extra]
    if view["limitations"]:
        lines += ["", "测量限制（解读时须考虑）："] + [f"- {x}" for x in view["limitations"]]
    lines += ["", "请按主要问题 / 可能原因 / 训练建议三部分输出中文建议。"]
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def prompt_preview(evaluation: dict) -> dict:
    messages = build_messages(evaluation)
    return {
        "messages": messages,
        "evaluationRevision": evaluation.get("evaluation_revision"),
        "note": "将发送给 AI 的全部内容：只有结构化参数，不含视频、不含源标识。",
    }


def generate(cfg: dict, messages: list, opener=None) -> str:
    if not (cfg.get("apiKey") and cfg.get("baseUrl") and cfg.get("model")):
        raise CoachError("尚未配置 AI 接口：请先填写 API 地址、模型名和 API Key")
    url = cfg["baseUrl"].rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0.4,
    }).encode("utf-8")
    req = request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cfg["apiKey"],
    })
    open_fn = opener or (lambda r: request.urlopen(r, timeout=TIMEOUT_S))
    try:
        with open_fn(req) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            pass
        # A provider echoing the credential must never leak it back out.
        detail = str(detail).replace(cfg["apiKey"], "…")[:200]
        hint = "（多为 API Key 无效或模型名不对）" if e.code in (401, 403, 404) else ""
        raise CoachError(f"AI 接口返回 {e.code}{hint}：{detail}".rstrip("："))
    except TimeoutError:
        raise CoachError(
            f"等待 AI 响应超时（超过 {TIMEOUT_S} 秒）；可能是提示词较长或思考模型响应较慢，可重试或改用响应更快的模型")
    except error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise CoachError(
                f"等待 AI 响应超时（超过 {TIMEOUT_S} 秒）；可能是提示词较长或思考模型响应较慢，可重试或改用响应更快的模型")
        raise CoachError(f"连接 AI 接口失败（{type(e).__name__}），请检查 API 地址和网络后重试")
    except OSError as e:
        raise CoachError(f"连接 AI 接口失败（{type(e).__name__}），请检查 API 地址和网络后重试")
    except ValueError:
        raise CoachError("AI 接口返回了无法解析的内容")
    try:
        message = payload["choices"][0]["message"]
        content = (message.get("content") or "").strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise CoachError("AI 接口返回格式不符合 OpenAI 兼容协议")
    if not content:
        if isinstance(message, dict) and message.get("reasoning_content"):
            raise CoachError("AI 仅返回了思考过程而未输出正文建议，请重试或换用其他模型")
        raise CoachError("AI 返回了空建议，请重新生成")
    return content
