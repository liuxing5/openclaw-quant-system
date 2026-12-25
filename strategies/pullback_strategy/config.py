"""回调买入法 — 参数配置"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PullbackConfig:
    # ---- 步骤1: 强势股筛选 ----
    # 2026-10-13 参数审查修复:
    #   - 原 20 日动能 ≥20% 落在 A 股"短期反转"区间（动量证据: <1周有效、
    #     更长反转；中期 3~6 个月形成期才有动量证据）→ 改为 120 日形成期
    #   - 原绝对阈值 20% 随 regime 漂移 → 改为当日截面百分位
    momentum_lookback: int = 120      # 动能回看窗口(交易日, 中期动量形成期)
    min_momentum_pctile: float = 70.0 # 当日截面动能百分位 ≥ 70（前30%）
    min_momentum_pct: float = 0.0     # 绝对下限: 累计涨幅 > 0（只作正动量兜底）
    ema_fast: int = 9
    ema_mid: int = 21
    ema_slow: int = 50

    # ---- 步骤2: 回调到支撑 ----
    pullback_lookback: int = 20       # 20日高点窗口
    min_pullback_pct: float = 5.0     # 自高点回撤 ≥ 5%
    max_pullback_pct: float = 25.0    # 但不超过 25%（浅回调，趋势未坏）
    support_tolerance_pct: float = 3.0   # 近5日低点进入 EMA21/EMA50 上下 ±3% 视为"触及支撑"（2026-12-25 修复：引擎下界原写死 -10%，与配置 ±3% 不符，旧回测信号集作废需重跑）
    volume_shrink_ratio: float = 0.9  # 回调日量能相对20日均量 ≤ 90%（缩量回调）

    # ---- 步骤3: 价格回升确认 ----
    require_reclaim_ema21: bool = True   # 收盘重新站上 EMA21
    require_bullish_day: bool = True     # 当日收阳 (close > open)
    require_beat_prev_close: bool = True # 收盘高于前一日收盘

    # ---- 步骤4: 波动率止损入场 ----
    stop_lookback: int = 5            # 近5日低点
    stop_below_support_pct: float = 1.0  # 止损设在支撑下方 1%
    atr_stop_mult: float = 1.5        # 止损至少 1.5×ATR14 宽（2026-10-13: 原3%比日噪声窄，67%被噪声止损）
    max_risk_pct: float = 6.0         # 风险上限（原3%→6%，与1.5ATR下限配套）
    # 2026-10-14 收益改造: RR 2→3（离线出场网格: 全样本聚类 t 1.46→1.85/1.70，
    # 叠加宽度门控后 t=2.86*，验证窗 +0.27%；固定 2R 小目标是公开策略公认的
    # "截断利润"缺陷——O'Neil/Turtle 均主张让赢家跑）
    # 2026-10-19 考古注: 上述"验证窗 +0.27%"出自已删旧脚本 sim_exits.py 的
    #   另一收益口径（非 exit_ret）；exit_ret 口径下基线验证窗(>=2026-04-01)
    #   为 -0.12%~-0.16%（见 docs/收益改造报告_2026-10-14.md 第二轮考古注）。
    reward_risk: float = 3.0          # 目标 = 入场 + 3×风险

    # ---- 市场宽度门控 (2026-10-14 收益改造) ----
    # Faber/O'Neil 市场内在环境过滤: 信号日全市场 %站上MA20 低于阈值时不开新仓。
    # 证据(12817 笔, 训练<2026-04 / 验证>=2026-04): b20>=0.4 使全样本聚类 t
    # 1.04→2.07*, 验证窗 -1.12→+0.27；低宽度日止损率显著更高(2026-06/07 宽度
    # 崩塌月均值 -2.65%~-0.46%)。0=关闭门控。
    # （此处 -1.12→+0.27 同为旧脚本非 exit_ret 口径，见 reward_risk 处考古注）
    min_market_breadth: float = 0.4

    # ---- 流动性/风控过滤 ----
    min_amount_yi: float = 0.5        # 成交额 ≥ 0.5亿
    min_close: float = 3.0            # 股价 ≥ 3元
    exclude_st: bool = True
    exclude_new_days: int = 60        # 剔除上市不足60天的次新股
    exclude_limit_day: bool = True    # 剔除当日涨停/跌停（无法成交）

    # ---- 2026-11-26 改造：评分 IC 反向修复 ----
    # 10459 笔历史成交按评分分五桶：Q1(最低) 胜率35.0%/均值+0.65%，
    # Q5(最高) 胜率29.4%/均值+0.29%；final_score 与 5日收益 IC=-0.366。
    # 根因：高动能分位在 A 股中期后跟短期反转，原 mom_pts 方向相反。
    # 改为反向动能分（低动能得分高），并保留开关便于回滚。
    invert_momentum_score: bool = True
    max_new_positions_per_day: int = 5   # 资金约束：每日最多新开 5 仓（原无约束，峰值并发 397）

    # ---- 每日输出 ----
    top_n: int = 10                   # 每日输出候选数量

    # ---- 回测 ----
    bt_start: str = "2025-01-01"
    bt_end: str = ""                  # 空 = 最新日期
    bt_max_hold: int = 10             # 最长持有交易日
    bt_universe_top_momentum: int = 0 # 0 = 全市场，否则只取每日动能前N（加速回测）

    # ---- 时间止损 (2026-10-19 出场改造; 预注册网格 V3b) ----
    # 规则: 持有第 bt_time_stop_days 个交易日收盘仍未盈利 → 按当日收盘离场
    #   （同日止损/止盈判定优先）。预注册: 8 变体固定 + 验证窗(>=2026-04-01)
    #   exit_ret 均值>0 才可入选 + 按全样本聚类 t 排序取第一（准则见报告第二轮）。
    #   结果: V3b(5日) t=2.47 vs V0 2.35（+0.12，噪声级、效应不显著），
    #   验证窗 -0.16%→+0.05%；保本/移动止损变体显著有害（V2a t=-10.8）。
    #   0 = 关闭（完全回退 V0 超时出场）。证据链与 before/after:
    #   docs/收益改造报告_2026-10-14.md 第二轮。
    bt_time_stop_days: int = 5

    # ---- 批量 ----
    batch_limit: int = 400            # 每批处理股票数（控制内存）


DEFAULT_CONFIG = PullbackConfig()
