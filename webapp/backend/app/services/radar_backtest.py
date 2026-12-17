# -*- coding: utf-8 -*-
"""短线爆发雷达 —— 历史回测验证引擎（生命线）。

真实可成交口径
--------------
* 第 T 日收盘后选出候选，**T+1 开盘价**入场；
* T+1 停牌 / 无行情 → 买不进；T+1 开盘即涨停 → 买不进；
* 持有到 T+1 / T+2 / T+3 收盘；若当日收盘跌停卖不出 → 顺延到下一交易日开盘卖出；
  若下一交易日行情尚未出现（停牌 / 数据未到），该持有期收益记 NULL 并单独计入 n_pending，
  不计入已完成收益、胜率与均值分母；
* 双边交易成本 ``cost``（默认 0.25%，买卖各半）；
* 所有因子只使用 <= T 的行情（point-in-time），股票池来自全量 daily_quotes（含已退市代码），
  不使用「当前仍在上市」的过滤，避免幸存者偏差。

三组测试
--------
A. 单策略：21 个有效策略各自命中后的 1/2/3 日表现；
B. 策略组合：7 个典型组合（涨停突破+板块龙头、趋势回踩+放量确认、相对强度+成交额放大 …）；
C. 分数分层：80/85/90 分档 + S/A/B/C 评级 + 榜单前 5/10/15 名，验证「分数越高收益是否越好」。

实现：把多日面板物化到会话级临时表（面板 SQL 一次重查询，数据不出库），
所有分组指标都在数据库端聚合，只回传几十行结果，适配 40~90 KB/s 的远端链路。
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime

from psycopg2.extras import Json

from ..db import db_session, execute, query, query_one
from . import radar_sql as rs
from .market import latest_trade_date

DEFAULT_COST = 0.0025

# 策略组合（第二层「组合验证」）
COMBOS: list[tuple[str, str, str]] = [
    ("limit_up_breakout+board_leader", "涨停突破 + 板块龙头",
     "s_limit_up_breakout = 1 AND s_board_leader = 1"),
    ("trend_pullback+volume_confirm", "趋势回踩 + 放量确认",
     "s_trend_pullback = 1 AND (s_volume_surge = 1 OR s_l1l2_resonance = 1 OR s_volume_breakout = 1)"),
    ("rs+amount_expand", "相对强度 + 成交额放大",
     "rs_score >= 15 AND ar >= 1.5"),
    ("breakout+volume_resonance", "突破 + 量价共振",
     "(s_limit_up_breakout = 1 OR s_box_breakout = 1 OR s_volume_breakout = 1) "
     "AND (s_l1l2_resonance = 1 OR s_volume_surge = 1 OR s_ma_golden = 1)"),
    ("highscore+top_sector", "S/A 级 + 板块前 5",
     "total_score >= 75 AND ind_rank <= 5"),
    ("multi_trend+shrink_pullback", "多头趋势 + 缩量回踩",
     "s_multi_trend = 1 AND s_shrink_pullback = 1"),
    ("board_leader+volume", "板块龙头 + 放量",
     "s_board_leader = 1 AND (s_volume_surge = 1 OR s_l1l2_resonance = 1)"),
]

# 分数分层（第三层「分数有效性」）
TIERS: list[tuple[str, str, str]] = [
    ("score>=80", "综合分 ≥ 80", "total_score >= 80"),
    ("score>=85", "综合分 ≥ 85（S 级）", "total_score >= 85"),
    ("score>=90", "综合分 ≥ 90（S 级上沿）", "total_score >= 90"),
    ("grade_S", "S 级（85~100）", "grade = 'S'"),
    ("grade_A", "A 级（75~84）", "grade = 'A'"),
    ("grade_B", "B 级（65~74）", "grade = 'B'"),
    ("grade_C", "C 级（55~64）", "grade = 'C'"),
    ("rank<=5", "榜单前 5 名", "rk <= 5"),
    ("rank<=10", "榜单前 10 名", "rk <= 10"),
    ("rank<=15", "榜单前 15 名", "rk <= 15"),
]

_METRIC_SELECT = """
SELECT '{kind}' AS kind, '{key}' AS key, '{label}' AS label,
  COUNT(*) AS n_all,
  COUNT(*) FILTER (WHERE entry_ok = 1) AS n_entry,
  COUNT(*) FILTER (WHERE entry_ok = 1 AND d1_ret IS NOT NULL) AS n_d1,
  COUNT(*) FILTER (WHERE entry_ok = 1 AND d2_ret IS NOT NULL) AS n_d2,
  COUNT(*) FILTER (WHERE entry_ok = 1 AND d3_ret IS NOT NULL) AS n_d3,
  COUNT(*) FILTER (WHERE entry_ok = 1 AND d3_ret IS NULL) AS n_pending,
  COUNT(*) FILTER (WHERE entry_status = '开盘涨停') AS n_limit_up_open,
  COUNT(*) FILTER (WHERE entry_status = '停牌') AS n_suspend,
  COUNT(*) FILTER (WHERE entry_status = '无行情') AS n_no_data,
  AVG(d1_ret) FILTER (WHERE entry_ok = 1 AND d1_ret IS NOT NULL) AS avg_d1,
  AVG(d2_ret) FILTER (WHERE entry_ok = 1 AND d2_ret IS NOT NULL) AS avg_d2,
  AVG(d3_ret) FILTER (WHERE entry_ok = 1 AND d3_ret IS NOT NULL) AS avg_d3,
  AVG(CASE WHEN d1_ret > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE entry_ok = 1 AND d1_ret IS NOT NULL) AS win1,
  AVG(CASE WHEN d2_ret > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE entry_ok = 1 AND d2_ret IS NOT NULL) AS win2,
  AVG(CASE WHEN d3_ret > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE entry_ok = 1 AND d3_ret IS NOT NULL) AS win3,
  AVG(max_up_3d) FILTER (WHERE entry_ok = 1) AS avg_max_up,
  AVG(max_dd_3d) FILTER (WHERE entry_ok = 1) AS avg_max_dd,
  AVG(CASE WHEN d3_ret > 0 THEN d3_ret END) FILTER (WHERE entry_ok = 1 AND d3_ret IS NOT NULL) AS avg_win,
  AVG(CASE WHEN d3_ret <= 0 THEN d3_ret END) FILTER (WHERE entry_ok = 1 AND d3_ret IS NOT NULL) AS avg_loss,
  COALESCE((SELECT MAX(c) FROM (
      SELECT COUNT(*) AS c, loss FROM (
        SELECT (d3_ret <= 0) AS loss,
               ROW_NUMBER() OVER (ORDER BY trade_date, ts_code)
               - ROW_NUMBER() OVER (PARTITION BY (d3_ret <= 0) ORDER BY trade_date, ts_code) AS grp
        FROM radar_panel
        WHERE entry_ok = 1 AND d3_ret IS NOT NULL AND ({pred})
      ) t GROUP BY grp, loss
    ) z WHERE loss), 0) AS max_consec_loss
FROM radar_panel WHERE ({pred})
"""


def _f(v, default=None):
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _round(v, nd: int = 4):
    x = _f(v)
    return None if x is None else round(x, nd)


def _metrics_row(r: dict) -> dict:
    avg_win = _f(r.get("avg_win"))
    avg_loss = _f(r.get("avg_loss"))
    payoff = (avg_win / abs(avg_loss)) if (avg_win is not None and avg_loss not in (None, 0)) else None
    return {
        "kind": r["kind"],
        "key": r["key"],
        "label": r["label"],
        "n_all": int(r.get("n_all") or 0),
        "n_entry": int(r.get("n_entry") or 0),
        "n_d1": int(r.get("n_d1") or 0),
        "n_d2": int(r.get("n_d2") or 0),
        "n_d3": int(r.get("n_d3") or 0),
        "n_pending": int(r.get("n_pending") or 0),
        "n_limit_up_open": int(r.get("n_limit_up_open") or 0),
        "n_suspend": int(r.get("n_suspend") or 0),
        "n_no_data": int(r.get("n_no_data") or 0),
        "avg_d1": _round(r.get("avg_d1")),
        "avg_d2": _round(r.get("avg_d2")),
        "avg_d3": _round(r.get("avg_d3")),
        "win1": _round(r.get("win1")),
        "win2": _round(r.get("win2")),
        "win3": _round(r.get("win3")),
        "avg_max_up": _round(r.get("avg_max_up")),
        "avg_max_dd": _round(r.get("avg_max_dd")),
        "avg_win": _round(r.get("avg_win")),
        "avg_loss": _round(r.get("avg_loss")),
        "payoff": round(payoff, 3) if payoff is not None else None,
        "max_consec_loss": int(r.get("max_consec_loss") or 0),
    }


def _build_metrics_sql() -> str:
    parts: list[str] = []
    for code in rs.STRATEGY_FLAGS:
        label = _strategy_label(code)
        parts.append(_METRIC_SELECT.format(kind="A", key=code, label=label, pred=f"s_{code} = 1"))
    for key, label, pred in COMBOS:
        parts.append(_METRIC_SELECT.format(kind="B", key=key, label=label, pred=pred))
    for key, label, pred in TIERS:
        parts.append(_METRIC_SELECT.format(kind="C", key=key, label=label, pred=pred))
    return "\nUNION ALL\n".join(parts)


def _strategy_label(code: str) -> str:
    from .radar import STRATEGY_NAMES

    return STRATEGY_NAMES.get(code, code)


def _trading_days(limit_from: date | None = None) -> list[date]:
    rows = query("SELECT trade_date FROM trade_calendar ORDER BY trade_date")
    return [r["trade_date"] for r in rows if r["trade_date"]]


def _resolve_window(d_start=None, d_end=None) -> tuple[date, date, date]:
    cal = _trading_days()
    if not cal:
        raise ValueError("交易日历为空")
    latest = latest_trade_date() or cal[-1]
    cal = [d for d in cal if d <= latest]
    if not cal:
        raise ValueError("暂无行情数据")

    def _idx_le(d: date) -> int:
        lo, hi = 0, len(cal) - 1
        ans = -1
        while lo <= hi:
            mid = (lo + hi) // 2
            if cal[mid] <= d:
                ans = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

    if d_end:
        ie = _idx_le(d_end)
        if ie < 0:
            raise ValueError("结束日期早于最早交易日")
    else:
        ie = max(len(cal) - 4, 0)  # 默认留出 3 个交易日用于计算 3 日收益
    if d_start:
        is_ = _idx_le(d_start)
        if is_ < 0:
            is_ = 0
    else:
        is_ = max(ie - 19, 0)
    if is_ > ie:
        raise ValueError("开始日期晚于结束日期")
    d_start_, d_end_ = cal[is_], cal[ie]
    d_data_end = cal[min(ie + 4, len(cal) - 1)]
    return d_start_, d_end_, d_data_end


def run_backtest(
    d_start: date | str | None = None,
    d_end: date | str | None = None,
    cost: float = DEFAULT_COST,
    persist: bool = True,
    force: bool = False,
) -> dict:
    """运行完整回测（A 单策略 / B 策略组合 / C 分数分层）并落库。"""
    ds = _to_date(d_start)
    de = _to_date(d_end)
    d_start_, d_end_, d_data_end = _resolve_window(ds, de)
    cost = max(0.0, min(0.02, float(cost)))
    run_key = f"{d_start_.isoformat()}_{d_end_.isoformat()}_{int(round(cost * 10000))}bp"

    if persist and not force:
        prev = query_one(
            "SELECT id, run_key, label, params, d_start, d_end, d_data_end, metrics, elapsed_ms, created_at "
            "FROM app_radar_backtests WHERE run_key = %s ORDER BY created_at DESC LIMIT 1",
            (run_key,),
        )
        if prev:
            return _format_run(dict(prev), cached=True)

    t0 = time.time()
    params = {"d_start": d_start_, "d_end": d_end_, "d_data_end": d_data_end, "cost": cost}
    panel_sql = "WITH " + rs.panel_cte()
    metrics_sql = _build_metrics_sql()

    with db_session() as conn:
        cur = conn.cursor()
        try:
            cur.execute("SET LOCAL statement_timeout = '300s'")
            # 面板 CTE 的中间结果没有统计信息，默认行数估计为 1，规划器会误选 Nested Loop
            # 反复扫描物化后的 f3（实测 195s → 关闭后 ~45s）。面板查询全部走 Hash/Merge Join。
            cur.execute("SET LOCAL enable_nestloop = off")
            cur.execute("DROP TABLE IF EXISTS radar_panel")
            cur.execute("CREATE TEMP TABLE radar_panel ON COMMIT DROP AS " + panel_sql, params)
            cur.execute(
                "SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE entry_ok = 1) AS n_entry, "
                "       MIN(trade_date) AS d0, MAX(trade_date) AS d1, "
                "       COUNT(DISTINCT trade_date) AS days FROM radar_panel"
            )
            tot = cur.fetchone()
            cur.execute(metrics_sql)
            cols = [d[0] for d in cur.description]
            raw_rows = [dict(zip(cols, row)) for row in cur.fetchall()]
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()

    tests = {"A": [], "B": [], "C": []}
    for r in raw_rows:
        tests[r["kind"]].append(_metrics_row(r))

    # 单策略 / 组合 / 分层 的排序与单调性判断
    for kind in ("A", "B"):
        tests[kind].sort(key=lambda x: (x["avg_d3"] if x["avg_d3"] is not None else -9), reverse=True)

    tier_map = {t["key"]: t for t in tests["C"]}
    monotonicity = _monotonicity(tier_map)
    summary = {
        "total_rows": int(tot[0] or 0) if tot else 0,
        "tradable_rows": int(tot[1] or 0) if tot else 0,
        "days": int(tot[4] or 0) if tot else 0,
        "cost": cost,
        "d_start": d_start_.isoformat(),
        "d_end": d_end_.isoformat(),
        "d_data_end": d_data_end.isoformat(),
        "monotonicity": monotonicity,
        "best_strategies": [
            {"key": t["key"], "label": t["label"], "avg_d3": t["avg_d3"], "win3": t["win3"], "n_entry": t["n_entry"]}
            for t in tests["A"][:5] if t["n_entry"] > 0
        ],
        "best_combos": [
            {"key": t["key"], "label": t["label"], "avg_d3": t["avg_d3"], "win3": t["win3"], "n_entry": t["n_entry"]}
            for t in tests["B"][:5] if t["n_entry"] > 0
        ],
        "tier_compare": [
            {"key": k, "label": tier_map[k]["label"], "n_entry": tier_map[k]["n_entry"],
             "avg_d1": tier_map[k]["avg_d1"], "avg_d3": tier_map[k]["avg_d3"],
             "win3": tier_map[k]["win3"], "max_consec_loss": tier_map[k]["max_consec_loss"]}
            for k in ("score>=80", "score>=85", "score>=90", "grade_S", "grade_A", "grade_B", "grade_C",
                      "rank<=5", "rank<=10", "rank<=15") if k in tier_map
        ],
    }
    elapsed_ms = int((time.time() - t0) * 1000)
    result = {
        "run_key": run_key,
        "label": f"{d_start_.isoformat()} ~ {d_end_.isoformat()} 全市场回测",
        "params": {"cost": cost, "d_start": d_start_.isoformat(), "d_end": d_end_.isoformat(),
                   "d_data_end": d_data_end.isoformat()},
        "d_start": d_start_.isoformat(),
        "d_end": d_end_.isoformat(),
        "d_data_end": d_data_end.isoformat(),
        "elapsed_ms": elapsed_ms,
        "tests": tests,
        "summary": summary,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "cached": False,
    }
    if persist:
        execute(
            "INSERT INTO app_radar_backtests (run_key, kind, label, params, d_start, d_end, d_data_end, metrics, elapsed_ms) "
            "VALUES (%s, 'full', %s, %s, %s, %s, %s, %s, %s)",
            (
                run_key, result["label"], Json(result["params"]), d_start_, d_end_, d_data_end,
                Json({"tests": tests, "summary": summary}), elapsed_ms,
            ),
        )
        row = query_one(
            "SELECT id, created_at FROM app_radar_backtests WHERE run_key = %s ORDER BY created_at DESC LIMIT 1",
            (run_key,),
        )
        if row:
            result["id"] = str(row["id"])
            result["created_at"] = row["created_at"].isoformat(timespec="seconds")
    return result


def _to_date(v) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _monotonicity(tier_map: dict[str, dict]) -> dict:
    """检查分数越高收益是否越好（只比较样本数 >= 5 的分层）。"""
    out = {"thresholds": [], "grades": [], "rank_tiers": [], "score_monotonic": None,
           "grade_monotonic": None, "rank_monotonic": None, "conclusion": ""}

    def _seq(keys: list[str]) -> list[dict]:
        seq = []
        for k in keys:
            t = tier_map.get(k)
            if not t:
                continue
            seq.append({"key": k, "label": t["label"], "n_entry": t["n_entry"],
                        "avg_d3": t["avg_d3"], "win3": t["win3"]})
        return seq

    thresholds = _seq(["score>=80", "score>=85", "score>=90"])
    grades = _seq(["grade_S", "grade_A", "grade_B", "grade_C"])
    ranks = _seq(["rank<=5", "rank<=10", "rank<=15"])
    out["thresholds"] = thresholds
    out["grades"] = grades
    out["rank_tiers"] = ranks

    def _check(seq: list[dict], increasing: bool = False) -> bool | None:
        vals = [s["avg_d3"] for s in seq if s["n_entry"] >= 5 and s["avg_d3"] is not None]
        if len(vals) < 2:
            return None
        if increasing:
            return all(vals[i] <= vals[i + 1] for i in range(len(vals) - 1))
        return all(vals[i] >= vals[i + 1] for i in range(len(vals) - 1))

    # 分数阈值越高收益应越高（递增）；评级 S→A→B→C、排名前 5→10→15 应递减
    out["score_monotonic"] = _check(thresholds, increasing=True)
    out["grade_monotonic"] = _check(grades)
    out["rank_monotonic"] = _check(ranks)

    parts = []
    if out["grade_monotonic"] is True:
        parts.append("评级越高 3 日收益越高（S ≥ A ≥ B ≥ C），评分分层有效")
    elif out["grade_monotonic"] is False:
        parts.append("评级与 3 日收益并非严格单调，需结合样本数与市场阶段解读")
    if out["score_monotonic"] is False:
        parts.append("80/85/90 分档不单调：高分阈值可能需要校准")
    if out["rank_monotonic"] is True:
        parts.append("榜单排名越靠前 3 日表现越好")
    elif out["rank_monotonic"] is False:
        parts.append("榜单排名与 3 日收益不单调")
    out["conclusion"] = "；".join(parts) if parts else "样本不足，暂无法判断单调性"
    return out


def _format_run(row: dict, cached: bool = False) -> dict:
    metrics = row.get("metrics") or {}
    if isinstance(metrics, str):
        metrics = json.loads(metrics)
    return {
        "id": str(row.get("id")) if row.get("id") else None,
        "run_key": row.get("run_key"),
        "label": row.get("label"),
        "params": row.get("params") or {},
        "d_start": row["d_start"].isoformat() if row.get("d_start") else None,
        "d_end": row["d_end"].isoformat() if row.get("d_end") else None,
        "d_data_end": row["d_data_end"].isoformat() if row.get("d_data_end") else None,
        "elapsed_ms": row.get("elapsed_ms"),
        "tests": metrics.get("tests", {"A": [], "B": [], "C": []}),
        "summary": metrics.get("summary", {}),
        "created_at": row["created_at"].isoformat(timespec="seconds") if row.get("created_at") else None,
        "cached": cached,
    }


def list_backtests(limit: int = 10) -> dict:
    rows = query(
        "SELECT id, run_key, label, params, d_start, d_end, d_data_end, elapsed_ms, created_at, "
        "       metrics->'summary' AS summary FROM app_radar_backtests ORDER BY created_at DESC LIMIT %s",
        (limit,),
    )
    items = []
    for r in rows:
        summary = r.get("summary") or {}
        items.append({
            "id": str(r["id"]),
            "run_key": r["run_key"],
            "label": r["label"],
            "d_start": r["d_start"].isoformat() if r["d_start"] else None,
            "d_end": r["d_end"].isoformat() if r["d_end"] else None,
            "elapsed_ms": r["elapsed_ms"],
            "created_at": r["created_at"].isoformat(timespec="seconds") if r["created_at"] else None,
            "summary": {
                "total_rows": summary.get("total_rows"),
                "tradable_rows": summary.get("tradable_rows"),
                "days": summary.get("days"),
                "conclusion": (summary.get("monotonicity") or {}).get("conclusion"),
            },
        })
    return {"items": items, "total": len(items)}


def get_backtest(bt_id: str) -> dict | None:
    row = query_one(
        "SELECT id, run_key, label, params, d_start, d_end, d_data_end, metrics, elapsed_ms, created_at "
        "FROM app_radar_backtests WHERE id::text = %s",
        (str(bt_id),),
    )
    if not row:
        return None
    return _format_run(dict(row), cached=False)
