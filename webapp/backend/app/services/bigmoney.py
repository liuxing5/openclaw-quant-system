# -*- coding: utf-8 -*-
"""盘中大资金异动实时监测 + 盘后龙虎榜席位对账 + 次日溢价回填。

数据源（2026-12-28 盘中实测，见面板标注）：
- 全市场快照：腾讯 qt.gtimg.cn 批量接口（live_snapshot，盘中 10 秒一轮），
  给价格/涨跌幅/成交额/量比/涨跌停价/买一卖一。两轮快照差分 = 短窗成交额增量。
- 逐笔：腾讯 ifzq getMingxi **3 秒聚合分笔**（时间/价/量(手)/金额/B买盘 S卖盘），
  与全市场快照同为 gtimg 域；2026-12-28 实测东财 push2 在 Render 出口全灭
  （tick_ok=0），故换腾讯为主源、东财 push2delay 短超时兜底。腾讯单次只回最近
  20 笔（约 60 秒），内存按笔号累积拼满 3 分钟窗口并标注实际覆盖秒数。
  不是 Level-2 真逐笔、更不是席位数据——席位盘中不公开，谁都拿不到。
- 龙虎榜：东方财富 datacenter 公开报表（盘后披露），营业部净买与当日异动对账。

规则透明、只做观察名单：已涨停标「跟不上」、涨幅过高标「风险高」，不荐股。
事件落库 app_bigmoney_events，次日用 daily_quotes 回填开/高/收溢价（扣 0.25% 成本，
与现有事后回填口径一致），样本量明示，不宣称正期望。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..cache import ttl_cache
from ..db import execute, query
from . import live_snapshot

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
       "Referer": "https://quote.eastmoney.com/"}
_TICK_URL = ("https://push2delay.eastmoney.com/api/qt/stock/details/get"
             "?secid={secid}&fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54,f55&pos=-120")
_TX_TICK_URL = "https://ifzq.gtimg.cn/appstock/app/dealinfo/getMingxi?code={symbol}"
_TX_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
          "Referer": "https://gu.qq.com/"}
_DC_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get?"

# 异动阈值（透明规则，面板同步展示）
RULES = {
    "tick_window_sec": 180,
    "net_buy_3m_min": 3_000_000,      # 3 分钟买盘净额 ≥300 万
    "big_tick_min": 1_000_000,        # 单个 3 秒聚合笔 ≥100 万算大单
    "delta_amount_min": 10_000_000,   # 快照间隔成交额增量 ≥1000 万
    "candidate_top": 24,              # 每轮抓逐笔的候选股上限（控请求量）
}
COST = 0.0025  # 双边成本，与事后回填一致

_prev: dict[str, dict] = {}
_prev_at: float = 0.0
_lock = threading.Lock()
# 腾讯分笔只回最近 20 笔（约 60 秒）：按 (code -> {笔号: tick}) 累积拼 3 分钟窗口
_tick_ring: dict[str, dict[int, dict]] = {}
_tick_err: str | None = None


def _now() -> datetime:
    # 服务器时区不保证是北京时间，交易判断/触发时间一律按 Asia/Shanghai
    return datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)


def _is_trading(now: datetime | None = None) -> bool:
    now = now or _now()
    if now.weekday() >= 5:
        return False
    t = now.hour * 60 + now.minute
    return (9 * 60 + 25) <= t <= (11 * 60 + 30) or (13 * 60) <= t <= (15 * 60)


def _secid(ts_code: str) -> str:
    pure, _, ex = ts_code.partition(".")
    return f"{'1' if ex.upper() == 'SH' else '0'}.{pure}"


def _get_json(url: str, timeout: float = 8, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers=headers or _UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 域名固定
        return json.loads(resp.read().decode("utf-8", "replace"))


# ---------------------------------------------------------------------------
# 东财 3 秒聚合逐笔
# ---------------------------------------------------------------------------

def _stats_from_ticks(ticks: list[dict], started: float, source: str) -> dict | None:
    if not ticks:
        return None
    ticks.sort(key=lambda t: t["sec"])
    last_sec = ticks[-1]["sec"]
    window = [t for t in ticks if last_sec - t["sec"] <= RULES["tick_window_sec"]]
    if not window:
        return None
    buy = sum(t["amount"] for t in window if t["side"] == 1)
    sell = sum(t["amount"] for t in window if t["side"] == 2)
    big_buy = sum(t["amount"] for t in window
                  if t["side"] == 1 and t["amount"] >= RULES["big_tick_min"])
    max_tick = max((t["amount"] for t in window), default=0)
    first_price = window[0]["price"]
    return {
        "buy_3m": round(buy), "sell_3m": round(sell), "net_buy_3m": round(buy - sell),
        "big_buy_3m": round(big_buy), "max_tick": round(max_tick),
        "tick_count_3m": len(window), "last_tick_time": ticks[-1]["time"],
        "window_sec": last_sec - window[0]["sec"],
        "price_chg_3m_pct": round((ticks[-1]["price"] / first_price - 1) * 100, 2)
        if first_price else None,
        "fetch_ms": round((time.time() - started) * 1000),
        "tick_source": source,
    }


def _tick_stats_tencent(ts_code: str) -> dict | None:
    """腾讯 getMingxi 3 秒聚合分笔：idx/时间/价/涨跌/量(手)/金额(元)/B|S|M。

    单次只回最近 20 笔，内存累积拼窗口（重启后约 2 分钟拼满 3 分钟）。
    """
    global _tick_err
    pure, _, ex = ts_code.partition(".")
    symbol = f"{'sh' if ex.upper() == 'SH' else 'sz'}{pure}"
    started = time.time()
    try:
        data = _get_json(_TX_TICK_URL.format(symbol=symbol), timeout=3.5, headers=_TX_UA)
        raw = ((data.get("data") or {}).get("data")) or ""
        rows = [r for r in str(raw).split("|") if r]
    except Exception as exc:  # noqa: BLE001
        _tick_err = f"tencent {type(exc).__name__}: {str(exc)[:100]}"
        return None
    parsed: dict[int, dict] = {}
    for row in rows:
        parts = row.split("/")
        if len(parts) < 7:
            continue
        try:
            idx = int(parts[0])
            h, m, sec = (int(x) for x in parts[1].split(":"))
            price, amount = float(parts[2]), float(parts[5])
        except (ValueError, IndexError):
            continue
        side = {"B": 1, "S": 2}.get(parts[6].strip().upper(), 4)
        parsed[idx] = {"sec": h * 3600 + m * 60 + sec, "time": parts[1],
                       "price": price, "amount": amount, "side": side}
    if not parsed:
        _tick_err = "tencent empty details"
        return None
    with _lock:
        ring = _tick_ring.setdefault(ts_code, {})
        ring.update(parsed)
        last_sec = max(t["sec"] for t in ring.values())
        for k in [k for k, t in ring.items() if last_sec - t["sec"] > 240]:
            del ring[k]
        ticks = list(ring.values())
    return _stats_from_ticks(ticks, started, "tencent-mingxi")


def _tick_stats_em(ts_code: str) -> dict | None:
    """东财 push2delay 3 秒聚合逐笔兜底（短超时，Render 出口实测 push2 全灭）。"""
    global _tick_err
    started = time.time()
    try:
        data = _get_json(_TICK_URL.format(secid=_secid(ts_code)), timeout=2.5)
        details = (data.get("data") or {}).get("details") or []
    except Exception as exc:  # noqa: BLE001
        _tick_err = f"eastmoney {type(exc).__name__}: {str(exc)[:100]}"
        return None
    ticks = []
    for row in details:
        parts = str(row).split(",")
        if len(parts) < 5:
            continue
        try:
            h, m, sec = (int(x) for x in parts[0].split(":"))
            price, vol_hands, side = float(parts[1]), float(parts[2]), int(parts[4])
        except (ValueError, IndexError):
            continue
        ticks.append({"sec": h * 3600 + m * 60 + sec, "time": parts[0],
                      "price": price, "amount": price * vol_hands * 100, "side": side})
    return _stats_from_ticks(ticks, started, "eastmoney-delay")


def _tick_stats(ts_code: str) -> dict | None:
    """腾讯分笔为主、东财延迟域兜底；单股失败不拖垮整轮。"""
    return _tick_stats_tencent(ts_code) or _tick_stats_em(ts_code)


# ---------------------------------------------------------------------------
# 盘中扫描：快照差分筛候选 → 逐笔确认 → 规则打分
# ---------------------------------------------------------------------------

def _followable(row: dict) -> tuple[str, str]:
    price, limit_up, pct = row.get("price"), row.get("limit_up_price"), row.get("pct_chg") or 0
    if price and limit_up and price >= limit_up - 0.011:
        return "limit_up", "已涨停·跟不上"
    if pct >= 8:
        return "hot", "涨幅过高·风险高"
    if pct >= 5:
        return "risen", "已拉升·谨慎"
    return "watch", "未涨停·可观察"


@ttl_cache(8)
def scan() -> dict:
    global _prev, _prev_at
    snap = live_snapshot.get_snapshot()
    items = snap.get("items") or []
    now = _now()
    quote_date = snap.get("quote_date")
    trading = _is_trading(now) and quote_date == now.strftime("%Y-%m-%d")

    with _lock:
        prev, prev_at = _prev, _prev_at
        _prev = {r["ts_code"]: {"amount": r.get("amount") or 0, "price": r.get("price"),
                                "pct_chg": r.get("pct_chg")} for r in items}
        _prev_at = time.time()
    interval = round(time.time() - prev_at) if prev_at else None

    cands = []
    for r in items:
        pct = r.get("pct_chg")
        if pct is None or pct < 0.5 or r.get("is_st"):
            continue
        if not r["ts_code"].endswith((".SH", ".SZ")):  # 沪深口径，不含北交所
            continue
        p = prev.get(r["ts_code"])
        delta_amt = max(0.0, (r.get("amount") or 0) - p["amount"]) if p else None
        delta_pct = round(pct - p["pct_chg"], 2) if p and p.get("pct_chg") is not None else None
        # 预筛分：短窗增量优先，其次量比×涨幅；无差分（首轮）用成交额×量比
        pre = (delta_amt or 0) / 1e6 + (r.get("volume_ratio") or 0) * max(pct, 0)
        if delta_amt is None:
            pre = (r.get("amount") or 0) / 1e8 + (r.get("volume_ratio") or 0) * max(pct, 0)
        cands.append({**r, "delta_amount": round(delta_amt) if delta_amt is not None else None,
                      "delta_pct": delta_pct, "_pre": pre})
    cands.sort(key=lambda x: -x["_pre"])
    top = cands[: RULES["candidate_top"]]

    tick_ms: list[int] = []
    if trading and top:
        with ThreadPoolExecutor(max_workers=12) as pool:
            stats = list(pool.map(lambda r: _tick_stats(r["ts_code"]), top))
        for r, st in zip(top, stats):
            r["tick"] = st
            if st:
                tick_ms.append(st["fetch_ms"])
    else:
        for r in top:
            r["tick"] = None

    events = []
    for r in top:
        tick = r.get("tick") or {}
        reasons, score = [], 0.0
        net3 = tick.get("net_buy_3m") or 0
        big3 = tick.get("big_buy_3m") or 0
        if net3 >= RULES["net_buy_3m_min"]:
            reasons.append(f"3分钟买盘净额{net3/1e4:.0f}万")
            score += min(40, net3 / 1e6 * 4)
        if big3 >= RULES["big_tick_min"]:
            reasons.append(f"大单买入合计{big3/1e4:.0f}万（单笔≥100万）")
            score += min(30, big3 / 1e6 * 3)
        if (r.get("delta_amount") or 0) >= RULES["delta_amount_min"]:
            reasons.append(f"{interval or 10}秒成交增量{r['delta_amount']/1e4:.0f}万")
            score += min(20, r["delta_amount"] / 1e6)
        if (r.get("volume_ratio") or 0) >= 3:
            reasons.append(f"量比{r['volume_ratio']:.1f}")
            score += 5
        if (tick.get("price_chg_3m_pct") or 0) >= 1:
            reasons.append(f"3分钟拉升{tick['price_chg_3m_pct']:.1f}%")
            score += 5
        # 必须有资金类触发（净额/大单/成交增量），量比与拉升只加分不单独成异动
        if not any(k in "".join(reasons) for k in ("净额", "大单", "增量")):
            continue
        level, level_label = _followable(r)
        events.append({
            "ts_code": r["ts_code"], "code": r["ts_code"][:6], "name": r["name"],
            "price": r.get("price"), "pct_chg": r.get("pct_chg"),
            "amount": r.get("amount"), "volume_ratio": r.get("volume_ratio"),
            "turnover_rate": r.get("turnover_rate"),
            "delta_amount": r.get("delta_amount"), "delta_pct": r.get("delta_pct"),
            "net_buy_3m": tick.get("net_buy_3m"), "big_buy_3m": tick.get("big_buy_3m"),
            "max_tick": tick.get("max_tick"), "last_tick_time": tick.get("last_tick_time"),
            "price_chg_3m_pct": tick.get("price_chg_3m_pct"),
            "tick_window_sec": tick.get("window_sec"),
            "tick_source": tick.get("tick_source"),
            "score": round(score, 1), "reasons": reasons,
            "follow_level": level, "follow_label": level_label,
            "trigger_at": now.isoformat(timespec="seconds"),
        })
    events.sort(key=lambda x: -x["score"])
    events = events[:30]
    if trading and events:
        _persist(events, quote_date)

    return {
        "as_of": now.isoformat(timespec="seconds"),
        "quote_date": quote_date, "snapshot_as_of": snap.get("as_of"),
        "trading": trading, "snapshot_count": snap.get("count"),
        "snapshot_interval_sec": interval, "refresh_sec": 10,
        "tick_fetch_ms_avg": round(sum(tick_ms) / len(tick_ms)) if tick_ms else None,
        "tick_ok": len(tick_ms), "candidate_n": len(top),
        "tick_error": _tick_err if len(tick_ms) < len(top) else None,
        "events": events,
        "source": {
            "snapshot": "腾讯行情全市场快照（盘中10秒一轮）",
            "tick": "腾讯3秒聚合分笔（内存累积3分钟窗口，东财延迟域兜底；非Level-2、非席位数据）",
            "seat": "营业部席位盘中不公开，仅盘后龙虎榜",
        },
        "rules": RULES,
        "note": ("盘中实时异动（观察名单，不荐股）；已涨停/涨幅过高明确标注跟不上/风险高"
                 if trading else
                 f"非交易时段：以下为{quote_date or '上一交易日'}收盘快照口径，逐笔未抓，勿当实时"),
    }


def _persist(events: list[dict], trade_date: str) -> None:
    """事件落库（5 分钟桶去重），供盘后对账与次日回填。DB 失败静默降级。"""
    try:
        for e in events:
            bucket = e["trigger_at"][:15] + "0"  # HH:Mx -> 10 分钟桶近似
            execute(
                """INSERT INTO app_bigmoney_events
                   (trade_date, ts_code, name, trigger_at, bucket, price, pct_chg, score,
                    net_buy_3m, big_buy_3m, delta_amount, follow_level, reasons)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (trade_date, ts_code, bucket) DO NOTHING""",
                (trade_date, e["ts_code"], e["name"], e["trigger_at"], bucket,
                 e["price"], e["pct_chg"], e["score"], e["net_buy_3m"],
                 e["big_buy_3m"], e["delta_amount"], e["follow_level"],
                 json.dumps(e["reasons"], ensure_ascii=False)),
            )
    except Exception:  # noqa: BLE001 表未建/DB 抖动不影响实时面板
        pass


# ---------------------------------------------------------------------------
# 盘后龙虎榜席位对账（东财 datacenter 公开报表）
# ---------------------------------------------------------------------------

@ttl_cache(600)
def dragon_tiger_latest() -> dict:
    """最新一期龙虎榜买入席位：按股聚合净买 TOP 席位。盘中拿到的是上一交易日。"""
    try:
        q = urllib.parse.urlencode({
            "reportName": "RPT_BILLBOARD_DAILYDETAILSBUY", "columns": "ALL",
            "pageNumber": 1, "pageSize": 500,
            "sortColumns": "TRADE_DATE,NET", "sortTypes": "-1,-1",
            "source": "WEB", "client": "WEB",
        })
        rows = ((_get_json(_DC_URL + q).get("result") or {}).get("data")) or []
    except Exception as exc:  # noqa: BLE001
        return {"date": None, "by_code": {}, "error": str(exc)[:120]}
    if not rows:
        return {"date": None, "by_code": {}}
    latest = str(rows[0]["TRADE_DATE"])[:10]
    by_code: dict[str, dict] = {}
    for r in rows:
        if str(r["TRADE_DATE"])[:10] != latest:
            continue
        code = str(r.get("SECURITY_CODE") or "")
        slot = by_code.setdefault(code, {"name": r.get("SECURITY_NAME_ABBR"),
                                         "net_total": 0.0, "seats": []})
        net = float(r.get("NET") or 0)
        slot["net_total"] += net
        slot["seats"].append({"seat": r.get("OPERATEDEPT_NAME"),
                               "buy": r.get("BUY"), "sell": r.get("SELL"), "net": net})
    for slot in by_code.values():
        slot["seats"].sort(key=lambda x: -(x["net"] or 0))
        slot["seats"] = slot["seats"][:3]
        slot["net_total"] = round(slot["net_total"])
    return {"date": latest, "by_code": by_code, "stock_n": len(by_code)}


# ---------------------------------------------------------------------------
# 次日溢价回填统计
# ---------------------------------------------------------------------------

@ttl_cache(600)
def history_stats() -> dict:
    """已落库异动事件的次日溢价（触发价→次日开/高/收，扣 0.25% 成本）。"""
    try:
        rows = query(
            """SELECT DISTINCT ON (e.id) e.trade_date, e.ts_code, e.name, e.trigger_at,
                      e.price, e.pct_chg, e.score, e.follow_level,
                      q.trade_date AS next_date, q.open AS n_open, q.high AS n_high,
                      q.close AS n_close
               FROM app_bigmoney_events e
               LEFT JOIN daily_quotes q
                 ON q.ts_code = e.ts_code AND q.trade_date > e.trade_date
               ORDER BY e.id, q.trade_date ASC""")
    except Exception:  # noqa: BLE001
        return {"n_events": 0, "n_filled": 0, "recent": [], "note": "事件表暂无数据"}
    filled, recent = [], []
    for r in rows:
        item = {"trade_date": str(r["trade_date"]), "ts_code": r["ts_code"],
                "name": r["name"], "trigger_at": str(r["trigger_at"])[:19],
                "price": float(r["price"]) if r["price"] else None,
                "pct_chg": float(r["pct_chg"]) if r["pct_chg"] is not None else None,
                "score": float(r["score"]) if r["score"] is not None else None,
                "follow_level": r["follow_level"], "next_date": None,
                "next_open_ret": None, "next_high_ret": None, "next_close_ret": None}
        if r.get("next_date") and item["price"]:
            item["next_date"] = str(r["next_date"])
            for key, col in (("next_open_ret", "n_open"), ("next_high_ret", "n_high"),
                             ("next_close_ret", "n_close")):
                if r.get(col):
                    item[key] = round((float(r[col]) / item["price"] - 1 - COST) * 100, 2)
            filled.append(item)
        recent.append(item)
    recent.sort(key=lambda x: x["trigger_at"], reverse=True)

    def agg(key):
        vals = [f[key] for f in filled if f[key] is not None]
        if not vals:
            return None
        return {"n": len(vals), "avg_pct": round(sum(vals) / len(vals), 2),
                "win_rate": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1)}

    return {
        "n_events": len(rows), "n_filled": len(filled),
        "next_open": agg("next_open_ret"), "next_high": agg("next_high_ret"),
        "next_close": agg("next_close_ret"), "recent": recent[:20],
        "note": (f"样本{len(filled)}条已回填（触发价→次日，扣0.25%成本）；"
                 "样本不足385条前不宣称正期望" if len(filled) < 385 else "样本已达385条"),
    }


def payload() -> dict:
    data = scan()
    lhb = dragon_tiger_latest()
    matched = []
    for e in data["events"]:
        slot = lhb["by_code"].get(e["code"])
        if slot:
            matched.append({"code": e["code"], "name": e["name"],
                            "lhb_date": lhb["date"], "net_total": slot["net_total"],
                            "seats": slot["seats"]})
    data["lhb"] = {"date": lhb["date"], "stock_n": lhb.get("stock_n"),
                   "matched_today_events": matched,
                   "note": f"龙虎榜为盘后披露，最新一期{lhb['date'] or '暂无'}；"
                           "与今日盘中异动重合=昨日已被大资金买过，今日再异动需防出货"}
    data["history"] = history_stats()
    return data


# ---------------------------------------------------------------------------
# 后台刷新：盘中每 10 秒重扫，页面永远读热缓存
# ---------------------------------------------------------------------------

_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop() -> None:
    # 周期调度：整轮（含逐笔抓取）压进 10 秒周期，而不是干完再等 10 秒
    while not _stop.is_set():
        started = time.time()
        try:
            scan.refresh()
        except Exception:  # noqa: BLE001
            pass
        period = 10 if _is_trading() else 300
        if _stop.wait(max(0.5, period - (time.time() - started))):
            break


def start_refresher() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="bigmoney", daemon=True)
    _thread.start()


def stop_refresher() -> None:
    _stop.set()
