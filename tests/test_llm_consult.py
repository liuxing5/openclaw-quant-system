# -*- coding: utf-8 -*-
"""多模型交叉会诊回归：未配置降级、JSON 校验、429 冷却、分歧标注、缓存。
运行：python tests/test_llm_consult.py
"""
from __future__ import annotations
import io, json, os, sys, types, urllib.error
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "webapp", "backend")))
try:
    import psycopg2  # noqa
except ImportError:
    stub = types.ModuleType("psycopg2"); extras = types.ModuleType("psycopg2.extras")
    extras.Json = lambda x: x; extras.execute_values = lambda *a, **k: None; extras.RealDictCursor = object
    stub.extras = extras; sys.modules["psycopg2"] = stub; sys.modules["psycopg2.extras"] = extras
_d = types.ModuleType("dotenv"); _d.load_dotenv = lambda *a, **k: None; _d.find_dotenv = lambda *a, **k: ""
sys.modules.setdefault("dotenv", _d)

for k in ("GROQ_API_KEY", "COHERE_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(k, None)
from app.services import llm_consult as L

PASS = FAIL = 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print(f"  PASS  {name}")
    else: FAIL += 1; print(f"  FAIL  {name}  {detail}")

# 未配置 -> 明示降级，不抛错
r = L.consult({"ts_code": "600519.SH"}, "hold")
check("未配置降级", r["status"] == "not_configured" and r["degraded_reasons"], str(r))
st = L.provider_status()
check("状态不回显Key", st["configured_count"] == 0 and all("key" not in p or p["env_key"] for p in st["providers"]))

# JSON 校验
check("合法JSON", L._parse_json('{"stance":"bullish","confidence":72,"one_liner":"偏多","key_points":[],"risks":[]}')["confidence"] == 72)
check("代码围栏JSON", L._parse_json('```json\n{"stance":"neutral","confidence":50}\n```') is not None)
check("非法stance丢弃", L._parse_json('{"stance":"moon","confidence":1}') is None)
check("垃圾文本丢弃", L._parse_json("随便聊聊") is None)
check("置信度钳制", L._parse_json('{"stance":"bearish","confidence":999}')["confidence"] == 100)

# 模拟三模型：groq 偏多、cohere 中性、openrouter 429 -> 分歧 + 降级明示 + 冷却
class FakeResp:
    def __init__(self, payload): self._b = json.dumps(payload).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False

def fake_urlopen(req, timeout=None):
    url = req.full_url
    assert req.headers.get("User-agent"), "必须带 UA（Groq Cloudflare 403/1010 教训）"
    if "groq" in url:
        return FakeResp({"model": "openai/gpt-oss-120b", "choices": [{"message": {"content":
            '{"stance":"bullish","confidence":70,"one_liner":"趋势偏多","key_points":["趋势分72"],"risks":["量比过高"]}'}}]})
    if "cohere" in url:
        return FakeResp({"message": {"content": [{"text":
            '{"stance":"neutral","confidence":55,"one_liner":"信号中性","key_points":[],"risks":[]}'}]}})
    raise urllib.error.HTTPError(url, 429, "rate limited", {}, io.BytesIO(b""))

os.environ["GROQ_API_KEY"] = "test"; os.environ["COHERE_API_KEY"] = "test"; os.environ["OPENROUTER_API_KEY"] = "test"
_orig = L.urllib.request.urlopen
L.urllib.request.urlopen = fake_urlopen
try:
    r = L.consult({"ts_code": "000001.SZ", "trend_score": 72}, "buy")
    check("部分成功=degraded", r["status"] == "degraded", r["status"])
    check("分歧标注", r["consensus"]["disagreement"] is True, str(r["consensus"]))
    check("与规则一致计数", r["consensus"]["agree_with_rule"] == 1)
    check("429降级明示", any("OpenRouter" in x and "429" in x for x in r["degraded_reasons"]), str(r["degraded_reasons"]))
    # 同快照第二次走缓存，不重复烧额度
    r2 = L.consult({"ts_code": "000001.SZ", "trend_score": 72}, "buy")
    check("同快照缓存", "hit" in r2["cache"], r2["cache"])
    # 新快照：openrouter 处于冷却，应 skipped 而非硬闯
    r3 = L.consult({"ts_code": "000002.SZ"}, "hold")
    orr = [m for m in r3["models"] if m["provider"] == "openrouter"][0]
    check("429后冷却不硬闯", orr["status"] == "skipped" and "冷却" in orr["error"], str(orr))
finally:
    L.urllib.request.urlopen = _orig
    for k in ("GROQ_API_KEY", "COHERE_API_KEY", "OPENROUTER_API_KEY"):
        os.environ.pop(k, None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
