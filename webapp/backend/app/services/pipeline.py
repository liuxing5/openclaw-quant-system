# -*- coding: utf-8 -*-
"""串联融合流水线（2026-12-26 用户拍板）：不是参数拼凑，是串联分工。

雷达出 10 候选（筛选器）→ 环境定性定总仓上限（退潮只观察）
→ 博主共振只做情绪校验（一致不加仓、背离降级提示、无数据明示）
→ 事后回填 d1/d2/d3 记账当裁判 → 试错记账 + DSR 运气门槛判正期望。

红线：无策略被证明正期望前，本面板只给仓位上限与校验结论，
不给个股买卖点、不跟单、不调权重凑胜率。数据缺哪块明示哪块。
"""
from __future__ import annotations

import math
from datetime import datetime
from statistics import NormalDist

from ..cache import ttl_cache
from ..db import execute, query, scalar
from . import blogger, radar

_NORM = NormalDist()

# 环境状态 → 总仓上限（与 radar._STATE_ADVICE 文案一致，数字在此显式化）
POSITION_CAP = {"偏强": 0.7, "震荡": 0.5, "偏弱": 0.3, "退潮": 0.0}

# 试错记账种子：2026-12-25 回测审计已试变体的保守下限
# （32 预设 + 漏斗 + 通用八步 + 杨永兴 + LLM多源 + 主升浪 + 回调 + Kronos 等）。
# 真实试错只多不少；此后每试一个新变体/参数组必须登记 +1，门槛随之抬高。
_SEED_TRIALS = 40
_SEED_NOTE = "2026-12-25 审计已试变体保守下限（32预设+漏斗+八步+杨永兴+LLM+主升浪+回调+Kronos等）"


def _ensure_ledger() -> None:
    execute(
        "CREATE TABLE IF NOT EXISTS app_trial_ledger ("
        " id SERIAL PRIMARY KEY, name TEXT NOT NULL, note TEXT,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    n = scalar("SELECT COUNT(*) FROM app_trial_ledger")
    if not n:
        execute("INSERT INTO app_trial_ledger (name, note) VALUES (%s, %s)",
                ("历史试错种子", _SEED_NOTE))
        # 种子代表 _SEED_TRIALS 次历史试错，补齐占位行使计数真实
        for i in range(_SEED_TRIALS - 1):
            execute("INSERT INTO app_trial_ledger (name, note) VALUES (%s, %s)",
                    (f"历史试错#{i + 2}", "种子占位，见首行说明"))


def trial_count() -> int:
    try:
        _ensure_ledger()
        return int(scalar("SELECT COUNT(*) FROM app_trial_ledger") or _SEED_TRIALS)
    except Exception:  # noqa: BLE001 DB 不可用时用种子下限，不假装更低
        return _SEED_TRIALS


def register_trial(name: str, note: str = "") -> dict:
    """登记一次新试错（新策略变体/参数组/离场规则），DSR 门槛随之抬高。"""
    _ensure_ledger()
    execute("INSERT INTO app_trial_ledger (name, note) VALUES (%s, %s)",
            (name[:120], note[:300]))
    return {"ok": True, "trials": trial_count()}


def dsr_gate(returns: list[float], trials: int) -> dict:
    """Deflated Sharpe 近似门槛（Bailey & López de Prado 思路，iid 假设）。

    SR0 = N 次试错下纯运气期望最大 Sharpe ≈ sqrt(2 ln N / T)；
    DSR = Φ((SR-SR0)·sqrt(T-1) / sqrt(1-γ3·SR+(γ4-1)/4·SR²))。
    DSR>0.95 才算过运气门槛；样本 <385 只次（胜率 ±5pp 所需）只报数不判过。
    """
    xs = [x for x in returns if x is not None and math.isfinite(x)]
    n = len(xs)
    if n < 10:
        return {"n": n, "trials": trials, "verdict": "样本不足，不判定",
                "mean": None, "t": None, "dsr": None, "sr0": None}
    mean = sum(xs) / n
    var = sum((x - mean) ** 2 for x in xs) / (n - 1)
    sd = math.sqrt(var) if var > 0 else 0.0
    if sd == 0:
        return {"n": n, "trials": trials, "verdict": "收益方差为零，数据异常不判定",
                "mean": mean, "t": None, "dsr": None, "sr0": None}
    sr = mean / sd
    t = sr * math.sqrt(n)
    skew = sum(((x - mean) / sd) ** 3 for x in xs) / n
    kurt = sum(((x - mean) / sd) ** 4 for x in xs) / n
    sr0 = math.sqrt(2 * math.log(max(trials, 2)) / n)
    denom = math.sqrt(max(1e-9, 1 - skew * sr + (kurt - 1) / 4 * sr * sr))
    dsr = _NORM.cdf((sr - sr0) * math.sqrt(n - 1) / denom)
    if n < 385:
        verdict = f"样本 {n} < 385，只报数不判正期望"
    elif dsr > 0.95:
        verdict = "过 DSR 运气门槛（仍需前向样本持续确认）"
    else:
        verdict = "未过 DSR 运气门槛，不宣称正期望"
    return {"n": n, "trials": trials, "mean": round(mean, 5), "sd": round(sd, 5),
            "sharpe_per_trade": round(sr, 4), "t": round(t, 2),
            "sr0_luck": round(sr0, 4), "dsr": round(dsr, 4), "verdict": verdict,
            "note": "DSR 为 iid 近似；试错数取记账下限，真实门槛只高不低"}


def _pooled_returns() -> dict:
    """观察池全部已回填 d1/d2/d3 收益序列（entry ok，扣成本口径同回填）。"""
    out = {"d1": [], "d2": [], "d3": []}
    try:
        rows = query(
            "SELECT d1_ret, d2_ret, d3_ret FROM app_radar_candidates "
            "WHERE in_watch AND entry_status = 'ok' AND stage = 'final'")
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        for k in out:
            v = r.get(f"{k}_ret")
            if v is not None:
                out[k].append(float(v))
    return out


def _resonance_check(watch: list[dict]) -> tuple[dict, dict]:
    """博主共振情绪校验：逐候选对表 + 全局温度。只校验不加仓。"""
    res = blogger.resonance(limit=50)
    by_code = {r["code"]: r for r in res.get("rows") or []}
    checks = {}
    for w in watch:
        code = str(w.get("ts_code") or "")[:6]
        r = by_code.get(code)
        if not r:
            checks[code] = {"state": "无博主动作", "buy_weight": 0, "sell_weight": 0}
        elif r["sell_weight"] > r["buy_weight"]:
            checks[code] = {"state": "背离：博主卖出占优，降级提示",
                            "buy_weight": r["buy_weight"], "sell_weight": r["sell_weight"]}
        elif r["buy_weight"] > 0:
            checks[code] = {"state": "一致：博主买入占优（只校验，不加仓）",
                            "buy_weight": r["buy_weight"], "sell_weight": r["sell_weight"]}
        else:
            checks[code] = {"state": "有动作但权重为零（审计降权）",
                            "buy_weight": 0, "sell_weight": 0}
    buy_total = sum(r["buy_weight"] for r in by_code.values())
    sell_total = sum(r["sell_weight"] for r in by_code.values())
    temp = {"ok": bool(res.get("ok")), "asof": res.get("asof"),
            "trade_date": res.get("trade_date"),
            "buy_weight": round(buy_total, 2), "sell_weight": round(sell_total, 2),
            "note": res.get("note") or "共振只当情绪温度计，不跟单"}
    return checks, temp


@ttl_cache(120)
def pipeline() -> dict:
    home = radar.radar_home(stage="auto")
    env = home.get("market") or {}
    state = env.get("state") or "未知"
    cap = POSITION_CAP.get(state)
    watch = home.get("watch") or []
    checks, temp = _resonance_check(watch)
    candidates = []
    for w in watch:
        code = str(w.get("ts_code") or "")[:6]
        chk = checks.get(code, {})
        if cap == 0:
            gate = "环境退潮：只观察，不开仓"
        elif "背离" in (chk.get("state") or ""):
            gate = "共振背离：降级，优先剔除"
        else:
            gate = "通过串联校验（仓位受总上限约束）"
        candidates.append({
            "rank": w.get("rank"), "ts_code": w.get("ts_code"), "name": w.get("name"),
            "score": w.get("score"), "grade": w.get("grade"),
            "resonance": chk, "gate": gate,
        })
    pooled = _pooled_returns()
    trials = trial_count()
    judge = {k: dsr_gate(v, trials) for k, v in pooled.items()}
    hist = radar.radar_history(days=30)
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "trade_date": home.get("trade_date"),
        "steps": [
            {"key": "radar", "label": "① 雷达筛选", "detail": f"观察池 {len(watch)} 只（六维评分，只当候选池）"},
            {"key": "env", "label": "② 环境定仓",
             "detail": f"{state}（{env.get('score')} 分）→ 总仓上限 "
                       f"{'暂无' if cap is None else f'{cap * 100:.0f}%'}；{env.get('position_advice') or ''}"},
            {"key": "resonance", "label": "③ 共振校验",
             "detail": f"博主加权买 {temp['buy_weight']} / 卖 {temp['sell_weight']}"
                       f"（{temp.get('trade_date') or '暂无数据'}，只校验不加仓）"},
            {"key": "judge", "label": "④ 回填裁判",
             "detail": f"d1 样本 {judge['d1']['n']}，{judge['d1']['verdict']}"},
        ],
        "env": {"state": state, "score": env.get("score"),
                "position_cap": cap, "position_advice": env.get("position_advice"),
                "risk_level": env.get("risk_level")},
        "candidates": candidates,
        "resonance_temp": temp,
        "judge": judge,
        "history_days": len(hist.get("items") or []),
        "trials": trials,
        "disclaimer": "串联融合只做筛选+定仓上限+情绪校验+事后裁判；"
                      "无策略被证明正期望，不构成投资建议，不自动实盘",
    }
