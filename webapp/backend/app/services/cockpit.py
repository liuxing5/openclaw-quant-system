# -*- coding: utf-8 -*-
"""大盘驾驶舱聚合（MVP）：一帧 JSON 供 /cockpit 页 60 秒轮询。

数据全部来自已有真实数据源，不编造：
- 广度/情绪/连板梯队/指数：live_market（腾讯全市场快照 + 日线历史）
- 板块主力净流入：live_market.boards_page（东财 push2 f62，算法估算口径，页面明示）
任一板块失败返回 None/空并在 degraded 列表明示，前端显示「暂无」与数据时间，
绝不拿旧数据冒充实时、绝不新旧混拼。口径：沪深两市，不含北交所。
"""
from __future__ import annotations

import concurrent.futures
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime

from ..cache import ttl_cache
from . import live_market

SCOPE = "沪深两市口径（主板/创业板/科创板），不含北交所"


def _safe(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001 单块失败只降级该块
        return None


def _sina_sector_flows() -> list[dict]:
    """新浪行业资金流（fenlei=0）：净流入前15+净流出前10，netamount 单位元，估算口径。"""
    out, seen = [], set()
    for asc, num in ((0, 15), (1, 10)):
        params = {"page": "1", "num": str(num), "sort": "netamount", "asc": str(asc), "fenlei": "0"}
        url = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               "MoneyFlow.ssl_bkzj_bk?" + urllib.parse.urlencode(params))
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Referer": "https://finance.sina.com.cn/"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            rows = json.loads(resp.read().decode("utf-8", "replace") or "[]")
        for r in rows if isinstance(rows, list) else []:
            name = r.get("name")
            if not name or name in seen:
                continue
            seen.add(name)
            try:
                net = float(r.get("netamount"))
                pct = round(float(r.get("avg_changeratio") or 0) * 100, 2)
            except (TypeError, ValueError):
                continue
            out.append({"code": r.get("category"), "name": name, "pct_chg": pct,
                        "net_inflow": net, "up_count": None, "down_count": None,
                        "lead_stock_name": r.get("ts_name") or ""})
    if not out:
        raise ValueError("sina sector flow empty")
    return out


def _flows(board_type: str) -> list[dict]:
    """板块资金流：净流入榜前 15 + 净流出榜前 10（东财 f62 估算口径）。"""
    top = live_market.boards_page(board_type, "net_inflow", 15, 0)
    items = list(top.get("items") or [])
    total = int(top.get("total") or 0)
    if total > 15:
        tail = live_market.boards_page(board_type, "net_inflow", 10, max(0, total - 10))
        seen = {i.get("code") for i in items}
        items += [i for i in (tail.get("items") or []) if i.get("code") not in seen]
    out = []
    for i in items:
        if i.get("net_inflow") is None:
            continue
        out.append({
            "code": i.get("code"), "name": i.get("name"),
            "pct_chg": i.get("pct_chg"), "net_inflow": i.get("net_inflow"),
            "up_count": i.get("up_count"), "down_count": i.get("down_count"),
            "lead_stock_name": i.get("lead_stock_name") or "",
        })
    return out


def _heat(board_type: str) -> list[dict]:
    """板块热力：涨幅榜前 30（面积权重用成分股数，颜色用涨跌幅）。"""
    page = live_market.boards_page(board_type, "pct_chg_desc", 30, 0)
    return [{
        "code": i.get("code"), "name": i.get("name"), "pct_chg": i.get("pct_chg"),
        "net_inflow": i.get("net_inflow"),
        "stock_count": i.get("stock_count") or ((i.get("up_count") or 0) + (i.get("down_count") or 0)) or None,
    } for i in (page.get("items") or [])]


def _lights(br: dict, senti: dict, flows: list[dict], indexes: list[dict]) -> list[dict]:
    """四盏灯：资金/情绪/量能/结构。green=健康 yellow=中性 red=风险，依据数字随灯返回。"""
    lights = []
    inflow = sum(f["net_inflow"] for f in flows if f["net_inflow"] > 0)
    outflow = sum(-f["net_inflow"] for f in flows if f["net_inflow"] < 0)
    net = inflow - outflow
    lights.append({
        "key": "fund", "label": "资金",
        "level": "green" if net > 0 else ("red" if outflow > inflow * 1.5 else "yellow"),
        "basis": f"板块主力净流入合计 {inflow/1e8:.0f} 亿、净流出合计 {outflow/1e8:.0f} 亿（估算口径）" if flows else "暂无板块资金流数据",
    })
    score = senti.get("score")
    lights.append({
        "key": "sentiment", "label": "情绪",
        "level": "green" if (score or 0) >= 60 else ("red" if score is not None and score < 35 else "yellow"),
        "basis": f"情绪分 {score}（{senti.get('level') or '—'}），涨停 {br.get('limit_up', '—')} 家、跌停 {br.get('limit_down', '—')} 家" if score is not None else "暂无情绪数据",
    })
    ratio = senti.get("amount_ratio")
    if ratio is not None and (not isinstance(ratio, (int, float)) or math.isnan(ratio)):
        ratio = None
    lights.append({
        "key": "volume", "label": "量能",
        "level": "green" if (ratio or 0) >= 1.1 else ("red" if ratio is not None and ratio < 0.7 else "yellow"),
        "basis": f"成交额折算为 20 日均额的 {ratio:.2f} 倍" if ratio else "暂无量能对比数据",
    })
    pcts = [i.get("pct_chg") for i in indexes if i.get("pct_chg") is not None]
    up_idx = sum(1 for p in pcts if p > 0)
    lights.append({
        "key": "structure", "label": "结构",
        "level": "green" if pcts and up_idx >= len(pcts) * 0.75 else ("red" if pcts and up_idx <= len(pcts) * 0.25 else "yellow"),
        "basis": f"{len(pcts)} 个主要指数中 {up_idx} 个上涨，上涨 {br.get('up', '—')} 家 / 下跌 {br.get('down', '—')} 家" if pcts else "暂无指数数据",
    })
    return lights


def _conclusion(br: dict, senti: dict, flows: list[dict]) -> str:
    """一句话结论：模板填真实数字，缺哪块就不写哪块，绝不编。"""
    parts = []
    ratio = senti.get("amount_ratio")
    if ratio is not None and (not isinstance(ratio, (int, float)) or math.isnan(ratio)):
        ratio = None
    amount = br.get("amount")
    if amount:
        vol = "放量" if (ratio or 0) >= 1.1 else ("缩量" if ratio is not None and ratio < 0.85 else "量能平稳")
        parts.append(f"今天{vol}，成交 {amount/1e12:.2f} 万亿" if amount >= 1e12 else f"今天{vol}，成交 {amount/1e8:.0f} 亿")
    top_in = max((f for f in flows if f["net_inflow"] > 0), key=lambda f: f["net_inflow"], default=None)
    top_out = min((f for f in flows if f["net_inflow"] < 0), key=lambda f: f["net_inflow"], default=None)
    if top_in:
        parts.append(f"钱主要往{top_in['name']}跑（净流入 {top_in['net_inflow']/1e8:.0f} 亿，估算）")
    if top_out:
        parts.append(f"{top_out['name']}被抽血 {-top_out['net_inflow']/1e8:.0f} 亿")
    if senti.get("score") is not None:
        parts.append(f"情绪{senti.get('level') or ''}（{senti['score']} 分），涨停 {br.get('limit_up', '—')} 家、跌停 {br.get('limit_down', '—')} 家")
    return "；".join(parts) + "。" if parts else "数据暂无，稍后自动重试。"


@ttl_cache(60)
def frame() -> dict:
    degraded: list[str] = []
    if not live_market.available():
        return {
            "live": False, "scope": SCOPE, "as_of": None,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "conclusion": "实时行情暂不可用，稍后自动重试。",
            "lights": [], "breadth": None, "sentiment": None, "ladder": None,
            "indexes": [], "flows": [], "heat": [], "degraded": ["live_market"],
        }
    tasks = {
        "breadth": live_market.breadth,
        "sentiment": live_market.sentiment,
        "ladder": lambda: live_market.limit_ladder(detail=False),
        "indexes": live_market.indexes,
        "flows": _sina_sector_flows,
        "heat": _sina_sector_flows,
    }
    results: dict[str, object] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {k: pool.submit(_safe, fn) for k, fn in tasks.items()}
        for k, fut in futures.items():
            results[k] = fut.result()
            if results[k] is None:
                degraded.append(k)
    br = results.get("breadth") or {}
    senti = results.get("sentiment") or {}
    flows = results.get("flows") or []
    indexes = results.get("indexes") or []
    ladder = results.get("ladder") or {}
    return {
        "live": True, "scope": SCOPE,
        "as_of": br.get("as_of") or senti.get("as_of"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "trade_date": br.get("trade_date"),
        "conclusion": _conclusion(br, senti, flows),
        "lights": _lights(br, senti, flows, indexes),
        "breadth": {k: br.get(k) for k in ("up", "down", "flat", "limit_up", "limit_down",
                                            "broken", "touched", "seal_rate", "amount", "up_ratio", "total")} or None,
        "sentiment": {k: senti.get(k) for k in ("score", "level", "hint", "dims",
                                                "amount_today", "amount_avg20", "amount_ratio")} or None,
        "ladder": {"max_streak": ladder.get("max_streak"), "limit_up": ladder.get("limit_up"),
                   "tiers": [{"streak": t.get("streak"), "count": t.get("count")} for t in (ladder.get("tiers") or [])]},
        "indexes": [{"name": i.get("name"), "pct_chg": i.get("pct_chg"), "close": i.get("close")} for i in indexes],
        "flows": flows,
        "heat": results.get("heat") or [],
        "degraded": degraded,
        "flow_note": "主力净流入为新浪算法估算（大单买入−大单卖出），不是真实账户数据",
    }
