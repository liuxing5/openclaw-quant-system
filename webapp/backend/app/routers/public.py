# -*- coding: utf-8 -*-
"""免登录公开页聚合接口（推广落地页）。

    GET /public/overview   市场总览 + 雷达统计 + 观察池事后表现 + 策略池概览

只返回聚合统计：指数、涨跌家数、成交额、涨跌分布、雷达扫描计数与
评级分布、观察池事后收益均值/胜率、策略数量与最近运行时间。
不返回任何个股明细、候选名单或买卖点；完整功能仍需登录。
任一数据源失败时该板块返回 None，前端显示「暂无」，不编造数据。
"""
from __future__ import annotations

from fastapi import APIRouter

from ..cache import ttl_cache
from ..services import live_market
from ..services import market as market_svc
from ..services import radar as radar_svc
from ..services import strategy as strategy_svc

router = APIRouter(prefix="/public", tags=["public"])

# 扫描池/广度数据口径：stock_basic_info 与 daily_quotes 只含沪深两市
# （主板/创业板/科创板），北交所不在实时池内，页面与接口统一标注。
MARKET_SCOPE = "沪深两市口径（主板/创业板/科创板），不含北交所"


def _safe(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001 公开页单板块失败不拖垮整页
        return None


def _market() -> dict | None:
    if live_market.available():
        br = live_market.breadth()
        senti = _safe(live_market.sentiment) or {}
        indexes = live_market.indexes()
        live = True
        trade_date = str(live_market.today())
        as_of = br.get("as_of")
    else:
        day = market_svc.latest_trade_date()
        if not day:
            return None
        br = market_svc.breadth(day)
        senti = _safe(lambda: market_svc.sentiment(day)) or {}
        indexes = market_svc.index_overview(day)
        live = False
        trade_date = str(day)
        as_of = None
    if not br:
        return None
    return {
        "trade_date": trade_date,
        "scope": MARKET_SCOPE,
        "live": live,
        "as_of": as_of,
        "data_note": (f"实时行情 {as_of or ''}".strip() if live
                      else live_market.fallback_note(trade_date)),
        "indexes": [
            {
                "ts_code": i.get("ts_code"),
                "name": i.get("name"),
                "close": i.get("close"),
                "pct_chg": i.get("pct_chg"),
            }
            for i in (indexes or [])
        ],
        "breadth": {
            k: br.get(k)
            for k in (
                "total", "up", "flat", "down", "limit_up", "limit_down",
                "broken", "touched", "seal_rate", "amount", "up_ratio",
                "histogram",
            )
        },
        "sentiment": {
            "score": senti.get("score"),
            "level": senti.get("level"),
        },
    }


def _radar() -> dict | None:
    home = radar_svc.radar_home(stage="auto")
    if not home or home.get("empty"):
        return None
    stats = home.get("stats") or {}
    env = home.get("market") or {}
    meta = home.get("meta") or {}
    return {
        "trade_date": home.get("trade_date"),
        "stage": home.get("stage"),
        "scope": MARKET_SCOPE,
        "data_time": home.get("data_time"),
        "market_state": env.get("state"),
        "market_score": env.get("score"),
        "scanned_cnt": stats.get("scanned_cnt"),
        "prefiltered_cnt": stats.get("prefiltered_cnt"),
        "qualified_cnt": stats.get("qualified_cnt"),
        "watch_cnt": stats.get("watch_cnt"),
        "grade_counts": stats.get("grade_counts"),
        "model_counts": stats.get("model_counts"),
        "active_strategies": meta.get("active_strategies"),
        "inactive_strategies": meta.get("inactive_strategies"),
    }


def _history() -> dict | None:
    data = radar_svc.radar_history(days=10)
    items = (data or {}).get("items") or []
    if not items:
        return None
    # 只保留聚合字段（radar_history 本身即每日聚合，无个股明细）
    keys = (
        "trade_date", "market_state", "market_score", "scanned_cnt",
        "qualified_cnt", "watch_n", "tradable_n",
        "avg_d1", "avg_d2", "avg_d3", "win1", "win3", "n_d1", "n_d2", "n_d3",
        "avg_max_up", "avg_max_dd",
    )
    return {
        "items": [{k: it.get(k) for k in keys} for it in items],
        # 事后表现口径：样本量随行给出，避免只看均值/胜率误读
        "methodology": "T+1开盘入场，d1/d2/d3=T+2/T+3/T+4收盘（T+1合规），"
                       "已扣双边0.25%成本；开盘涨停/停牌不可入场不进分母；"
                       "scanned_cnt为通过流动性等过滤的评分池，非全市场",
    }


def _strategies() -> dict | None:
    stats = strategy_svc.run_stats(days=30)
    if not stats:
        return None
    return {
        "total_strategies": stats.get("total_strategies"),
        "runs_30d": stats.get("runs_30d"),
        "total_hits_30d": stats.get("total_hits_30d"),
        "last_run_at": stats.get("last_run_at"),
        "window_days": stats.get("window_days"),
    }


@ttl_cache(60)
def _overview() -> dict:
    return {
        "market": _safe(_market),
        "radar": _safe(_radar),
        "history": _safe(_history),
        "strategies": _safe(_strategies),
        "scope": MARKET_SCOPE,
        "disclaimer": "本平台仅提供数据辅助分析，不构成投资建议。股市有风险，投资需谨慎，操作盈亏自负。",
    }


@router.get("/overview")
def public_overview():
    """免登录聚合总览：只出统计，不出个股明细与买卖点。"""
    return _overview()
