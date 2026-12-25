# -*- coding: utf-8 -*-
"""多模型交叉会诊（免费 API，可选增强层）。

定位：规则会诊（ai_research，权重 35/25/20/20）是唯一计分口径；
本模块只做交叉验证与小白解读，不改分、不改决策，避免未校准的
LLM 输出污染已审计的评分体系。分歧会被显式标注，而不是被平均掉。

接入方式：Render 环境变量配置 Key（绝不写进代码/仓库）：
  GROQ_API_KEY        -> api.groq.com，模型 GROQ_MODEL（默认 openai/gpt-oss-120b）
  OPENROUTER_API_KEY  -> openrouter.ai，模型 OPENROUTER_MODEL（默认 openrouter/free，免费档约 50 次/日）
  COHERE_API_KEY      -> api.cohere.com，模型 COHERE_MODEL（默认 command-a-03-2025，Trial 限流）
未配置任何 Key 时返回 status=not_configured，前端明示降级为规则会诊。

护栏：
- 只发送公开行情快照（评分/量价/公告标题等），不含用户持仓与个人信息；
- 每模型独立超时、并行调用；429 后冷却 10 分钟不硬闯；
- 每日调用上限（OpenRouter 默认 40，留余量给 50/日免费档）；
- 同一快照 30 分钟缓存，重复查看不重复烧额度；
- 输出必须通过 JSON 结构校验，解析失败按失败降级，不拿原文冒充结论。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

_UA = "Mozilla/5.0 (X11; Linux x86_64) quant-research/1.0"  # 无 UA 时 Groq 前置 Cloudflare 返回 403/1010（2026-12-25 实测）

_PROVIDERS = (
    {"provider": "groq", "label": "Groq", "env_key": "GROQ_API_KEY",
     "env_model": "GROQ_MODEL", "default_model": "openai/gpt-oss-120b",
     "url": "https://api.groq.com/openai/v1/chat/completions", "kind": "openai",
     "timeout": 15, "daily_cap_env": "LLM_DAILY_CAP_GROQ", "daily_cap": 200},
    {"provider": "cohere", "label": "Cohere", "env_key": "COHERE_API_KEY",
     "env_model": "COHERE_MODEL", "default_model": "command-a-03-2025",
     "url": "https://api.cohere.com/v2/chat", "kind": "cohere",
     "timeout": 15, "daily_cap_env": "LLM_DAILY_CAP_COHERE", "daily_cap": 100},
    {"provider": "openrouter", "label": "OpenRouter", "env_key": "OPENROUTER_API_KEY",
     "env_model": "OPENROUTER_MODEL", "default_model": "openrouter/free",
     "url": "https://openrouter.ai/api/v1/chat/completions", "kind": "openai",
     "timeout": 25, "daily_cap_env": "LLM_DAILY_CAP_OPENROUTER", "daily_cap": 40},
)

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict]] = {}
_COOLDOWN_UNTIL: dict[str, float] = {}
_DAILY: dict[str, tuple[str, int]] = {}
_CACHE_TTL = 1800
_COOLDOWN_SEC = 600

_SYSTEM = (
    "你是A股短线研究交叉验证员。只能使用用户给出的公开数据快照，禁止编造快照之外的数字、"
    "新闻或公司信息；快照没有的字段就说数据不足。推演强度分是规则打分不是概率，不要改称概率。"
    "只输出一个JSON对象，不要输出其他文字："
    '{"stance":"bullish|neutral|bearish","confidence":0到100的整数,'
    '"one_liner":"一句小白能懂的定性解读,不超过60字",'
    '"key_points":["最多3条,每条引用快照中的具体字段值"],'
    '"risks":["最多2条风险或反证"]}'
)


def _enabled() -> bool:
    return (os.environ.get("LLM_CONSULT_ENABLED") or "1").strip() not in ("0", "false", "False")


def provider_status() -> dict:
    """只报是否配置与模型名，绝不回显 Key。"""
    items = []
    for p in _PROVIDERS:
        with _LOCK:
            day, n = _DAILY.get(p["provider"], ("", 0))
            cooldown = _COOLDOWN_UNTIL.get(p["provider"], 0) > time.time()
        items.append({
            "provider": p["provider"], "label": p["label"],
            "model": os.environ.get(p["env_model"]) or p["default_model"],
            "configured": bool(os.environ.get(p["env_key"])),
            "env_key": p["env_key"],
            "calls_today": n if day == datetime.now().date().isoformat() else 0,
            "daily_cap": int(os.environ.get(p["daily_cap_env"]) or p["daily_cap"]),
            "cooldown": cooldown,
        })
    return {"enabled": _enabled(), "providers": items,
            "configured_count": sum(1 for i in items if i["configured"])}


def _reserve(p: dict) -> str | None:
    """占额度/查冷却；返回拒绝原因或 None。"""
    cap = int(os.environ.get(p["daily_cap_env"]) or p["daily_cap"])
    today = datetime.now().date().isoformat()
    with _LOCK:
        if _COOLDOWN_UNTIL.get(p["provider"], 0) > time.time():
            return "限流冷却中（上次 429 后 10 分钟内不重试）"
        day, n = _DAILY.get(p["provider"], (today, 0))
        if day != today:
            day, n = today, 0
        if n >= cap:
            return f"已达本站每日上限 {cap} 次（保护免费额度）"
        _DAILY[p["provider"]] = (day, n + 1)
    return None


def _parse_json(text: str) -> dict | None:
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(t[start:end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("stance") not in ("bullish", "neutral", "bearish"):
        return None
    try:
        conf = max(0, min(100, int(float(data.get("confidence")))))
    except (TypeError, ValueError):
        conf = 50
    def _strs(v, limit):
        return [str(x)[:160] for x in v[:limit]] if isinstance(v, list) else []
    return {"stance": data["stance"], "confidence": conf,
            "one_liner": str(data.get("one_liner") or "")[:120],
            "key_points": _strs(data.get("key_points"), 3),
            "risks": _strs(data.get("risks"), 2)}


def _call_one(p: dict, snapshot: dict) -> dict:
    model = os.environ.get(p["env_model"]) or p["default_model"]
    base = {"provider": p["provider"], "label": p["label"], "model": model}
    key = os.environ.get(p["env_key"]) or ""
    if not key:
        return {**base, "status": "not_configured", "error": f"未配置环境变量 {p['env_key']}"}
    denied = _reserve(p)
    if denied:
        return {**base, "status": "skipped", "error": denied}
    user = "公开数据快照（JSON）：\n" + json.dumps(snapshot, ensure_ascii=False)
    if p["kind"] == "cohere":
        body = {"model": model, "temperature": 0.2, "max_tokens": 600,
                "messages": [{"role": "system", "content": _SYSTEM},
                             {"role": "user", "content": user}]}
    else:
        body = {"model": model, "temperature": 0.2, "max_tokens": 800,
                "messages": [{"role": "system", "content": _SYSTEM},
                             {"role": "user", "content": user}]}
    req = urllib.request.Request(
        p["url"], data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": _UA,
                 "Authorization": f"Bearer {key}"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=p["timeout"]) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            with _LOCK:
                _COOLDOWN_UNTIL[p["provider"]] = time.time() + _COOLDOWN_SEC
        return {**base, "status": "failed", "latency_ms": round((time.time() - t0) * 1000),
                "error": f"HTTP {e.code}" + ("（限流，已冷却不重试）" if e.code == 429 else "")}
    except Exception as e:  # noqa: BLE001 超时/网络一律降级明示
        return {**base, "status": "failed", "latency_ms": round((time.time() - t0) * 1000),
                "error": f"{type(e).__name__}"}
    latency = round((time.time() - t0) * 1000)
    text = ""
    try:
        if p["kind"] == "cohere":
            text = data["message"]["content"][0]["text"]
        else:
            text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        text = ""
    parsed = _parse_json(text)
    if not parsed:
        return {**base, "status": "failed", "latency_ms": latency,
                "error": "返回内容为空或未通过 JSON 结构校验，已丢弃不冒充结论",
                "actual_model": data.get("model") if isinstance(data, dict) else None}
    return {**base, "status": "ok", "latency_ms": latency,
            "actual_model": data.get("model") if isinstance(data, dict) else model, **parsed}


def consult(snapshot: dict, rule_decision: str) -> dict:
    """并行多模型交叉会诊；任何失败都降级明示，绝不阻塞规则会诊结论。"""
    if not _enabled():
        return {"status": "disabled", "models": [], "consensus": None,
                "degraded_reasons": ["LLM_CONSULT_ENABLED=0，多模型会诊已关闭，仅规则会诊"]}
    configured = [p for p in _PROVIDERS if os.environ.get(p["env_key"])]
    if not configured:
        return {"status": "not_configured", "models": [], "consensus": None,
                "degraded_reasons": ["未配置免费 API Key 环境变量（GROQ_API_KEY / COHERE_API_KEY / "
                                      "OPENROUTER_API_KEY），已降级为规则会诊"]}
    cache_key = hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    with _LOCK:
        hit = _CACHE.get(cache_key)
        if hit and time.time() - hit[0] < _CACHE_TTL:
            cached = dict(hit[1])
            cached["cache"] = "hit（30 分钟内同快照复用，不重复烧免费额度）"
            return cached
    with ThreadPoolExecutor(max_workers=len(_PROVIDERS)) as pool:
        models = list(pool.map(lambda p: _call_one(p, snapshot), _PROVIDERS))
    ok = [m for m in models if m["status"] == "ok"]
    degraded = [f"{m['label']}：{m['error']}" for m in models if m["status"] != "ok"]
    stance_map = {"buy": "bullish", "hold": "neutral", "sell": "bearish"}
    rule_stance = stance_map.get(rule_decision, "neutral")
    consensus = None
    if ok:
        counts = {s: sum(1 for m in ok if m["stance"] == s)
                  for s in ("bullish", "neutral", "bearish")}
        agree = counts.get(rule_stance, 0)
        consensus = {
            "counts": counts, "ok_models": len(ok),
            "rule_stance": rule_stance, "agree_with_rule": agree,
            "disagreement": len([s for s, n in counts.items() if n]) > 1 or agree == 0,
            "note": ("模型之间或与规则结论存在分歧，已逐模型标注，不做平均掩盖"
                     if (len([s for s, n in counts.items() if n]) > 1 or agree == 0)
                     else "多模型与规则结论方向一致（交叉验证通过，不改变规则评分）"),
        }
    result = {
        "status": "ok" if len(ok) == len(configured) else ("degraded" if ok else "failed"),
        "models": models, "consensus": consensus,
        "degraded_reasons": degraded,
        "generated_at": (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat(timespec="seconds"),
        "cache": "miss",
        "note": "多模型仅作交叉验证与解读，不改变规则会诊评分（35/25/20/20）与推演强度分口径；"
                "发送内容仅为公开行情快照，不含持仓与个人信息",
    }
    if ok:
        with _LOCK:
            _CACHE[cache_key] = (time.time(), result)
            if len(_CACHE) > 200:
                _CACHE.pop(next(iter(_CACHE)))
    return result
