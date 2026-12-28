# -*- coding: utf-8 -*-
"""短线爆发雷达的 SQL 构建器（全量下推 PostgreSQL）。

两条路径共用同一套六维评分表达式：

* ``scan_cte()``   —— 单日扫描（每日榜单 / 回填快照）。只对「最新一天」做一次
  HashAggregate 滚动统计，一条 SQL 秒级返回候选，供 API 实时调用。
* ``panel_cte()``  —— 多日面板（历史回测）。逐日逐股计算因子与前瞻收益，
  一次重查询（约 40~60s）后写入会话级临时表，再做分组统计。

口径说明
--------
* 时间点严格：第 T 行的所有因子只用到 <= T 的行情；回测入场按 T+1 开盘价。
* 涨跌停走 market_rules 同口径：沪深主板 ST 以 2026-07-06 为界（5% → 10%），
  创业板/科创板 20%，北交所 30%，新股特殊阶段单列。
* 老数据缺 ``pre_close`` / ``turnover_rate`` 时：前者用上一交易日收盘价推导，
  后者用 ``app_radar_float_shares``（近月成交量/换手率中位数估的流通股本）折算。
"""
from __future__ import annotations

# 六维满分（合计 100）
WEIGHTS = {
    "sector": 20.0,
    "rs": 20.0,
    "volume": 20.0,
    "momentum": 15.0,
    "trend": 15.0,
    "price": 10.0,
}

DIM_LABELS = {
    "sector": "板块强度",
    "rs": "个股相对强度",
    "volume": "量价配合",
    "momentum": "短线动量",
    "trend": "趋势结构",
    "price": "价格位置",
}

# 有 SQL 谓词的策略（21 个）→ 布尔列 s_<code>；其余 11 个在 STRATEGY_REGISTRY 里标为不参与
STRATEGY_FLAGS: dict[str, str] = {
    "limit_up_breakout": "c.is_lu = 1 AND (c.lu_prev20 >= 1 OR (c.hh60_prev IS NOT NULL AND c.close >= c.hh60_prev))",
    "trend_pullback": "c.close > c.ema20 AND c.ma20 > c.ma60 AND LEAST(c.ema10, c.ma20) * 1.03 >= c.low AND c.close > c.ma20",
    "volume_surge": "c.vr >= 2 AND c.pct_chg > 3",
    "high_turnover": "c.turnover_rate >= 8 AND c.pct_chg > 0",
    "board_leader": "c.ind_rank <= 5 AND c.pct_chg >= 5",
    "multi_trend": "c.close > c.ma20 AND c.ma5 > c.ma10 AND c.ma10 > c.ma20",
    "dragon_head": "c.pct_chg >= 5 AND c.turnover_rate >= 5 AND c.amount >= 5e8",
    "yang_three_yin": "c.pct_chg BETWEEN -3 AND 3 AND c.volume < c.vma20_prev * 0.9 AND c.close > c.ma20",
    "hot_theme": "c.pct_chg >= 3 AND c.amount >= 5e8 AND c.turnover_rate >= 3",
    "low_rebound": "c.pct_chg > 0 AND c.close < c.ma20 * 1.03 AND c.close > c.ma5",
    "limit_gene": "c.lu20 >= 1 AND c.close > c.ma10 AND c.turnover_rate >= 4",
    "ma_golden": "c.close > c.ma5 AND c.ma5 > c.ma10 AND c.ma10 > c.ma20 AND c.volume > c.vma20_prev",
    "box_breakout": "c.hh20_prev IS NOT NULL AND c.close >= c.hh20_prev * 0.99 AND c.pct_chg >= 5",
    "l1l2_resonance": "c.volume >= c.vma20_prev * 1.5 AND c.pct_chg >= 3",
    "volume_breakout": "c.hh20_prev IS NOT NULL AND c.close >= c.hh20_prev * 0.99 AND c.volume >= c.vma20_prev * 1.5",
    "capital_heat": "c.volume > c.vma20_prev AND c.pct_chg > 0 AND c.ar >= 1.2",
    "w_bottom": "c.close > c.ma20 AND c.hh20_prev IS NOT NULL AND c.close < c.hh20_prev * 0.96 AND c.pct_chg >= 3",
    "bottom_volume": "c.pct_chg >= 3 AND c.close < c.ma20 AND c.volume >= c.vma20_prev * 2",
    "shrink_pullback": "c.close > c.ma20 AND c.volume < c.vma20_prev * 0.8 AND c.pct_chg < 2 AND c.pct_chg > -3",
    "limit_pullback": "c.pct_chg BETWEEN -3 AND 3 AND c.close > c.ma5 AND c.turnover_rate >= 3 AND c.lu_prev20 >= 1",
    "winrate_priority": (
        "c.close > c.ma20 AND c.ma20 > c.ma60 AND c.ma5 > c.ma10 AND c.close > c.ma5 * 0.97 "
        "AND c.close BETWEEN c.ma20 * 1.03 AND c.ma20 * 1.08 AND c.pct_chg BETWEEN 0 AND 2 "
        "AND c.amount BETWEEN 2e8 AND 2e9 AND c.turnover_rate BETWEEN 3 AND 8 AND c.vr BETWEEN 1.1 AND 2.2"
    ),
}

# 与 market_rules.limit_rule 同口径的 SQL 表达式（作用于 ts_code / trade_date / is_st / list_days）
_LIM_PCT = (
    "CASE "
    "WHEN ts_code ~ '^(300|301|688|689)' THEN CASE WHEN list_days IS NOT NULL AND list_days <= 5 THEN NULL ELSE 20.0 END "
    "WHEN ts_code ~ '^(4|8|920)' THEN CASE WHEN list_days = 1 THEN NULL ELSE 30.0 END "
    "WHEN list_days = 1 THEN 44.0 "
    "WHEN is_st AND trade_date < DATE '2026-07-06' THEN 5.0 "
    "ELSE 10.0 END"
)
_LIM_DN_PCT = (
    "CASE "
    "WHEN ts_code ~ '^(300|301|688|689)' THEN CASE WHEN list_days IS NOT NULL AND list_days <= 5 THEN NULL ELSE 20.0 END "
    "WHEN ts_code ~ '^(4|8|920)' THEN CASE WHEN list_days = 1 THEN NULL ELSE 30.0 END "
    "WHEN list_days = 1 THEN 36.0 "
    "WHEN is_st AND trade_date < DATE '2026-07-06' THEN 5.0 "
    "ELSE 10.0 END"
)


def _clamp(expr: str) -> str:
    return f"LEAST(1.0, GREATEST(0.0, {expr}))"


def _flags_sql() -> str:
    parts = [f"({expr})::int AS s_{code}" for code, expr in STRATEGY_FLAGS.items()]
    parts.append(
        "(" + " + ".join(f"(CASE WHEN {expr} THEN 1 ELSE 0 END)" for expr in STRATEGY_FLAGS.values()) + ") AS hit_count"
    )
    return ",\n         ".join(parts)


def _calc_sql() -> str:
    """六维评分 + 风险扣分（0..1 归一化后乘满分）。别名约定：f=个股因子, i=行业, d=市场。"""
    sector = f"""ROUND(({WEIGHTS["sector"]} * (
          0.45 * {_clamp("(1.0 - (i.ind_rank - 1)::float8 / GREATEST(i.ind_total - 1, 1) - 0.5) / 0.5")}
        + 0.25 * {_clamp("(i.ind_pct + 1.0) / 4.0")}
        + 0.20 * COALESCE(i.ind_up_ratio, 0)
        + 0.10 * {_clamp("(COALESCE(i.ind_amount / NULLIF(i.ind_amt_prev5, 0), 1.0) - 0.8) / 0.7")}
        ))::numeric, 2)::float8 AS sector_score"""
    rs = f"""ROUND(({WEIGHTS["rs"]} * (
          0.40 * {_clamp("(COALESCE(f.ret5, 0) - COALESCE(d.m_ret5, 0) + 0.02) / 0.12")}
        + 0.30 * {_clamp("(COALESCE(f.ret10, 0) - COALESCE(d.m_ret10, 0) + 0.03) / 0.20")}
        + 0.30 * {_clamp("(COALESCE(f.ret5, 0) - COALESCE(i.ind_ret5, 0) + 0.02) / 0.10")}
        ))::numeric, 2)::float8 AS rs_score"""
    turnover = (
        "CASE WHEN f.turnover_rate IS NULL THEN 0.0 "
        "WHEN f.turnover_rate BETWEEN 3 AND 12 THEN 1.0 "
        "WHEN f.turnover_rate < 3 THEN f.turnover_rate / 3.0 "
        "WHEN f.turnover_rate <= 25 THEN 1.0 - (f.turnover_rate - 12) / 26.0 "
        "WHEN f.turnover_rate <= 50 THEN 0.5 * (1.0 - (f.turnover_rate - 25) / 25.0) "
        "ELSE 0.0 END"
    )
    vol = f"""ROUND(({WEIGHTS["volume"]} * (
          0.35 * {_clamp("(f.vr - 0.8) / 1.7")}
        + 0.25 * ({turnover})
        + 0.25 * f.close_pos
        + 0.15 * {_clamp("(f.ar - 0.8) / 1.2")}
         ) * CASE WHEN f.pct_chg >= 0 THEN 1.0
                WHEN f.pct_chg >= -3 THEN 1.0 + f.pct_chg * 0.0833
                WHEN f.pct_chg >= -7 THEN 0.75 + (f.pct_chg + 3) * 0.0875
                ELSE 0.4 END)::numeric, 2)::float8 AS vol_score"""
    mom = f"""ROUND(({WEIGHTS["momentum"]} * (
          0.35 * {_clamp("COALESCE(f.ret3, 0) / 0.09")}
        + 0.30 * {_clamp("COALESCE(f.ret5, 0) / 0.15")}
        + 0.20 * CASE WHEN f.close >= f.hh20_prev * 0.995 THEN 1.0 WHEN f.close >= f.hh20_prev * 0.95 THEN 0.5 ELSE 0.0 END
        + 0.15 * LEAST(1.0, f.lu20 / 2.0)
        ))::numeric, 2)::float8 AS mom_score"""
    trend = f"""ROUND(({WEIGHTS["trend"]} * (
          0.25 * CASE WHEN f.close > f.ma5 THEN 1.0 ELSE 0.0 END
        + 0.15 * CASE WHEN f.ma5 > f.ma10 THEN 1.0 ELSE 0.0 END
        + 0.15 * CASE WHEN f.ma10 > f.ma20 THEN 1.0 ELSE 0.0 END
        + 0.15 * CASE WHEN f.close > f.ma20 THEN 1.0 ELSE 0.0 END
        + 0.15 * {_clamp("(f.ma20 / NULLIF(f.ma20_prev5, 0) - 1) / 0.03")}
        + 0.15 * CASE WHEN f.close > f.ema20 THEN 1.0 ELSE 0.0 END
        ))::numeric, 2)::float8 AS trend_score"""
    price = f"""ROUND(({WEIGHTS["price"]} * (
          0.40 * CASE WHEN f.hh60_prev > 0 THEN LEAST(1.0, GREATEST(0.0, 1.0 - GREATEST(1.0 - f.close / f.hh60_prev, 0) / 0.12)) ELSE 0.5 END
        + 0.30 * {_clamp("1.0 - GREATEST(COALESCE(f.ret20, 0) - 0.15, 0) / 0.35")}
        + 0.30 * {_clamp("1.0 - GREATEST(f.close / NULLIF(f.ma20, 0) - 1 - 0.08, 0) / 0.22")}
        ))::numeric, 2)::float8 AS price_score"""
    deduction = """(
          CASE WHEN (f.high - f.close) > 0.5 * (f.high - f.low) AND f.pct_chg >= 3 AND f.vr >= 1.5 THEN 5 ELSE 0 END
        + CASE WHEN f.open / NULLIF(f.pre_close, 0) - 1 >= 0.05 THEN 3 ELSE 0 END
        + CASE WHEN COALESCE(f.ret5, 0) >= 0.30 OR f.lu20 >= 3 THEN 5 ELSE 0 END
        + CASE WHEN i.ind_pct < 0 OR (1.0 - (i.ind_rank - 1)::float8 / GREATEST(i.ind_total - 1, 1)) < 0.30 THEN 4 ELSE 0 END
        + CASE WHEN f.limit_up_px IS NOT NULL AND f.close >= f.limit_up_px * 0.98 THEN 2 ELSE 0 END
        + CASE WHEN f.close / NULLIF(f.ma20, 0) - 1 > 0.20 THEN 3 ELSE 0 END
        + CASE WHEN f.turnover_rate > 25 THEN 2 ELSE 0 END
        + CASE WHEN f.is_lu = 1 AND f.limit_up_px IS NOT NULL AND f.open >= f.limit_up_px - 0.005 AND f.low >= f.limit_up_px - 0.005 THEN 2 ELSE 0 END
        ) AS deduction"""
    return ",\n         ".join([sector, rs, vol, mom, trend, price, deduction])


_META_CTE = """
meta AS MATERIALIZED (
  SELECT sb.ts_code, sb.stock_name AS name, COALESCE(sb.is_st, FALSE) AS is_st, sb.list_date,
         f.industry,
         (SELECT MIN(c.seq) FROM cal c WHERE c.trade_date >= sb.list_date) AS list_seq,
         fs.float_shares
  FROM stock_basic_info sb
  LEFT JOIN (
    SELECT DISTINCT ON (ts_code) ts_code, industry
    FROM stock_fundamentals
    WHERE industry IS NOT NULL AND industry <> ''
    ORDER BY ts_code, report_date DESC
  ) f ON f.ts_code = sb.ts_code
  LEFT JOIN app_radar_float_shares fs ON fs.ts_code = sb.ts_code
)
"""

_CAL_CTE = """
cal AS MATERIALIZED (
  SELECT trade_date, ROW_NUMBER() OVER (ORDER BY trade_date) AS seq FROM trade_calendar
)
"""

_SCORED_TAIL = f"""
calc AS (
  SELECT f.ts_code, f.trade_date, f.name, f.industry, f.is_st, f.list_days,
         f.open, f.high, f.low, f.close, f.pre_close, f.volume, f.amount, f.pct_chg,
         f.turnover_rate, f.total_market_cap, f.pe_ratio, f.pb_ratio,
         f.ma5, f.ma10, f.ma20, f.ma60, f.ema10, f.ema20, f.atr14,
         f.hh20_prev, f.hh60_prev, f.ll10, f.vr, f.ar, f.vwap,
         f.ret1, f.ret3, f.ret5, f.ret10, f.ret20, f.close_pos,
         f.lu20, f.lu_prev20, f.lu_streak, f.is_lu, f.is_ld, f.limit_up_px, f.limit_dn_px,
         f.vma20_prev, f.ama20_prev, f.bars,
         i.ind_pct, i.ind_up_ratio, i.ind_rank, i.ind_total, i.ind_ret5,
         d.m_ret, d.breadth, d.lu_count, d.ld_count, d.total_amount, d.total_stocks,
         d.eq_index, d.eq_ma10, d.amt_ma5, d.lu_ma5, d.m_ret5, d.m_ret10,
         {_calc_sql()}
  FROM {{src}} f
  JOIN ind2 i ON i.industry = f.industry{{ind_join}}
  JOIN {{mkt_src}} d ON {{mkt_join}}
),
scored AS (
  SELECT c.*,
         {_flags_sql()},
         ROUND(GREATEST(0.0, LEAST(100.0, c.sector_score + c.rs_score + c.vol_score + c.mom_score + c.trend_score + c.price_score - c.deduction))::numeric, 1)::float8 AS total_score
  FROM calc c
),
universe AS (
  SELECT p.*,
         CASE WHEN p.total_score >= 85 THEN 'S' WHEN p.total_score >= 75 THEN 'A'
              WHEN p.total_score >= 65 THEN 'B' WHEN p.total_score >= 55 THEN 'C' ELSE 'D' END AS grade,
         COUNT(*) FILTER (WHERE p.hit_count >= 1) OVER (PARTITION BY p.trade_date) AS prefiltered_cnt,
         COUNT(*) FILTER (WHERE p.total_score >= 55) OVER (PARTITION BY p.trade_date) AS qualified_cnt,
         COUNT(*) FILTER (WHERE p.total_score >= 85) OVER (PARTITION BY p.trade_date) AS grade_s_cnt,
         COUNT(*) FILTER (WHERE p.total_score >= 75 AND p.total_score < 85) OVER (PARTITION BY p.trade_date) AS grade_a_cnt,
         COUNT(*) FILTER (WHERE p.total_score >= 65 AND p.total_score < 75) OVER (PARTITION BY p.trade_date) AS grade_b_cnt,
         COUNT(*) FILTER (WHERE p.total_score >= 55 AND p.total_score < 65) OVER (PARTITION BY p.trade_date) AS grade_c_cnt,
         COUNT(*) OVER (PARTITION BY p.trade_date) AS scanned_cnt
  FROM scored p
  WHERE p.bars >= 60
    AND p.pre_close IS NOT NULL AND p.pre_close > 0
    AND NOT p.is_st
    AND POSITION('ST' IN UPPER(COALESCE(p.name, ''))) = 0
    AND POSITION('退' IN COALESCE(p.name, '')) = 0
    AND p.list_days >= 60
    AND p.amount >= 1e8
    AND p.pct_chg IS NOT NULL AND ABS(p.pct_chg) <= 31
    AND p.close >= 2
    AND p.atr14::text NOT IN ('NaN', 'Infinity', '-Infinity')
    AND p.close::text NOT IN ('NaN', 'Infinity', '-Infinity')
    AND p.ma20 IS NOT NULL AND p.ma60 IS NOT NULL AND p.hh20_prev IS NOT NULL
),
ranked AS (
  SELECT u.*, ROW_NUMBER() OVER (PARTITION BY u.trade_date ORDER BY u.total_score DESC, u.amount DESC) AS rk
  FROM universe u
)
"""


def scan_cte(lookback: int = 66) -> str:
    """单日扫描 SQL（参数：%(d)s 与市场环境标量 m_ret/breadth/lu_count/...）。

    只对每只股票在回看窗口内做一次 HashAggregate，得到「最新一天」的全部因子。
    """
    tail = _SCORED_TAIL.format(src="day_rows", ind_join="", mkt_src="mkt1", mkt_join="TRUE")
    return f"""
params AS MATERIALIZED (SELECT %(d)s::date AS d),
cal AS MATERIALIZED (
  -- 盘中当日尚无日线、trade_calendar 还没有今天：把目标日并入日历，
  -- 否则 base JOIN cal 会把全部盘中快照行丢弃（扫描池=0）。
  SELECT trade_date, ROW_NUMBER() OVER (ORDER BY trade_date) AS seq FROM (
    SELECT trade_date FROM trade_calendar
    UNION
    SELECT (SELECT d FROM params) WHERE %(snap_stage)s::text IS NOT NULL
  ) t
),
lb AS (
  SELECT MIN(trade_date) AS lb_start, MAX(trade_date) AS lb_end FROM (
    SELECT trade_date FROM cal WHERE trade_date < (SELECT d FROM params)
    ORDER BY trade_date DESC LIMIT {int(lookback)}
  ) x
),
lb_ind AS (
  SELECT MIN(trade_date) AS d0 FROM (
    SELECT trade_date FROM cal WHERE trade_date < (SELECT d FROM params)
    ORDER BY trade_date DESC LIMIT 6
  ) x
),
{_META_CTE},
quotes AS (
  -- 收盘后定稿（%(snap_stage)s 为 NULL）：只用 daily_quotes；
  -- 盘中阶段（pre / confirm）：当日行改用盘中快照，绝不使用收盘后的日线数据。
  SELECT q.ts_code, q.trade_date,
         q.open::float8 AS open, q.high::float8 AS high, q.low::float8 AS low, q.close::float8 AS close,
         q.pre_close::float8 AS raw_pc, q.volume::float8 AS volume, q.amount::float8 AS amount,
         q.pct_chg::float8 AS raw_pct, q.turnover_rate::float8 AS raw_tr,
         q.total_market_cap::float8 AS total_market_cap, q.pe_ratio::float8 AS pe_ratio,
         q.pb_ratio::float8 AS pb_ratio
  FROM daily_quotes q
  WHERE q.trade_date >= (SELECT lb_start FROM lb) AND q.trade_date <= (SELECT d FROM params)
    AND q.close IS NOT NULL AND q.close > 0
    AND NOT (
      q.trade_date = (SELECT d FROM params)
      AND %(snap_stage)s::text IS NOT NULL
      AND EXISTS (
        SELECT 1 FROM app_radar_intraday_quotes s
        WHERE s.trade_date = (SELECT d FROM params) AND s.stage = %(snap_stage)s::text
      )
    )
  UNION ALL
  SELECT s.ts_code, s.trade_date,
         s.open::float8, s.high::float8, s.low::float8, s.close::float8,
         s.pre_close::float8, s.volume::float8, s.amount::float8,
         s.pct_chg::float8, s.turnover_rate::float8,
         s.total_market_cap::float8, s.pe_ratio::float8, s.pb_ratio::float8
  FROM app_radar_intraday_quotes s
  WHERE %(snap_stage)s::text IS NOT NULL
    AND s.trade_date = (SELECT d FROM params)
    AND s.stage = %(snap_stage)s::text
    AND s.close > 0
),
base AS (
  SELECT q.ts_code, q.trade_date,
         q.open, q.high, q.low, q.close,
         q.raw_pc, q.volume, q.amount,
         q.raw_pct, q.raw_tr,
         q.total_market_cap, q.pe_ratio, q.pb_ratio,
         m.name, m.is_st, COALESCE(m.industry, '未分类') AS industry, m.float_shares,
         GREATEST(c.seq - COALESCE(m.list_seq, c.seq - 9999) + 1, 1) AS list_days
  FROM quotes q
  JOIN meta m ON m.ts_code = q.ts_code
  JOIN cal c ON c.trade_date = q.trade_date
),
b2 AS (
  SELECT b.*,
         ROW_NUMBER() OVER (PARTITION BY ts_code ORDER BY trade_date DESC) AS rn,
         COALESCE(NULLIF(b.raw_pc, 0), LEAD(b.close) OVER (PARTITION BY ts_code ORDER BY b.trade_date DESC)) AS pre_close
  FROM base b
),
b3 AS (
  SELECT b2.*, GREATEST(high - low, ABS(high - pre_close), ABS(low - pre_close)) AS tr,
         CASE WHEN high > low THEN (close - low) / (high - low) WHEN pre_close > 0 AND close > pre_close THEN 1.0 WHEN pre_close > 0 AND close < pre_close THEN 0.0 ELSE 0.5 END AS close_pos,
         CASE WHEN pre_close > 0 THEN (close / pre_close - 1) * 100.0 END AS pct_chg,
         COALESCE(raw_tr, CASE WHEN float_shares > 0 THEN LEAST(GREATEST(volume / float_shares * 100.0, 0.01), 80.0) END) AS turnover_rate,
         {_LIM_PCT} AS lim_pct,
         {_LIM_DN_PCT} AS lim_dn_pct
  FROM b2
),
f2 AS (
  SELECT b3.*,
    CASE WHEN lim_pct IS NOT NULL AND close >= ROUND((pre_close * (1 + lim_pct / 100.0))::numeric, 2)::float8 - 0.005 THEN 1 ELSE 0 END AS is_lu,
    CASE WHEN lim_dn_pct IS NOT NULL AND close <= ROUND((pre_close * (1 - lim_dn_pct / 100.0))::numeric, 2)::float8 + 0.005 THEN 1 ELSE 0 END AS is_ld,
    CASE WHEN lim_pct IS NOT NULL THEN ROUND((pre_close * (1 + lim_pct / 100.0))::numeric, 2)::float8 END AS limit_up_px,
    CASE WHEN lim_dn_pct IS NOT NULL THEN ROUND((pre_close * (1 - lim_dn_pct / 100.0))::numeric, 2)::float8 END AS limit_dn_px
  FROM b3
),
agg AS (
  SELECT ts_code,
    COUNT(*) AS bars,
    MAX(trade_date) AS trade_date,
    MAX(name) FILTER (WHERE rn = 1) AS name,
    MAX(industry) FILTER (WHERE rn = 1) AS industry,
    BOOL_OR(is_st) FILTER (WHERE rn = 1) AS is_st,
    MAX(list_days) FILTER (WHERE rn = 1) AS list_days,
    MAX(open) FILTER (WHERE rn = 1) AS open,
    MAX(high) FILTER (WHERE rn = 1) AS high,
    MAX(low) FILTER (WHERE rn = 1) AS low,
    MAX(close) FILTER (WHERE rn = 1) AS close,
    MAX(pre_close) FILTER (WHERE rn = 1) AS pre_close,
    MAX(volume) FILTER (WHERE rn = 1) AS volume,
    MAX(amount) FILTER (WHERE rn = 1) AS amount,
    MAX(pct_chg) FILTER (WHERE rn = 1) AS pct_chg,
    MAX(turnover_rate) FILTER (WHERE rn = 1) AS turnover_rate,
    MAX(total_market_cap) FILTER (WHERE rn = 1) AS total_market_cap,
    MAX(pe_ratio) FILTER (WHERE rn = 1) AS pe_ratio,
    MAX(pb_ratio) FILTER (WHERE rn = 1) AS pb_ratio,
    MAX(close_pos) FILTER (WHERE rn = 1) AS close_pos,
    MAX(is_lu) FILTER (WHERE rn = 1) AS is_lu,
    MAX(is_ld) FILTER (WHERE rn = 1) AS is_ld,
    MAX(limit_up_px) FILTER (WHERE rn = 1) AS limit_up_px,
    MAX(limit_dn_px) FILTER (WHERE rn = 1) AS limit_dn_px,
    AVG(close) FILTER (WHERE rn <= 5) AS ma5,
    AVG(close) FILTER (WHERE rn <= 10) AS ma10,
    AVG(close) FILTER (WHERE rn <= 20) AS ma20,
    AVG(close) FILTER (WHERE rn <= 60) AS ma60,
    SUM(close * POWER(1.2222222, -rn)) FILTER (WHERE rn <= 30) / NULLIF(SUM(POWER(1.2222222, -rn)) FILTER (WHERE rn <= 30), 0) AS ema10,
    SUM(close * POWER(1.1052632, -rn)) FILTER (WHERE rn <= 40) / NULLIF(SUM(POWER(1.1052632, -rn)) FILTER (WHERE rn <= 40), 0) AS ema20,
    AVG(tr) FILTER (WHERE rn <= 14) AS atr14,
    AVG(volume) FILTER (WHERE rn BETWEEN 2 AND 21) AS vma20_prev,
    AVG(amount) FILTER (WHERE rn BETWEEN 2 AND 21) AS ama20_prev,
    MAX(high) FILTER (WHERE rn BETWEEN 2 AND 21) AS hh20_prev,
    MAX(high) FILTER (WHERE rn BETWEEN 2 AND 61) AS hh60_prev,
    MIN(low) FILTER (WHERE rn <= 10) AS ll10,
    AVG(close) FILTER (WHERE rn BETWEEN 6 AND 25) AS ma20_prev5,
    MAX(close) FILTER (WHERE rn = 2) AS c1,
    MAX(close) FILTER (WHERE rn = 4) AS c3,
    MAX(close) FILTER (WHERE rn = 6) AS c5,
    MAX(close) FILTER (WHERE rn = 11) AS c10,
    MAX(close) FILTER (WHERE rn = 21) AS c20,
    SUM(is_lu) FILTER (WHERE rn <= 20) AS lu20,
    SUM(is_lu) FILTER (WHERE rn BETWEEN 2 AND 21) AS lu_prev20,
    COALESCE(MIN(rn) FILTER (WHERE is_lu = 0) - 1, COUNT(*)) AS lu_streak
  FROM f2
  GROUP BY ts_code
  HAVING MAX(trade_date) = (SELECT d FROM params)
),
day_rows AS (
  SELECT a.*,
    a.close / NULLIF(a.c1, 0) - 1 AS ret1,
    a.close / NULLIF(a.c3, 0) - 1 AS ret3,
    a.close / NULLIF(a.c5, 0) - 1 AS ret5,
    a.close / NULLIF(a.c10, 0) - 1 AS ret10,
    a.close / NULLIF(a.c20, 0) - 1 AS ret20,
    a.volume / NULLIF(a.vma20_prev, 0) AS vr,
    a.amount / NULLIF(a.ama20_prev, 0) AS ar,
    a.amount / NULLIF(a.volume, 0) AS vwap
  FROM agg a
),
ind AS (
  SELECT industry,
         AVG(pct_chg) AS ind_pct,
         AVG(CASE WHEN pct_chg > 0 THEN 1.0 ELSE 0.0 END) AS ind_up_ratio,
         SUM(amount) AS ind_amount,
         AVG(ret5) AS ind_ret5,
         COUNT(*) AS ind_count
  FROM day_rows GROUP BY industry
),
ind_prev AS (
  SELECT x.industry, AVG(x.amt) AS amt
  FROM (
    SELECT q.trade_date, m2.industry, SUM(q.amount::float8) AS amt
    FROM daily_quotes q
    JOIN meta m2 ON m2.ts_code = q.ts_code
    WHERE q.trade_date >= (SELECT d0 FROM lb_ind) AND q.trade_date < (SELECT d FROM params)
    GROUP BY q.trade_date, m2.industry
  ) x
  GROUP BY x.industry
),
ind2 AS (
  SELECT i.*,
         RANK() OVER (ORDER BY i.ind_pct DESC NULLS LAST) AS ind_rank,
         COUNT(*) OVER () AS ind_total,
         ip.amt AS ind_amt_prev5
  FROM ind i LEFT JOIN ind_prev ip ON ip.industry = i.industry
),
mkt1 AS (
  SELECT %(m_ret)s::float8 AS m_ret, %(breadth)s::float8 AS breadth,
         %(lu_count)s::int AS lu_count, %(ld_count)s::int AS ld_count,
         %(total_amount)s::float8 AS total_amount, %(total_stocks)s::int AS total_stocks,
         %(eq_index)s::float8 AS eq_index, %(eq_ma10)s::float8 AS eq_ma10,
         %(amt_ma5)s::float8 AS amt_ma5, %(lu_ma5)s::float8 AS lu_ma5,
         %(m_ret5)s::float8 AS m_ret5, %(m_ret10)s::float8 AS m_ret10
),
{tail}
"""


def panel_cte(lookback: int = 68) -> str:
    """多日回测面板 SQL（参数：%(d_start)s / %(d_end)s / %(d_data_end)s / %(cost)s）。"""
    tail = _SCORED_TAIL.format(
        src="(SELECT * FROM f3 WHERE trade_date BETWEEN (SELECT d_start FROM params) AND (SELECT d_end FROM params))",
        ind_join=" AND i.trade_date = f.trade_date", mkt_src="mkt3", mkt_join="d.trade_date = f.trade_date"
    )
    return f"""
params AS MATERIALIZED (
  SELECT %(d_start)s::date AS d_start, %(d_end)s::date AS d_end, %(d_data_end)s::date AS d_data_end
),
{_CAL_CTE},
lb AS (
  SELECT MIN(trade_date) AS lb_start FROM (
    SELECT trade_date FROM cal WHERE trade_date < (SELECT d_start FROM params)
    ORDER BY trade_date DESC LIMIT {int(lookback)}
  ) x
),
lb_ind AS (
  SELECT MIN(trade_date) AS d0 FROM (
    SELECT trade_date FROM cal WHERE trade_date < (SELECT d_start FROM params)
    ORDER BY trade_date DESC LIMIT 6
  ) x
),
{_META_CTE},
base AS (
  SELECT q.ts_code, q.trade_date, c.seq,
         q.open::float8 AS open, q.high::float8 AS high, q.low::float8 AS low, q.close::float8 AS close,
         q.pre_close::float8 AS raw_pc, q.volume::float8 AS volume, q.amount::float8 AS amount,
         q.pct_chg::float8 AS raw_pct, q.turnover_rate::float8 AS raw_tr,
         q.total_market_cap::float8 AS total_market_cap, q.pe_ratio::float8 AS pe_ratio,
         q.pb_ratio::float8 AS pb_ratio,
         m.name, m.is_st, COALESCE(m.industry, '未分类') AS industry, m.float_shares,
         GREATEST(c.seq - COALESCE(m.list_seq, c.seq - 9999) + 1, 1) AS list_days
  FROM daily_quotes q
  JOIN meta m ON m.ts_code = q.ts_code
  JOIN cal c ON c.trade_date = q.trade_date
  WHERE q.trade_date >= (SELECT lb_start FROM lb) AND q.trade_date <= (SELECT d_data_end FROM params)
    AND q.close IS NOT NULL AND q.close > 0
),
b2 AS (
  SELECT b.*, ROW_NUMBER() OVER (PARTITION BY ts_code ORDER BY trade_date) AS rn,
         COALESCE(NULLIF(b.raw_pc, 0), LAG(b.close) OVER (PARTITION BY ts_code ORDER BY b.trade_date)) AS pre_close
  FROM base b
),
b3 AS (
  SELECT b2.*, GREATEST(high - low, ABS(high - pre_close), ABS(low - pre_close)) AS tr,
         CASE WHEN high > low THEN (close - low) / (high - low) WHEN pre_close > 0 AND close > pre_close THEN 1.0 WHEN pre_close > 0 AND close < pre_close THEN 0.0 ELSE 0.5 END AS close_pos,
         CASE WHEN pre_close > 0 THEN (close / pre_close - 1) * 100.0 END AS pct_chg,
         COALESCE(raw_tr, CASE WHEN float_shares > 0 THEN LEAST(GREATEST(volume / float_shares * 100.0, 0.01), 80.0) END) AS turnover_rate,
         {_LIM_PCT} AS lim_pct,
         {_LIM_DN_PCT} AS lim_dn_pct
  FROM b2
),
f2 AS (
  SELECT b3.*,
    CASE WHEN lim_pct IS NOT NULL AND close >= ROUND((pre_close * (1 + lim_pct / 100.0))::numeric, 2)::float8 - 0.005 THEN 1 ELSE 0 END AS is_lu,
    CASE WHEN lim_dn_pct IS NOT NULL AND close <= ROUND((pre_close * (1 - lim_dn_pct / 100.0))::numeric, 2)::float8 + 0.005 THEN 1 ELSE 0 END AS is_ld,
    CASE WHEN lim_pct IS NOT NULL THEN ROUND((pre_close * (1 + lim_pct / 100.0))::numeric, 2)::float8 END AS limit_up_px,
    CASE WHEN lim_dn_pct IS NOT NULL THEN ROUND((pre_close * (1 - lim_dn_pct / 100.0))::numeric, 2)::float8 END AS limit_dn_px
  FROM b3
),
cum AS (
  SELECT f2.*,
    SUM(close) OVER w AS s_close,
    SUM(tr) OVER w AS s_tr,
    SUM(volume) OVER w AS s_vol,
    SUM(amount) OVER w AS s_amt,
    SUM(is_lu) OVER w AS s_lu,
    SUM(close * POWER(1.2222222, rn)) OVER w AS s_e10n,
    SUM(POWER(1.2222222, rn)) OVER w AS s_e10d,
    SUM(close * POWER(1.1052632, rn)) OVER w AS s_e20n,
    SUM(POWER(1.1052632, rn)) OVER w AS s_e20d,
    MAX(CASE WHEN is_lu = 0 THEN rn END) OVER w AS last_non_lu
  FROM f2
  WINDOW w AS (PARTITION BY ts_code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
),
lagd AS (
  SELECT c.*,
    LAG(s_close, 5) OVER w AS l_c5, LAG(s_close, 10) OVER w AS l_c10, LAG(s_close, 20) OVER w AS l_c20,
    LAG(s_close, 25) OVER w AS l_c25, LAG(s_close, 60) OVER w AS l_c60,
    LAG(s_tr, 14) OVER w AS l_tr14,
    LAG(s_vol, 1) OVER w AS l_vol1, LAG(s_vol, 21) OVER w AS l_vol21,
    LAG(s_amt, 1) OVER w AS l_amt1, LAG(s_amt, 21) OVER w AS l_amt21,
    LAG(s_e10n, 30) OVER w AS l_e10n, LAG(s_e10d, 30) OVER w AS l_e10d,
    LAG(s_e20n, 40) OVER w AS l_e20n, LAG(s_e20d, 40) OVER w AS l_e20d,
    LAG(s_lu, 1) OVER w AS l_lu1, LAG(s_lu, 20) OVER w AS l_lu20, LAG(s_lu, 21) OVER w AS l_lu21,
    LAG(close, 1) OVER w AS c1, LAG(close, 3) OVER w AS c3, LAG(close, 5) OVER w AS c5,
    LAG(close, 10) OVER w AS c10, LAG(close, 20) OVER w AS c20
  FROM cum c
  WINDOW w AS (PARTITION BY ts_code ORDER BY trade_date)
),
feat AS (
  SELECT lagd.*,
    (s_close - COALESCE(l_c5, 0)) / LEAST(rn, 5) AS ma5,
    (s_close - COALESCE(l_c10, 0)) / LEAST(rn, 10) AS ma10,
    (s_close - COALESCE(l_c20, 0)) / LEAST(rn, 20) AS ma20,
    (s_close - COALESCE(l_c60, 0)) / LEAST(rn, 60) AS ma60,
    (s_e10n - COALESCE(l_e10n, 0)) / NULLIF(s_e10d - COALESCE(l_e10d, 0), 0) AS ema10,
    (s_e20n - COALESCE(l_e20n, 0)) / NULLIF(s_e20d - COALESCE(l_e20d, 0), 0) AS ema20,
    (s_tr - COALESCE(l_tr14, 0)) / LEAST(rn, 14) AS atr14,
    CASE WHEN rn > 1 THEN (l_vol1 - COALESCE(l_vol21, 0)) / LEAST(rn - 1, 20) END AS vma20_prev,
    CASE WHEN rn > 1 THEN (l_amt1 - COALESCE(l_amt21, 0)) / LEAST(rn - 1, 20) END AS ama20_prev,
    CASE WHEN rn > 5 THEN (l_c5 - COALESCE(l_c25, 0)) / LEAST(rn - 5, 20) END AS ma20_prev5,
    s_lu - COALESCE(l_lu20, 0) AS lu20,
    COALESCE(l_lu1, 0) - COALESCE(l_lu21, 0) AS lu_prev20,
    rn - COALESCE(last_non_lu, 0) AS lu_streak
  FROM lagd
),
hl AS (
  SELECT feat.*,
    MAX(high) OVER w60p AS hh60_prev,
    MAX(high) OVER w20p AS hh20_prev,
    MIN(low) OVER w10 AS ll10
  FROM feat
  WINDOW
    w60p AS (PARTITION BY ts_code ORDER BY trade_date ROWS BETWEEN 60 PRECEDING AND 1 PRECEDING),
    w20p AS (PARTITION BY ts_code ORDER BY trade_date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),
    w10 AS (PARTITION BY ts_code ORDER BY trade_date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW)
),
f3 AS MATERIALIZED (
  SELECT ts_code, trade_date, seq, name, industry, is_st, list_days,
    open, high, low, close, pre_close, volume, amount, pct_chg, turnover_rate,
    total_market_cap, pe_ratio, pb_ratio,
    ma5, ma10, ma20, ma60, ema10, ema20, atr14, hh20_prev, hh60_prev, ll10, ma20_prev5,
    volume / NULLIF(vma20_prev, 0) AS vr,
    amount / NULLIF(ama20_prev, 0) AS ar,
    amount / NULLIF(volume, 0) AS vwap,
    close / NULLIF(c1, 0) - 1 AS ret1,
    close / NULLIF(c3, 0) - 1 AS ret3,
    close / NULLIF(c5, 0) - 1 AS ret5,
    close / NULLIF(c10, 0) - 1 AS ret10,
    close / NULLIF(c20, 0) - 1 AS ret20,
    close_pos,
    lu20, lu_prev20, lu_streak, is_lu, is_ld, limit_up_px, limit_dn_px,
    vma20_prev, ama20_prev, rn AS bars
  FROM hl
),
mkt AS (
  SELECT trade_date, AVG(pct_chg) AS m_ret,
         AVG(CASE WHEN pct_chg > 0 THEN 1.0 ELSE 0.0 END) AS breadth,
         SUM(is_lu) AS lu_count, SUM(is_ld) AS ld_count,
         SUM(amount) AS total_amount, COUNT(*) AS total_stocks
  FROM f3 GROUP BY trade_date
),
mkt2 AS (
  SELECT mkt.*,
    1000 * EXP(SUM(LN(GREATEST(1 + LEAST(GREATEST(COALESCE(m_ret, 0), -20), 20) / 100.0, 0.01))) OVER (ORDER BY trade_date)) AS eq_index
  FROM mkt
),
mkt3 AS (
  SELECT mkt2.*,
    AVG(eq_index) OVER (ORDER BY trade_date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS eq_ma10,
    AVG(total_amount) OVER (ORDER BY trade_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS amt_ma5,
    AVG(lu_count) OVER (ORDER BY trade_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS lu_ma5,
    eq_index / NULLIF(LAG(eq_index, 5) OVER (ORDER BY trade_date), 0) - 1 AS m_ret5,
    eq_index / NULLIF(LAG(eq_index, 10) OVER (ORDER BY trade_date), 0) - 1 AS m_ret10
  FROM mkt2
),
ind AS (
  SELECT trade_date, industry,
         AVG(pct_chg) AS ind_pct,
         AVG(CASE WHEN pct_chg > 0 THEN 1.0 ELSE 0.0 END) AS ind_up_ratio,
         SUM(amount) AS ind_amount,
         AVG(ret5) AS ind_ret5,
         COUNT(*) AS ind_count
  FROM f3
  WHERE trade_date BETWEEN (SELECT d0 FROM lb_ind) AND (SELECT d_end FROM params)
  GROUP BY trade_date, industry
),
ind2 AS (
  SELECT ind.*,
    RANK() OVER (PARTITION BY trade_date ORDER BY ind_pct DESC NULLS LAST) AS ind_rank,
    COUNT(*) OVER (PARTITION BY trade_date) AS ind_total,
    AVG(ind_amount) OVER (PARTITION BY industry ORDER BY trade_date ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING) AS ind_amt_prev5
  FROM ind
),
{tail},
fwd AS (
  SELECT ts_code, trade_date, seq,
    LEAD(trade_date, 1) OVER w AS n1_date, LEAD(trade_date, 2) OVER w AS n2_date, LEAD(trade_date, 3) OVER w AS n3_date,
    LEAD(seq, 1) OVER w AS n1_seq,
    LEAD(open, 1) OVER w AS n1_open, LEAD(open, 2) OVER w AS n2_open, LEAD(open, 3) OVER w AS n3_open, LEAD(open, 4) OVER w AS n4_open, LEAD(open, 5) OVER w AS n5_open,
    LEAD(high, 1) OVER w AS n1_high, LEAD(high, 2) OVER w AS n2_high, LEAD(high, 3) OVER w AS n3_high,
    LEAD(low, 1) OVER w AS n1_low, LEAD(low, 2) OVER w AS n2_low, LEAD(low, 3) OVER w AS n3_low,
    LEAD(close, 1) OVER w AS n1_close, LEAD(close, 2) OVER w AS n2_close, LEAD(close, 3) OVER w AS n3_close, LEAD(close, 4) OVER w AS n4_close,
    LEAD(is_lu, 1) OVER w AS n1_lu, LEAD(is_ld, 1) OVER w AS n1_ld, LEAD(is_ld, 2) OVER w AS n2_ld, LEAD(is_ld, 3) OVER w AS n3_ld, LEAD(is_ld, 4) OVER w AS n4_ld,
    LEAD(limit_up_px, 1) OVER w AS n1_limit_up_px
  FROM (SELECT ts_code, trade_date, seq, open, high, low, close, is_lu, is_ld, limit_up_px
        FROM f3 WHERE trade_date >= (SELECT d_start FROM params)) f3f
  WINDOW w AS (PARTITION BY ts_code ORDER BY trade_date)
),
panel0 AS (
  SELECT r.*, f.n1_date, f.n1_open, f.n2_open, f.n3_open, f.n4_open, f.n5_open,
         f.n1_high, f.n2_high, f.n3_high, f.n1_low, f.n2_low, f.n3_low,
         f.n1_close, f.n2_close, f.n3_close, f.n4_close,
         f.n1_lu, f.n1_ld, f.n2_ld, f.n3_ld, f.n4_ld,
         CASE WHEN f.n1_date IS NULL THEN '无行情'
              WHEN f.n1_seq IS DISTINCT FROM f.seq + 1 THEN '停牌'
              WHEN f.n1_open IS NULL OR f.n1_open <= 0 THEN '停牌'
              WHEN f.n1_limit_up_px IS NOT NULL AND f.n1_open >= f.n1_limit_up_px - 0.005 THEN '开盘涨停'
              ELSE 'ok' END AS entry_status
  FROM ranked r
  JOIN fwd f ON f.ts_code = r.ts_code AND f.trade_date = r.trade_date
  WHERE r.trade_date BETWEEN (SELECT d_start FROM params) AND (SELECT d_end FROM params)
    AND (r.hit_count >= 1 OR r.total_score >= 55 OR r.rk <= 15)
),
panel1 AS (
  SELECT p.*,
         CASE WHEN p.entry_status = 'ok' AND p.n1_open > 0 THEN p.n1_open * (1 + %(cost)s::float8 / 2.0) END AS entry_price,
         CASE WHEN p.entry_status = 'ok' AND p.n1_open > 0 THEN 1 ELSE 0 END AS entry_ok,
         CASE WHEN p.n1_lu = 1 THEN 1 ELSE 0 END AS entry_limit_up
  FROM panel0 p
),
panel AS (
  SELECT p.*,
    -- 跌停卖不出：顺延到下一交易日开盘；若下一日行情尚未出现则收益记 NULL（待确认），
    -- 绝不能用跌停日收盘价冒充可成交退出价。
    CASE WHEN p.entry_ok = 1 THEN
      (CASE WHEN p.n2_ld = 1 THEN p.n3_open ELSE p.n2_close END) * (1 - %(cost)s::float8 / 2.0) / NULLIF(p.entry_price, 0) - 1 END AS d1_ret,
    CASE WHEN p.entry_ok = 1 THEN
      (CASE WHEN p.n3_ld = 1 THEN p.n4_open ELSE p.n3_close END) * (1 - %(cost)s::float8 / 2.0) / NULLIF(p.entry_price, 0) - 1 END AS d2_ret,
    CASE WHEN p.entry_ok = 1 THEN
      (CASE WHEN p.n4_ld = 1 THEN p.n5_open ELSE p.n4_close END) * (1 - %(cost)s::float8 / 2.0) / NULLIF(p.entry_price, 0) - 1 END AS d3_ret,
    CASE WHEN p.entry_ok = 1 AND (p.n2_ld = 1 OR p.n3_ld = 1 OR p.n4_ld = 1) THEN 1 ELSE 0 END AS exit_deferred,
    CASE WHEN p.entry_ok = 1 THEN
      GREATEST(p.n1_high, p.n2_high, p.n3_high) / NULLIF(p.entry_price, 0) - 1 END AS max_up_3d,
    CASE WHEN p.entry_ok = 1 THEN
      LEAST(p.n1_low, p.n2_low, p.n3_low) / NULLIF(p.entry_price, 0) - 1 END AS max_dd_3d,
    CASE WHEN p.entry_ok = 1 AND p.n4_ld = 1 THEN p.n5_open
         WHEN p.entry_ok = 1 THEN p.n4_close END AS exit_d3_price
  FROM panel1 p
)
SELECT {PANEL_COLUMNS} FROM panel
"""


# 扫描返回列（与 scan_cte / panel_cte 的 ranked 输出对齐）
SCAN_COLUMNS = """
  rk, trade_date, ts_code, name, industry, close, pct_chg, turnover_rate, amount, total_market_cap,
  is_lu, is_ld, limit_up_px, limit_dn_px, lu20, lu_streak, open, high, low, pre_close, volume, vwap, atr14,
  ma5, ma10, ma20, ma60, ema10, ema20, hh20_prev, hh60_prev, ll10, vr, ar,
  ret1, ret3, ret5, ret10, ret20, close_pos, list_days, pe_ratio, pb_ratio,
  ind_pct, ind_up_ratio, ind_rank, ind_total, ind_ret5,
  m_ret, breadth, lu_count, ld_count, total_amount, total_stocks, eq_index, eq_ma10, amt_ma5, lu_ma5,
  sector_score, rs_score, vol_score, mom_score, trend_score, price_score, deduction, total_score, grade, hit_count,
  prefiltered_cnt, qualified_cnt, scanned_cnt,
  grade_s_cnt, grade_a_cnt, grade_b_cnt, grade_c_cnt
"""
FLAG_COLUMNS = ", ".join(f"s_{c}" for c in STRATEGY_FLAGS)
SCAN_COLUMNS_ALL = SCAN_COLUMNS.rstrip().rstrip(",") + ",\n  " + FLAG_COLUMNS
PANEL_COLUMNS = SCAN_COLUMNS_ALL + """
  , n1_date, n1_open, n2_open, n3_open, n4_open, n1_high, n2_high, n3_high, n1_low, n2_low, n3_low,
  n1_close, n2_close, n3_close,
  entry_status, entry_ok, entry_price, entry_limit_up, d1_ret, d2_ret, d3_ret,
  max_up_3d, max_dd_3d, exit_deferred, exit_d3_price
"""
