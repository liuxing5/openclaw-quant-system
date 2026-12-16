# -*- coding: utf-8 -*-
"""market_rules —— A 股涨跌停规则的唯一口径。

为什么必须独立成模块
--------------------
短线策略里「涨停买不进、跌停卖不出、接近涨停不宜追」「涨停基因」「连板数」
全都依赖涨跌停价。把比例写死成 10% 会同时踩三个坑：

1. **2026-07-06 新规**：沪深主板风险警示股票（ST / *ST）涨跌幅限制由 5% 调整为 10%
   （上交所《交易规则（2026 年修订）》、深交所《交易规则（2026 年修订）》均自
   2026-07-06 起施行）。同一天起创业板/科创板 ST 仍为 20%、北交所仍为 30%。
   因此同一只 ST 股在 2026-07-03 与 2026-07-06 的涨跌停价规则不同，必须按
   **交易日期** 判断，不能只看当前状态。
2. **特殊上市阶段**：创业板/科创板新股上市前 5 个交易日无涨跌幅限制；北交所
   新股上市首日无涨跌幅限制；沪深主板新股上市首日涨幅 44% / 跌幅 36%，次日起 10%。
3. **板块差异**：主板 10%、创业板（300/301）与科创板（688/689）20%、北交所
   （4/8/920 开头）30%。

价格取整沿用交易所口径：涨跌停价 = round(前收盘价 × (1 ± 比例), 2)，
判断封板时允许 0.005 元的浮点误差（与 services/market.py 的 `_FX_CTE` 一致）。

本模块不依赖数据库，纯函数即可单测；需要「上市后第几个交易日」时由调用方传入
`list_days`（1 表示上市首日），也可用 `trading_days_since_list()` 查交易日历。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

# 2026 年修订交易规则施行日：沪深主板 ST/*ST 涨跌幅 5% -> 10%
ST_REFORM_DATE = dt.date(2026, 7, 6)
RULE_VERSION = "2026.07.06"

# 板块代码前缀
_CHINEXT_PREFIX = ("300", "301")
_STAR_PREFIX = ("688", "689")
_BSE_PREFIX = ("4", "8", "920")

# 特殊阶段：无涨跌幅限制 / 主板首日
NO_LIMIT = None
MAIN_FIRST_DAY_UP = 44.0
MAIN_FIRST_DAY_DOWN = 36.0
NEW_LISTING_FREE_DAYS = 5  # 创业板/科创板上市前 5 个交易日不设涨跌幅


@dataclass(frozen=True)
class LimitRule:
    """某只股票在某交易日的涨跌停规则。"""

    ts_code: str
    trade_date: dt.date
    board: str  # main / chinext / star / bse
    is_st: bool
    list_days: int | None  # 上市后第几个交易日（1 = 首日）；None 表示未知/已上市很久
    up_pct: float | None  # 涨停比例（%）；None = 无涨跌幅限制
    down_pct: float | None  # 跌停比例（%）；None = 无涨跌幅限制
    note: str

    def limit_prices(self, pre_close: float | None) -> tuple[float | None, float | None]:
        """按前收盘价计算 (涨停价, 跌停价)；无限制或前收缺失返回 (None, None)。"""
        if pre_close is None or pre_close <= 0:
            return None, None
        up = None if self.up_pct is None else round(pre_close * (1 + self.up_pct / 100.0) + 1e-9, 2)
        down = None if self.down_pct is None else round(pre_close * (1 - self.down_pct / 100.0) + 1e-9, 2)
        return up, down


def board_of(ts_code: str) -> str:
    """按证券代码判断板块：main / chinext / star / bse。"""
    code = str(ts_code or "").strip().upper()
    if "." in code:
        code = code.split(".")[0]
    if code.startswith(_CHINEXT_PREFIX):
        return "chinext"
    if code.startswith(_STAR_PREFIX):
        return "star"
    if code.startswith(_BSE_PREFIX):
        return "bse"
    return "main"


BOARD_LABELS = {"main": "主板", "chinext": "创业板", "star": "科创板", "bse": "北交所"}


def limit_rule(
    ts_code: str,
    trade_date: dt.date | str,
    is_st: bool = False,
    list_days: int | None = None,
    stock_name: str | None = None,
) -> LimitRule:
    """计算某证券在某交易日的涨跌停规则。

    参数
    ----
    ts_code     证券代码（如 300001.SZ / 600519.SH / 920001.BJ）
    trade_date  交易日（date 或 YYYY-MM-DD）
    is_st       该交易日是否处于风险警示状态（调用方按 stock_st_history 还原）
    list_days   上市后第几个交易日（1 = 首日）；None 视为非新股
    stock_name  可选，名称含 ST 时兜底视为风险警示股
    """
    d = _as_date(trade_date)
    code = str(ts_code or "").strip()
    board = board_of(code)
    name_st = bool(stock_name) and "ST" in str(stock_name).upper()
    st = bool(is_st) or name_st

    # 1) 新股特殊阶段
    if list_days is not None and list_days >= 1:
        if board in ("chinext", "star") and list_days <= NEW_LISTING_FREE_DAYS:
            return LimitRule(code, d, board, st, list_days, NO_LIMIT, NO_LIMIT,
                             f"{BOARD_LABELS[board]}新股上市前 {NEW_LISTING_FREE_DAYS} 个交易日不设涨跌幅（第 {list_days} 日）")
        if board == "bse" and list_days == 1:
            return LimitRule(code, d, board, st, list_days, NO_LIMIT, NO_LIMIT,
                             "北交所新股上市首日不设涨跌幅")
        if board == "main" and list_days == 1:
            return LimitRule(code, d, board, st, list_days, MAIN_FIRST_DAY_UP, MAIN_FIRST_DAY_DOWN,
                             "沪深主板新股上市首日涨幅 44% / 跌幅 36%")

    # 2) 常规阶段
    if board in ("chinext", "star"):
        return LimitRule(code, d, board, st, list_days, 20.0, 20.0,
                         f"{BOARD_LABELS[board]}股票涨跌幅限制 20%（风险警示股同样 20%）")
    if board == "bse":
        return LimitRule(code, d, board, st, list_days, 30.0, 30.0,
                         "北交所股票涨跌幅限制 30%（风险警示股同样 30%）")
    # 主板
    if st:
        if d >= ST_REFORM_DATE:
            return LimitRule(code, d, board, st, list_days, 10.0, 10.0,
                             "沪深主板风险警示股涨跌幅 10%（2026-07-06 新规）")
        return LimitRule(code, d, board, st, list_days, 5.0, 5.0,
                         "沪深主板风险警示股涨跌幅 5%（2026-07-06 前旧规）")
    return LimitRule(code, d, board, st, list_days, 10.0, 10.0, "沪深主板股票涨跌幅限制 10%")


def is_at_price(price: float | None, target: float | None, tol: float = 0.005) -> bool:
    """价格是否触及目标价（默认容忍 0.005 元，覆盖 2 位小数取整误差）。"""
    if price is None or target is None:
        return False
    return abs(float(price) - float(target)) <= tol


def is_limit_up(close: float | None, pre_close: float | None, rule: LimitRule) -> bool:
    up, _ = rule.limit_prices(pre_close)
    if up is None:
        return False
    return close is not None and float(close) >= up - 0.005


def is_limit_down(close: float | None, pre_close: float | None, rule: LimitRule) -> bool:
    _, down = rule.limit_prices(pre_close)
    if down is None:
        return False
    return close is not None and float(close) <= down + 0.005


def is_one_word_board(open_: float | None, high: float | None, low: float | None,
                      close: float | None, pre_close: float | None, rule: LimitRule) -> bool:
    """一字板：全天只有涨/跌停一个价（开盘=最高=最低=收盘=涨跌停价）。"""
    up, down = rule.limit_prices(pre_close)
    if up is None or down is None or close is None:
        return False
    at_limit = (abs(float(close) - up) <= 0.005) or (abs(float(close) - down) <= 0.005)
    if not at_limit:
        return False
    vals = [v for v in (open_, high, low, close) if v is not None]
    return max(vals) - min(vals) <= 0.005


def tradable_on_open(open_: float | None, pre_close: float | None, rule: LimitRule) -> tuple[bool, str]:
    """次日开盘能否买入：一字涨停 / 开盘即涨停 买不进；停牌无价格也买不进。"""
    if open_ is None or pre_close is None or float(pre_close) <= 0:
        return False, "停牌或无行情"
    up, down = rule.limit_prices(pre_close)
    if up is not None and float(open_) >= up - 0.005:
        return False, "开盘涨停买不进"
    if down is not None and float(open_) <= down + 0.005:
        # 跌停开盘可以挂单买入（对手盘充足），但需提示
        return True, "跌停开盘（可成交但承接需谨慎）"
    return True, "正常开盘"


def sql_limit_pct_expr(
    code_col: str,
    date_col: str,
    st_col: str,
    list_days_col: str,
    prefix: str = "",
) -> str:
    """生成 SQL CASE 表达式：给定列返回该行涨停比例（%），NULL 表示无涨跌幅限制。

    与 `limit_rule()` 保持同一口径；`list_days_col` 为上市后第几个交易日
    （1 = 首日，NULL 表示已上市很久）。SQL 中 ST 新规以 DATE '2026-07-06' 分界。
    """
    c = code_col
    d = date_col
    st = st_col
    ld = list_days_col
    return (
        f"CASE "
        f"WHEN {c} ~ '^(300|301|688|689)' THEN CASE WHEN {ld} IS NOT NULL AND {ld} <= {NEW_LISTING_FREE_DAYS} THEN NULL ELSE 20.0 END "
        f"WHEN {c} ~ '^(4|8|920)' THEN CASE WHEN {ld} = 1 THEN NULL ELSE 30.0 END "
        f"WHEN {ld} = 1 THEN {MAIN_FIRST_DAY_UP} "
        f"WHEN {st} AND {d} < DATE '{ST_REFORM_DATE.isoformat()}' THEN 5.0 "
        f"ELSE 10.0 END"
    )


def sql_limit_down_pct_expr(
    code_col: str,
    date_col: str,
    st_col: str,
    list_days_col: str,
) -> str:
    """跌停比例（主板新股首日为 36%，其余与涨停比例相同）。"""
    c = code_col
    d = date_col
    st = st_col
    ld = list_days_col
    return (
        f"CASE "
        f"WHEN {c} ~ '^(300|301|688|689)' THEN CASE WHEN {ld} IS NOT NULL AND {ld} <= {NEW_LISTING_FREE_DAYS} THEN NULL ELSE 20.0 END "
        f"WHEN {c} ~ '^(4|8|920)' THEN CASE WHEN {ld} = 1 THEN NULL ELSE 30.0 END "
        f"WHEN {ld} = 1 THEN {MAIN_FIRST_DAY_DOWN} "
        f"WHEN {st} AND {d} < DATE '{ST_REFORM_DATE.isoformat()}' THEN 5.0 "
        f"ELSE 10.0 END"
    )


def rules_summary() -> dict:
    """给前端/文档展示的规则摘要。"""
    return {
        "version": RULE_VERSION,
        "st_reform_date": ST_REFORM_DATE.isoformat(),
        "boards": [
            {"board": "main", "label": "沪深主板", "pct": 10.0,
             "note": "风险警示股 2026-07-06 前 5%，之后 10%；新股首日 +44% / -36%"},
            {"board": "chinext", "label": "创业板", "pct": 20.0,
             "note": "风险警示股同为 20%；新股上市前 5 个交易日不设涨跌幅"},
            {"board": "star", "label": "科创板", "pct": 20.0,
             "note": "风险警示股同为 20%；新股上市前 5 个交易日不设涨跌幅"},
            {"board": "bse", "label": "北交所", "pct": 30.0,
             "note": "风险警示股同为 30%；新股上市首日不设涨跌幅"},
        ],
        "formula": "涨跌停价 = round(前收盘价 × (1 ± 比例), 2)，判断封板容差 0.005 元",
    }


def _as_date(v: dt.date | str) -> dt.date:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def trading_days_since_list(list_date: dt.date | str | None, trade_date: dt.date | str,
                            calendar: list[dt.date] | None = None) -> int | None:
    """上市后第几个交易日（1 = 上市首日）；list_date 为空返回 None。

    calendar 为升序交易日列表；不传时从 trade_calendar 表读取（调用方保证 DB 可用）。
    """
    if not list_date:
        return None
    ld = _as_date(list_date)
    td = _as_date(trade_date)
    if ld > td:
        return 0
    if calendar is None:
        from ..db import query  # 延迟导入，纯函数测试不需要数据库

        rows = query(
            "SELECT trade_date FROM trade_calendar WHERE trade_date >= %s AND trade_date <= %s ORDER BY trade_date",
            (ld, td),
        )
        calendar = [r["trade_date"] for r in rows]
    n = sum(1 for d in calendar if ld <= d <= td)
    return n if n > 0 else None
