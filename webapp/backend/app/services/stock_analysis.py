# -*- coding: utf-8 -*-
"""个股量价推演（AI 量价推演的后端算法）。

不依赖外部 LLM：用日线 + 实时价做一套可复现的量化推演，
输出目标价、概率、路径与触发条件，前端只负责展示。

模型口径
--------
* 趋势分：50 为中性，站上/跌破 MA5/MA10/MA20/MA60 对称加减分，0~100；
* 量能：最近完整交易日成交量 / 前 5 日均量（不含该日），带方向——
  放量上涨加分、放量下跌扣分，封板缩量不作弱势；
* 阻力：枢轴 R1、20 日高点、布林上轨取最近的一个作为第一目标，
  目标价以 4×ATR14 封顶（1~3 日短线口径，T+1 当日买入不可卖）；
* 推演强度分（非概率，未做历史校准）：趋势分与带方向量能合成，并按
  目标距离（以 ATR14 为波动单位）衰减——目标越远强度越低；
* 支撑取现价下方最近一档（非最低档），止损以 ATR 限定距离；
* 盘中当日未完成日线不进指标计算（避免枢轴/均线被半根 K 线污染）。
* 三情景：强势延续 / 冲高回落 / 破位下行，互斥定义，权重归一为 100，
  权重是规则打分而非历史统计概率，页面须如实标注；
* 止损：S1、MA20、20 日低点的较低者再下浮 1%，且恒低于现价。
"""
from __future__ import annotations

import math
import statistics
from datetime import date, datetime, timedelta, timezone

from ..db import query
from . import realtime


def _f(v, default=None):
    try:
        if v is None:
            return default
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _norm(code: str) -> str:
    c = (code or "").strip().upper()
    if not c:
        return ""
    if "." in c:
        return c
    if c.startswith(("4", "8", "920")):
        return f"{c}.BJ"
    return f"{c}.SH" if c.startswith(("6", "9")) else f"{c}.SZ"


def _ma(vals: list[float], n: int) -> float | None:
    if len(vals) < n or n <= 0:
        return None
    return sum(vals[-n:]) / n


def projection(code: str, target: float | None = None) -> dict | None:
    ts_code = _norm(code)
    if not ts_code:
        return None
    rows = query(
        """
        SELECT trade_date, open, high, low, close, pre_close, volume, amount,
               pct_chg, turnover_rate
        FROM daily_quotes WHERE ts_code = %s
        ORDER BY trade_date DESC LIMIT 250
        """,
        (ts_code,),
    )
    if not rows:
        return None
    rows = list(reversed(rows))
    rows = [r for r in rows if _f(r["close"]) is not None and _f(r["high"]) is not None and _f(r["low"]) is not None]
    closes = [_f(r["close"]) for r in rows]
    highs = [_f(r["high"]) for r in rows]
    lows = [_f(r["low"]) for r in rows]
    vols = [_f(r["volume"], 0) or 0 for r in rows]
    if len(closes) < 20:
        return None

    # 盘中当日日线未完成：指标只用完整日线，现价用实时价
    bj_today = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    partial_today = False
    try:
        partial_today = str(rows[-1]["trade_date"])[:10] == bj_today.isoformat() and realtime.is_trading()
    except Exception:  # noqa: BLE001
        partial_today = False
    if partial_today and len(rows) > 25:
        rows = rows[:-1]
        closes, highs, lows = closes[:-1], highs[:-1], lows[:-1]
        vols = vols[:-1]
    live = {}
    try:
        live = (realtime.snapshot_rows([ts_code]) or [{}])[0]
    except Exception:  # noqa: BLE001
        live = {}
    last = rows[-1]
    price = _f(live.get("price")) or closes[-1]
    if not price:
        return None

    ma5, ma10, ma20, ma60 = (_ma(closes, n) for n in (5, 10, 20, 60))
    high20 = max(highs[-20:]) if highs else price
    low20 = min(lows[-20:]) if lows else price
    high60 = max(highs[-60:]) if len(highs) >= 60 else high20

    # 枢轴点（用最后一根完整日线）
    h, l, c = _f(last["high"], price), _f(last["low"], price), _f(last["close"], price)
    pivot = (h + l + c) / 3
    r1, s1 = 2 * pivot - l, 2 * pivot - h

    # 布林带
    mid = ma20 or price
    std = statistics.pstdev(closes[-20:]) if len(closes) >= 20 else 0
    boll_up, boll_low = mid + 2 * std, mid - 2 * std

    # ATR14（真实波幅，含跳空）作为波动单位，优于收盘价标准差
    trs = []
    for i in range(1, len(rows)):
        pc = closes[i - 1]
        trs.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))
    atr = sum(trs[-14:]) / len(trs[-14:]) if trs else price * 0.02
    if not atr or atr <= 0:
        atr = price * 0.02

    # 趋势分：偏离均线的距离以 ATR 归一（刚站上≠远离），排列只计一次
    score = 50.0
    for ma, pts in ((ma5, 10), (ma10, 10), (ma20, 12), (ma60, 8)):
        if ma:
            score += pts * math.tanh((price - ma) / atr)
    if ma5 and ma10 and ma20:
        score += 10 if ma5 > ma10 > ma20 else (-10 if ma5 < ma10 < ma20 else 0)
    trend_score = max(0.0, min(100.0, score))
    momentum_5d = (closes[-1] / closes[-6] - 1) * 100 if len(closes) >= 6 and closes[-6] else None

    avg5 = sum(vols[-6:-1]) / 5 if len(vols) >= 6 else (sum(vols) / len(vols) if vols else 0)
    volume_ratio = (vols[-1] / avg5) if avg5 else 1.0
    # 量能方向：最近完整日涨跌决定放量是确认还是派发；涨停封板缩量不扣分
    last_pct = _f(last.get("pct_chg"))
    if last_pct is None and _f(last.get("pre_close")):
        last_pct = (closes[-1] / _f(last["pre_close"]) - 1) * 100
    sealed_limit_up = bool(last_pct is not None and last_pct >= 9.5 and volume_ratio < 0.8)
    vol_dir = 1.0 if (last_pct or 0) > 0 else (-1.0 if (last_pct or 0) < 0 else 0.0)
    if sealed_limit_up:
        vol_dir = 0.5
    volume_signal = vol_dir * (min(volume_ratio, 3) - 1)

    # 目标价：用户给定优先；否则取 R1 / 20 日高点 / 布林上轨中最近的「上方」阻力
    resistances = [x for x in (r1, high20, boll_up, high60) if x and x > price * 1.01]
    default_target = min(resistances) * 1.005 if resistances else price * 1.08
    target_price = _f(target) or default_target
    if target_price <= price:
        target_price = price * 1.05
    if not _f(target):  # 默认目标封顶 4×ATR，避免远阻力给出不切实际的空间
        target_price = min(target_price, price + 4 * atr)

    # 推演强度分：趋势+量能，并按目标距离（波动单位）衰减；不是校准概率
    dist_units = max(0.0, (target_price - price) / atr)
    strength = 50 + (trend_score - 50) * 0.6 + volume_signal * 6 - dist_units * 4
    strength = max(5, min(92, round(strength)))
    prob = strength  # 兼容旧字段名；前端展示为「推演强度分」

    below = [x for x in (s1, ma20, low20, boll_low) if x and x < price]
    support = max(below) if below else price - atr  # 最近支撑，非最低档
    stop = support * 0.99
    stop = max(stop, price - 2.5 * atr)   # 距离过远的止损无短线意义
    stop = min(stop, price - 0.8 * atr)   # 贴太近会被正常波动扫掉
    if stop >= price:
        stop = price * 0.97
    upside = (target_price / price - 1) * 100
    downside = (stop / price - 1) * 100

    # 路径价格升序、强度沿路径单调递减；R1 已在现价下方则标注已突破
    if r1 > price:
        mid_strength = max(prob, min(95, prob + 8))
        path = [
            {"label": "当前", "price": round(price, 2), "prob": 100, "note": "实时/最新收盘价"},
            {"label": "突破 R1", "price": round(r1, 2), "prob": mid_strength, "note": "放量站上枢轴阻力"},
            {"label": "目标价", "price": round(target_price, 2), "prob": prob, "note": f"较现价 {upside:+.2f}%"},
        ]
    else:
        path = [
            {"label": "当前（已站上 R1）", "price": round(price, 2), "prob": 100, "note": f"R1 {r1:.2f} 已突破"},
            {"label": "目标价", "price": round(target_price, 2), "prob": prob, "note": f"较现价 {upside:+.2f}%"},
        ]
    # 三情景（互斥）：强势延续=站稳R1冲目标；冲高回落=未破目标回落MA20上方；
    # 破位下行=收盘跌破MA20/止损。权重由强度分派生并归一，非历史概率。
    w_up = max(5, strength - 10)
    w_down = max(5, round((100 - trend_score) * 0.45 + (12 if price < (ma20 or price) else 0)
                           + (8 if volume_signal < -0.5 else 0)))
    w_mid = max(5, 100 - w_up - w_down)
    mid_target = ma20 if (ma20 and ma20 < price) else support
    _tot = w_up + w_mid + w_down
    scenarios = [
        {"name": "强势延续", "weight": round(w_up / _tot * 100), "condition": f"收盘站上 R1 {r1:.2f} 且量 > 5 日均量 1.2 倍", "target": round(target_price, 2)},
        {"name": "冲高回落", "weight": round(w_mid / _tot * 100), "condition": f"冲高未破目标、回落但收盘守住 MA20 {ma20:.2f}" if ma20 else "冲高回落、守住支撑", "target": round(mid_target, 2) if mid_target else None},
        {"name": "破位下行", "weight": 0, "condition": f"收盘跌破止损位 {stop:.2f}", "target": round(stop, 2)},
    ]
    scenarios[2]["weight"] = 100 - scenarios[0]["weight"] - scenarios[1]["weight"]
    triggers = []
    if r1:
        triggers.append(
            {
                "condition": f"收盘价站上 R1 {r1:.2f} 且成交量 > 5 日均量 1.2 倍",
                "action": "确认突破，可按计划仓位跟进",
                "tone": "up", "status": "已触发" if price >= r1 else "未触发",
            }
        )
    if ma20:
        triggers.append(
            {
                "condition": f"收盘价跌破 MA20 {ma20:.2f}",
                "action": "趋势转弱，减仓/离场",
                "tone": "down", "status": "已触发" if price < ma20 else "未触发",
            }
        )
    triggers.append(
        {
            "condition": f"跌破止损位 {stop:.2f}",
            "action": f"严格止损（距现价 {downside:.2f}%）",
            "tone": "down", "status": "已触发" if price <= stop else "未触发",
        }
    )

    return {
        "ts_code": ts_code,
        "name": live.get("name") or ts_code,
        "trade_date": str(last["trade_date"]),
        "as_of": live.get("as_of"),
        "price": round(price, 2),
        "pct_chg": _f(live.get("pct_chg")),
        "target": round(target_price, 2),
        "upside_pct": round(upside, 2),
        "probability": prob,
        "strength_score": strength,
        "strength_label": "推演强度分（规则打分，非历史校准概率）",
        "scenarios": scenarios,
        "stop": round(stop, 2),
        "downside_pct": round(downside, 2),
        "trend_score": round(trend_score, 1),
        "volume_ratio": round(volume_ratio, 2),
        "volume_date": str(last["trade_date"]),
        "volume_signal": round(volume_signal, 2),
        "atr14": round(atr, 3),
        "momentum_5d_pct": round(momentum_5d, 2) if momentum_5d is not None else None,
        "support": round(support, 2),
        "horizon": "1~3 个交易日（T+1：当日买入次日才可卖）",
        "data_note": ("盘中：指标基于上一完整交易日，现价为实时价" if partial_today
                      else f"指标与量能基于 {str(last['trade_date'])} 完整日线"),
        "levels": {
            "pivot": round(pivot, 2),
            "r1": round(r1, 2),
            "s1": round(s1, 2),
            "high20": round(high20, 2),
            "low20": round(low20, 2),
            "high60": round(high60, 2),
            "ma5": round(ma5, 2) if ma5 else None,
            "ma10": round(ma10, 2) if ma10 else None,
            "ma20": round(ma20, 2) if ma20 else None,
            "ma60": round(ma60, 2) if ma60 else None,
            "boll_up": round(boll_up, 2),
            "boll_low": round(boll_low, 2),
        },
        "path": path,
        "triggers": triggers,
        "basis": {
            "ma5": round(ma5, 2) if ma5 else None,
            "ma20": round(ma20, 2) if ma20 else None,
            "ma60": round(ma60, 2) if ma60 else None,
            "volume_ratio": round(volume_ratio, 2),
            "trend_score": round(trend_score, 1),
        },
        "disclaimer": "由本地量化引擎按均线/量价/枢轴推演，仅供研究参考，不构成投资建议。",
    }


def hot_today(limit: int = 6) -> dict:
    """今日市场焦点：当日实时成交额排行（每日最新），日线库仅作兜底。

    日线落库通常滞后一个交易日，用它排行会把昨日冒充今日；实时池
    （live_market）含当日成交额/涨跌幅，优先使用并明示数据日。
    """
    bj_now = datetime.now(timezone.utc) + timedelta(hours=8)
    bj_today = bj_now.date()
    items: list[dict] = []
    basis = "当日成交额排行（实时行情）"
    try:
        from . import live_market
        rows = live_market.rankings("amount", limit=max(1, min(limit, 20))) or []
        items = [{
            "code": str(r["ts_code"]).split(".")[0], "ts_code": r["ts_code"],
            "name": r.get("name") or r["ts_code"], "close": _f(r.get("close")),
            "pct_chg": _f(r.get("pct_chg")), "amount": _f(r.get("amount")),
            "turnover_rate": _f(r.get("turnover_rate")),
        } for r in rows]
    except Exception:  # noqa: BLE001
        items = []
    if items:
        return {"trade_date": bj_today.isoformat(), "is_today": True,
                "generated_at": bj_now.isoformat(timespec="seconds"),
                "basis": basis, "items": items}
    rows = query(
        """
        SELECT dq.ts_code, sb.stock_name, dq.trade_date, dq.close, dq.pct_chg,
               dq.amount, dq.turnover_rate
        FROM daily_quotes dq
        LEFT JOIN stock_basic_info sb ON sb.ts_code = dq.ts_code
        WHERE dq.trade_date = (SELECT MAX(trade_date) FROM daily_quotes)
          AND dq.amount IS NOT NULL
        ORDER BY dq.amount DESC LIMIT %s
        """,
        (max(1, min(limit, 20)),),
    ) or []
    trade_date = str(rows[0]["trade_date"])[:10] if rows else None
    return {
        "trade_date": trade_date,
        "is_today": trade_date == bj_today.isoformat(),
        "generated_at": bj_now.isoformat(timespec="seconds"),
        "basis": "最新交易日成交额排行（日线兜底）",
        "items": [{
            "code": str(r["ts_code"]).split(".")[0], "ts_code": r["ts_code"],
            "name": r.get("stock_name") or r["ts_code"], "close": _f(r.get("close")),
            "pct_chg": _f(r.get("pct_chg")), "amount": _f(r.get("amount")),
            "turnover_rate": _f(r.get("turnover_rate")),
        } for r in rows],
    }
