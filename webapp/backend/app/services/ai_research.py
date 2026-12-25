# -*- coding: utf-8 -*-
"""多 Agent 个股会诊（可解释规则版）。

吸收外部 daily_stock_analysis 的 Technical / Intel / Risk / Skill / Decision
分层思路，但保持本地系统可复现、无外部 LLM 依赖：

- Technical：趋势、均线、量比、RSI、支撑压力
- Intel：新闻/研报/公告/LLM 多源信号
- Risk：ST、亏损、负债、估值、回撤、负面公告；高风险否决
- Skill：外部策略 YAML 思路的本地规则投影
- Decision：技术 40% + 信息 30% + 风险 30% + 技能 20% 的加权综合
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from ..db import query
from . import blogger, llm_consult, realtime, stock_analysis, strategy_skills

BUY_WORDS = ("买入", "增持", "推荐", "看多", "强烈推荐", "目标价", "上调评级", "中标", "订单", "预增")
SELL_WORDS = ("卖出", "减持", "看空", "下调评级", "预亏", "亏损", "立案", "处罚", "解禁", "诉讼", "退市", "风险提示")


def _f(v, default=None):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _signal_score(signal: str) -> float:
    return {"buy": 1.0, "strong_buy": 1.0, "hold": 0.0, "sell": -1.0, "strong_sell": -1.0}.get(signal, 0.0)


def _rsi(closes: list[float], n: int = 14) -> float | None:
    if len(closes) < n + 1:
        return None
    gains, losses = [], []
    for i in range(-n, 0):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    ag, al = sum(gains) / n, sum(losses) / n
    if al == 0:
        return 100.0
    rs = ag / al
    return round(100 - 100 / (1 + rs), 1)


def _load_context(ts_code: str):
    daily = query(
        """SELECT trade_date, open, high, low, close, pre_close, volume, amount,
                  pct_chg, turnover_rate
           FROM daily_quotes WHERE ts_code = %s ORDER BY trade_date DESC LIMIT 120""",
        (ts_code,),
    )
    daily = list(reversed(daily))
    basic = query("SELECT * FROM stock_basic_info WHERE ts_code = %s LIMIT 1", (ts_code,)) or [{}]
    fund = query(
        "SELECT * FROM stock_fundamentals WHERE ts_code = %s ORDER BY report_date DESC LIMIT 1",
        (ts_code,),
    ) or [{}]
    announcements = query(
        """SELECT title, category, publish_date, url FROM stock_announcements
           WHERE ts_code = %s ORDER BY publish_date DESC LIMIT 10""",
        (ts_code,),
    )
    recs = query(
        """SELECT source_name, recommendation_type, strength, logic_summary, pub_time, confidence
           FROM extracted_recommendations WHERE ts_code = %s
           ORDER BY pub_time DESC NULLS LAST LIMIT 10""",
        (ts_code,),
    )
    live = {}
    try:
        live = (realtime.snapshot_rows([ts_code]) or [{}])[0]
    except Exception:  # noqa: BLE001
        live = {}
    return daily, basic[0], fund[0], announcements, recs, live


def _technical(daily, live, proj):
    closes = [_f(r.get("close")) for r in daily if _f(r.get("close"))]
    highs = [_f(r.get("high")) for r in daily if _f(r.get("high"))]
    lows = [_f(r.get("low")) for r in daily if _f(r.get("low"))]
    price = _f(live.get("price")) or (closes[-1] if closes else None)
    levels = proj.get("levels") or {}
    ma5, ma10, ma20, ma60 = (_f(levels.get(k)) for k in ("ma5", "ma10", "ma20", "ma60"))
    trend = _f(proj.get("trend_score"), 50) or 50
    vr = _f(proj.get("volume_ratio"), 1) or 1
    rsi = _rsi(closes)
    alignment = bool(ma5 and ma10 and ma20 and ma5 > ma10 > ma20 and price and price > ma20)
    if alignment and trend >= 65 and vr >= 1 and not (rsi is not None and rsi >= 85):
        signal, conf = "buy", min(0.9, 0.55 + (trend - 60) / 100)
    elif price and ma20 and price < ma20:
        signal, conf = "sell", min(0.85, 0.55 + max(0, 55 - trend) / 100)
    else:
        signal, conf = "hold", 0.45
    reasons = [
        f"趋势分 {trend:.0f}，量比 {vr:.2f}",
        "均线多头排列" if alignment else "均线尚未形成多头排列",
        f"RSI(14) {rsi}" if rsi is not None else "RSI 数据不足",
    ]
    if levels.get("r1"):
        reasons.append(f"上方 R1 {levels['r1']:.2f}")
    return {
        "agent": "technical",
        "label": "技术面",
        "signal": signal,
        "confidence": round(conf, 2),
        "score": round(trend, 1),
        "reasons": reasons,
    }


def _intel(recs, announcements):
    texts = []
    pos = neg = 0
    for r in recs:
        text = " ".join(str(r.get(k) or "") for k in ("logic_summary", "recommendation_type", "source_name"))
        texts.append(text)
        pos += sum(1 for w in BUY_WORDS if w in text)
        neg += sum(1 for w in SELL_WORDS if w in text and not any(f"{n}{w}" in text for n in ("不", "未", "无", "非")))
    for a in announcements:
        text = f"{a.get('category') or ''} {a.get('title') or ''}"
        texts.append(text)
        pos += sum(1 for w in BUY_WORDS if w in text)
        neg += sum(1 for w in SELL_WORDS if w in text and not any(f"{n}{w}" in text for n in ("不", "未", "无", "非")))
    strength = sum(_f(r.get("strength"), 0) or 0 for r in recs) / max(1, len(recs))
    if not texts:
        return {
            "agent": "intel",
            "label": "信息面",
            "signal": "hold",
            "confidence": 0.2,
            "score": 50,
            "reasons": ["近期没有可用的新闻/研报/公告信号"],
            "evidence": [],
        }
    if neg > pos:
        signal, conf = "sell", min(0.85, 0.5 + neg * 0.08)
    elif pos > neg or (strength >= 3 and pos >= neg and pos > 0):
        signal, conf = "buy", min(0.85, 0.5 + pos * 0.06 + strength * 0.03)
    else:
        signal, conf = "hold", 0.4
    return {
        "agent": "intel",
        "label": "信息面",
        "signal": signal,
        "confidence": round(conf, 2),
        "score": round(max(0, min(100, 50 + (pos - neg) * 8 + strength * 5)), 1),
        "reasons": [f"近期信号 {len(texts)} 条", f"正面词 {pos} / 负面词 {neg}", f"平均推荐强度 {strength:.1f}"],
        "evidence": texts[:4],
    }


def _risk(daily, basic, fund, live, announcements, proj):
    flags = []
    if basic.get("is_st") or live.get("is_st"):
        flags.append({"severity": "high", "category": "ST", "description": "ST/*ST 风险标的"})
    profit = _f(fund.get("net_profit"))
    if profit is not None and profit < 0:
        flags.append({"severity": "high", "category": "业绩", "description": "最近报告期净利润为负"})
    debt = _f(fund.get("debt_ratio"))
    if debt is not None and debt > 70:
        flags.append({"severity": "medium", "category": "负债", "description": f"资产负债率 {debt:.1f}%"})
    pe, pb = _f(fund.get("pe_ratio")), _f(fund.get("pb_ratio"))
    if pe is not None and (pe < 0 or pe > 100):
        flags.append({"severity": "medium", "category": "估值", "description": f"PE {pe:.1f} 异常"})
    if pb is not None and pb > 10:
        flags.append({"severity": "medium", "category": "估值", "description": f"PB {pb:.1f} 偏高"})
    price = _f(live.get("price")) or ( _f(daily[-1].get("close")) if daily else None)
    high20 = _f((proj.get("levels") or {}).get("high20"))
    if price and high20 and price / high20 - 1 < -0.15:
        flags.append({"severity": "medium", "category": "技术", "description": "距 20 日高点回撤超过 15%"})
    for a in announcements:
        text = f"{a.get('category') or ''} {a.get('title') or ''}"
        bad = [w for w in ("减持", "预亏", "立案", "处罚", "解禁", "诉讼", "退市") if w in text]
        if bad:
            flags.append({"severity": "high" if any(w in text for w in ("立案", "退市", "预亏")) else "medium",
                          "category": "公告", "description": text[:80]})
    hard = any(f["severity"] == "high" for f in flags)
    mediums = sum(1 for f in flags if f["severity"] == "medium")
    return {
        "agent": "risk",
        "label": "风险面",
        "signal": "sell" if hard or mediums >= 3 else "hold",
        "confidence": 0.85 if hard else (0.75 if mediums >= 3 else (0.6 if flags else 0.55)),
        "score": max(0, 100 - sum(35 if f["severity"] == "high" else 12 for f in flags)),
        "flags": flags,
        "veto": hard,
        "reasons": [f["description"] for f in flags[:4]] or ["未发现高优先级风险标记"],
    }


def _skills(daily, basic, fund, proj, intel, risk):
    levels = proj.get("levels") or {}
    price = _f(proj.get("price"))
    ma5, ma10, ma20, ma60 = (_f(levels.get(k)) for k in ("ma5", "ma10", "ma20", "ma60"))
    vr = _f(proj.get("volume_ratio"), 1) or 1
    high20 = _f(levels.get("high20"))
    out = []

    def add(skill_id, name, ok, signal, reason):
        out.append({"skill": skill_id, "name": name, "matched": bool(ok), "signal": signal if ok else "hold",
                    "confidence": 0.7 if ok else 0.25, "reason": reason})

    add("bull_trend", "多头趋势", bool(ma5 and ma10 and ma20 and ma5 > ma10 > ma20 and price > ma20),
        "buy", "MA5>MA10>MA20 且价格站上 MA20")
    add("volume_breakout", "放量突破", bool(price and high20 and price >= high20 * 0.99 and vr >= 1.5),
        "buy", "接近/突破 20 日高且量比≥1.5")
    add("shrink_pullback", "缩量回踩", bool(price and ma20 and abs(price / ma20 - 1) <= 0.03 and vr < 1),
        "buy", "价格贴近 MA20 且缩量")
    add("bottom_volume", "底部放量", bool(ma60 and price and price < ma60 and vr >= 2 and _f(daily[-1].get("pct_chg"), 0) > 3),
        "buy", "低位放量反弹")
    add("growth_quality", "成长质量", bool((_f(fund.get("profit_yoy"), 0) or 0) > 20 and (_f(fund.get("roe"), 0) or 0) > 10),
        "buy", "利润增速>20% 且 ROE>10%")
    add("event_driven", "事件驱动", intel.get("signal") == "buy" and intel.get("score", 0) >= 55,
        "buy", "信息面出现正向事件/研报信号")
    add("risk_guard", "风险规避", not risk.get("veto") and not risk.get("flags"),
        "buy", "无高优先级风险标记")
    return out


# ---------------------------------------------------------------------------
# 融合解读：雷达六维 + 博主共振权重 + 资金流估算 + 市场情绪
# ---------------------------------------------------------------------------
def _radar_snapshot(ts_code: str) -> dict | None:
    try:
        rows = query(
            "SELECT trade_date, rk, total_score, grade, payload, entry_status, "
            "d1_ret, d3_ret, max_up_3d, max_dd_3d FROM app_radar_candidates "
            "WHERE ts_code = %s AND stage = 'final' ORDER BY trade_date DESC LIMIT 1",
            (ts_code,),
        )
    except Exception:  # noqa: BLE001 雷达表不可用时明示暂无，不拖垮会诊
        return None
    if not rows:
        return None
    r = rows[0]
    payload = r.get("payload") or {}
    return {
        "trade_date": str(r["trade_date"])[:10], "rank": r.get("rk"),
        "score": _f(r.get("total_score")), "grade": r.get("grade"),
        "grade_label": payload.get("grade_label"),
        "dims": payload.get("dims") or [],
        "risk_notes": (payload.get("risk_notes") or [])[:3],
        "entry_status": r.get("entry_status"),
        "d1_ret": _f(r.get("d1_ret")), "d3_ret": _f(r.get("d3_ret")),
    }


def _blogger_resonance(ts_code: str) -> dict:
    """只回聚合权重不回博主明细（明细为登录后内部版，见 cockpit）。"""
    code6 = ts_code.split(".")[0]
    try:
        data = blogger.for_stock(code6)
    except Exception:  # noqa: BLE001
        data = {"asof": None, "actions": []}
    actions = data.get("actions") or []

    def weighted(side):
        seen: dict[str, float] = {}
        for a in actions:
            if a.get("side") == side:
                seen[a.get("group") or a.get("key")] = max(
                    seen.get(a.get("group") or a.get("key"), 0), _f(a.get("weight"), 0) or 0)
        return len(seen), round(sum(seen.values()), 2)

    buy_n, buy_w = weighted("buy")
    sell_n, sell_w = weighted("sell")
    timing = {}
    for a in actions:
        timing[a.get("timing") or "unknown"] = timing.get(a.get("timing") or "unknown", 0) + 1
    return {
        "asof": data.get("asof"), "actions": len(actions),
        "buy_groups": buy_n, "buy_weight": buy_w,
        "sell_groups": sell_n, "sell_weight": sell_w,
        "timing": timing,
        "note": ("权重为一期审计临时值（2026-12-25）：未核实游资名降权 0.2、双号合并、零动作不计；"
                 "盘后晒单不代表事前信号；此处仅聚合，明细登录后在驾驶舱查看")
        if actions else "该股暂无博主动作记录（雷达同步未覆盖或近期无动作）",
    }


def _money_flow(ts_code: str) -> dict:
    """个股主力流入/流出（新浪算法估算口径，明示非真实账户数据）。"""
    code6, _, suffix = ts_code.partition(".")
    symbol = ("sh" if suffix == "SH" else "sz" if suffix == "SZ" else "") + code6
    note = "主力流入/流出为新浪算法估算（超大单+大单+中单），不是真实账户数据"
    if not symbol.startswith(("sh", "sz")):
        return {"available": False, "note": f"北交所标的暂无该口径资金流；{note}"}
    try:
        q = urllib.parse.urlencode({"daima": symbol})
        req = urllib.request.Request(
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "MoneyFlow.ssi_ssfx_flzjtj?" + q,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            r = json.loads(resp.read().decode("utf-8", "replace"))
        if not isinstance(r, dict) or not r:
            raise ValueError("empty")
        tiers = {}
        for k, label in (("r0", "超大单"), ("r1", "大单"), ("r2", "中单"), ("r3", "小单")):
            tiers[label] = {"in": _f(r.get(k + "_in")), "out": _f(r.get(k + "_out"))}
        main_in = sum(v["in"] or 0 for lab, v in tiers.items() if lab != "小单")
        main_out = sum(v["out"] or 0 for lab, v in tiers.items() if lab != "小单")
        return {"available": True, "source": "sina-moneyflow-estimate",
                "as_of": (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat(timespec="seconds"),
                "net_inflow": _f(r.get("netamount")),
                "in_amount": main_in, "out_amount": main_out, "tiers": tiers,
                "note": note}
    except Exception:  # noqa: BLE001
        return {"available": False, "note": f"资金流接口暂不可用，已明示缺失不编造；{note}"}


def _sentiment() -> dict:
    try:
        from . import live_market
        s = live_market.sentiment() or {}
    except Exception:  # noqa: BLE001
        s = {}
    if not s:
        return {"available": False, "note": "市场情绪暂不可用"}
    return {"available": True, "score": s.get("score"), "level": s.get("level"),
            "hint": s.get("hint"), "trade_date": s.get("trade_date"),
            "as_of": s.get("as_of"),
            "dims": [{"label": d.get("label"), "value": d.get("value")} for d in s.get("dims") or []]}


def _fusion(ts_code, decision_type, tech, risk) -> dict:
    # 四件套并行：情绪冷算与资金流外呼是主要延迟，串行会拖慢会诊卡
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_radar = pool.submit(_radar_snapshot, ts_code)
        f_reso = pool.submit(_blogger_resonance, ts_code)
        f_flow = pool.submit(_money_flow, ts_code)
        f_senti = pool.submit(_sentiment)
        radar, resonance, flow, senti = (f_radar.result(), f_reso.result(),
                                         f_flow.result(), f_senti.result())
    # 一句话小白解读：纯规则拼装（降级路径永远可用），每句都落到真实字段
    parts = []
    if radar and radar.get("score") is not None:
        parts.append(f"雷达给它 {radar['score']:.0f} 分（{radar.get('grade') or ''}级，{radar['trade_date']}）")
    else:
        parts.append("它还没进雷达候选池")
    parts.append({"buy": "技术面偏多", "sell": "技术面偏空"}.get(tech["signal"], "技术面中性"))
    if resonance["actions"]:
        if resonance["buy_weight"] > resonance["sell_weight"]:
            parts.append(f"跟踪博主买入共振权重 {resonance['buy_weight']} 高于卖出 {resonance['sell_weight']}")
        elif resonance["sell_weight"] > resonance["buy_weight"]:
            parts.append(f"跟踪博主卖出共振权重 {resonance['sell_weight']} 高于买入 {resonance['buy_weight']}")
        else:
            parts.append("跟踪博主买卖共振打平")
    else:
        parts.append("暂无博主动作")
    if flow.get("available") and flow.get("net_inflow") is not None:
        yi = flow["net_inflow"] / 1e8
        parts.append(f"主力资金估算{'净流入' if yi >= 0 else '净流出'} {abs(yi):.2f} 亿")
    if senti.get("available"):
        parts.append(f"全市场情绪「{senti.get('level')}」{senti.get('score')} 分")
    if risk.get("veto"):
        parts.append("但有高优先级风险否决，先别碰")
    one_liner = "；".join(parts) + "。"
    return {"radar": radar, "blogger_resonance": resonance, "money_flow": flow,
            "sentiment": senti, "one_liner": one_liner,
            "one_liner_basis": "规则拼装（雷达分/技术信号/博主共振权重/资金流估算/情绪分），非 LLM 生成"}


# ---------------------------------------------------------------------------
# 事后复盘归因：雷达历史快照（事前预测）vs 真实前瞻收益
# ---------------------------------------------------------------------------
def _attribution(ts_code: str) -> dict:
    try:
        rows = query(
            "SELECT trade_date, rk, total_score, grade, entry_status, entry_price, "
            "d1_ret, d3_ret, max_up_3d, max_dd_3d FROM app_radar_candidates "
            "WHERE ts_code = %s AND stage = 'final' ORDER BY trade_date DESC LIMIT 15",
            (ts_code,),
        )
    except Exception:  # noqa: BLE001
        rows = []
    items = []
    for r in rows or []:
        d3, dd, up = _f(r.get("d3_ret")), _f(r.get("max_dd_3d")), _f(r.get("max_up_3d"))
        score = _f(r.get("total_score"))
        tags = []
        if r.get("entry_status") and r["entry_status"] != "ok":
            tags.append(f"不可入场（{r['entry_status']}），预测未兑现为可交易机会")
        elif d3 is None:
            tags.append("前瞻收益未到期，暂不归因")
        else:
            if d3 > 0.03:
                tags.append("趋势延续兑现")
            elif d3 < -0.03:
                tags.append("高分失效" if (score or 0) >= 75 else "入选后走弱")
            else:
                tags.append("横盘未兑现")
            if dd is not None and dd < -0.05:
                tags.append("3 日内最大回撤超 5%，追高风险兑现")
            if up is not None and up > 0.05 and d3 <= 0:
                tags.append("冲高未守住（最高浮盈超 5% 后回落）")
        items.append({
            "trade_date": str(r["trade_date"])[:10], "rank": r.get("rk"),
            "score": score, "grade": r.get("grade"),
            "entry_status": r.get("entry_status"),
            "d1_ret": _f(r.get("d1_ret")), "d3_ret": d3,
            "max_up_3d": up, "max_dd_3d": dd, "tags": tags,
        })
    done = [i for i in items if i["d3_ret"] is not None and i["entry_status"] == "ok"]
    summary = None
    if done:
        summary = {
            "n": len(done),
            "win3": round(sum(1 for i in done if i["d3_ret"] > 0) / len(done), 3),
            "avg_d3_ret": round(sum(i["d3_ret"] for i in done) / len(done), 4),
            "note": "样本为该股近 15 次雷达入选且可入场记录；样本小，只作归因参考，不代表策略胜率",
        }
    return {"items": items, "summary": summary,
            "basis": "事前预测=雷达定稿快照评分；实际=T+1 开盘入场后收益（扣 0.25% 双边成本，与回测同口径）",
            "note": None if items else "该股无雷达历史快照，暂无可归因的事前预测记录"}


def _evidence_chain(proj, tech, intel, risk, daily, fund, announcements, recs, live) -> list[dict]:
    """每条结论引用真实字段 + 时间戳，点开可核对。"""
    last_date = str(daily[-1].get("trade_date"))[:10] if daily else None
    levels = proj.get("levels") or {}
    chain = [
        {"claim": f"技术面{ {'buy': '偏多', 'sell': '偏空'}.get(tech['signal'], '中性') }",
         "field": "trend_score / volume_ratio / MA5·MA10·MA20",
         "value": f"趋势分 {tech['score']}，量比 {proj.get('volume_ratio')}，"
                  f"MA5 {levels.get('ma5')} / MA10 {levels.get('ma10')} / MA20 {levels.get('ma20')}",
         "as_of": proj.get("volume_date") or last_date, "source": "daily_quotes 日线计算"},
        {"claim": f"推演强度分 {proj.get('strength_score')}（非概率）",
         "field": "strength_score / target / stop",
         "value": f"目标 {proj.get('target')}，止损 {proj.get('stop')}，ATR14 {proj.get('atr14')}",
         "as_of": proj.get("trade_date"), "source": "stock_analysis 量价推演"},
    ]
    if live.get("price"):
        chain.append({"claim": "现价为实时价", "field": "realtime.price",
                      "value": str(live.get("price")), "as_of": live.get("as_of"),
                      "source": "实时行情快照"})
    for a in (announcements or [])[:3]:
        chain.append({"claim": "公告证据", "field": "stock_announcements.title",
                      "value": str(a.get("title") or "")[:100],
                      "as_of": str(a.get("publish_date") or "")[:10] or None,
                      "source": a.get("category") or "公告"})
    for r in (recs or [])[:3]:
        chain.append({"claim": "研报/推荐信号", "field": "extracted_recommendations.logic_summary",
                      "value": str(r.get("logic_summary") or "")[:100],
                      "as_of": str(r.get("pub_time") or "")[:19] or None,
                      "source": r.get("source_name") or "推荐信号"})
    if fund:
        chain.append({"claim": "财务风险检查", "field": "net_profit / debt_ratio / pe_ratio / pb_ratio",
                      "value": f"净利润 {fund.get('net_profit')}，负债率 {fund.get('debt_ratio')}，"
                               f"PE {fund.get('pe_ratio')}，PB {fund.get('pb_ratio')}",
                      "as_of": str(fund.get("report_date") or "")[:10] or None,
                      "source": "stock_fundamentals 最近报告期"})
    for f in (risk.get("flags") or [])[:3]:
        chain.append({"claim": f"风险标记[{f['category']}]", "field": "risk_flags",
                      "value": f["description"], "as_of": last_date, "source": "风险规则"})
    return chain


def research(code: str, include_llm: bool = False) -> dict | None:
    ts_code = stock_analysis._norm(code)
    proj = stock_analysis.projection(ts_code)
    if not proj:
        return None
    daily, basic, fund, announcements, recs, live = _load_context(ts_code)
    tech = _technical(daily, live, proj)
    intel = _intel(recs, announcements)
    risk = _risk(daily, basic, fund, live, announcements, proj)
    yaml_ctx = {
        "price": _f(proj.get("price")),
        "ma5": _f((proj.get("levels") or {}).get("ma5")),
        "ma10": _f((proj.get("levels") or {}).get("ma10")),
        "ma20": _f((proj.get("levels") or {}).get("ma20")),
        "ma60": _f((proj.get("levels") or {}).get("ma60")),
        "high20": _f((proj.get("levels") or {}).get("high20")),
        "low20": _f((proj.get("levels") or {}).get("low20")),
        "pct_chg": _f(live.get("pct_chg")) or (_f(daily[-1].get("pct_chg")) if daily else None),
        "volume_ratio": _f(proj.get("volume_ratio"), 1),
        "news_score": _f(intel.get("score"), 50),
        "risk_veto": bool(risk.get("veto")),
        "debt_ratio": _f(fund.get("debt_ratio")),
        "profit_yoy": _f(fund.get("profit_yoy")),
        "roe": _f(fund.get("roe")),
        "pe_ratio": _f(fund.get("pe_ratio")),
        "pb_ratio": _f(fund.get("pb_ratio")),
    }
    skills = strategy_skills.evaluate_all(yaml_ctx)
    if not skills:
        skills = _skills(daily, basic, fund, proj, intel, risk)
    # 技能层居中计分：命中 buy +1 / 命中 sell -1 / 未命中 -0.3，避免只加不减的单边偏多
    skill_avg = sum(
        (1.0 if s["signal"] == "buy" else -1.0 if s["signal"] == "sell" else -0.3)
        if s.get("matched") else -0.3
        for s in skills
    ) / max(1, len(skills))
    # 权重合计 100%：技术35 / 信息25 / 风险20 / 技能20
    weighted = (
        _signal_score(tech["signal"]) * tech["confidence"] * 0.35
        + _signal_score(intel["signal"]) * intel["confidence"] * 0.25
        + _signal_score(risk["signal"]) * risk["confidence"] * 0.20
        + skill_avg * 0.20
    )
    if risk.get("veto"):
        decision = "hold"
        confidence = "低"
        advice = "存在高优先级风险，暂不参与，等待风险解除"
    elif weighted >= 0.30:
        decision = "buy"
        confidence = "高" if weighted >= 0.45 else "中"
        advice = "可纳入观察/回踩分批，严格设置止损"
    elif weighted <= -0.25:
        decision = "sell"
        confidence = "中"
        advice = "趋势或风险偏弱，反弹减仓"
    else:
        decision = "hold"
        confidence = "中"
        advice = "信号不一致，等待突破或回踩确认"
    tech_score = max(0, min(100, 50 + weighted * 50))
    limitations = []
    if daily:
        last = str(daily[-1].get("trade_date"))
        if last < date.today().isoformat():
            limitations.append(f"日线最新到 {last}")
    else:
        limitations.append("日线数据不足")
    if not recs and not announcements:
        limitations.append("近期无新闻/研报/公告证据")
    if not live.get("price"):
        limitations.append("实时价不可用，使用最新收盘价")
    fusion = _fusion(ts_code, decision, tech, risk)
    attribution = _attribution(ts_code)
    evidence_chain = _evidence_chain(proj, tech, intel, risk, daily, fund,
                                     announcements, recs, live)
    multi_model = None
    if include_llm:
        # 只发公开行情快照：评分/量价/融合字段/公告标题，不含持仓与个人信息
        radar = fusion.get("radar") or {}
        flow = fusion.get("money_flow") or {}
        senti = fusion.get("sentiment") or {}
        snapshot = {
            "ts_code": ts_code, "name": live.get("name") or proj.get("name"),
            "trade_date": proj.get("trade_date"), "price": proj.get("price"),
            "pct_chg": proj.get("pct_chg"),
            "rule_decision": decision, "rule_score": round(tech_score, 1),
            "weights": "技术35/信息25/风险20/技能20",
            "agents": [{"label": a["label"], "signal": a["signal"],
                        "confidence": a["confidence"], "reasons": a["reasons"]}
                       for a in (tech, intel, risk)],
            "trend_score": proj.get("trend_score"),
            "volume_ratio": proj.get("volume_ratio"),
            "strength_score_non_probability": proj.get("strength_score"),
            "scenarios": proj.get("scenarios"),
            "target": proj.get("target"), "stop": proj.get("stop"),
            "radar": {"score": radar.get("score"), "grade": radar.get("grade"),
                      "trade_date": radar.get("trade_date"),
                      "dims": [{"label": d.get("label"), "score": d.get("score"),
                                "max": d.get("max")} for d in radar.get("dims") or []]}
            if radar else None,
            "blogger_resonance_weights": {
                "buy": fusion["blogger_resonance"]["buy_weight"],
                "sell": fusion["blogger_resonance"]["sell_weight"]},
            "money_flow_estimate_net_yuan": flow.get("net_inflow") if flow.get("available") else None,
            "market_sentiment": {"score": senti.get("score"), "level": senti.get("level")}
            if senti.get("available") else None,
            "announcement_titles": [a.get("title") for a in announcements[:3]],
            "risk_flags": [f["description"] for f in risk.get("flags") or []],
            "data_limitations": limitations,
        }
        multi_model = llm_consult.consult(snapshot, decision)
    return {
        "ts_code": ts_code,
        "name": live.get("name") or proj.get("name") or ts_code,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "method": "deterministic-multi-agent",
        "decision": {
            "type": decision,
            "score": round(tech_score, 1),
            "confidence": confidence,
            "advice": advice,
            "weighted": round(weighted, 3),
            "veto": bool(risk.get("veto")),
            "disagreement": len({tech["signal"], intel["signal"], risk["signal"]} - {"hold"}) > 1,
            "target": None if risk.get("veto") else proj.get("target"),
            "stop": proj.get("stop"),
            "probability": None if risk.get("veto") else proj.get("probability"),
            "strength_score": None if risk.get("veto") else proj.get("strength_score"),
        },
        "agents": [tech, intel, risk],
        "skills": skills,
        "risk_flags": risk.get("flags") or [],
        "evidence": {
            "news": [r.get("logic_summary") for r in recs[:3] if r.get("logic_summary")],
            "announcements": [a.get("title") for a in announcements[:3] if a.get("title")],
        },
        "data_limitations": limitations,
        "fusion": fusion,
        "attribution": attribution,
        "evidence_chain": evidence_chain,
        "multi_model": multi_model,
        "llm_status": llm_consult.provider_status(),
        "disclaimer": "多 Agent 规则会诊 + 可选多模型交叉验证，仅用于研究，不构成投资建议。",
    }
