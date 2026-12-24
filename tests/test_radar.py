# -*- coding: utf-8 -*-
"""短线爆发雷达单元测试（纯函数，不依赖数据库）

运行：python tests/test_radar.py
"""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "webapp", "backend")))

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def test_market_rules():
    print("\n[1] market_rules 涨跌停规则")
    from app.services import market_rules as mr

    d = dt.date(2026, 12, 16)
    r = mr.limit_rule("600519.SH", d)
    check("主板 10%", r.up_pct == 10.0 and r.down_pct == 10.0 and r.board == "main")
    check("主板涨停价取整", r.limit_prices(100.0) == (110.0, 90.0), r.limit_prices(100.0))
    check("主板涨停价四舍五入", r.limit_prices(10.05) == (11.06, 9.05), r.limit_prices(10.05))

    st_old = mr.limit_rule("600001.SH", dt.date(2026, 7, 3), is_st=True)
    st_new = mr.limit_rule("600001.SH", dt.date(2026, 7, 6), is_st=True)
    check("主板 ST 2026-07-06 前 5%", st_old.up_pct == 5.0 and st_old.down_pct == 5.0)
    check("主板 ST 2026-07-06 起 10%", st_new.up_pct == 10.0 and st_new.down_pct == 10.0)
    check("ST 名称兜底", mr.limit_rule("600001.SH", d, stock_name="*ST 某某").up_pct == 10.0)

    check("创业板 20%", mr.limit_rule("300001.SZ", d).up_pct == 20.0)
    check("科创板 20%", mr.limit_rule("688001.SH", d).up_pct == 20.0)
    check("创业板 ST 仍 20%", mr.limit_rule("300001.SZ", d, is_st=True).up_pct == 20.0)
    check("北交所 30%", mr.limit_rule("920001.BJ", d).up_pct == 30.0)
    check("北交所 8 开头 30%", mr.limit_rule("830001.BJ", d).up_pct == 30.0)

    cy_new = mr.limit_rule("300002.SZ", d, list_days=3)
    check("创业板新股前 5 日无限制", cy_new.up_pct is None and cy_new.limit_prices(10.0) == (None, None))
    check("创业板新股第 6 日 20%", mr.limit_rule("300002.SZ", d, list_days=6).up_pct == 20.0)
    check("北交所首日无限制", mr.limit_rule("920002.BJ", d, list_days=1).up_pct is None)
    main_new = mr.limit_rule("600002.SH", d, list_days=1)
    check("主板首日 +44/-36", main_new.up_pct == 44.0 and main_new.down_pct == 36.0)
    check("主板次日 10%", mr.limit_rule("600002.SH", d, list_days=2).up_pct == 10.0)

    check("is_limit_up 容差", mr.is_limit_up(11.0, 10.0, r) and mr.is_limit_up(10.995, 10.0, r))
    check("is_limit_down", mr.is_limit_down(9.0, 10.0, r))
    check("一字板判定", mr.is_one_word_board(11.0, 11.0, 11.0, 11.0, 10.0, r))
    check("非一字板", not mr.is_one_word_board(11.0, 11.0, 10.9, 11.0, 10.0, r))
    ok, reason = mr.tradable_on_open(11.0, 10.0, r)
    check("开盘涨停买不进", (not ok) and "涨停" in reason)
    ok2, _ = mr.tradable_on_open(10.2, 10.0, r)
    check("正常开盘可买", ok2)

    check("board_of", mr.board_of("300001.SZ") == "chinext" and mr.board_of("688001.SH") == "star"
          and mr.board_of("920001.BJ") == "bse" and mr.board_of("600000.SH") == "main")
    cal = [dt.date(2026, 12, 1) + dt.timedelta(days=i) for i in range(10)]
    check("trading_days_since_list", mr.trading_days_since_list(cal[2], cal[4], cal) == 3)
    sql = mr.sql_limit_pct_expr("ts_code", "trade_date", "is_st", "list_days")
    check("SQL 表达式含 2026-07-06 分界", "2026-07-06" in sql and "20.0" in sql and "30.0" in sql)


def test_scoring_and_registry():
    print("\n[2] 评分权重 / 策略注册表 / SQL 构建器")
    from app.services import radar
    from app.services import radar_sql as rs

    check("六维满分合计 100", abs(sum(rs.WEIGHTS.values()) - 100.0) < 1e-9, rs.WEIGHTS)
    check("有效策略 21 个", len(rs.STRATEGY_FLAGS) == 21, len(rs.STRATEGY_FLAGS))
    active = [s for s in radar.STRATEGY_REGISTRY if s["active"]]
    inactive = [s for s in radar.STRATEGY_REGISTRY if not s["active"]]
    check("注册表 32 个 = 21 有效 + 11 不参与", len(radar.STRATEGY_REGISTRY) == 32 and len(active) == 21 and len(inactive) == 11)
    check("有效策略与 SQL 标志一一对应", {s["code"] for s in active} == set(rs.STRATEGY_FLAGS))
    check("不参与策略均给出原因", all(s.get("reason") for s in inactive))

    cte = rs.scan_cte()
    check("scan_cte 含硬过滤（ST / 次新 / 成交额 / 价格）",
          "POSITION('ST'" in cte and "list_days >= 60" in cte and "amount >= 1e8" in cte and "close >= 2" in cte)
    check("scan_cte 评级阈值 S/A/B/C", ">= 85 THEN 'S'" in cte and ">= 75 THEN 'A'" in cte
          and ">= 65 THEN 'B'" in cte and ">= 55 THEN 'C'" in cte)
    panel = rs.panel_cte()
    check("panel_cte 含 T+1 开盘入场与涨停不可买", "开盘涨停" in panel and "entry_price" in panel)
    check("panel_cte 含跌停顺延", "exit_deferred" in panel and "n1_ld" in panel)
    check("panel_cte 跌停且次日无行情时收益为 NULL（不退回跌停日收盘价）",
          "CASE WHEN p.n4_ld = 1 THEN p.n5_open ELSE p.n4_close END" in panel
          and "CASE WHEN p.n2_ld = 1 THEN p.n3_open ELSE p.n2_close END" in panel
          and "p.n3_ld = 1 AND p.n4_open IS NOT NULL THEN p.n4_open ELSE p.n3_close" not in panel)
    check("panel_cte 前视收益字段", all(k in rs.PANEL_COLUMNS for k in ("d1_ret", "d2_ret", "d3_ret", "max_up_3d", "max_dd_3d")))
    check("scan_cte 支持盘中快照覆盖当日行情",
          "app_radar_intraday_quotes" in cte and "%(snap_stage)s" in cte and "UNION ALL" in cte)
    from app.services import radar_backtest as bt
    check("回测指标区分已完成与待确认样本",
          "n_pending" in bt._METRIC_SELECT and "d3_ret IS NOT NULL" in bt._METRIC_SELECT
          and "n_d1" in bt._METRIC_SELECT and "n_d3" in bt._METRIC_SELECT)


def _row(**kw):
    base = {
        "ts_code": "600000.SH", "name": "测试股", "industry": "测试行业", "close": 20.0, "open": 19.6,
        "high": 20.4, "low": 19.5, "pre_close": 19.4, "pct_chg": 3.1, "volume": 2e7, "amount": 4e8,
        "turnover_rate": 6.0, "vr": 2.1, "ar": 1.8, "vwap": 19.9, "atr14": 0.6, "is_lu": 0, "is_ld": 0,
        "limit_up_px": 21.34, "limit_dn_px": 17.46, "lu20": 1, "lu_streak": 0, "list_days": 800,
        "ma5": 19.6, "ma10": 19.2, "ma20": 18.6, "ma60": 17.8, "ema10": 19.4, "ema20": 19.0,
        "hh20_prev": 19.8, "hh60_prev": 23.0, "ll10": 18.4, "ret1": 0.031, "ret3": 0.06, "ret5": 0.08,
        "ret10": 0.12, "ret20": 0.15, "close_pos": 0.55, "ind_pct": 1.2, "ind_up_ratio": 0.6,
        "ind_rank": 3, "ind_total": 90, "ind_ret5": 0.02, "m_ret": 0.3, "m_ret5": 0.01, "m_ret10": 0.02,
        "vma20_prev": 1e7, "ama20_prev": 2.5e8, "bars": 300, "sector_score": 16.0, "rs_score": 17.0,
        "vol_score": 16.0, "mom_score": 12.0, "trend_score": 13.0, "price_score": 7.0, "deduction": 0.0,
        "total_score": 81.0, "grade": "A", "hit_count": 2, "rk": 3, "trade_date": dt.date(2026, 12, 16),
    }
    base.update(kw)
    return base


def test_watch_plan():
    print("\n[3] 观察价模型 A/B/C")
    from app.services import radar

    # A 突破型：收盘突破 20 日高点
    r = _row(close=20.5, hh20_prev=19.8, pct_chg=5.0, high=20.6, low=19.6, open=19.7)
    plan = radar.build_watch_plan(r, ["limit_up_breakout"])
    check("突破 → 模型 A", plan["model"] == "A" and plan["model_label"] == "突破型")
    check("A 观察区间有序", plan["obs_low"] < plan["obs_high"])
    check("A 失效位低于观察区间", plan["invalidation"] < plan["obs_low"], plan)
    check("A 盈亏比与风险为正", plan["risk_pct"] > 0 and plan["upside_pct"] > 0 and plan["rr"] > 0)
    check("A 含参考说明与免责提示", len(plan["reasons"]) >= 2 and "不构成交易指令" in plan["note"])

    # B 趋势回踩型：未突破、未放量启动
    r2 = _row(close=19.6, hh20_prev=21.5, hh60_prev=23.0, pct_chg=0.8, vr=1.1, open=19.4, high=19.8, low=19.2)
    plan2 = radar.build_watch_plan(r2, ["trend_pullback"])
    check("回踩 → 模型 B", plan2["model"] == "B" and plan2["model_label"] == "趋势回踩型")
    check("B 失效位低于观察区间", plan2["invalidation"] < plan2["obs_low"], plan2)

    # C 放量启动型：未突破前高，但放量大涨
    r3 = _row(close=19.5, hh20_prev=21.5, hh60_prev=23.0, pct_chg=6.0, vr=3.0, open=18.6, high=19.7, low=18.5)
    plan3 = radar.build_watch_plan(r3, ["volume_surge"])
    check("放量启动 → 模型 C", plan3["model"] == "C" and plan3["model_label"] == "放量启动型")
    check("C 失效位低于观察区间", plan3["invalidation"] < plan3["obs_low"], plan3)
    check("C 观察上沿不高于现价", plan3["obs_high"] <= plan3["close"] + 1e-9)


def test_risk_notes_and_evidence():
    print("\n[4] 风险提示 / 策略依据")
    from app.services import radar
    from app.services import radar_sql as rs

    # 接近涨停
    r = _row(close=21.3, limit_up_px=21.34, is_lu=0)
    codes = {n["code"] for n in radar.build_risk_notes(r, [])}
    check("接近涨停提示", "near_limit" in codes, codes)
    # 一字板
    r2 = _row(close=21.34, high=21.34, low=21.34, open=21.34, limit_up_px=21.34, is_lu=1)
    codes2 = {n["code"] for n in radar.build_risk_notes(r2, [])}
    check("一字板提示", "one_word" in codes2, codes2)
    # 跳空高开
    r3 = _row(open=21.0, pre_close=19.4, pct_chg=3.0)
    check("跳空高开提示", "gap_up" in {n["code"] for n in radar.build_risk_notes(r3, [])})
    # 短期涨幅过大
    r4 = _row(ret5=0.35, pct_chg=4.0, close=20.0, high=20.0, low=19.6, limit_up_px=21.34)
    check("短期涨幅过大提示", "overheated" in {n["code"] for n in radar.build_risk_notes(r4, [])})
    # 市场偏弱
    env = {"state": "退潮"}
    notes = radar.build_risk_notes(_row(), [], env)
    check("退潮市场提示", any(n["code"] == "market_weak" and n["level"] == "high" for n in notes))

    # 21 个策略都能生成非空依据
    missing = []
    for code in rs.STRATEGY_FLAGS:
        ev = radar._strategy_evidence(code, _row(lu_prev20=2, hh60_prev=19.0, close=20.0))
        if not ev or ev == code:
            missing.append(code)
    check("21 个策略依据齐全", not missing, missing)


def test_candidate_build_and_watch():
    print("\n[5] 候选构建 / 观察池选择")
    from app.services import radar

    r = _row()
    r["s_trend_pullback"] = 1
    r["s_multi_trend"] = 1
    r["hit_count"] = 2
    env = radar.market_env.__wrapped__(dt.date(2026, 12, 16)) if False else {"state": "震荡", "score": 55.0}
    c = radar._build_candidate(r, env)
    check("六维拆解 6 项", len(c["dims"]) == 6 and all(d["max"] > 0 for d in c["dims"]))
    check("命中策略带依据", len(c["strategies"]) == 2 and all(s["evidence"] for s in c["strategies"]))
    check("标签取前 3 个策略名", len(c["tags"]) == 2 and c["tags"][0] == "趋势回踩")
    check("观察价 plan 完整", all(k in c["plan"] for k in ("model", "obs_low", "obs_high", "invalidation", "target_price")))
    check("payload 可 JSON 序列化", isinstance(__import__("json").dumps(c, ensure_ascii=False), str))

    fake = [
        {"ts_code": "A", "grade": "S"}, {"ts_code": "B", "grade": "A"}, {"ts_code": "C", "grade": "B"},
        {"ts_code": "D", "grade": "C"}, {"ts_code": "E", "grade": "C"}, {"ts_code": "F", "grade": "D"},
    ]
    w = radar._select_watch(fake)
    codes = [x["ts_code"] for x in w]
    check("观察池优先 S/A/B 并按 5 只下限补 C", codes == ["A", "B", "C", "D", "E"], codes)
    many = [{"ts_code": f"X{i}", "grade": "A"} for i in range(20)]
    check("观察池上限 10 只", len(radar._select_watch(many)) == 10)
    check("观察池固定名额常量 = 10", radar.WATCH_POOL_SIZE == 10)


def test_forward_returns():
    print("\n[6] 前瞻收益（T+1 开盘入场 / 涨停不可买 / 跌停顺延）")
    from app.services import radar

    d1, d2, d3, d4 = dt.date(2026, 12, 11), dt.date(2026, 12, 14), dt.date(2026, 12, 15), dt.date(2026, 12, 16)
    bars = [
        {"trade_date": d1, "open": 10.2, "high": 10.5, "low": 10.1, "close": 10.4},
        {"trade_date": d2, "open": 10.4, "high": 10.8, "low": 10.3, "close": 10.6},
        {"trade_date": d3, "open": 10.6, "high": 10.9, "low": 10.5, "close": 10.7},
        {"trade_date": d4, "open": 10.7, "high": 11.0, "low": 10.6, "close": 10.9},
    ]
    fwd = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 10), bars, 10.0, {"is_st": False}, 0.0025)
    entry = 10.2 * 1.00125
    check("正常入场状态 ok", fwd["entry_status"] == "ok" and abs(fwd["entry_price"] - entry) < 1e-3, fwd["entry_price"])
    check("d1=首个可卖日(T+2)收益含成本", abs(fwd["d1_ret"] - (10.6 * 0.99875 / entry - 1)) < 1e-4, fwd["d1_ret"])
    check("d3=T+4收益含成本", abs(fwd["d3_ret"] - (10.9 * 0.99875 / entry - 1)) < 1e-4, fwd["d3_ret"])
    check("3 日最大浮盈取最高价", abs(fwd["max_up_3d"] - (11.0 / entry - 1)) < 1e-4)
    check("3 日最大回撤取最低价", abs(fwd["max_dd_3d"] - (10.1 / entry - 1)) < 1e-4)
    check("未触发跌停顺延", fwd["exit_deferred"] is False)

    # T+1 开盘涨停（10.0 * 1.1 = 11.0）→ 买不进
    bars_lu = [{"trade_date": d1, "open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0}]
    fwd_lu = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 10), bars_lu, 10.0, {"is_st": False}, 0.0025)
    check("开盘涨停买不进", fwd_lu["entry_status"] == "开盘涨停" and fwd_lu["entry_price"] is None and fwd_lu["d1_ret"] is None)
    check("开盘涨停记录 T+1 封板", fwd_lu["entry_limit_up"] == 1)

    # T+3 收盘跌停（T+2 收盘 10.6 → 跌停价 9.54）→ 顺延 T+4 开盘卖出
    bars_ld = [
        {"trade_date": d1, "open": 10.2, "high": 10.5, "low": 10.1, "close": 10.4},
        {"trade_date": d2, "open": 10.4, "high": 10.8, "low": 10.3, "close": 10.6},
        {"trade_date": d3, "open": 10.0, "high": 10.0, "low": 9.54, "close": 9.54},
        {"trade_date": d4, "open": 9.4, "high": 9.6, "low": 9.3, "close": 9.5},
    ]
    fwd_ld = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 10), bars_ld, 10.0, {"is_st": False}, 0.0025)
    check("T+3 跌停顺延 T+4 开盘(d2)", fwd_ld["exit_deferred"] is True
          and abs(fwd_ld["d2_ret"] - (9.4 * 0.99875 / entry - 1)) < 1e-4, fwd_ld)

    # T+3 跌停但 T+4 行情尚未出现 → 退出未成交，d3_ret 必须为空，不能退回跌停日收盘价
    fwd_pending = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 10), bars_ld[:3], 10.0, {"is_st": False}, 0.0025)
    check("T+3 跌停且 T+4 缺失：d3 记空不冒充成交", fwd_pending["d3_ret"] is None, fwd_pending["d3_ret"])
    check("T+3 跌停且 T+4 缺失：标记顺延待确认", fwd_pending["exit_deferred"] is True)
    check("T+3 跌停且 T+4 缺失：d1仍可计算、d2记空",
          fwd_pending["d1_ret"] is not None and fwd_pending["d2_ret"] is None)

    # T+1 跌停且 T+2 行情尚未出现 → d1_ret 记空
    bars_t1_ld = [
        {"trade_date": d1, "open": 10.0, "high": 10.0, "low": 9.0, "close": 9.0},
    ]
    fwd_t1 = radar._forward_from_bars("600000.SH", dt.date(2026, 12, 10), bars_t1_ld, 10.0, {"is_st": False}, 0.0025)
    check("T+1 跌停且 T+2 缺失：d1 记空", fwd_t1["entry_status"] == "ok" and fwd_t1["d1_ret"] is None, fwd_t1)

    # 创业板 20%：T+1 开盘 +15% 不是涨停，可以买
    bars_cy = [{"trade_date": d1, "open": 11.5, "high": 11.8, "low": 11.2, "close": 11.6}]
    fwd_cy = radar._forward_from_bars("300001.SZ", dt.date(2026, 12, 10), bars_cy, 10.0, {"is_st": False}, 0.0025)
    check("创业板 +15% 开盘可买", fwd_cy["entry_status"] == "ok")


def test_backtest_monotonicity():
    print("\n[7] 回测单调性判断")
    from app.services.radar_backtest import _monotonicity

    def tier(n, d3, win=0.5):
        return {"n_entry": n, "avg_d3": d3, "win3": win, "label": "x"}

    good = {k: tier(20, v) for k, v in
            [("score>=80", 0.01), ("score>=85", 0.02), ("score>=90", 0.03),
             ("grade_S", 0.03), ("grade_A", 0.02), ("grade_B", 0.01), ("grade_C", 0.0),
             ("rank<=5", 0.03), ("rank<=10", 0.02), ("rank<=15", 0.01)]}
    m = _monotonicity(good)
    check("单调递增判定为 True", m["grade_monotonic"] is True and m["score_monotonic"] is True and m["rank_monotonic"] is True)
    bad = dict(good)
    bad["grade_A"] = tier(20, 0.05)
    m2 = _monotonicity(bad)
    check("破坏单调判定为 False", m2["grade_monotonic"] is False and "并非严格单调" in m2["conclusion"])
    small = {k: tier(2, 0.01) for k in good}
    m3 = _monotonicity(small)
    check("样本不足返回 None", m3["grade_monotonic"] is None and "样本不足" in m3["conclusion"])


def test_intraday_snapshot_parser():
    print("\n[8] 盘中快照解析（腾讯行情）")
    from app.services import radar

    check("代码转换 SH/SZ/BJ", radar._tencent_symbol("600000.SH") == "sh600000"
          and radar._tencent_symbol("000001.SZ") == "sz000001"
          and radar._tencent_symbol("920001.BJ") == "bj920001")
    fields = [""] * 50
    fields[0] = "1"
    fields[1] = "浦发银行"
    fields[2] = "600000"
    fields[3] = "10.40"
    fields[4] = "10.32"
    fields[5] = "10.31"
    fields[6] = "441482"
    fields[30] = "20261216143000"
    fields[33] = "10.43"
    fields[34] = "10.24"
    fields[37] = "45728"
    fields[38] = "0.13"
    fields[39] = "6.69"
    fields[45] = "3463.81"
    fields[46] = "0.46"
    line = 'v_sh600000="' + "~".join(fields) + '";'
    q = radar.parse_tencent_quote(line)
    check("解析腾讯单行快照", q is not None and q["ts_code"] == "600000.SH" and abs(q["close"] - 10.40) < 1e-9, q)
    check("快照字段单位换算", q and abs(q["volume"] - 44148200) < 1 and abs(q["amount"] - 457280000) < 1
          and abs(q["total_market_cap"] - 3463.81e8) < 1 and abs(q["turnover_rate"] - 0.13) < 1e-9)
    check("快照涨跌幅由现价/昨收计算", q and abs(q["pct_chg"] - (10.40 / 10.32 - 1) * 100) < 1e-3)
    check("快照时间戳解析", q and q["snap_time"].strftime("%Y-%m-%d %H:%M:%S") == "2026-12-16 14:30:00")
    check("无效行返回 None", radar.parse_tencent_quote("garbage") is None
          and radar.parse_tencent_quote('v_sh600000="1~x~600000~0~10~10~1";') is None)
    bad = list(fields)
    bad[3] = "0"
    check("价格为 0（停牌/无行情）返回 None",
          radar.parse_tencent_quote('v_sh600000="' + "~".join(bad) + '";') is None)
    check("扫描阶段常量包含 pre/confirm/final", [s["code"] for s in radar.STAGES] == ["pre", "confirm", "final"])


if __name__ == "__main__":
    test_market_rules()
    test_scoring_and_registry()
    test_watch_plan()
    test_risk_notes_and_evidence()
    test_candidate_build_and_watch()
    test_forward_returns()
    test_backtest_monotonicity()
    test_intraday_snapshot_parser()
    print(f"\n===== PASS {PASS}  FAIL {FAIL} =====")
    raise SystemExit(0 if FAIL == 0 else 1)
