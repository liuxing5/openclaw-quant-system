# -*- coding: utf-8 -*-
"""大盘驾驶舱聚合（MVP）：一帧 JSON 供 /cockpit 页 60 秒轮询。

数据全部来自已有真实数据源，不编造：
- 广度/情绪/连板梯队/指数：盘中 live_market（腾讯全市场快照 + 日线历史）；
  非交易日/盘前/快照不可用时回退 market 日线口径的最近交易日收盘
  （与公开 overview 同源），live:false + trade_date + data_note 明示日期
- 板块主力净流入：新浪 MoneyFlow（算法估算口径，页面明示）；
  非交易日新浪返回最近交易日收盘资金流，照常展示并在 flow_note
  明示数据日期（最近交易日），不冒充当日实时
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
from . import live_market, market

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
            def _f(k):
                try: return float(r.get(k))
                except (TypeError, ValueError): return None
            out.append({"code": r.get("category"), "name": name, "pct_chg": pct,
                        "net_inflow": net, "in_amount": _f("inamount"), "out_amount": _f("outamount"),
                        "up_count": None, "down_count": None,
                        "lead_stock_name": r.get("ts_name") or "",
                        "lead_stock_symbol": r.get("ts_symbol") or "",
                        "lead_pct_chg": round((_f("ts_changeratio") or 0) * 100, 2)})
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


def _lights(br: dict, senti: dict, flows: list[dict], indexes: list[dict], live: bool = True) -> list[dict]:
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
        "basis": f"成交额{'折算' if live else ''}为 20 日均额的 {ratio:.2f} 倍" if ratio else "暂无量能对比数据",
    })
    pcts = [i.get("pct_chg") for i in indexes if i.get("pct_chg") is not None]
    up_idx = sum(1 for p in pcts if p > 0)
    lights.append({
        "key": "structure", "label": "结构",
        "level": "green" if pcts and up_idx >= len(pcts) * 0.75 else ("red" if pcts and up_idx <= len(pcts) * 0.25 else "yellow"),
        "basis": f"{len(pcts)} 个主要指数中 {up_idx} 个上涨，上涨 {br.get('up', '—')} 家 / 下跌 {br.get('down', '—')} 家" if pcts else "暂无指数数据",
    })
    return lights


def _conclusion(br: dict, senti: dict, flows: list[dict], day_label: str = "今天") -> str:
    """一句话结论：模板填真实数字，缺哪块就不写哪块，绝不编。

    非实时帧 day_label 传交易日期（如「2026-12-25」），不写「今天」冒充当日。
    """
    parts = []
    ratio = senti.get("amount_ratio")
    if ratio is not None and (not isinstance(ratio, (int, float)) or math.isnan(ratio)):
        ratio = None
    amount = br.get("amount")
    if amount:
        vol = "放量" if (ratio or 0) >= 1.1 else ("缩量" if ratio is not None and ratio < 0.85 else "量能平稳")
        parts.append(f"{day_label}{vol}，成交 {amount/1e12:.2f} 万亿" if amount >= 1e12 else f"{day_label}{vol}，成交 {amount/1e8:.0f} 亿")
    top_in = max((f for f in flows if f["net_inflow"] > 0), key=lambda f: f["net_inflow"], default=None)
    top_out = min((f for f in flows if f["net_inflow"] < 0), key=lambda f: f["net_inflow"], default=None)
    if top_in:
        parts.append(f"钱主要往{top_in['name']}跑（净流入 {top_in['net_inflow']/1e8:.0f} 亿，估算）")
    if top_out:
        parts.append(f"{top_out['name']}被抽血 {-top_out['net_inflow']/1e8:.0f} 亿")
    if senti.get("score") is not None:
        parts.append(f"情绪{senti.get('level') or ''}（{senti['score']} 分），涨停 {br.get('limit_up', '—')} 家、跌停 {br.get('limit_down', '—')} 家")
    return "；".join(parts) + "。" if parts else "数据暂无，稍后自动重试。"



def _verdict(br: dict, senti: dict, flows: list[dict]) -> dict:
    """今日定性：规则透明、只用帧内真实数字，依据随定性返回。"""
    score = senti.get("score")
    lu, ld = br.get("limit_up") or 0, br.get("limit_down") or 0
    up_ratio = br.get("up_ratio")
    inflow = sum(f["net_inflow"] for f in flows if f["net_inflow"] > 0)
    outflow = sum(-f["net_inflow"] for f in flows if f["net_inflow"] < 0)
    if score is None and not br:
        return {"label": "数据暂无", "tone": "flat", "basis": "行情源暂不可用"}
    if ld >= max(30, lu * 2) and (score or 0) < 50:
        label, tone = "退潮防守", "cold"
    elif (score or 0) >= 65 and (up_ratio or 0) >= 0.6 and inflow >= outflow:
        label, tone = "进攻", "hot"
    elif (score or 0) >= 55 and (up_ratio or 0) >= 0.5:
        label, tone = "偏暖轮动", "warm"
    elif (score or 0) < 40 or (up_ratio is not None and up_ratio < 0.3):
        label, tone = "弱势观望", "cold"
    else:
        label, tone = "震荡分化", "flat"
    basis = (f"情绪 {score} 分 · 涨停 {lu} / 跌停 {ld} · 上涨占比 "
             f"{(up_ratio * 100):.0f}%" if up_ratio is not None else f"情绪 {score} 分")
    if flows:
        basis += f" · 板块净流入 {inflow/1e8:.0f}亿 / 净流出 {outflow/1e8:.0f}亿（估算）"
    return {"label": label, "tone": tone, "basis": basis}


def _finite(v):
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None

def _run_tasks(tasks: dict) -> tuple[dict, list[str]]:
    results: dict[str, object] = {}
    degraded: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {k: pool.submit(_safe, fn) for k, fn in tasks.items()}
        for k, fut in futures.items():
            results[k] = fut.result()
            if results[k] is None:
                degraded.append(k)
    return results, degraded


def _assemble(results: dict, degraded: list[str], *, live: bool,
              trade_date, data_note: str, flow_note: str) -> dict:
    br = results.get("breadth") or {}
    senti = results.get("sentiment") or {}
    flows = results.get("flows") or []
    indexes = results.get("indexes") or []
    ladder = results.get("ladder") or {}
    return {
        "live": live, "scope": SCOPE,
        "as_of": (br.get("as_of") or senti.get("as_of")) if live else None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "trade_date": trade_date or br.get("trade_date"),
        "data_note": data_note,
        "conclusion": _conclusion(br, senti, flows,
                                  day_label="今天" if live else f"{trade_date} "),
        "verdict": _verdict(br, senti, flows),
        "lights": _lights(br, senti, flows, indexes, live=live),
        "breadth": {k: br.get(k) for k in ("up", "down", "flat", "limit_up", "limit_down",
                                            "broken", "touched", "seal_rate", "amount", "up_ratio", "total",
                                            "histogram")} or None,
        "sentiment": ({**{k: senti.get(k) for k in ("score", "level", "hint", "dims", "amount_today")},
                       "amount_avg20": _finite(senti.get("amount_avg20")) or None,
                       "amount_ratio": _finite(senti.get("amount_ratio"))} if senti else None),
        "ladder": {"max_streak": ladder.get("max_streak"), "limit_up": ladder.get("limit_up"),
                   "tiers": [{"streak": t.get("streak"), "count": t.get("count")} for t in (ladder.get("tiers") or [])]},
        # curve = 近 30 日收盘价（日线真实值；实时帧末点为今日实时价），前端标注口径
        "indexes": [{"name": i.get("name"), "pct_chg": i.get("pct_chg"), "close": i.get("close"),
                     "curve": [c.get("close") for c in (i.get("curve") or [])
                               if _finite(c.get("close"))]} for i in indexes],
        "flows": flows,
        "heat": flows,
        "degraded": degraded,
        "flow_note": flow_note,
    }


@ttl_cache(60)
def frame() -> dict:
    if live_market.available():
        results, degraded = _run_tasks({
            "breadth": live_market.breadth,
            "sentiment": live_market.sentiment,
            "ladder": lambda: live_market.limit_ladder(detail=False),
            "indexes": live_market.indexes,
            "flows": _sina_sector_flows,
        })
        br = results.get("breadth") or {}
        return _assemble(
            results, degraded, live=True,
            trade_date=br.get("trade_date"),
            data_note=f"实时行情 {br.get('as_of') or ''}".strip(),
            flow_note="主力净流入为新浪算法估算（大单买入−大单卖出），不是真实账户数据",
        )
    # 非交易日/盘前/快照不可用：回退最近交易日日线收盘（与公开 overview 同源），
    # 不再返回空帧。资金流取新浪最近交易日收盘值并明示日期。
    day = _safe(market.latest_trade_date)
    if not day:
        return {
            "live": False, "scope": SCOPE, "as_of": None, "trade_date": None,
            "data_note": live_market.fallback_note(None),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "conclusion": "行情数据暂无，稍后自动重试。",
            "verdict": {"label": "数据暂无", "tone": "flat", "basis": "行情源暂不可用"},
            "lights": [], "breadth": None, "sentiment": None, "ladder": None,
            "indexes": [], "flows": [], "heat": [], "degraded": ["live_market", "daily_quotes"],
            "flow_note": "板块资金流暂无",
        }
    results, degraded = _run_tasks({
        "breadth": lambda: market.breadth(day),
        "sentiment": lambda: market.sentiment(day),
        "ladder": lambda: market.limit_ladder(day, detail=False),
        "indexes": lambda: market.index_overview(day),
        # 非交易日/盘前新浪 MoneyFlow 返回最近交易日收盘资金流，
        # 与本帧 trade_date（最近交易日）同日，展示并明示日期+估算口径。
        "flows": _sina_sector_flows,
    })
    return _assemble(
        results, degraded, live=False,
        trade_date=str(day),
        data_note=live_market.fallback_note(day),
        flow_note=f"非交易日/盘前，展示 {day} 收盘板块资金流（新浪算法估算，大单买入−大单卖出，不是真实账户数据）",
    )


# ---- 二期：板块→个股下钻（新浪 MoneyFlow，估算口径，流入/流出拆分） ----
import re as _re
import time as _time

_SINA_H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
           "Referer": "https://finance.sina.com.cn/"}
_SAMPLES: dict[str, list[dict]] = {}  # 个股主力净额采样曲线（自首次查看起，进程内）


def _get(url: str):
    req = urllib.request.Request(url, headers=_SINA_H)
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8", "replace") or "[]")


def _fv(r, k):
    try:
        x = float(r.get(k)); return x if x == x else None
    except (TypeError, ValueError):
        return None


def _stock_row(r: dict) -> dict | None:
    sym = str(r.get("symbol") or "")
    if not _re.fullmatch(r"(sh|sz)\d{6}", sym):
        return None
    return {"symbol": sym, "code": sym[2:], "name": r.get("name") or sym,
            "price": _fv(r, "trade"), "pct_chg": round((_fv(r, "changeratio") or 0) * 100, 2),
            "amount": _fv(r, "amount"), "in_amount": _fv(r, "inamount"),
            "out_amount": _fv(r, "outamount"), "net_inflow": _fv(r, "netamount"),
            "super_net": _fv(r, "r0_net"), "net_ratio": round((_fv(r, "ratioamount") or 0) * 100, 2)}


@ttl_cache(60)
def sector_stocks(code: str) -> dict:
    """板块内个股主力流入/流出排行。code=新浪行业 category（如 new_jrhy）。"""
    if not _re.fullmatch(r"[a-z0-9_]{2,32}", code or ""):
        return {"ok": False, "error": "板块代码不合法", "inflow": [], "outflow": []}
    base = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "MoneyFlow.ssl_bkzj_ssggzj?")
    def fetch(asc):
        q = urllib.parse.urlencode({"page": "1", "num": "15", "sort": "netamount",
                                    "asc": str(asc), "bankuai": code, "shangzhang": ""})
        rows = _get(base + q)
        return [x for x in (_stock_row(r) for r in rows if isinstance(rows, list)) if x]
    inflow = _safe(lambda: fetch(0)) or []
    outflow = _safe(lambda: fetch(1)) or []
    inflow = [x for x in inflow if (x["net_inflow"] or 0) > 0]
    outflow = [x for x in outflow if (x["net_inflow"] or 0) < 0]
    return {"ok": bool(inflow or outflow), "code": code, "inflow": inflow, "outflow": outflow,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "note": "主力流入/流出为新浪算法估算（大单口径），不是真实账户数据"}


@ttl_cache(60)
def stock_detail(symbol: str, blogger_data: dict | None = None) -> dict:
    """个股详情：分时（腾讯）+ 主力流入/流出拆分（新浪）+ 采样曲线 + 博主动作（登录后）。"""
    if not _re.fullmatch(r"(sh|sz)\d{6}", symbol or ""):
        return {"ok": False, "error": "股票代码不合法"}
    def flow():
        q = urllib.parse.urlencode({"daima": symbol})
        r = _get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                 "MoneyFlow.ssi_ssfx_flzjtj?" + q)
        if not isinstance(r, dict) or not r:
            return None
        tiers = {}
        for k, label in (("r0", "超大单"), ("r1", "大单"), ("r2", "中单"), ("r3", "小单")):
            tiers[label] = {"in": _fv(r, k + "_in"), "out": _fv(r, k + "_out")}
        main_in = sum(v["in"] or 0 for v in tiers.values() if v is not tiers["小单"])
        main_out = sum(v["out"] or 0 for v in tiers.values() if v is not tiers["小单"])
        return {"name": r.get("name"), "price": _fv(r, "trade"),
                "pct_chg": round((_fv(r, "changeratio") or 0) * 100, 2),
                "net_inflow": _fv(r, "netamount"), "in_amount": main_in, "out_amount": main_out,
                "tiers": tiers}
    def minute():
        req = urllib.request.Request(
            f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}",
            headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            d = json.loads(resp.read().decode("utf-8", "replace"))
        rows = (((d.get("data") or {}).get(symbol) or {}).get("data") or {}).get("data") or []
        pts = []
        for row in rows:
            parts = str(row).split()
            if len(parts) >= 2:
                try: pts.append({"t": parts[0], "price": float(parts[1])})
                except ValueError: pass
        return pts
    fl = _safe(flow)
    pts = _safe(minute) or []
    now = datetime.now()
    curve = []
    if fl and fl.get("net_inflow") is not None:
        buf = _SAMPLES.setdefault(symbol, [])
        if not buf or _time.time() - buf[-1]["ts"] >= 50:
            buf.append({"ts": _time.time(), "t": now.strftime("%H:%M"),
                        "net": fl["net_inflow"]})
            del buf[:-240]
        curve = [{"t": b["t"], "net": b["net"]} for b in buf]
    return {"ok": bool(fl or pts), "symbol": symbol, "flow": fl, "minute": pts,
            "flow_curve": curve,
            "flow_curve_note": "免费源不提供历史分钟资金流曲线；此曲线为本站自首次查看起每分钟采样累计净额" if len(curve) < 2 else "本站每分钟采样累计净额（自首次查看起）",
            "bloggers": blogger_data,
            "blogger_note": ("博主动作见下方（审计权重标注）" if blogger_data and blogger_data.get("actions")
                             else "该股暂无博主动作记录" if blogger_data else "博主明细需登录后查看"),
            "generated_at": now.isoformat(timespec="seconds"),
            "note": "主力流入/流出为新浪算法估算（超大单+大单+中单），不是真实账户数据"}
