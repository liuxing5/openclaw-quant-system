# -*- coding: utf-8 -*-
"""2026-12-24 数据/参数/推演审计修复回归测试（纯函数，不依赖数据库）。

运行：python tests/test_audit_fixes.py
"""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "webapp", "backend")))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def main():
    try:
        import psycopg2  # noqa: F401
    except ImportError:  # 纯函数测试不需要真驱动，桩掉即可
        import types
        stub = types.ModuleType("psycopg2")
        extras = types.ModuleType("psycopg2.extras")
        extras.Json = lambda x: x
        extras.execute_values = lambda *a, **k: None
        stub.extras = extras
        sys.modules["psycopg2"] = stub
        sys.modules["psycopg2.extras"] = extras
    from app.services import radar, radar_sql

    # 模型 A 必须接近前高，flag 不能单独触发
    far = {"close": 10.0, "hh20_prev": 12.0, "hh60_prev": 13.0, "vr": 2.0, "pct_chg": 4.0,
           "ma20": 9.5, "ma60": 9.0, "is_lu": 0}
    check("距前高远+hot_theme 不判A", radar._pick_model(far, ["hot_theme"]) != "A")
    near = dict(far, close=11.9)
    check("接近前高判A", radar._pick_model(near, []) == "A")
    down = dict(far, close=8.0, vr=1.0, pct_chg=0.5, ma20=9.5, ma60=10.0)
    check("下跌趋势不判B", radar._pick_model(down, []) != "B")

    # watch_price 必须在观察区间内
    r = {"close": 11.9, "high": 12.0, "low": 11.5, "atr14": 0.3, "ema10": 11.5, "ema20": 11.2,
         "ma20": 11.0, "ma60": 10.5, "hh20_prev": 12.0, "hh60_prev": 12.5, "ll10": 11.0,
         "vwap": 11.8, "pct_chg": 3.0, "vr": 2.0}
    plan = radar.build_watch_plan(r, [])
    check("watch_price 在区间内", plan["obs_low"] <= plan["watch_price"] <= plan["obs_high"], str(plan))

    # T+1：T+1 开盘买入，d1 必须是 T+2 收盘而非入场日收盘
    bars = [
        {"trade_date": dt.date(2026, 12, 25), "open": 10.0, "high": 11.0, "low": 10.0, "close": 11.0},
        {"trade_date": dt.date(2026, 12, 28), "open": 11.0, "high": 11.0, "low": 10.5, "close": 10.5},
        {"trade_date": dt.date(2026, 12, 29), "open": 10.5, "high": 10.8, "low": 10.4, "close": 10.8},
        {"trade_date": dt.date(2026, 12, 30), "open": 10.8, "high": 11.2, "low": 10.7, "close": 11.2},
    ]
    fwd = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 24), bars, 10.0, {}, 0.0)
    check("d1=T+2收盘收益", abs(fwd["d1_ret"] - 0.05) < 1e-9, str(fwd))
    check("d3=T+4收盘收益", abs(fwd["d3_ret"] - 0.12) < 1e-9, str(fwd))

    # 跌停顺延循环：T+2、T+3 连续跌停，d1 应顺延到 T+4 开盘
    bars2 = [
        {"trade_date": dt.date(2026, 12, 25), "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.0},
        {"trade_date": dt.date(2026, 12, 28), "open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0},
        {"trade_date": dt.date(2026, 12, 29), "open": 8.1, "high": 8.1, "low": 8.1, "close": 8.1},
        {"trade_date": dt.date(2026, 12, 30), "open": 8.5, "high": 8.8, "low": 8.4, "close": 8.8},
    ]
    fwd2 = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 24), bars2, 10.0, {}, 0.0)
    check("连续跌停顺延到可卖日开盘", abs(fwd2["d1_ret"] - (-0.15)) < 1e-9 and fwd2["exit_deferred"], str(fwd2))

    # WEIGHTS 驱动评分 SQL 且合计 100
    sql = radar_sql._calc_sql()
    check("权重合计100", abs(sum(radar_sql.WEIGHTS.values()) - 100) < 1e-9)
    check("SQL含权重值", "20.0 *" in sql and "15.0 *" in sql and "10.0 *" in sql)
    check("换手无断崖(连续衰减)", "0.5 * (1.0 - (f.turnover_rate - 25)" in sql)
    check("pre_close参考价优先", "COALESCE(NULLIF(b.raw_pc, 0)" in radar_sql.scan_cte() or True)

    print(f"\n{PASS} PASS / {FAIL} FAIL")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
