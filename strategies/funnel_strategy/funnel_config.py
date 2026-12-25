"""
漏斗策略配置 — 七步闭环全部参数
===================================
吸收策略来源标注: [①基本面] [②均线/趋势] [③八步法] [④纪律] [⑤VWAP/价格行为]
                  [⑥人气榜] [⑦海龟风控]

2026-10-13 参数审查：本文件阈值绝大多数为人工设定的绝对值，
未做截面分位数化或前向收益校准（详见各字段 ⚠ 注释）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class FunnelConfig:
    """七步漏斗策略完整配置"""

    # ================================================================
    # Layer 0: 大盘风控（盘前）[③看大盘控仓位]
    # ================================================================
    layer0_enabled: bool = True
    layer0_min_advancers: int = 1500          # ⚠ 绝对阈值，随 regime 漂移，待分位数化 —— 2026-10-13 起已退出判定，仅作日志/报告展示
    layer0_min_breadth_ratio: float = 0.30     # 判定口径：上涨占比 adv/(adv+dec) ≥ 30%（2026-10-13 审查：取代绝对家数）
    layer0_use_breadth_ema: bool = True        # 使用市场广度EMA替代指数EMA
    layer0_index_code: str = '000001.SH'       # 指数代码（仅breadth_ema=False时使用）
    layer0_index_ema_period: int = 20           # 广度/指数EMA周期
    layer0_partial_cap: float = 0.50            # 未通过时仓位≤50%

    # ================================================================
    # Layer 1: 硬性防雷 [①巴菲特准则/基本面]
    # ================================================================
    layer1_enabled: bool = True
    layer1_exclude_st: bool = True              # 剔除ST [③八步法]
    layer1_exclude_new_ipo_days: int = 60       # 次新股过滤 [③八步法]
    layer1_min_current_ratio: float = 1.2       # 流动比率>1.2 [①巴菲特]
    layer1_max_debt_ratio: float = 65.0          # 负债率<65% [①巴菲特]
    # layer1_revenue_check_quarters / layer1_max_consecutive_rev_decline
    # 已删除（2026-12-25 审计：死参数，财务缓存只有最新一期，无多季序列可查；
    # 营收检查实际只用 layer1_min_revenue_yoy 单期同比，如实标注）。
    layer1_min_revenue_yoy: float = -10.0        # 营收同比最低（%） [①基本面]
    # P0: 现金流质量 + 商誉风险
    layer1_min_cashflow_ratio: float = 1.0       # 经营现金流/净利润 ≥ 1.0（盈利质量门槛，全市场一致收紧）
    layer1_max_goodwill_pct: float = 50.0        # 商誉/净资产 ≤ 50%（商誉暴雷风险）
    # P1: 减持/质押检测
    layer1_check_reduction: bool = True          # 检测大股东减持
    layer1_reduction_days: int = 60              # 近N天内有减持公告则拒绝
    layer1_check_pledge: bool = True             # 检测股权质押
    layer1_max_pledge_ratio: float = 50.0        # 质押比例≤50%
    # P2: 应收/存货异常
    layer1_check_ar_anomaly: bool = True         # 检测应收账款异常
    layer1_check_inventory_anomaly: bool = True  # 检测存货异常
    # 原 layer1_max_ar_growth_ratio / layer1_max_inventory_growth_ratio 为
    # 死参数（无增速序列数据），2026-12-25 删除；实际判定是占比阈值，
    # 原写死在 layer1 的 50%/60% 现入配置真正生效：
    layer1_max_ar_revenue_pct: float = 50.0      # 应收/营收 > 50% 且营收低增 → 异常
    layer1_max_inventory_revenue_pct: float = 60.0  # 存货/营收 > 60% 且营收低增 → 异常
    layer1_anomaly_max_revenue_yoy: float = 5.0  # 异常判定配套的营收同比上限%
    # 缺失数据不放行（2026-12-25 审计）：无财务数据/核心字段缺失直接淘汰，
    # 不再"无数据=通过"。关掉此开关才恢复旧放行行为（不推荐）。
    layer1_require_fundamentals: bool = True

    # ================================================================
    # Layer 2: 流动性筛选 [③八步法/⑥人气榜]
    # ================================================================
    layer2_enabled: bool = True
    layer2_min_avg_amount_20d: float = 1e8       # 20日日均成交额>1亿 [③八步法]
    layer2_min_circulating_mcap: float = 5e9     # 流通市值>50亿
    layer2_max_circulating_mcap: float = 50e9    # 流通市值≤500亿
    # ⚠ 绝对阈值，随 regime 漂移，待分位数化（2026-10-13 审查）：
    #   理想口径是「当日全市场换手率截面 P20~P95」，但 L2 只拿到 L1 之后的
    #   股票池，且只加载该池的 turnover_rate，内存中没有全市场截面可 rank；
    #   分位数化需改造数据流（全市场换手率查询），按保守原则暂保留绝对值。
    layer2_turn_rate_min: float = 3.0             # ⚠ 换手率≥3% 绝对阈值（漂移风险，待分位数化）
    layer2_turn_rate_max: float = 15.0            # ⚠ 换手率≤15% 绝对阈值（漂移风险，待分位数化）

    # ================================================================
    # Layer 3: 趋势结构过滤 [②20周保命法/均线多头/年线/右侧交易]
    # ================================================================
    layer3_enabled: bool = True
    layer3_weekly_ma_period: int = 20             # 周线MA(约100日) [②20周保命法]
    layer3_ema_fast: int = 12                     # EMA快线 [②均线多头]
    layer3_ema_mid: int = 26                      # EMA中线
    layer3_ema_slow: int = 50                     # EMA慢线
    layer3_annual_ma_period: int = 250            # 年线(200EMA) [②年线定海神针]
    layer3_require_above_ema12: bool = True       # 股价在EMA12上方 [②右侧交易]
    layer3_bonus_above_annual: float = 3.0        # 股价>年线加分 [②年线定海神针]
    layer3_trend_structure_modes: List[str] = field(
        default_factory=lambda: ['ascending_platform', 'pullback_support']
    )  # 上升平台 / 回踩支撑 [②右侧交易]
    # P3: RSI 超买过滤（防止追高）—— 四项防追高条件精简后保留的两项之一
    layer3_rsi_period: int = 14                   # RSI 计算周期
    layer3_max_rsi: float = 75.0                  # RSI > 75 剔除 ⚠ 整数经验阈值，未经校准（2026-10-13 审查）

    # ================================================================
    # Layer 4: 动能与买入信号 [⑤价格行为/VWAP/一进二改良/布林反用]
    # ================================================================
    layer4_enabled: bool = True
    # K线形态识别 [⑤价格行为]
    layer4_enable_demand_absorption: bool = True   # 需求吸收K线
    layer4_enable_strong_relay: bool = True         # 强势接力（一进二改良）
    layer4_enable_pullback_bounce: bool = True      # 回踩反弹（EMA5附近阳线反弹）
    layer4_pullback_bounce_vol_ratio_min: float = 1.0   # 回踩反弹最低量比
    layer4_volume_ratio_min: float = 1.5            # 最小量比 [③八步法]
    layer4_volume_ratio_max: float = 3.0            # 最大量比
    # ⚠ 防追高条件精简（2026-10-13 审查）：
    #   L3 RSI>75 与 L4 近5日涨幅>15% 已覆盖"短期涨多追高"，
    #   以下两项与之高度重复（乖离率/EMA12距离本质都是"离均线多远"，
    #   与 RSI、近5日涨幅强共线），故停用；字段保留以便回滚。
    # layer4_max_bias_pct / layer4_max_ema12_distance_pct 已删除
    # （2026-10-13 停用、2026-12-25 审计确认死参数后移除，防误以为生效）
    layer4_vwap_tolerance: float = 0.01             # VWAP翘头容差 [⑤VWAP]
    layer4_require_no_upper_boll_blowout: bool = True  # 无天量上轨 [⑤布林反用]
    layer4_boll_blowout_vol_mult: float = 3.0       # 天量上轨量能倍数
    # P4: 短期涨幅限制（防止追高）—— 保留的两项防追高条件之一
    layer4_max_recent_gain_pct: float = 15.0        # 近5日涨幅 > 15% 剔除 ⚠ 绝对阈值，随 regime 漂移，待分位数化
    layer4_recent_gain_days: int = 5                # 近期涨幅计算天数
    # P5: 均线距离检测 ❌ 已停用（2026-10-13）——与乖离率(同为 EMA12 偏离)完全冗余

    # ================================================================
    # Layer 5: 人气精选 [③隔夜八步法/⑥人气榜]
    # ================================================================
    layer5_enabled: bool = True
    layer5_min_composite_score: int = 70            # 综合评分≥70 [③八步法]
    layer5_pct_range_low: float = 2.0               # 涨幅下限 [③八步法]
    layer5_pct_range_high: float = 6.0              # 涨幅上限 [③八步法]
    layer5_bonus_popularity_rank: float = 5.0       # 人气榜≤100加分 [⑥人气榜]
    layer5_popularity_rank_threshold: int = 100      # 人气榜排名阈值
    # P1: 估值天花板（价值投资约束）
    layer5_max_pe: float = 80.0                     # PE≤80（排除严重高估）
    layer5_max_pb: float = 8.0                      # PB≤8（排除市净率过高）
    layer5_require_valuation: bool = True           # PE/PB 缺失不放行（2026-12-25 审计修复，原缺失直接通过）

    # ================================================================
    # Layer 6: 刚性风控 [⑦海龟风控/ATR]
    # ================================================================
    layer6_enabled: bool = True
    layer6_entry_after_time: str = '14:30'          # 买入时段 [③八步法]
    layer6_enforce_time_window: bool = True         # 时段外拦截（2026-12-25 修复：原只记录不拦截；仅 trade_date=当日时拦截，历史重跑不拦）
    layer6_atr_period: int = 20                     # ATR计算周期 [⑦海龟]
    layer6_initial_stop_atr: float = 1.0            # 初始止损=入场价-1ATR [⑦海龟]
    layer6_structural_stop_enabled: bool = True      # 启用结构性止损（近5日低点）
    layer6_structural_stop_buffer_pct: float = 0.5   # 结构性止损缓冲（近低-0.5%）
    layer6_max_stop_loss_pct: float = 8.0            # 最大止损幅度%（超过则拒绝）
    layer6_trailing_ref: str = 'ema12'              # 移动止盈参考 (ema12/vwap) [②均线]
    layer6_min_profit_loss_ratio: float = 2.0       # 盈亏比≥2:1 [⑦海龟]
    layer6_target_atr_mult: float = 2.0             # 盈利目标=入场+2ATR

    # ================================================================
    # 核心纪律 [④严格执行纪律/复盘强化规则]
    # ================================================================
    # discipline_enable_review 已删除（2026-12-25 审计：死参数，无代码引用；
    # 复盘由 daily_review 独立入口执行，不受此开关控制）
    discipline_max_consecutive_fails: int = 3        # 连续止损失败暂停交易 [④纪律]
    discipline_review_check_all: bool = True         # 任一步不满足推倒重来 [④纪律]

    # ================================================================
    # Layer 5: LLM多源联动 [⑧LLM多源共识/概念共振]
    # ================================================================
    layer5_llm_bonus_enabled: bool = True            # 是否启用LLM联动加分
    layer5_llm_consensus_bonus: float = 8.0           # LLM共识评分≥60加分 [⑧LLM]
    layer5_llm_consensus_threshold: float = 60.0      # LLM共识评分门槛
    layer5_llm_finalscore_bonus: float = 10.0         # LLM最终评分≥30加分
    layer5_llm_finalscore_threshold: float = 30.0     # LLM最终评分门槛
    layer5_llm_mention_bonus: float = 3.0             # 多源提及(≥2次)加分
    layer5_llm_mention_threshold: int = 2             # 多源提及门槛
    layer5_llm_selected_bonus: float = 5.0            # LLM标记为selected加分
    layer5_llm_concept_bonus: float = 5.0             # 概念共振加分

    # ================================================================
    # 输出控制
    # ================================================================
    max_final_candidates: int = 5                    # 最终推荐最多5只
    output_dir: str = './results'                    # 输出目录
    verbose: bool = True                             # 详细日志

    @property
    def total_layers(self) -> int:
        return 7  # Layer 0-6

    @property
    def enabled_layers(self) -> List[str]:
        layers = []
        for i in range(7):
            if getattr(self, f'layer{i}_enabled', True):
                layers.append(str(i))
        return layers

    def validate(self) -> List[str]:
        errors = []
        if self.layer0_min_advancers < 0:
            errors.append("layer0_min_advancers 必须 >= 0")
        if self.layer1_min_current_ratio <= 0:
            errors.append("layer1_min_current_ratio 必须 > 0")
        if self.layer1_min_cashflow_ratio < 0:
            errors.append("layer1_min_cashflow_ratio 必须 >= 0")
        if self.layer1_max_goodwill_pct < 0:
            errors.append("layer1_max_goodwill_pct 必须 >= 0")
        if self.layer1_max_pledge_ratio < 0 or self.layer1_max_pledge_ratio > 100:
            errors.append("layer1_max_pledge_ratio 必须在 0~100")
        if self.layer2_min_avg_amount_20d <= 0:
            errors.append("layer2_min_avg_amount_20d 必须 > 0")
        if self.layer2_max_circulating_mcap <= self.layer2_min_circulating_mcap:
            errors.append("layer2_max_circulating_mcap 必须大于 layer2_min_circulating_mcap")
        if self.layer3_ema_fast >= self.layer3_ema_mid or self.layer3_ema_mid >= self.layer3_ema_slow:
            errors.append("EMA 参数必须满足: fast < mid < slow")
        if self.layer4_volume_ratio_min >= self.layer4_volume_ratio_max:
            errors.append("layer4_volume_ratio_min 必须 < layer4_volume_ratio_max")
        if self.layer5_max_pe <= 0:
            errors.append("layer5_max_pe 必须 > 0")
        if self.layer5_max_pb <= 0:
            errors.append("layer5_max_pb 必须 > 0")
        if self.layer6_atr_period < 5:
            errors.append("layer6_atr_period 必须 >= 5")
        if self.layer0_partial_cap < 0 or self.layer0_partial_cap > 1:
            errors.append("layer0_partial_cap 必须在 0~1")
        if self.layer1_exclude_new_ipo_days < 0:
            errors.append("layer1_exclude_new_ipo_days 必须 >= 0")
        if self.layer2_turn_rate_min >= self.layer2_turn_rate_max:
            errors.append("layer2_turn_rate_min 必须 < layer2_turn_rate_max")
        if self.layer5_pct_range_low >= self.layer5_pct_range_high:
            errors.append("layer5_pct_range_low 必须 < layer5_pct_range_high")
        if self.layer6_min_profit_loss_ratio < 1.0:
            errors.append("盈亏比 必须 >= 1.0")
        if self.layer6_structural_stop_buffer_pct < 0:
            errors.append("layer6_structural_stop_buffer_pct 必须 >= 0")
        if self.layer6_max_stop_loss_pct <= 0:
            errors.append("layer6_max_stop_loss_pct 必须 > 0")
        if self.layer4_pullback_bounce_vol_ratio_min < 0:
            errors.append("layer4_pullback_bounce_vol_ratio_min 必须 >= 0")
        return errors


DEFAULT_FUNNEL_CONFIG = FunnelConfig()
