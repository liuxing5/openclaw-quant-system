"""统一回测口径（2026-12-25 策略回测优化定版，全策略共用）。

口径：
  1. PIT 时点：信号日 T 的特征只能用 T 日收盘前可得数据；日线特征用
     T-1 及以前（盘后补跑不得混入 T 日收盘），财务用披露日 <= T 的最新期，
     ST 状态用 T 日 PIT 状态。
  2. 入场：T+1 开盘买入（涨停开盘/停牌无法成交 → 剔除并计数）；
     前向收益 d_h = close[T+1+h]/open[T+1]-1，即 d1 对应 T+2 收盘
     （持有满 1 个完整交易日），禁止把 T+1 当日涨跌算进 d1。
  3. 出场：止损/止盈/超时按日线判定；卖出日跌停（收盘封死跌停且
     无成交可能）顺延到下一可卖日，按顺延日收盘价成交并标注顺延天数。
  4. 成本：往返 0.25%（买 0.10% 含滑点 + 卖 0.15% 含印花税滑点），
     见 backtest_stats.COST_BUY/COST_SELL。
  5. 样本范围：沪深两市（.SH/.SZ，主板/创业板/科创板），不含北交所；
     报告必须标注此口径，北交所标的信号单独剔除计数。
  6. 指标：样本数/胜率/单笔期望（均值）/中位数/最大回撤（按信号日
     等权组合日收益净值）/95% 置信区间（按日聚类 t）/t/p；
     有效样本不足（n_eff<10 或信号日<20）明说低功效、不调参。
  7. 参数与评估同区间调优过的，p 值偏乐观，必须披露；样本污染时
     权重不调（六维 20/20/20/15/15/10 保留）。
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

import numpy as np

from strategies.shared.backtest_stats import fwd_stats, net_returns

SCOPE_NOTE = "沪深两市口径（主板/创业板/科创板，.SH/.SZ），不含北交所"
ENTRY_NOTE = "信号日T盘后生成，T+1开盘买入，前向d_h=close[T+1+h]/open[T+1]-1（d1=T+2收盘）"
EXIT_NOTE = "卖出日跌停封死顺延至下一可卖日收盘成交；涨停开盘/停牌入场剔除并计数"
CONVENTION_NOTE = f"{SCOPE_NOTE}；{ENTRY_NOTE}；{EXIT_NOTE}；成本往返0.25%（买0.10%+卖0.15%，含滑点）"


def is_hs_code(ts_code: str) -> bool:
    return ts_code.endswith(".SH") or ts_code.endswith(".SZ")


def limit_down_pct(ts_code: str, is_st: bool = False) -> float:
    """跌停幅度（%）：ST 5 / 创业板科创板 20 / 北交所 30 / 主板 10。"""
    code = ts_code.split(".")[0]
    if ts_code.endswith(".BJ"):
        return 30.0
    if is_st:
        return 5.0
    if code.startswith(("300", "301", "688", "689")):
        return 20.0
    return 10.0


def is_limit_down_close(ts_code: str, pct_chg: float, is_st: bool = False,
                        tol: float = 0.3) -> bool:
    """收盘是否封死跌停（卖不出）：跌幅达到跌停幅度 - tol 内。"""
    if pct_chg is None or (isinstance(pct_chg, float) and math.isnan(pct_chg)):
        return False
    return pct_chg <= -(limit_down_pct(ts_code, is_st) - tol)


def defer_exit_index(ts_code: str, pct_chgs: Sequence[float], start_idx: int,
                     is_st: bool = False) -> int:
    """从 start_idx 起找第一个非跌停封死日作为实际卖出日（跌停顺延）。

    pct_chgs 为信号后逐日涨跌幅（%）序列；全部跌停则返回最后一天
    （仍按收盘计，调用方应标注未成交风险）。
    """
    i = start_idx
    while i < len(pct_chgs) - 1 and is_limit_down_close(ts_code, pct_chgs[i], is_st):
        i += 1
    return i


def max_drawdown(daily_returns: Sequence[float]) -> float:
    """等权组合日收益序列的最大回撤（负数，如 -0.12）。"""
    arr = np.asarray(daily_returns, dtype=np.float64)
    arr = arr[~np.isnan(arr)]
    if arr.size == 0:
        return 0.0
    nav = np.cumprod(1.0 + arr)
    peak = np.maximum.accumulate(nav)
    return float((nav / peak - 1.0).min())


def unified_metrics(returns: Sequence[float], dates: Optional[Sequence] = None,
                    horizon: int = 1, already_net: bool = True) -> Dict:
    """统一指标：n/胜率/期望/中位数/最大回撤/CI95/t/p/低功效标记。

    returns 为单笔收益（小数）；already_net=False 时先扣往返成本。
    最大回撤按信号日等权日均收益净值计算（同日多信号等权）。
    """
    arr = np.asarray(returns, dtype=np.float64)
    mask = ~np.isnan(arr)
    arr = arr[mask]
    dts = [d for d, m in zip(dates, mask) if m] if dates is not None else None
    if not already_net:
        arr = net_returns(arr)
    st = fwd_stats(arr, dates=dts, horizon=horizon)
    dd = 0.0
    if dts:
        by_day: Dict = {}
        for v, d in zip(arr, dts):
            by_day.setdefault(str(d)[:10], []).append(float(v))
        dd = max_drawdown([float(np.mean(by_day[d])) for d in sorted(by_day)])
    return {
        "n": st["count"], "n_days": st.get("n_days", 0),
        "win_rate": st["win_rate"], "expectancy": st["mean"],
        "median": st["median"], "std": st["std"],
        "max_drawdown_daily_eq": dd,
        "ci95": [st["ci95_low"], st["ci95_high"]],
        "t": st["t"], "p": st["p"], "n_eff": st["n_eff"],
        "low_power": st["low_power"],
        "convention": CONVENTION_NOTE,
    }
