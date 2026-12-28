# -*- coding: utf-8 -*-
"""短线爆发雷达（1~3 日强势股雷达）—— 四层漏斗服务层。

    第一层  市场情绪过滤   market_env()      → 市场状态 / 风险等级 / 仓位建议
    第二层  短线机会发现   STRATEGY_REGISTRY → 32 个旧策略重组为 21 个有效信号 + 11 个不参与
    第三层  100 分综合评分 radar_sql 下推   → 六维得分 - 风险扣分 → S/A/B/C/D
    第四层  观察价与风险   build_watch_plan() → 突破型 / 趋势回踩型 / 放量启动型

数据全部来自本地 PostgreSQL（daily_quotes + stock_basic_info + stock_fundamentals），
聚合全部下推到 SQL，回传结果集 < 100 KB。每日扫描结果落库 app_radar_candidates /
app_radar_scans，供历史验证与次日跟踪。
"""
from __future__ import annotations

import math
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from psycopg2.extras import Json, execute_values

from ..cache import cache_get, cache_set, ttl_cache
from ..db import db_session, execute, query, query_one, scalar
from . import market_rules
from . import radar_sql as rs
from .market import latest_trade_date

# ---------------------------------------------------------------------------
# 常量：策略注册表（32 个旧策略 → 21 个有效信号 + 11 个不参与）
# ---------------------------------------------------------------------------
# 有效策略的中文名 / 家族（与 app_strategy_defs 对齐）
_ACTIVE_META = {
    "limit_up_breakout": ("涨停突破", "momentum"),
    "trend_pullback": ("趋势回踩", "trend"),
    "volume_surge": ("放量异动", "volume"),
    "high_turnover": ("高换手活跃", "activity"),
    "board_leader": ("板块龙头联动", "sector"),
    "multi_trend": ("多头趋势跟踪", "trend"),
    "dragon_head": ("龙头策略", "momentum"),
    "yang_three_yin": ("一阳夹三阴", "pattern"),
    "hot_theme": ("热点题材", "sector"),
    "low_rebound": ("低位反弹精选", "reversal"),
    "limit_gene": ("涨停基因", "momentum"),
    "ma_golden": ("均线金叉", "trend"),
    "box_breakout": ("箱体首板突破", "pattern"),
    "l1l2_resonance": ("L1-L2量价共振", "volume"),
    "volume_breakout": ("放量突破", "volume"),
    "capital_heat": ("资金热度", "capital"),
    "w_bottom": ("W底突破", "pattern"),
    "bottom_volume": ("底部放量", "reversal"),
    "shrink_pullback": ("缩量回踩", "trend"),
    "limit_pullback": ("打板涨停回调", "momentum"),
    "winrate_priority": ("胜率优先", "multi_factor"),
}

# 不参与本系统筛选的旧策略及原因（数据缺失 / 与 1~3 日短线强势定位不符）
_INACTIVE_META = {
    "northbound_inflow": ("北向增持", "capital", "北向资金逐日明细未入库，无法做时点还原"),
    "trend_quality": ("趋势质量", "trend", "依赖 ROE 等财务因子，属于中线质量维度，不在短线评分内重复计分"),
    "macd_golden": ("MACD 金叉", "momentum", "滞后指标，动量维度已由 3/5 日涨幅与突破覆盖，避免重复计分"),
    "double_low": ("双低选股", "value", "估值因子对 1~3 日短线无预测力，且估值分历史缺失"),
    "chan_theory": ("缠论", "pattern", "笔/线段/买点需逐日结构识别，历史不可复现，暂不纳入"),
    "growth_quality": ("成长质量", "quality", "依赖财报同比数据，属中线逻辑"),
    "box_range": ("箱体震荡", "pattern", "箱体震荡与「短线强势」定位相反，降级为风险提示（突破前形态）"),
    "bluechip_quality": ("蓝筹收益质量", "quality", "大盘蓝筹弹性不足，与 1~3 日短线目标不符"),
    "wave_theory": ("波浪理论", "pattern", "浪型划分主观、历史不可复现"),
    "balanced_factor": ("均衡多因子", "multi_factor", "依赖质量/估值分，已由六维综合评分替代"),
    "smart_deep_scan": ("智能深度筛选", "ai", "无固定规则的全市场打分器，已由 100 分综合评分替代"),
}

STRATEGY_REGISTRY: list[dict] = [
    {"code": c, "name": n, "family": f, "active": True}
    for c, (n, f) in _ACTIVE_META.items()
] + [
    {"code": c, "name": n, "family": f, "active": False, "reason": reason}
    for c, (n, f, reason) in _INACTIVE_META.items()
]
_STRATEGY_BY_CODE = {s["code"]: s for s in STRATEGY_REGISTRY}
STRATEGY_NAMES = {s["code"]: s["name"] for s in STRATEGY_REGISTRY}

# 观察价模型
MODEL_LABELS = {"A": "突破型", "B": "趋势回踩型", "C": "放量启动型"}

# 每日最终观察池固定名额（与前端「最终观察池」展示一致）
WATCH_POOL_SIZE = 10

# 六维评分规则版本：权重/阈值/扣分任一变更必须升版，校准样本按版隔离
SCORE_RULE_VERSION = "score-v1-20261225"

GRADE_LABELS = {
    "S": "重点观察",
    "A": "优先观察",
    "B": "普通观察",
    "C": "暂不优先",
    "D": "不入选",
}

SCORE_BANDS = [
    {"grade": "S", "min": 85, "max": 100, "label": "重点观察", "action": "列入核心观察池，等回踩或次日确认"},
    {"grade": "A", "min": 75, "max": 85, "label": "优先观察", "action": "优先跟踪，符合观察价区间再考虑"},
    {"grade": "B", "min": 65, "max": 75, "label": "普通观察", "action": "一般跟踪，需额外信号确认"},
    {"grade": "C", "min": 55, "max": 65, "label": "暂不优先", "action": "暂不操作，仅记录观察"},
    {"grade": "D", "min": 0, "max": 55, "label": "不入选", "action": "不进入榜单"},
]

# 触发观察价模型选择的策略集合
_BREAKOUT_FLAGS = {
    "limit_up_breakout", "box_breakout", "volume_breakout", "l1l2_resonance",
    "dragon_head", "hot_theme", "board_leader",
}
_LAUNCH_FLAGS = {
    "volume_surge", "bottom_volume", "capital_heat", "limit_gene", "ma_golden", "high_turnover",
}

RISK_NOTE_LEVELS = {"high": "高", "medium": "中", "low": "低"}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _d(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _f(v, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _num(v) -> float | None:
    """任意值 → 有限浮点数或 None（PostgreSQL 的 NaN/Infinity 一律视为缺失）。"""
    try:
        if v is None:
            return None
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _r2(x) -> float | None:
    v = _num(x)
    return None if v is None else round(v, 2)


def _pct(x) -> float | None:
    v = _num(x)
    return None if v is None else round(v, 4)


def _clean(obj):
    """递归清理 NaN/Infinity，保证 payload 能写入 JSONB。"""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _batch(sql: str, rows: list[tuple], page_size: int = 100) -> None:
    if not rows:
        return
    with db_session() as conn:
        cur = conn.cursor()
        try:
            execute_values(cur, sql, rows, page_size=page_size)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()


# ---------------------------------------------------------------------------
# 第一层：市场情绪过滤
# ---------------------------------------------------------------------------
_MARKET_STATS_SQL = """
WITH rng AS (
  SELECT trade_date FROM trade_calendar
  WHERE trade_date <= %(d_to)s ORDER BY trade_date DESC LIMIT %(n)s
),
q AS (
  SELECT dq.ts_code, dq.trade_date, dq.close::float8 AS close, dq.amount::float8 AS amount,
         LAG(dq.close::float8) OVER (PARTITION BY dq.ts_code ORDER BY dq.trade_date) AS pc
  FROM daily_quotes dq
  WHERE dq.trade_date >= (SELECT MIN(trade_date) FROM rng)
    AND dq.trade_date <= %(d_to)s AND dq.close > 0
),
r AS (
  SELECT ts_code, trade_date, close, amount,
         CASE WHEN pc > 0 THEN (close / pc - 1) * 100.0 END AS pct
  FROM q
)
SELECT trade_date,
       AVG(pct) AS m_ret,
       AVG(CASE WHEN pct > 0 THEN 1.0 ELSE 0.0 END) AS breadth,
       SUM(CASE WHEN pct >= CASE
             WHEN ts_code ~ '^(300|301|688|689)' THEN 19.5
             WHEN ts_code ~ '^(4|8|920)' THEN 29.5
             ELSE 9.5 END THEN 1 ELSE 0 END) AS lu_count,
       SUM(CASE WHEN pct <= -CASE
             WHEN ts_code ~ '^(300|301|688|689)' THEN 19.5
             WHEN ts_code ~ '^(4|8|920)' THEN 29.5
             ELSE 9.5 END THEN 1 ELSE 0 END) AS ld_count,
       SUM(amount) AS total_amount,
       COUNT(*) AS total_stocks
FROM r
WHERE pct IS NOT NULL
GROUP BY trade_date
ORDER BY trade_date
"""

_MARKET_COLS = (
    "trade_date, m_ret, breadth, lu_count, ld_count, total_amount, total_stocks, eq_index"
)


def _compute_market_stats(d_to: date, n_days: int) -> dict[date, dict]:
    rows = query(_MARKET_STATS_SQL, {"d_to": d_to, "n": n_days + 1})
    return {_d(r["trade_date"]): r for r in rows if r["trade_date"]}


def _ensure_market_days(day: date, need: int = 25) -> list[dict]:
    """确保 app_radar_market_daily 覆盖 day 之前 need 个交易日，返回升序行列表。"""
    cal_rows = query(
        "SELECT trade_date FROM trade_calendar WHERE trade_date <= %s ORDER BY trade_date DESC LIMIT %s",
        (day, need),
    )
    cal = sorted(_d(r["trade_date"]) for r in cal_rows if r["trade_date"])
    if not cal:
        return []
    existing_rows = query(
        f"SELECT {_MARKET_COLS} FROM app_radar_market_daily WHERE trade_date >= %s AND trade_date <= %s",
        (cal[0], cal[-1]),
    )
    existing = {_d(r["trade_date"]): r for r in existing_rows}
    missing = [d for d in cal if d not in existing]
    if missing:
        stats = _compute_market_stats(cal[-1], len(cal))
        prev_eq = scalar(
            "SELECT eq_index FROM app_radar_market_daily WHERE trade_date < %s ORDER BY trade_date DESC LIMIT 1",
            (cal[0],),
        )
        prev_eq = _f(prev_eq, 1000.0) or 1000.0
        upserts: list[tuple] = []
        for d in cal:
            if d in existing:
                prev_eq = _f(existing[d].get("eq_index"), prev_eq) or prev_eq
                continue
            st = stats.get(d)
            if not st:
                continue
            m_ret = _f(st.get("m_ret"), 0.0)
            prev_eq = prev_eq * (1.0 + _clamp(m_ret, -20.0, 20.0) / 100.0)
            upserts.append(
                (
                    d,
                    m_ret,
                    _f(st.get("breadth"), 0.0),
                    int(st.get("lu_count") or 0),
                    int(st.get("ld_count") or 0),
                    _f(st.get("total_amount"), 0.0),
                    int(st.get("total_stocks") or 0),
                    prev_eq,
                )
            )
        if upserts:
            _batch(
                "INSERT INTO app_radar_market_daily "
                "(trade_date, m_ret, breadth, lu_count, ld_count, total_amount, total_stocks, eq_index) "
                "VALUES %s ON CONFLICT (trade_date) DO UPDATE SET "
                "m_ret=EXCLUDED.m_ret, breadth=EXCLUDED.breadth, lu_count=EXCLUDED.lu_count, "
                "ld_count=EXCLUDED.ld_count, total_amount=EXCLUDED.total_amount, "
                "total_stocks=EXCLUDED.total_stocks, eq_index=EXCLUDED.eq_index, updated_at=now()",
                upserts,
            )
        existing_rows = query(
            f"SELECT {_MARKET_COLS} FROM app_radar_market_daily WHERE trade_date >= %s AND trade_date <= %s",
            (cal[0], cal[-1]),
        )
        existing = {_d(r["trade_date"]): r for r in existing_rows}
    return [existing[d] for d in cal if d in existing]


# ---------------------------------------------------------------------------
# 盘中快照（14:30 初筛 / 14:50 确认）：腾讯实时行情 → app_radar_intraday_quotes
# ---------------------------------------------------------------------------
_BJ_TZ = timezone(timedelta(hours=8))
_INTRADAY_MIN_COVERAGE = 3000

_SNAP_MARKET_SQL = """
SELECT AVG(pct) AS m_ret,
       AVG(CASE WHEN pct > 0 THEN 1.0 ELSE 0.0 END) AS breadth,
       SUM(CASE WHEN pct >= CASE
             WHEN ts_code ~ '^(300|301|688|689)' THEN 19.5
             WHEN ts_code ~ '^(4|8|920)' THEN 29.5
             ELSE 9.5 END THEN 1 ELSE 0 END) AS lu_count,
       SUM(CASE WHEN pct <= -CASE
             WHEN ts_code ~ '^(300|301|688|689)' THEN 19.5
             WHEN ts_code ~ '^(4|8|920)' THEN 29.5
             ELSE 9.5 END THEN 1 ELSE 0 END) AS ld_count,
       SUM(amount) AS total_amount,
       COUNT(*) AS total_stocks
FROM (
  SELECT ts_code, amount,
         CASE WHEN pre_close > 0 THEN (close / pre_close - 1) * 100.0 END AS pct
  FROM app_radar_intraday_quotes
  WHERE trade_date = %s AND stage = %s AND close > 0
) s
WHERE pct IS NOT NULL
"""


def beijing_now() -> datetime:
    return datetime.now(_BJ_TZ)


def beijing_today() -> date:
    return beijing_now().date()


def _parse_snap_time(raw: str) -> datetime | None:
    try:
        return datetime.strptime((raw or "").strip(), "%Y%m%d%H%M%S").replace(tzinfo=_BJ_TZ)
    except ValueError:
        return None


def _tencent_symbol(ts_code: str) -> str:
    code, _, mkt = (ts_code or "").partition(".")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(mkt.upper())
    return f"{prefix}{code}" if prefix and len(code) == 6 else ""


def parse_tencent_quote(line: str) -> dict | None:
    """解析腾讯行情接口单行 ``v_sh600000="..."``；无效行返回 None（纯函数，便于测试）。"""
    if "~" not in line:
        return None
    p = line.split("~")
    if len(p) < 47:
        return None
    try:
        symbol = p[0].split("=")[0].strip()[-8:]  # 如 sh600000
        mkt = symbol[:2].upper()
        if mkt not in ("SH", "SZ", "BJ"):
            return None
        code = (p[2] or "").strip() or symbol[2:]
        price = float(p[3])
        pre = float(p[4])
        if price <= 0 or pre <= 0 or len(code) != 6:
            return None
        snap_time = _parse_snap_time(p[30])
        open_ = float(p[5]) if p[5] not in ("", "--") else 0.0
        if open_ <= 0:
            open_ = price
        high = float(p[33]) if p[33] not in ("", "--") else price
        low = float(p[34]) if p[34] not in ("", "--") else price
        volume = float(p[6] or 0) * 100.0            # 手 → 股
        amount = float(p[37] or 0) * 1e4             # 万元 → 元
        turnover = float(p[38]) if p[38] not in ("", "--") else None
        pe = float(p[39]) if p[39] not in ("", "--") else None
        total_mv = float(p[45]) * 1e8 if p[45] not in ("", "--") else None
        pb = float(p[46]) if len(p) > 46 and p[46] not in ("", "--") else None
        return {
            "ts_code": f"{code}.{mkt}",
            "open": open_,
            "high": max(high, price),
            "low": min(low, price),
            "close": price,
            "pre_close": pre,
            "volume": volume,
            "amount": amount,
            "pct_chg": round((price / pre - 1.0) * 100.0, 4),
            "turnover_rate": turnover,
            "total_market_cap": total_mv if total_mv and total_mv > 0 else None,
            "pe_ratio": pe if pe not in (None, 0) else None,
            "pb_ratio": pb if pb not in (None, 0) else None,
            "snap_time": snap_time,
        }
    except (ValueError, IndexError):
        return None


def fetch_intraday_quotes(codes: list[str], batch: int = 60, workers: int = 6) -> list[dict]:
    """批量抓取腾讯实时快照（全市场约 5200 只，6 线程约 5~10 秒）。"""
    symbols = [s for s in (_tencent_symbol(c) for c in codes) if s]
    chunks = [symbols[i:i + batch] for i in range(0, len(symbols), batch)]

    def _one(chunk: list[str]) -> list[dict]:
        url = "http://qt.gtimg.cn/q=" + ",".join(chunk)
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Referer": "http://qt.gtimg.cn/"}
        )
        try:
            txt = urllib.request.urlopen(req, timeout=10).read().decode("gbk", "replace")
        except Exception:  # noqa: BLE001 - 单批失败跳过，最终按覆盖率校验
            return []
        out: list[dict] = []
        for line in txt.split(";"):
            q = parse_tencent_quote(line)
            if q:
                out.append(q)
        return out

    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for part in ex.map(_one, chunks):
            rows.extend(part)
    return rows


def has_intraday(day: date, stage: str) -> bool:
    return bool(
        scalar(
            "SELECT 1 FROM app_radar_intraday_quotes WHERE trade_date = %s AND stage = %s LIMIT 1",
            (day, stage),
        )
    )


def ingest_intraday_snapshot(day: date, stage: str, refresh: bool = False) -> dict:
    """抓取全市场盘中快照并落库（按 trade_date + stage 分键，保证历史阶段可复现）。

    * 只允许为「北京时间当日」抓取，且快照时间戳必须等于目标交易日（防止盘前/节假日拿到上一交易日收盘价）；
    * 已有该阶段快照时默认复用，不会用更晚的数据覆盖（refresh=True 才重新抓取）；
    * 覆盖率不足 3000 只直接报错（fail closed），不生成残缺榜单。
    """
    if stage not in ("pre", "confirm", "final"):
        raise ValueError("stage 仅支持 pre / confirm / final")
    now_bj = beijing_now()
    if day != now_bj.date():
        raise ValueError(f"盘中快照仅支持当日抓取（北京时间 {now_bj.date()}），不能为历史日期 {day} 补造盘中数据")
    if stage in ("pre", "confirm") and (now_bj.hour < 9 or now_bj.hour >= 15):
        raise ValueError("盘中阶段快照仅可在交易时段（09:15-15:00）抓取")
    if has_intraday(day, stage) and not refresh:
        cnt = int(scalar(
            "SELECT COUNT(*) FROM app_radar_intraday_quotes WHERE trade_date = %s AND stage = %s",
            (day, stage),
        ) or 0)
        return {"trade_date": day.isoformat(), "stage": stage, "count": cnt, "cached": True}
    codes = [r["ts_code"] for r in query("SELECT ts_code FROM stock_basic_info")]
    rows = fetch_intraday_quotes(codes)
    rows = [r for r in rows if r.get("snap_time") and r["snap_time"].date() == day]
    if len(rows) < _INTRADAY_MIN_COVERAGE:
        raise ValueError(f"盘中快照覆盖不足（{len(rows)} 只 < {_INTRADAY_MIN_COVERAGE}），拒绝生成盘中榜单")
    # 覆盖达标且快照时间为当日 => 今日确为交易日。trade_calendar 由日线生成、
    # 盘中还没有今天，必须先补入，否则扫描 SQL 的 cal JOIN 丢弃全部盘中行。
    try:
        execute(
            "INSERT INTO trade_calendar (trade_date) VALUES (%s) ON CONFLICT DO NOTHING",
            (day,),
        )
    except Exception:  # noqa: BLE001 日历表异常不阻断快照，scan_cte 另有并入防御
        pass
    # 昨收统一取上一交易日收盘价（与日线扫描 SQL 的 LEAD(close) 口径一致），
    # 避免除权除息或接口字段差异导致盘中涨跌幅与日线口径不一致。
    prev_day = scalar(
        "SELECT MAX(trade_date) FROM trade_calendar WHERE trade_date < %s", (day,)
    )
    prev_close: dict[str, float] = {}
    if prev_day:
        prev_close = {
            r["ts_code"]: _f(r["close"])
            for r in query(
                "SELECT ts_code, close::float8 AS close FROM daily_quotes "
                "WHERE trade_date = %s AND close > 0",
                (prev_day,),
            )
        }
    for r in rows:
        pc = prev_close.get(r["ts_code"]) or r["pre_close"]
        r["pre_close"] = pc
        r["pct_chg"] = round((r["close"] / pc - 1.0) * 100.0, 4) if pc and pc > 0 else None
    snap_times = [r["snap_time"] for r in rows]
    snap_time = max(snap_times)
    execute("DELETE FROM app_radar_intraday_quotes WHERE trade_date = %s AND stage = %s", (day, stage))
    vals = [
        (
            day, stage, r["ts_code"], r["open"], r["high"], r["low"], r["close"], r["pre_close"],
            r["volume"], r["amount"], r["pct_chg"], r["turnover_rate"], r["total_market_cap"],
            r["pe_ratio"], r["pb_ratio"], snap_time,
        )
        for r in rows
    ]
    _batch(
        "INSERT INTO app_radar_intraday_quotes "
        "(trade_date, stage, ts_code, open, high, low, close, pre_close, volume, amount, pct_chg, "
        " turnover_rate, total_market_cap, pe_ratio, pb_ratio, snap_time) VALUES %s "
        "ON CONFLICT (trade_date, stage, ts_code) DO UPDATE SET "
        " open=EXCLUDED.open, high=EXCLUDED.high, low=EXCLUDED.low, close=EXCLUDED.close, "
        " pre_close=EXCLUDED.pre_close, volume=EXCLUDED.volume, amount=EXCLUDED.amount, "
        " pct_chg=EXCLUDED.pct_chg, turnover_rate=EXCLUDED.turnover_rate, "
        " total_market_cap=EXCLUDED.total_market_cap, pe_ratio=EXCLUDED.pe_ratio, "
        " pb_ratio=EXCLUDED.pb_ratio, snap_time=EXCLUDED.snap_time",
        vals,
        page_size=500,
    )
    execute("DELETE FROM app_radar_intraday_quotes WHERE trade_date < %s", (day - timedelta(days=30),))
    return {
        "trade_date": day.isoformat(), "stage": stage, "count": len(rows), "cached": False,
        "snap_time": snap_time.isoformat(timespec="seconds"),
    }


def _has_daily(day: date) -> bool:
    return bool(scalar("SELECT 1 FROM daily_quotes WHERE trade_date = %s LIMIT 1", (day,)))


def _market_stage(day: date, stage: str) -> str | None:
    """返回计算市场环境时应使用的盘中快照阶段；None 表示使用日线。"""
    if stage in ("pre", "confirm"):
        return stage if has_intraday(day, stage) else None
    if stage == "final" and not _has_daily(day) and has_intraday(day, "final"):
        return "final"
    return None


_STATE_ADVICE = {
    "偏强": ("可积极参与强势股回踩与突破确认，单票不超过 2 成，总仓上限 7 成", "低"),
    "震荡": ("结构性行情，半仓以内，优先趋势回踩型低吸，不追高", "中"),
    "偏弱": ("赚钱效应不足，轻仓（≤3 成）观察，只做 S/A 级最强标的", "高"),
    "退潮": ("情绪退潮期，以空仓观望为主，等待涨停家数与成交额修复", "高"),
}


@ttl_cache(60)
def market_env(day: date | str | None = None, stage: str = "final") -> dict:
    """第一层：市场情绪过滤。返回市场状态、情绪分、风险等级与仓位建议。

    stage 为 pre / confirm（或收盘瞬间尚无日线时的 final）时，当日市场统计取自
    app_radar_intraday_quotes 的盘中快照，历史日仍用日线，保证时点一致。
    """
    day = _d(day) or latest_trade_date()
    if not day:
        return {"trade_date": None, "state": "未知", "score": 0.0, "risk_level": "中",
                "position_advice": "暂无行情数据", "metrics": {}, "drivers": [], "warnings": [],
                "params": {}}
    snap_stage = _market_stage(day, stage)
    if snap_stage:
        st = query_one(_SNAP_MARKET_SQL, (day, snap_stage)) or {}
        prev_rows = query(
            "SELECT trade_date FROM trade_calendar WHERE trade_date < %s ORDER BY trade_date DESC LIMIT 24",
            (day,),
        )
        prev_days = sorted(_d(r["trade_date"]) for r in prev_rows if r["trade_date"])
        base_rows = _ensure_market_days(prev_days[-1], len(prev_days)) if prev_days else []
        base_rows = [r for r in base_rows if _d(r["trade_date"]) < day]
        prev_eq = _f(base_rows[-1].get("eq_index"), 1000.0) if base_rows else 1000.0
        snap_ret = _f(st.get("m_ret"), 0.0)
        day_row = {
            "trade_date": day,
            "m_ret": snap_ret,
            "breadth": _f(st.get("breadth"), 0.0),
            "lu_count": int(st.get("lu_count") or 0),
            "ld_count": int(st.get("ld_count") or 0),
            "total_amount": _f(st.get("total_amount"), 0.0),
            "total_stocks": int(st.get("total_stocks") or 0),
            "eq_index": prev_eq * (1.0 + _clamp(snap_ret, -20.0, 20.0) / 100.0),
        }
        rows = base_rows + [day_row]
    else:
        rows = _ensure_market_days(day, 25)
    if not rows:
        return {"trade_date": day.isoformat(), "state": "未知", "score": 0.0, "risk_level": "中",
                "position_advice": "暂无行情数据", "metrics": {}, "drivers": [], "warnings": [],
                "params": {}}
    last = rows[-1]
    eqs = [_f(r.get("eq_index"), 1000.0) for r in rows]
    amts = [_f(r.get("total_amount"), 0.0) for r in rows]
    lus = [_f(r.get("lu_count"), 0.0) for r in rows]

    eq_index = eqs[-1]
    eq_ma10 = sum(eqs[-10:]) / len(eqs[-10:])
    m_ret5 = (eq_index / eqs[-6] - 1.0) if len(eqs) >= 6 and eqs[-6] > 0 else 0.0
    m_ret10 = (eq_index / eqs[-11] - 1.0) if len(eqs) >= 11 and eqs[-11] > 0 else 0.0
    amt_ma5 = sum(amts[-5:]) / len(amts[-5:]) if amts else 0.0
    lu_ma5 = sum(lus[-5:]) / len(lus[-5:]) if lus else 0.0

    m_ret = _f(last.get("m_ret"), 0.0)
    breadth = _f(last.get("breadth"), 0.0)
    lu_count = int(last.get("lu_count") or 0)
    ld_count = int(last.get("ld_count") or 0)
    total_amount = _f(last.get("total_amount"), 0.0)
    total_stocks = int(last.get("total_stocks") or 0)

    # 情绪分 0~100：赚钱效应 28 + 指数趋势 28 + 涨停效应 25 + 量能 19 - 跌停惩罚 10
    s_breadth = 28.0 * _clamp(breadth)
    s_trend = (14.0 if eq_index >= eq_ma10 else 0.0) + 14.0 * _clamp((m_ret5 + 0.03) / 0.06)
    s_lu = 25.0 * _clamp(lu_count / max(lu_ma5 * 1.2, 1.0))
    s_amt = 19.0 * _clamp((total_amount / amt_ma5 - 0.7) / 0.6) if amt_ma5 > 0 else 0.0
    penalty = 10.0 * _clamp(ld_count / max(lu_count, 1))
    score = round(max(0.0, min(100.0, s_breadth + s_trend + s_lu + s_amt - penalty)), 1)

    if score >= 65:
        state = "偏强"
    elif score >= 50:
        state = "震荡"
    elif score >= 35:
        state = "偏弱"
    else:
        state = "退潮"
    # 极端退潮硬约束：涨停骤减 + 跌停增多，无论分数都按退潮处理
    if lu_ma5 > 0 and lu_count < lu_ma5 * 0.55 and ld_count >= max(lu_count, 5):
        state = "退潮"
        score = min(score, 34.0)
    advice, risk_level = _STATE_ADVICE[state]

    drivers: list[str] = []
    warnings: list[str] = []
    drivers.append(f"等权指数 {eq_index:.1f}，{'站上' if eq_index >= eq_ma10 else '跌破'} 10 日线 {eq_ma10:.1f}")
    drivers.append(f"上涨家数占比 {breadth * 100:.1f}%（{int(round(breadth * total_stocks))}/{total_stocks}）")
    drivers.append(f"涨停 {lu_count} 家（5 日均值 {lu_ma5:.0f}），跌停 {ld_count} 家")
    amt_ratio = total_amount / amt_ma5 if amt_ma5 > 0 else 0.0
    drivers.append(f"成交额 {total_amount / 1e8:.0f} 亿（5 日均值 {amt_ma5 / 1e8:.0f} 亿，{amt_ratio * 100:.0f}%）")
    if breadth < 0.40:
        warnings.append(f"赚钱效应偏弱：上涨家数占比仅 {breadth * 100:.0f}%")
    if eq_index < eq_ma10 and m_ret5 < 0:
        warnings.append("指数位于 10 日线下方且 5 日累计下跌，趋势偏弱")
    if amt_ratio and amt_ratio < 0.8:
        warnings.append(f"量能萎缩至 5 日均值的 {amt_ratio * 100:.0f}%，增量资金不足")
    if ld_count > lu_count * 0.5 and ld_count >= 5:
        warnings.append(f"跌停 {ld_count} 家，亏钱效应抬头")
    if lu_count < lu_ma5 * 0.7:
        warnings.append(f"涨停家数较 5 日均值回落 {(1 - lu_count / max(lu_ma5, 1)) * 100:.0f}%")

    params = {
        "m_ret": m_ret, "breadth": breadth, "lu_count": lu_count, "ld_count": ld_count,
        "total_amount": total_amount, "total_stocks": total_stocks,
        "eq_index": eq_index, "eq_ma10": eq_ma10, "amt_ma5": amt_ma5, "lu_ma5": lu_ma5,
        "m_ret5": m_ret5, "m_ret10": m_ret10,
    }
    return _clean({
        "trade_date": day.isoformat(),
        "state": state,
        "score": score,
        "risk_level": risk_level,
        "position_advice": advice,
        "summary": f"市场情绪「{state}」（{score:.0f} 分），{advice}",
        "metrics": {
            "m_ret": round(m_ret, 3), "m_ret5": round(m_ret5, 4), "m_ret10": round(m_ret10, 4),
            "breadth": round(breadth, 4), "up_count": int(round(breadth * total_stocks)),
            "down_count": int(round((1 - breadth) * total_stocks)),
            "lu_count": lu_count, "ld_count": ld_count, "lu_ma5": round(lu_ma5, 1),
            "lu_ratio": round(lu_count / lu_ma5, 2) if lu_ma5 > 0 else None,
            "total_amount": round(total_amount, 1), "amt_ma5": round(amt_ma5, 1),
            "amount_ratio": round(amt_ratio, 3) if amt_ratio else None,
            "eq_index": round(eq_index, 2), "eq_ma10": round(eq_ma10, 2),
            "eq_vs_ma10": round(eq_index / eq_ma10 - 1, 4) if eq_ma10 > 0 else None,
            "total_stocks": total_stocks,
        },
        "sub_scores": {
            "breadth": round(s_breadth, 1), "trend": round(s_trend, 1),
            "limit_up": round(s_lu, 1), "amount": round(s_amt, 1), "penalty": round(-penalty, 1),
        },
        "drivers": drivers,
        "warnings": warnings,
        "params": params,
    })


# ---------------------------------------------------------------------------
# 第二层：策略证据（每个命中策略给一句可读的依据）
# ---------------------------------------------------------------------------
def _strategy_evidence(code: str, r: dict) -> str:
    close = _f(r.get("close"))
    pct = _f(r.get("pct_chg"))
    tr = _f(r.get("turnover_rate"))
    amt = _f(r.get("amount")) / 1e8
    vr = _f(r.get("vr"))
    ar = _f(r.get("ar"))
    hh20 = _f(r.get("hh20_prev"))
    hh60 = _f(r.get("hh60_prev"))
    lu20 = int(r.get("lu20") or 0)
    is_lu_now = int(r.get("is_lu") or 0)
    lu_prev20 = max(lu20 - is_lu_now, 0)
    ind_rank = int(r.get("ind_rank") or 0)
    ind_total = int(r.get("ind_total") or 0)
    ema10 = _f(r.get("ema10"))
    ma20 = _f(r.get("ma20"))

    if code == "limit_up_breakout":
        parts = [f"今日涨停（+{pct:.1f}%）"]
        if lu_prev20 >= 1:
            parts.append(f"近20日已有 {lu_prev20} 次涨停")
        if hh60 > 0 and close >= hh60 * 0.995:
            parts.append(f"突破 60 日新高 {hh60:.2f}")
        return "，".join(parts)
    if code == "trend_pullback":
        return f"回踩 EMA10（{ema10:.2f}）/ MA20（{ma20:.2f}）企稳，收于 MA20 上方"
    if code == "volume_surge":
        return f"量比 {vr:.1f} 倍放量上攻 +{pct:.1f}%"
    if code == "high_turnover":
        return f"换手率 {tr:.1f}%，成交 {amt:.1f} 亿，筹码充分换手"
    if code == "board_leader":
        return f"所属板块涨幅居前（第 {ind_rank}/{ind_total} 名），个股 +{pct:.1f}%"
    if code == "multi_trend":
        return "MA5 > MA10 > MA20 多头排列，收盘站上 MA20"
    if code == "dragon_head":
        return f"涨幅 {pct:.1f}% + 换手 {tr:.1f}% + 成交 {amt:.1f} 亿，龙头气质"
    if code == "yang_three_yin":
        return "缩量回踩 MA20 上方，一阳夹三阴洗盘形态"
    if code == "hot_theme":
        return f"热点题材活跃：成交 {amt:.1f} 亿、换手 {tr:.1f}%、涨幅 {pct:.1f}%"
    if code == "low_rebound":
        return "低位反弹：站上 MA5 且仍贴近 MA20"
    if code == "limit_gene":
        return f"近 20 日 {lu20} 次涨停，股性活跃"
    if code == "ma_golden":
        return f"MA5 > MA10 > MA20 多头金叉，量能放大至均量 {vr:.1f} 倍"
    if code == "box_breakout":
        return f"突破 20 日箱体高点 {hh20:.2f}，涨幅 {pct:.1f}%"
    if code == "l1l2_resonance":
        return f"量价共振：量能达 20 日均量 {vr:.1f} 倍，涨幅 {pct:.1f}%"
    if code == "volume_breakout":
        return f"放量突破 20 日高点 {hh20:.2f}，量比 {vr:.1f} 倍"
    if code == "capital_heat":
        return f"资金热度：量能放大 {vr:.1f} 倍，成交额放大 {ar:.1f} 倍"
    if code == "w_bottom":
        return "W 底形态突破，收盘站上 MA20"
    if code == "bottom_volume":
        return f"底部放量 +{pct:.1f}%，量比 {vr:.1f} 倍"
    if code == "shrink_pullback":
        return "缩量回踩 MA20 上方，抛压有限"
    if code == "limit_pullback":
        return f"涨停后回踩 MA5 企稳，近 20 日 {lu_prev20} 次涨停"
    if code == "winrate_priority":
        return "均线多头 + 温和放量 + 回踩 5 日线，胜率优先形态"
    return STRATEGY_NAMES.get(code, code)


# ---------------------------------------------------------------------------
# 第四层：观察价与风险计算（三种模型）
# ---------------------------------------------------------------------------
def _pick_model(r: dict, flags: list[str]) -> str:
    close = _f(r.get("close"))
    hh20 = _f(r.get("hh20_prev"))
    hh60 = _f(r.get("hh60_prev"))
    vr = _f(r.get("vr"))
    pct = _f(r.get("pct_chg"))
    is_lu = int(r.get("is_lu") or 0)
    # A 必须先满足价格条件（接近/突破前高）；策略 flag 只能确认，不能单独触发，
    # 否则距前高很远的股票也会被标成「突破型」且观察价落在区间外。
    near_high = (hh20 > 0 and close >= hh20 * 0.985) or (hh60 > 0 and close >= hh60 * 0.995)
    if near_high:
        return "A"
    launch = (
        is_lu == 1
        or (vr >= 1.8 and pct >= 3.0)
        or (bool(set(flags) & {"volume_surge", "bottom_volume", "l1l2_resonance"}) and pct >= 2.0)
    )
    if launch:
        return "C"
    # B 必须真是趋势回踩：站上 MA20 且 MA20 不低于 MA60；否则归 C（启动/观察），
    # 不把下跌趋势伪装成「多头支撑」。
    ma20 = _f(r.get("ma20")); ma60 = _f(r.get("ma60"))
    if ma20 > 0 and close >= ma20 * 0.98 and (ma60 <= 0 or ma20 >= ma60 * 0.99):
        return "B"
    return "C"


def build_watch_plan(r: dict, flags: list[str], env: dict | None = None) -> dict:
    """第四层：按模型 A/B/C 计算参考观察区间、结构失效位与预期空间。

    所有价格仅为研究参考，不是交易指令，也不保证成交。
    """
    close = _f(r.get("close"))
    high = _f(r.get("high"), close)
    low = _f(r.get("low"), close)
    atr = _f(r.get("atr14"), close * 0.02) or close * 0.02
    atr = max(atr, close * 0.005)
    ema10 = _f(r.get("ema10"), close)
    ema20 = _f(r.get("ema20"), close)
    ma20 = _f(r.get("ma20"), close)
    ma60 = _f(r.get("ma60"), close)
    hh20 = _f(r.get("hh20_prev"))
    hh60 = _f(r.get("hh60_prev"))
    ll10 = _f(r.get("ll10"), low)
    vwap = _f(r.get("vwap"), close)
    pct = _f(r.get("pct_chg"))
    vr = _f(r.get("vr"))

    model = _pick_model(r, flags)
    reasons: list[str] = []

    if model == "A":
        level = hh60 if (hh60 > 0 and close >= hh60 * 0.99) else hh20
        if level <= 0:
            level = close
        obs_low = max(level * 0.985, close - 1.2 * atr)
        obs_high = min(close * 1.03, close + 0.5 * atr)
        if obs_low >= obs_high:
            obs_low = obs_high * 0.98
        invalidation = max(level * 0.97, close - 2.2 * atr)
        if invalidation >= obs_low:
            invalidation = obs_low * 0.97
        watch_price = min(max(level, obs_low), obs_high)
        reasons.append(f"突破结构：关键突破位 {level:.2f} 元，回踩不破视为有效")
        reasons.append(f"观察区间 {obs_low:.2f}~{obs_high:.2f} 元，高于 {obs_high:.2f} 不追")
        reasons.append(f"失效条件：收盘跌破 {invalidation:.2f} 元（突破位下方约 3% 或 2.2×ATR）")
    elif model == "C":
        obs_high = close
        obs_low = max(low, min(vwap, close - 0.8 * atr))
        if obs_low >= obs_high:
            obs_low = obs_high * 0.98
        invalidation = min(low, vwap) * 0.97
        invalidation = min(invalidation, obs_low * 0.98)
        watch_price = (obs_low + obs_high) / 2.0
        reasons.append(f"放量启动：今日量比 {vr:.1f} 倍、涨幅 {pct:.1f}%，启动日密集成交区约 {vwap:.2f} 元")
        reasons.append(f"观察区间 {obs_low:.2f}~{obs_high:.2f} 元，等回踩企稳再考虑，不追高开")
        reasons.append(f"失效条件：收盘跌破 {invalidation:.2f} 元（启动日低点/密集成交区下方约 3%）")
    else:
        obs_high = min(close, ema10 + 0.3 * atr)
        obs_low = max(ma20 * 0.97, min(ema20, ma20) - 0.5 * atr)
        if obs_low >= obs_high:
            obs_low = obs_high * 0.98
        invalidation = min(ll10, ema20) * 0.985
        invalidation = max(invalidation, close * 0.90)
        if invalidation >= obs_low:
            invalidation = obs_low * 0.97
        watch_price = (obs_low + obs_high) / 2.0
        reasons.append(f"趋势回踩：EMA10 {ema10:.2f} / EMA20 {ema20:.2f} / MA20 {ma20:.2f} 多头支撑")
        reasons.append(f"观察区间 {obs_low:.2f}~{obs_high:.2f} 元，回踩均线附近缩量企稳为佳")
        reasons.append(f"失效条件：收盘跌破 {invalidation:.2f} 元（近期波段低点 {ll10:.2f} 下方）")

    target = close + 2.0 * atr
    if hh60 > close:
        target = max(target, hh60 * 1.02)
    # 风险/空间/盈亏比以观察价为基准（执行口径是等回踩到观察区间），不用收盘价
    base = watch_price if watch_price > 0 else close
    risk_pct = (base - invalidation) / base if base > 0 else 0.0
    upside_pct = (target - base) / base if base > 0 else 0.0
    rr = (target - base) / (base - invalidation) if base > invalidation else 0.0

    return {
        "model": model,
        "model_label": MODEL_LABELS[model],
        "close": _r2(close),
        "atr14": _r2(atr),
        "breakout_level": _r2(hh60 if (model == "A" and hh60 > 0 and close >= hh60 * 0.99) else (hh20 if model == "A" else None)),
        "obs_low": _r2(obs_low),
        "obs_high": _r2(obs_high),
        "watch_price": _r2(watch_price),
        "invalidation": _r2(invalidation),
        "target_price": _r2(target),
        "risk_pct": _pct(risk_pct),
        "upside_pct": _pct(upside_pct),
        "rr": round(rr, 2) if rr else None,
        "reasons": reasons,
        "note": "以上为基于历史结构的参考观察区间与失效条件，不构成交易指令，不保证成交价。",
    }


def build_risk_notes(r: dict, flags: list[str], env: dict | None = None) -> list[dict]:
    """风险提示（扣分项的可读说明）。返回 [{code, level, text}]。"""
    notes: list[dict] = []
    close = _f(r.get("close"))
    high = _f(r.get("high"))
    low = _f(r.get("low"))
    open_ = _f(r.get("open"))
    pre_close = _f(r.get("pre_close"))
    pct = _f(r.get("pct_chg"))
    tr = _f(r.get("turnover_rate"))
    vr = _f(r.get("vr"))
    ar = _f(r.get("ar"))
    is_lu = int(r.get("is_lu") or 0)
    limit_up = _f(r.get("limit_up_px"))
    ma20 = _f(r.get("ma20"))
    ret5 = _f(r.get("ret5"))
    lu20 = int(r.get("lu20") or 0)
    ind_pct = _f(r.get("ind_pct"))
    ind_rank = int(r.get("ind_rank") or 0)
    ind_total = int(r.get("ind_total") or 0)

    if is_lu and limit_up > 0 and low >= limit_up - 0.005:
        notes.append({"code": "one_word", "level": "high",
                      "text": "一字涨停，次日大概率难以按观察价成交，仅作跟踪不追高"})
    elif limit_up > 0 and close >= limit_up * 0.98:
        notes.append({"code": "near_limit", "level": "high",
                      "text": "收盘接近涨停，次日开盘溢价与执行不确定性大，避免追高"})
    if pre_close > 0 and open_ > 0:
        gap = (open_ / pre_close - 1) * 100
        if gap >= 5:
            notes.append({"code": "gap_up", "level": "medium",
                          "text": f"今日跳空高开 {gap:.1f}%，谨防缺口回补，等回踩企稳"})
    if high > close and (high - low) > 0:
        upper = (high - close) / (high - low)
        if upper > 0.5 and pct >= 3 and vr >= 1.5:
            notes.append({"code": "upper_shadow", "level": "medium",
                          "text": "放量冲高回落，上影线较长，短线抛压待消化"})
    if ret5 >= 0.30 or lu20 >= 3:
        notes.append({"code": "overheated", "level": "high" if ret5 >= 0.45 else "medium",
                      "text": f"短期涨幅偏大（5 日 {ret5 * 100:.0f}%，近 20 日 {lu20} 次涨停），注意高位分歧与回撤"})
    if ma20 > 0 and close / ma20 - 1 > 0.20:
        notes.append({"code": "bias_high", "level": "medium",
                      "text": f"收盘价高于 MA20 {((close / ma20 - 1) * 100):.0f}%，乖离率偏高"})
    if tr > 25:
        notes.append({"code": "turnover_hot", "level": "medium",
                      "text": f"换手率 {tr:.0f}%，筹码交换过热，波动加大"})
    if ind_pct < 0 or (ind_total > 0 and ind_rank / max(ind_total, 1) > 0.70):
        notes.append({"code": "weak_sector", "level": "medium",
                      "text": f"所属板块偏弱（今日 {ind_pct:.1f}%，排名 {ind_rank}/{ind_total}），持续性存疑"})
    if ar >= 2.5 and vr >= 2.5 and pct < 0:
        notes.append({"code": "volume_fade", "level": "medium", "text": "放量下跌，资金分歧明显"})
    if env and env.get("state") in ("偏弱", "退潮"):
        notes.append({"code": "market_weak", "level": "high" if env["state"] == "退潮" else "medium",
                      "text": f"市场情绪「{env['state']}」，系统性风险偏高，控制仓位"})
    return notes


# ---------------------------------------------------------------------------
# 第三层：候选股构建（六维拆解 + 策略证据 + 观察价 + 风险提示）
# ---------------------------------------------------------------------------
def _dim_list(r: dict) -> list[dict]:
    return [
        {"key": "sector", "label": rs.DIM_LABELS["sector"], "score": _f(r.get("sector_score")), "max": rs.WEIGHTS["sector"],
         "detail": f"板块涨跌 {_f(r.get('ind_pct')):.2f}%，排名 {int(r.get('ind_rank') or 0)}/{int(r.get('ind_total') or 0)}，上涨占比 {_f(r.get('ind_up_ratio')) * 100:.0f}%"},
        {"key": "rs", "label": rs.DIM_LABELS["rs"], "score": _f(r.get("rs_score")), "max": rs.WEIGHTS["rs"],
         "detail": f"5 日 {_f(r.get('ret5')) * 100:.1f}%（超额 {(_f(r.get('ret5')) - _f(r.get('m_ret5'))) * 100:+.1f}%），10 日 {_f(r.get('ret10')) * 100:.1f}%（超额 {(_f(r.get('ret10')) - _f(r.get('m_ret10'))) * 100:+.1f}%）"},
        {"key": "volume", "label": rs.DIM_LABELS["volume"], "score": _f(r.get("vol_score")), "max": rs.WEIGHTS["volume"],
         "detail": f"量比 {_f(r.get('vr')):.2f}，换手 {_f(r.get('turnover_rate')):.1f}%，量能放大 {_f(r.get('ar')):.2f} 倍，收盘位置 {_f(r.get('close_pos')) * 100:.0f}%"},
        {"key": "momentum", "label": rs.DIM_LABELS["momentum"], "score": _f(r.get("mom_score")), "max": rs.WEIGHTS["momentum"],
         "detail": f"3 日 {_f(r.get('ret3')) * 100:+.1f}%，5 日 {_f(r.get('ret5')) * 100:+.1f}%，20 日涨停 {int(r.get('lu20') or 0)} 次"},
        {"key": "trend", "label": rs.DIM_LABELS["trend"], "score": _f(r.get("trend_score")), "max": rs.WEIGHTS["trend"],
         "detail": f"MA5 {_f(r.get('ma5')):.2f} / MA10 {_f(r.get('ma10')):.2f} / MA20 {_f(r.get('ma20')):.2f} / MA60 {_f(r.get('ma60')):.2f}"},
        {"key": "price", "label": rs.DIM_LABELS["price"], "score": _f(r.get("price_score")), "max": rs.WEIGHTS["price"],
         "detail": f"距 60 日高点 {_f(r.get('hh60_prev')):.2f} 为 {((_f(r.get('close')) / max(_f(r.get('hh60_prev')), 0.01) - 1) * 100):+.1f}%，20 日涨幅 {_f(r.get('ret20')) * 100:+.1f}%"},
    ]


def _build_candidate(r: dict, env: dict) -> dict:
    flags = [code for code in rs.STRATEGY_FLAGS if int(r.get(f"s_{code}") or 0) == 1]
    plan = build_watch_plan(r, flags, env)
    notes = build_risk_notes(r, flags, env)
    dims = _dim_list(r)
    strategies = [
        {
            "code": c,
            "name": _STRATEGY_BY_CODE[c]["name"],
            "family": _STRATEGY_BY_CODE[c]["family"],
            "evidence": _strategy_evidence(c, r),
        }
        for c in flags
    ]
    has_high = any(n["level"] == "high" for n in notes)
    has_medium = any(n["level"] == "medium" for n in notes)
    risk_level = "高" if has_high else ("中" if has_medium else "低")
    trade_date = _d(r.get("trade_date"))
    payload = {
        "trade_date": trade_date.isoformat() if trade_date else None,
        "ts_code": r.get("ts_code"),
        "name": r.get("name"),
        "industry": r.get("industry") or "未分类",
        "rank": int(r.get("rk") or 0),
        "score": _f(r.get("total_score")),
        "grade": r.get("grade"),
        "grade_label": GRADE_LABELS.get(r.get("grade"), ""),
        "deduction": _f(r.get("deduction")),
        "hit_count": int(r.get("hit_count") or 0),
        "close": _f(r.get("close")),
        "pct_chg": round(_f(r.get("pct_chg")), 2),
        "open": _f(r.get("open")),
        "high": _f(r.get("high")),
        "low": _f(r.get("low")),
        "pre_close": _f(r.get("pre_close")),
        "volume": _f(r.get("volume")),
        "amount": _f(r.get("amount")),
        "turnover_rate": round(_f(r.get("turnover_rate")), 2),
        "vr": round(_f(r.get("vr")), 2),
        "ar": round(_f(r.get("ar")), 2),
        "vwap": _r2(_f(r.get("vwap"))),
        "is_lu": int(r.get("is_lu") or 0),
        "is_ld": int(r.get("is_ld") or 0),
        "limit_up_px": _r2(r.get("limit_up_px")),
        "limit_dn_px": _r2(r.get("limit_dn_px")),
        "lu20": int(r.get("lu20") or 0),
        "lu_streak": int(r.get("lu_streak") or 0),
        "list_days": int(r.get("list_days") or 0),
        "total_market_cap": _f(r.get("total_market_cap")),
        "pe_ratio": _r2(r.get("pe_ratio")),
        "pb_ratio": _r2(r.get("pb_ratio")),
        "dims": dims,
        "flags": flags,
        "strategies": strategies,
        "tags": [s["name"] for s in strategies[:3]],
        "plan": plan,
        "risk_notes": notes,
        "risk_level": risk_level,
        "metrics": {
            "ret1": round(_f(r.get("ret1")), 4), "ret3": round(_f(r.get("ret3")), 4),
            "ret5": round(_f(r.get("ret5")), 4), "ret10": round(_f(r.get("ret10")), 4),
            "ret20": round(_f(r.get("ret20")), 4), "close_pos": round(_f(r.get("close_pos")), 3),
            "ma5": _r2(r.get("ma5")), "ma10": _r2(r.get("ma10")), "ma20": _r2(r.get("ma20")),
            "ma60": _r2(r.get("ma60")), "ema10": _r2(r.get("ema10")), "ema20": _r2(r.get("ema20")),
            "atr14": _r2(r.get("atr14")), "hh20_prev": _r2(r.get("hh20_prev")),
            "hh60_prev": _r2(r.get("hh60_prev")), "ll10": _r2(r.get("ll10")),
            "ind_pct": round(_f(r.get("ind_pct")), 2), "ind_rank": int(r.get("ind_rank") or 0),
            "ind_total": int(r.get("ind_total") or 0),
            "ind_up_ratio": round(_f(r.get("ind_up_ratio")), 3),
            "ind_ret5": round(_f(r.get("ind_ret5")), 4),
            "m_ret": round(_f(r.get("m_ret")), 3), "m_ret5": round(_f(r.get("m_ret5")), 4),
            "m_ret10": round(_f(r.get("m_ret10")), 4),
        },
    }
    return _clean(payload)


def _select_watch(candidates: list[dict], max_n: int = WATCH_POOL_SIZE, min_n: int = 5) -> list[dict]:
    watch = [c for c in candidates if c["grade"] in ("S", "A", "B")][:max_n]
    if len(watch) < min_n:
        chosen = {c["ts_code"] for c in watch}
        for c in candidates:
            if len(watch) >= min_n:
                break
            if c["grade"] == "C" and c["ts_code"] not in chosen:
                watch.append(c)
                chosen.add(c["ts_code"])
    return watch


# ---------------------------------------------------------------------------
# 扫描执行与落库
# ---------------------------------------------------------------------------
def _scan_raw(day: date, limit: int = 30, snap_stage: str | None = None) -> dict:
    key = f"radar:scan:{day.isoformat()}:{limit}:{snap_stage or 'daily'}"
    hit = cache_get(key)
    if hit is not None:
        return hit
    t0 = time.time()
    env = market_env(day, snap_stage or "final")
    params = dict(env.get("params") or {})
    params.update({"d": day, "limit": limit, "snap_stage": snap_stage})
    sql = (
        "WITH " + rs.scan_cte() + " SELECT " + rs.SCAN_COLUMNS_ALL
        + " FROM ranked WHERE rk <= %(limit)s ORDER BY rk"
    )
    rows = [dict(r) for r in query(sql, params)]
    res = {"rows": rows, "env": env, "elapsed_ms": int((time.time() - t0) * 1000), "data_time": datetime.now(_BJ_TZ)}
    cache_set(key, res, 300)
    return res



def _persist_calibration_samples(d: date, env: dict, snap_stage: str | None) -> int:
    """落库校准样本：合格池(>=55分，含S/A/B/C)全量 + D级确定性抽样150只。

    此前只落Top30候选，C/D事后表现无记录，评级区分度/IC/校准缺对照组。
    抽样用 md5(ts_code||日期) 排序，同日重扫结果一致（确定性）。
    失败只打印不阻断扫描主链路，但会在日志留痕。
    """
    params = dict(env.get("params") or {})
    params.update({"d": d, "snap_stage": snap_stage})
    sql = (
        "WITH " + rs.scan_cte() + ", sampled AS ("
        " SELECT r.*, ROW_NUMBER() OVER (PARTITION BY r.grade "
        "   ORDER BY md5(r.ts_code || %(d)s::text)) AS srn FROM ranked r)"
        " SELECT rk, ts_code, close, total_score, grade, sector_score, rs_score,"
        " vol_score, mom_score, trend_score, price_score, deduction, hit_count,"
        " CASE WHEN total_score >= 55 THEN 'qualified' ELSE 'd_sample' END AS sample_group"
        " FROM sampled WHERE total_score >= 55 OR (grade = 'D' AND srn <= 150)"
        " ORDER BY rk"
    )
    rows = [dict(r) for r in query(sql, params)]
    if not rows:
        return 0
    execute("DELETE FROM app_radar_calibration_samples WHERE trade_date = %s", (d,))
    vals = [
        (d, r["ts_code"], r.get("rk"), r.get("close"), r.get("total_score"), r.get("grade"),
         r.get("sector_score"), r.get("rs_score"), r.get("vol_score"), r.get("mom_score"),
         r.get("trend_score"), r.get("price_score"), r.get("deduction"), r.get("hit_count"),
         r.get("sample_group"), SCORE_RULE_VERSION, env.get("state"), env.get("score"))
        for r in rows
    ]
    _batch(
        "INSERT INTO app_radar_calibration_samples "
        "(trade_date, ts_code, rk, close, total_score, grade, sector_score, rs_score, "
        " vol_score, mom_score, trend_score, price_score, deduction, hit_count, "
        " sample_group, rule_version, market_state, market_score) VALUES %s "
        "ON CONFLICT (trade_date, ts_code) DO UPDATE SET "
        " rk=EXCLUDED.rk, close=EXCLUDED.close, total_score=EXCLUDED.total_score, "
        " grade=EXCLUDED.grade, sector_score=EXCLUDED.sector_score, rs_score=EXCLUDED.rs_score, "
        " vol_score=EXCLUDED.vol_score, mom_score=EXCLUDED.mom_score, "
        " trend_score=EXCLUDED.trend_score, price_score=EXCLUDED.price_score, "
        " deduction=EXCLUDED.deduction, hit_count=EXCLUDED.hit_count, "
        " sample_group=EXCLUDED.sample_group, rule_version=EXCLUDED.rule_version, "
        " market_state=EXCLUDED.market_state, market_score=EXCLUDED.market_score, "
        " updated_at=now()",
        vals,
    )
    return len(vals)


def run_scan(
    day: date | str | None = None,
    stage: str = "final",
    limit: int = 30,
    persist: bool = True,
    refresh_snapshot: bool = False,
) -> dict:
    """执行一次全市场扫描（第三层评分 + 第四层观察价），并落库当日快照。

    stage: pre(14:30 盘中初筛) / confirm(14:50 盘前确认) / final(15:00 后收盘定稿)。
    * pre / confirm：使用腾讯实时快照落库到 app_radar_intraday_quotes，当日行情只取当时可见数据；
      若该阶段快照已存在则复用（不会用收盘数据回填历史阶段），refresh_snapshot=True 才重新抓取。
    * final：优先使用 daily_quotes 完整日线；若 15:00 收盘瞬间日线尚未入库且为当日，
      则临时使用 15:00 收盘快照定稿，待 15:35 日线入库后再覆盖为正式定稿。
    """
    if stage not in ("pre", "confirm", "final"):
        raise ValueError("stage 仅支持 pre / confirm / final")
    if stage in ("pre", "confirm"):
        d = _d(day)
        if d is None:
            d = beijing_today()
            if not scalar("SELECT 1 FROM trade_calendar WHERE trade_date = %s", (d,)):
                raise ValueError("今日非交易日，无法执行盘中扫描")
        snap_stage: str | None = stage
        if not has_intraday(d, stage) or refresh_snapshot:
            ingest_intraday_snapshot(d, stage, refresh=refresh_snapshot)
    else:
        d = _d(day) or latest_trade_date()
        if not d:
            raise ValueError("暂无行情数据")
        if _has_daily(d):
            snap_stage = None
        else:
            if d != beijing_today():
                raise ValueError(f"{d} 暂无日线行情，无法定稿")
            snap_stage = "final"
            if not has_intraday(d, "final") or refresh_snapshot:
                ingest_intraday_snapshot(d, "final", refresh=refresh_snapshot)
    t0 = time.time()
    raw = _scan_raw(d, limit, snap_stage)
    env = raw["env"]
    rows = raw["rows"]
    candidates = [_build_candidate(r, env) for r in rows]
    # 观察池固定名额：每日统一 10 只，按综合评分排序取前 10
    watch = _select_watch(candidates, max_n=WATCH_POOL_SIZE)
    watch_codes = {c["ts_code"] for c in watch}

    scanned_cnt = int(rows[0].get("scanned_cnt") or 0) if rows else 0
    prefiltered_cnt = int(rows[0].get("prefiltered_cnt") or 0) if rows else 0
    qualified_cnt = int(rows[0].get("qualified_cnt") or 0) if rows else 0
    if rows:
        grade_counts = {
            "S": int(rows[0].get("grade_s_cnt") or 0),
            "A": int(rows[0].get("grade_a_cnt") or 0),
            "B": int(rows[0].get("grade_b_cnt") or 0),
            "C": int(rows[0].get("grade_c_cnt") or 0),
            "D": max(0, scanned_cnt - qualified_cnt),
        }
    else:
        grade_counts = _grade_counts(candidates)
    elapsed_ms = int((time.time() - t0) * 1000)
    data_time = datetime.now(_BJ_TZ)

    if persist:
        now = datetime.now(_BJ_TZ)
        # 重扫必须先清掉同日同 stage 的旧候选，否则旧 in_watch 残留会污染
        # 历史事后表现（样本变成多次扫描并集而非每日固定 10 只）。
        execute(
            "DELETE FROM app_radar_candidates WHERE trade_date = %s AND stage = %s",
            (d, stage),
        )
        vals = [
            (
                d, stage, c["ts_code"], c["rank"], c["name"], c["industry"], c["close"],
                c["pct_chg"], c["score"], c["grade"], c["hit_count"], c["ts_code"] in watch_codes,
                Json(c), now,
            )
            for c in candidates
        ]
        _batch(
            "INSERT INTO app_radar_candidates "
            "(trade_date, stage, ts_code, rk, name, industry, close, pct_chg, total_score, grade, "
            " hit_count, in_watch, payload, updated_at) VALUES %s "
            "ON CONFLICT (trade_date, stage, ts_code) DO UPDATE SET "
            " rk=EXCLUDED.rk, name=EXCLUDED.name, industry=EXCLUDED.industry, close=EXCLUDED.close, "
            " pct_chg=EXCLUDED.pct_chg, total_score=EXCLUDED.total_score, grade=EXCLUDED.grade, "
            " hit_count=EXCLUDED.hit_count, in_watch=EXCLUDED.in_watch, payload=EXCLUDED.payload, "
            " updated_at=now()",
            vals,
        )
        execute(
            "INSERT INTO app_radar_scans "
            "(trade_date, stage, data_time, scanned_cnt, prefiltered_cnt, qualified_cnt, watch_cnt, "
            " market_state, market_score, env, grade_counts, elapsed_ms) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (trade_date, stage) DO UPDATE SET "
            " data_time=EXCLUDED.data_time, scanned_cnt=EXCLUDED.scanned_cnt, "
            " prefiltered_cnt=EXCLUDED.prefiltered_cnt, qualified_cnt=EXCLUDED.qualified_cnt, "
            " watch_cnt=EXCLUDED.watch_cnt, market_state=EXCLUDED.market_state, "
            " market_score=EXCLUDED.market_score, env=EXCLUDED.env, "
            " grade_counts=EXCLUDED.grade_counts, elapsed_ms=EXCLUDED.elapsed_ms",
            (
                d, stage, data_time, scanned_cnt, prefiltered_cnt, qualified_cnt, len(watch),
                env.get("state"), env.get("score"), Json(env), Json(grade_counts), elapsed_ms,
            ),
        )

    if persist and stage == "final":
        try:
            _persist_calibration_samples(d, env, snap_stage)
        except Exception as exc:  # noqa: BLE001 校准落库失败不阻断榜单，但留痕
            print(f"[radar] calibration samples persist failed {d}: {exc!r}", flush=True)

    return {
        "trade_date": d.isoformat(),
        "stage": stage,
        "data_source": snap_stage or "daily",
        "data_time": data_time.isoformat(timespec="seconds"),
        "elapsed_ms": elapsed_ms,
        "market": env,
        "stats": {
            "scanned_cnt": scanned_cnt,
            "prefiltered_cnt": prefiltered_cnt,
            "qualified_cnt": qualified_cnt,
            "watch_cnt": len(watch),
            "grade_counts": grade_counts,
        },
        "watch": [_summary_item(c, c["ts_code"] in watch_codes) for c in watch],
        "candidates": candidates,
    }


def _grade_counts(candidates: list[dict]) -> dict:
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    for c in candidates:
        g = c.get("grade")
        if g in counts:
            counts[g] += 1
    return counts


def _summary_item(c: dict, in_watch: bool = True, fwd: dict | None = None) -> dict:
    plan = c.get("plan") or {}
    item = {
        "rank": c.get("rank"),
        "ts_code": c.get("ts_code"),
        "name": c.get("name"),
        "industry": c.get("industry"),
        "close": c.get("close"),
        "pct_chg": c.get("pct_chg"),
        "turnover_rate": c.get("turnover_rate"),
        "amount": c.get("amount"),
        "vr": c.get("vr"),
        "score": c.get("score"),
        "grade": c.get("grade"),
        "grade_label": c.get("grade_label"),
        "hit_count": c.get("hit_count"),
        "tags": c.get("tags") or [],
        "risk_level": c.get("risk_level"),
        "risk_notes": [n["text"] for n in (c.get("risk_notes") or [])],
        "in_watch": in_watch,
        "model": plan.get("model"),
        "model_label": plan.get("model_label"),
        "watch_price": plan.get("watch_price"),
        "obs_low": plan.get("obs_low"),
        "obs_high": plan.get("obs_high"),
        "invalidation": plan.get("invalidation"),
        "target_price": plan.get("target_price"),
        "risk_pct": plan.get("risk_pct"),
        "upside_pct": plan.get("upside_pct"),
        "rr": plan.get("rr"),
    }
    if fwd:
        item.update(fwd)
    return item


# ---------------------------------------------------------------------------
# 次日 / 3 日跟踪验证（把已落库候选的真实表现写回）
# ---------------------------------------------------------------------------
def update_forward(days: int = 15, cost: float = 0.0025) -> dict:
    """为最近 days 天落库的候选补算 T+1 开盘入场后的 1/2/3 日表现。

    规则与回测同口径：
      * T+1 开盘价入场；T+1 停牌 / 无行情 → 不可入场；
      * T+1 开盘即涨停 → 买不进（entry_status=开盘涨停）；
      * d1/d2/d3=T+2/T+3/T+4 收盘（T+1合规）；退出日跌停逐日顺延到首个非跌停日开盘；
      * 双边交易成本 cost（默认 0.25%）。
    """
    latest = latest_trade_date()
    if not latest:
        return {"updated": 0}
    since = latest - timedelta(days=days * 2 + 10)
    pending_rows = query(
        "SELECT trade_date, 'final' AS stage, ts_code, close FROM app_radar_candidates "
        "WHERE trade_date >= %s AND stage = 'final' "
        "  AND (entry_status IS NULL OR (entry_status = 'ok' AND d3_ret IS NULL)) "
        "UNION "
        "SELECT trade_date, 'final' AS stage, ts_code, close FROM app_radar_calibration_samples "
        "WHERE trade_date >= %s "
        "  AND (entry_status IS NULL OR (entry_status = 'ok' AND d3_ret IS NULL)) "
        "ORDER BY trade_date, ts_code",
        (since, since),
    )
    pending = [dict(r) for r in pending_rows]
    if not pending:
        return {"updated": 0, "pending": 0}

    codes = sorted({r["ts_code"] for r in pending})
    min_date = min(_d(r["trade_date"]) for r in pending)
    cal_rows = query(
        "SELECT trade_date FROM trade_calendar WHERE trade_date >= %s ORDER BY trade_date",
        (min_date,),
    )
    cal = [_d(r["trade_date"]) for r in cal_rows if r["trade_date"]]
    next_td: dict[date, date] = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}

    meta_rows = query(
        "SELECT ts_code, is_st, list_date FROM stock_basic_info WHERE ts_code = ANY(%s)", (codes,)
    )
    meta = {r["ts_code"]: r for r in meta_rows}

    bar_rows = query(
        "SELECT ts_code, trade_date, open::float8 AS open, high::float8 AS high, "
        "       low::float8 AS low, close::float8 AS close "
        "FROM daily_quotes WHERE ts_code = ANY(%s) AND trade_date > %s AND trade_date <= %s "
        "  AND close > 0 ORDER BY ts_code, trade_date",
        (codes, min_date, latest),
    )
    bars_by_code: dict[str, list[dict]] = {}
    for b in bar_rows:
        b = dict(b)
        b["trade_date"] = _d(b["trade_date"])
        bars_by_code.setdefault(b["ts_code"], []).append(b)

    updates: list[tuple] = []
    for p in pending:
        t_date = _d(p["trade_date"])
        nxt = next_td.get(t_date)
        if not nxt or nxt > latest:
            continue  # 下一交易日尚未到来，保持待验证
        code = p["ts_code"]
        bars = [b for b in bars_by_code.get(code, []) if b["trade_date"] > t_date]
        if not bars:
            fwd = {"entry_status": "停牌", "entry_date": None, "entry_price": None,
                   "entry_limit_up": None, "d1_ret": None, "d2_ret": None, "d3_ret": None,
                   "max_up_3d": None, "max_dd_3d": None, "exit_deferred": False}
        elif bars[0]["trade_date"] != nxt:
            # 下一交易日无行情 = 停牌
            fwd = {"entry_status": "停牌", "entry_date": None, "entry_price": None,
                   "entry_limit_up": None, "d1_ret": None, "d2_ret": None, "d3_ret": None,
                   "max_up_3d": None, "max_dd_3d": None, "exit_deferred": False}
        else:
            fwd = _forward_from_bars(code, _d(p["trade_date"]), bars, _f(p["close"]), meta.get(code, {}), cost)
        updates.append(
            (
                fwd["entry_status"], fwd["entry_date"], fwd["entry_price"], fwd["entry_limit_up"],
                fwd["d1_ret"], fwd["d2_ret"], fwd["d3_ret"], fwd["max_up_3d"], fwd["max_dd_3d"],
                bool(fwd["exit_deferred"]), t_date, "final", code,
            )
        )

    if updates:
        _batch(
            "UPDATE app_radar_candidates AS c SET "
            " entry_status = v.entry_status::text, entry_date = v.entry_date::date, "
            " entry_price = v.entry_price::double precision, entry_limit_up = v.entry_limit_up::int, "
            " d1_ret = v.d1_ret::double precision, d2_ret = v.d2_ret::double precision, "
            " d3_ret = v.d3_ret::double precision, max_up_3d = v.max_up_3d::double precision, "
            " max_dd_3d = v.max_dd_3d::double precision, exit_deferred = v.exit_deferred::boolean, "
            " updated_at = now() "
            "FROM (VALUES %s) AS v(entry_status, entry_date, entry_price, entry_limit_up, "
            " d1_ret, d2_ret, d3_ret, max_up_3d, max_dd_3d, exit_deferred, trade_date, stage, ts_code) "
            "WHERE c.trade_date = v.trade_date::date AND c.stage = v.stage::text AND c.ts_code = v.ts_code::text",
            updates,
            page_size=50,
        )
        _batch(
            "UPDATE app_radar_calibration_samples AS c SET "
            " entry_status = v.entry_status::text, entry_date = v.entry_date::date, "
            " entry_price = v.entry_price::double precision, entry_limit_up = v.entry_limit_up::int, "
            " d1_ret = v.d1_ret::double precision, d2_ret = v.d2_ret::double precision, "
            " d3_ret = v.d3_ret::double precision, max_up_3d = v.max_up_3d::double precision, "
            " max_dd_3d = v.max_dd_3d::double precision, exit_deferred = v.exit_deferred::boolean, "
            " updated_at = now() "
            "FROM (VALUES %s) AS v(entry_status, entry_date, entry_price, entry_limit_up, "
            " d1_ret, d2_ret, d3_ret, max_up_3d, max_dd_3d, exit_deferred, trade_date, stage, ts_code) "
            "WHERE c.trade_date = v.trade_date::date AND c.ts_code = v.ts_code::text",
            updates,
            page_size=50,
        )
    return {"updated": len(updates), "pending": len(pending) - len(updates)}


def _forward_from_bars(code: str, t_date: date, bars: list[dict], t_close: float, meta: dict, cost: float) -> dict:
    """由 T+1..T+4 的日线计算真实可成交口径的前瞻收益。"""
    n1 = bars[0]
    is_st = bool(meta.get("is_st"))
    rule1 = market_rules.limit_rule(code, n1["trade_date"], is_st=is_st, list_days=999)
    up1, _ = rule1.limit_prices(t_close)
    empty = {"entry_status": "ok", "entry_date": n1["trade_date"], "entry_price": None,
             "entry_limit_up": None, "d1_ret": None, "d2_ret": None, "d3_ret": None,
             "max_up_3d": None, "max_dd_3d": None, "exit_deferred": False}
    if up1 is not None and n1["open"] >= up1 - 0.005:
        # 开盘涨停买不进：记录 T+1 是否涨停封板，收益记空
        n1_is_lu = n1["close"] >= up1 - 0.005
        return {**empty, "entry_status": "开盘涨停", "entry_limit_up": 1 if n1_is_lu else 0}

    entry_price = n1["open"] * (1.0 + cost / 2.0)
    sell = 1.0 - cost / 2.0

    def _limit_down(bar: dict, prev_close: float) -> bool:
        rule = market_rules.limit_rule(code, bar["trade_date"], is_st=is_st, list_days=999)
        _, dn = rule.limit_prices(prev_close)
        return dn is not None and bar["close"] <= dn + 0.005

    def _exit_ret(idx: int) -> tuple[float | None, bool]:
        # A股 T+1：T+1 开盘买入，最早 T+2 才能卖。d1/d2/d3 分别对应
        # 入场后第 1/2/3 个可卖交易日收盘（bars[1]/[2]/[3]），
        # 不能用入场日收盘冒充可实现收益。
        # 跌停封死则逐日顺延到第一个非跌停日开盘卖出（循环检查，非只顺延一根）。
        j = idx
        deferred = False
        while j < len(bars):
            prev_close = bars[j - 1]["close"] if j > 0 else t_close
            if _limit_down(bars[j], prev_close):
                deferred = True
                j += 1
                continue
            if deferred:
                return bars[j]["open"] * sell / entry_price - 1.0, True
            return bars[j]["close"] * sell / entry_price - 1.0, False
        return None, deferred

    d1, def1 = _exit_ret(1)
    d2, def2 = _exit_ret(2)
    d3, def3 = _exit_ret(3)
    deferred = def1 or def2 or def3

    highs = [b["high"] for b in bars[:4]]
    lows = [b["low"] for b in bars[:4]]
    max_up = max(highs) / entry_price - 1.0 if highs else None
    max_dd = min(lows) / entry_price - 1.0 if lows else None
    n1_is_lu = up1 is not None and n1["close"] >= up1 - 0.005
    return {
        "entry_status": "ok",
        "entry_date": n1["trade_date"],
        "entry_price": round(entry_price, 4),
        "entry_limit_up": 1 if n1_is_lu else 0,
        "d1_ret": _pct(d1),
        "d2_ret": _pct(d2),
        "d3_ret": _pct(d3),
        "max_up_3d": _pct(max_up),
        "max_dd_3d": _pct(max_dd),
        "exit_deferred": bool(deferred),
    }


# ---------------------------------------------------------------------------
# 读接口：首页 / 候选列表 / 个股分析卡 / 历史 / 策略池
# ---------------------------------------------------------------------------
def _ensure_day(day: date | None, stage: str = "final") -> date | None:
    """确定要展示的交易日。

    * final：优先已有快照的最新日期，否则用最新行情日并现场扫描落库；
    * pre / confirm：只读取已落库的盘中快照（不现场补扫，避免用收盘数据伪造盘中记录）。
    """
    if stage in ("pre", "confirm"):
        if day:
            d = _d(day)
            exists = scalar(
                "SELECT 1 FROM app_radar_scans WHERE trade_date = %s AND stage = %s", (d, stage)
            )
            return d if exists else None
        row = query_one(
            "SELECT trade_date FROM app_radar_scans WHERE stage = %s ORDER BY trade_date DESC LIMIT 1",
            (stage,),
        )
        return _d(row["trade_date"]) if row and row["trade_date"] else None
    if day:
        d = _d(day)
        exists = scalar(
            "SELECT 1 FROM app_radar_scans WHERE trade_date = %s AND stage = %s", (d, stage)
        )
        if exists:
            return d
        if _has_daily(d):
            run_scan(d, stage, persist=True)
            return d
        return None
    row = query_one(
        "SELECT trade_date FROM app_radar_scans WHERE stage = %s ORDER BY trade_date DESC LIMIT 1",
        (stage,),
    )
    if row and row["trade_date"]:
        return _d(row["trade_date"])
    latest = latest_trade_date()
    if latest:
        run_scan(latest, stage, persist=True)
        return latest
    return None


def _resolve_auto_stage(day: date | None) -> tuple[date | None, str]:
    """auto：今日已有盘中扫描（confirm 优先于 pre）就展示今日，否则收盘定稿。"""
    today = beijing_today()
    if day and _d(day) != today:
        return _d(day), "final"
    for st in ("confirm", "pre"):
        row = query_one(
            "SELECT scanned_cnt FROM app_radar_scans WHERE trade_date = %s AND stage = %s",
            (today, st),
        )
        if row and int(row.get("scanned_cnt") or 0) > 0:
            return today, st
    return day, "final"


def radar_home(day: date | str | None = None, stage: str = "final") -> dict:
    """首页作战面板：市场环境 + 统计 + 当日观察池榜单。

    stage="auto" 时盘中优先今日 pre/confirm 快照，避免大屏/公开页整天停在
    上一交易日 final；无今日盘中扫描才回退 final 并如实标注 trade_date。
    """
    if stage == "auto":
        day, stage = _resolve_auto_stage(_d(day))
    d = _ensure_day(_d(day), stage)
    if not d:
        return {"trade_date": None, "stage": stage, "empty": True, "market": market_env(None),
                "stats": {}, "watch": [], "dates": []}
    scan = query_one(
        "SELECT trade_date, stage, data_time, scanned_cnt, prefiltered_cnt, qualified_cnt, watch_cnt, "
        "       market_state, market_score, grade_counts, env, elapsed_ms FROM app_radar_scans "
        "WHERE trade_date = %s AND stage = %s",
        (d, stage),
    ) or {}
    # 优先使用扫描当时落库的市场环境，保证历史阶段（14:30/14:50）不会被收盘数据改写
    env = scan.get("env") or market_env(d, stage)
    if not env.get("params"):
        env = market_env(d, stage)
    rows = [
        dict(r)
        for r in query(
            "SELECT payload, in_watch, rk, total_score, grade, entry_status, entry_date, entry_price, "
            "       d1_ret, d2_ret, d3_ret, max_up_3d, max_dd_3d, exit_deferred, entry_limit_up "
            "FROM app_radar_candidates WHERE trade_date = %s AND stage = %s AND in_watch = TRUE "
            "ORDER BY rk LIMIT %s",
            (d, stage, WATCH_POOL_SIZE),
        )
    ]
    watch = []
    for r in rows:
        p = r["payload"] or {}
        fwd = {
            "entry_status": r.get("entry_status"),
            "entry_date": _d(r.get("entry_date")).isoformat() if r.get("entry_date") else None,
            "entry_price": _f(r.get("entry_price"), None),
            "d1_ret": r.get("d1_ret"), "d2_ret": r.get("d2_ret"), "d3_ret": r.get("d3_ret"),
            "max_up_3d": r.get("max_up_3d"), "max_dd_3d": r.get("max_dd_3d"),
            "exit_deferred": bool(r.get("exit_deferred")),
            "entry_limit_up": r.get("entry_limit_up"),
        }
        watch.append(_summary_item(p, True, fwd))

    grade_counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    stored_grades = scan.get("grade_counts") or {}
    if stored_grades:
        for g in grade_counts:
            grade_counts[g] = int(stored_grades.get(g) or 0)
    else:
        grade_rows = query(
            "SELECT grade, COUNT(*) AS n FROM app_radar_candidates WHERE trade_date = %s AND stage = %s GROUP BY grade",
            (d, stage),
        )
        for g in grade_rows:
            if g["grade"] in grade_counts:
                grade_counts[g["grade"]] = int(g["n"])

    # 当日各策略命中数（已落库候选）
    flag_rows = query(
        "SELECT f AS code, COUNT(*) AS n FROM app_radar_candidates c, "
        "  jsonb_array_elements_text(c.payload->'flags') f "
        "WHERE c.trade_date = %s AND c.stage = %s GROUP BY f ORDER BY n DESC",
        (d, stage),
    )
    strategy_hits = [{"code": r["code"], "name": STRATEGY_NAMES.get(r["code"], r["code"]), "hits": int(r["n"])}
                     for r in flag_rows]

    model_counts = {"A": 0, "B": 0, "C": 0}
    for w in watch:
        if w.get("model") in model_counts:
            model_counts[w["model"]] += 1

    dates = [
        _d(r["trade_date"]).isoformat()
        for r in query(
            "SELECT trade_date FROM app_radar_scans WHERE stage = %s ORDER BY trade_date DESC LIMIT 30",
            (stage,),
        )
    ]

    stats = {
        "scanned_cnt": int(scan.get("scanned_cnt") or 0),
        "prefiltered_cnt": int(scan.get("prefiltered_cnt") or 0),
        "qualified_cnt": int(scan.get("qualified_cnt") or 0),
        "watch_cnt": len(watch),
        "grade_counts": grade_counts,
        "model_counts": model_counts,
        "strategy_hits": strategy_hits,
        "elapsed_ms": int(scan.get("elapsed_ms") or 0),
    }
    return {
        "trade_date": d.isoformat(),
        "stage": stage,
        "data_time": scan.get("data_time").isoformat(timespec="seconds") if scan.get("data_time") else None,
        "empty": False,
        "market": env,
        "stats": stats,
        "watch": watch,
        "dates": dates,
        "meta": {
            "weights": rs.WEIGHTS,
            "dim_labels": rs.DIM_LABELS,
            "grade_labels": GRADE_LABELS,
            "score_bands": SCORE_BANDS,
            "model_labels": MODEL_LABELS,
            "rule_version": market_rules.RULE_VERSION,
            "st_reform_date": market_rules.ST_REFORM_DATE.isoformat(),
            "active_strategies": len(_ACTIVE_META),
            "inactive_strategies": len(_INACTIVE_META),
            "stages": STAGES,
        },
    }


STAGES = [
    {"code": "pre", "time": "14:30-14:50", "label": "盘中初筛", "note": "14:30 自动任务抓取实时快照初筛，只使用当时可见行情"},
    {"code": "confirm", "time": "14:50-15:00", "label": "盘前确认", "note": "14:50 自动任务二次快照确认，记录尾盘状态"},
    {"code": "final", "time": "15:00 后", "label": "收盘定稿", "note": "15:00 快照临时定稿，15:35 日线入库后正式定稿并回填验证"},
]


def radar_candidates(
    day: date | str | None = None,
    stage: str = "final",
    grade: str | None = None,
    min_score: float = 0.0,
    model: str | None = None,
    limit: int = 50,
) -> dict:
    """候选榜单（含观察池外的候选），支持按评级/模型过滤。"""
    d = _ensure_day(_d(day), stage)
    if not d:
        return {"trade_date": None, "items": [], "total": 0}
    rows = [
        dict(r)
        for r in query(
            "SELECT payload, in_watch, rk, total_score, grade, entry_status, entry_date, entry_price, "
            "       d1_ret, d2_ret, d3_ret, max_up_3d, max_dd_3d, exit_deferred, entry_limit_up "
            "FROM app_radar_candidates WHERE trade_date = %s AND stage = %s ORDER BY rk",
            (d, stage),
        )
    ]
    items = []
    for r in rows:
        p = r["payload"] or {}
        if grade and p.get("grade") != grade:
            continue
        if min_score and _f(p.get("score")) < min_score:
            continue
        if model and (p.get("plan") or {}).get("model") != model:
            continue
        items.append(_summary_item(p, bool(r.get("in_watch")), {
            "entry_status": r.get("entry_status"),
            "d1_ret": r.get("d1_ret"), "d2_ret": r.get("d2_ret"), "d3_ret": r.get("d3_ret"),
        }))
    total = len(items)
    return {"trade_date": d.isoformat(), "stage": stage, "total": total, "items": items[:limit]}


def radar_candidate(ts_code: str, day: date | str | None = None, stage: str = "final") -> dict | None:
    """个股分析卡：六维拆解 + 命中策略与依据 + 观察价/失效位 + 风险提示 + 历史跟踪。

    stage 为 pre / confirm 时返回该阶段快照的 payload（盘中时点一致），
    forward 表现仍取同交易日 final 定稿后的真实跟踪结果。
    """
    if stage not in ("pre", "confirm", "final"):
        stage = "final"
    row = None
    if day:
        row = query_one(
            "SELECT * FROM app_radar_candidates WHERE ts_code = %s AND trade_date = %s AND stage = %s",
            (ts_code, _d(day), stage),
        )
    if not row:
        row = query_one(
            "SELECT * FROM app_radar_candidates WHERE ts_code = %s AND stage = %s "
            "ORDER BY trade_date DESC LIMIT 1",
            (ts_code, stage),
        )
    if not row and stage != "final":
        # 兼容：该阶段快照中不存在时回退到收盘定稿记录
        row = query_one(
            "SELECT * FROM app_radar_candidates WHERE ts_code = %s AND stage = 'final' "
            "ORDER BY trade_date DESC LIMIT 1",
            (ts_code,),
        )
    if not row:
        return None
    r = dict(row)
    payload = r["payload"] or {}
    fwd_row = r
    if r.get("stage") != "final" and r.get("entry_status") is None:
        fwd_row = query_one(
            "SELECT entry_status, entry_date, entry_price, entry_limit_up, d1_ret, d2_ret, d3_ret, "
            "       max_up_3d, max_dd_3d, exit_deferred "
            "FROM app_radar_candidates WHERE ts_code = %s AND trade_date = %s AND stage = 'final'",
            (r["ts_code"], r["trade_date"]),
        ) or r
    hist_rows = query(
        "SELECT trade_date, rk, total_score, grade, in_watch, entry_status, entry_date, entry_price, "
        "       d1_ret, d2_ret, d3_ret, max_up_3d, max_dd_3d "
        "FROM app_radar_candidates WHERE ts_code = %s AND stage = 'final' "
        "ORDER BY trade_date DESC LIMIT 15",
        (ts_code,),
    )
    history = [
        {
            "trade_date": _d(h["trade_date"]).isoformat(),
            "rank": h["rk"], "score": h["total_score"], "grade": h["grade"],
            "in_watch": bool(h["in_watch"]), "entry_status": h["entry_status"],
            "entry_date": _d(h["entry_date"]).isoformat() if h["entry_date"] else None,
            "entry_price": _f(h["entry_price"], None),
            "d1_ret": h["d1_ret"], "d2_ret": h["d2_ret"], "d3_ret": h["d3_ret"],
            "max_up_3d": h["max_up_3d"], "max_dd_3d": h["max_dd_3d"],
        }
        for h in hist_rows
    ]
    return {
        "trade_date": _d(r["trade_date"]).isoformat(),
        "ts_code": r["ts_code"],
        "candidate": payload,
        "forward": {
            "entry_status": fwd_row.get("entry_status"),
            "entry_date": _d(fwd_row.get("entry_date")).isoformat() if fwd_row.get("entry_date") else None,
            "entry_price": _f(fwd_row.get("entry_price"), None),
            "entry_limit_up": fwd_row.get("entry_limit_up"),
            "d1_ret": fwd_row.get("d1_ret"), "d2_ret": fwd_row.get("d2_ret"), "d3_ret": fwd_row.get("d3_ret"),
            "max_up_3d": fwd_row.get("max_up_3d"), "max_dd_3d": fwd_row.get("max_dd_3d"),
            "exit_deferred": bool(fwd_row.get("exit_deferred")),
        },
        "history": history,
    }


def radar_history(days: int = 30, stage: str = "final") -> dict:
    """每日扫描记录与观察池事后表现（次日/3 日收益与胜率）。"""
    rows = query(
        "SELECT s.trade_date, s.data_time, s.market_state, s.market_score, s.scanned_cnt, "
        "       s.prefiltered_cnt, s.qualified_cnt, s.watch_cnt, "
        "       COUNT(c.*) FILTER (WHERE c.in_watch) AS watch_n, "
        "       COUNT(c.*) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS tradable_n, "
        "       AVG(c.d1_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS avg_d1, "
        "       AVG(c.d2_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS avg_d2, "
        "       AVG(c.d3_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS avg_d3, "
        "       AVG(CASE WHEN c.d1_ret > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE c.in_watch AND c.entry_status = 'ok' AND c.d1_ret IS NOT NULL) AS win1, "
        "       AVG(CASE WHEN c.d3_ret > 0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE c.in_watch AND c.entry_status = 'ok' AND c.d3_ret IS NOT NULL) AS win3, "
        "       AVG(c.max_up_3d) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS avg_max_up, "
        "       AVG(c.max_dd_3d) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS avg_max_dd, "
        "       COUNT(c.d1_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS n_d1, "
        "       COUNT(c.d2_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS n_d2, "
        "       COUNT(c.d3_ret) FILTER (WHERE c.in_watch AND c.entry_status = 'ok') AS n_d3 "
        "FROM app_radar_scans s "
        "LEFT JOIN app_radar_candidates c ON c.trade_date = s.trade_date AND c.stage = s.stage "
        "WHERE s.stage = %s "
        "GROUP BY s.trade_date, s.data_time, s.market_state, s.market_score, s.scanned_cnt, "
        "         s.prefiltered_cnt, s.qualified_cnt, s.watch_cnt "
        "ORDER BY s.trade_date DESC LIMIT %s",
        (stage, days),
    )
    items = []
    for r in rows:
        items.append({
            "trade_date": _d(r["trade_date"]).isoformat(),
            "data_time": r["data_time"].isoformat(timespec="seconds") if r["data_time"] else None,
            "market_state": r["market_state"],
            "market_score": r["market_score"],
            "scanned_cnt": r["scanned_cnt"],
            "prefiltered_cnt": r["prefiltered_cnt"],
            "qualified_cnt": r["qualified_cnt"],
            "watch_cnt": r["watch_cnt"],
            "watch_n": int(r["watch_n"] or 0),
            "tradable_n": int(r["tradable_n"] or 0),
            "avg_d1": _f(r["avg_d1"], None), "avg_d2": _f(r["avg_d2"], None), "avg_d3": _f(r["avg_d3"], None),
            "win1": _f(r["win1"], None), "win3": _f(r["win3"], None),
            "avg_max_up": _f(r["avg_max_up"], None), "avg_max_dd": _f(r["avg_max_dd"], None),
            "n_d1": int(r.get("n_d1") or 0), "n_d2": int(r.get("n_d2") or 0), "n_d3": int(r.get("n_d3") or 0),
        })
    return {"items": items, "total": len(items)}


def radar_strategies() -> dict:
    """策略池：32 个旧策略在雷达里的角色（21 个有效信号 + 11 个不参与）及最近一次扫描命中数。"""
    latest = scalar("SELECT MAX(trade_date) FROM app_radar_candidates WHERE stage = 'final'")
    hits: dict[str, dict] = {}
    if latest:
        rows = query(
            "SELECT f AS code, COUNT(*) AS n, "
            "       COUNT(*) FILTER (WHERE c.in_watch) AS watch_n, "
            "       AVG(c.total_score) AS avg_score "
            "FROM app_radar_candidates c, jsonb_array_elements_text(c.payload->'flags') f "
            "WHERE c.trade_date = %s AND c.stage = 'final' GROUP BY f",
            (latest,),
        )
        for r in rows:
            hits[r["code"]] = {
                "hits": int(r["n"]),
                "watch_hits": int(r["watch_n"] or 0),
                "avg_score": round(_f(r["avg_score"]), 1),
            }
    items = []
    for s in STRATEGY_REGISTRY:
        item = dict(s)
        item.update(hits.get(s["code"], {"hits": 0, "watch_hits": 0, "avg_score": None}))
        item["family_label"] = _FAMILY_LABELS.get(s["family"], s["family"])
        items.append(item)
    return {
        "trade_date": _d(latest).isoformat() if latest else None,
        "items": items,
        "total": len(items),
        "active": sum(1 for s in items if s["active"]),
        "inactive": sum(1 for s in items if not s["active"]),
    }


_FAMILY_LABELS = {
    "momentum": "动量突破",
    "trend": "趋势跟踪",
    "volume": "量价关系",
    "sector": "板块题材",
    "pattern": "形态识别",
    "reversal": "超跌反转",
    "capital": "资金面",
    "activity": "交易活跃度",
    "multi_factor": "多因子综合",
    "quality": "质量因子",
    "value": "估值因子",
    "ai": "智能筛选",
}


# ---------------------------------------------------------------------------
# 预热入口：刷新最新交易日扫描并回填次日表现
# ---------------------------------------------------------------------------
@ttl_cache(300)
def refresh_latest() -> dict:
    """重算最新交易日快照、回填跟踪表现（供 warmup 调用）。"""
    day = latest_trade_date()
    if not day:
        return {"ok": False, "reason": "no_data"}
    res = run_scan(day, "final", persist=True)
    fwd = update_forward()
    return {
        "ok": True,
        "trade_date": day.isoformat(),
        "watch_cnt": res["stats"]["watch_cnt"],
        "market_state": res["market"]["state"],
        "forward_updated": fwd.get("updated", 0),
    }


def warm_latest(min_interval_sec: int = 1800) -> dict:
    """预热入口：最新交易日快照缺失或超过 min_interval_sec 未更新时才重扫。

    全市场扫描 SQL 约 20s，不能每轮预热都跑；日线数据收盘后不再变化，
    因此默认 30 分钟一次即可覆盖「盘后首次生成 / 数据更新」两种场景。
    """
    day = latest_trade_date()
    if not day:
        return {"ok": False, "reason": "no_data"}
    row = query_one(
        "SELECT data_time FROM app_radar_scans WHERE trade_date = %s AND stage = 'final'", (day,)
    )
    need = row is None
    if not need and row.get("data_time"):
        dt = row["data_time"]
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        need = (now - dt).total_seconds() > min_interval_sec
    if not need:
        return {"ok": True, "trade_date": day.isoformat(), "scanned": False}
    res = run_scan(day, "final", persist=True)
    fwd = update_forward()
    return {
        "ok": True,
        "trade_date": day.isoformat(),
        "scanned": True,
        "watch_cnt": res["stats"]["watch_cnt"],
        "market_state": res["market"]["state"],
        "forward_updated": fwd.get("updated", 0),
    }


def warm_intraday(min_interval_sec: int = 600) -> dict:
    """盘中自动扫描：交易时段每 min_interval_sec 刷新今日 pre（14:50 后 confirm）。

    此前 warmup 只重扫上一交易日 final，盘中 pre/confirm 没有任何自动任务，
    大屏雷达块整天停在上一交易日。快照覆盖不足（节假日/源故障）时
    ingest 会 fail-closed 报错，这里捕获后如实返回 ok=False，不造数据。
    15:00 后若当日日线未入库，用 final 收盘快照定稿（同口径）。
    """
    now = beijing_now()
    if now.weekday() >= 5:
        return {"ok": True, "scanned": False, "reason": "weekend"}
    mins = now.hour * 60 + now.minute
    if mins < 9 * 60 + 30 or mins > 15 * 60 + 35:
        return {"ok": True, "scanned": False, "reason": "off_hours"}
    today = now.date()
    if mins >= 15 * 60:
        stage = "final"
        if _has_daily(today):
            return {"ok": True, "scanned": False, "reason": "daily_ready"}
    elif mins >= 14 * 60 + 50:
        stage = "confirm"
    else:
        stage = "pre"
    row = query_one(
        "SELECT data_time, scanned_cnt FROM app_radar_scans "
        "WHERE trade_date = %s AND stage = %s",
        (today, stage),
    )
    if row and int(row.get("scanned_cnt") or 0) > 0 and row.get("data_time"):
        dt = row["data_time"]
        age = (datetime.now(dt.tzinfo) - dt).total_seconds() if dt.tzinfo else 99999
        if age < min_interval_sec:
            return {"ok": True, "scanned": False, "trade_date": today.isoformat(),
                    "stage": stage, "age_sec": int(age)}
    try:
        res = run_scan(today, stage, persist=True, refresh_snapshot=True)
    except Exception as exc:  # noqa: BLE001 节假日/覆盖不足：不生成残缺榜单
        return {"ok": False, "scanned": False, "trade_date": today.isoformat(),
                "stage": stage, "reason": str(exc)[:200]}
    return {"ok": True, "scanned": True, "trade_date": today.isoformat(),
            "stage": stage, "scanned_cnt": res["stats"]["scanned_cnt"],
            "watch_cnt": res["stats"]["watch_cnt"],
            "market_state": res["market"]["state"]}
