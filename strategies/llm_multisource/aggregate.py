"""每日候选池生成 - 盘后运行（15:10+）为主，保留 morning 盘前回退分支

信号链路：
  Day T 收盘后(15:10): LLM策略运行 → 写入 daily_candidates (辅助数据)
  Day T+1 14:30: 八步法读取昨日LLM结果 → 生成买入信号
  Day T+2 09:30: 卖出系统读取昨日LLM结果 → 辅助卖出决策

运行模式（RUN_MODE，默认 afternoon）：
  - afternoon / intraday: 正常聚合当日信号（主链路，15:10 后运行），
    避免盘前数据不完整导致误判；
  - morning: 盘前参考。若当日聚合无合格候选、而昨日 afternoon 有选中候选，
    走"回退复制"分支（见 aggregate_today 内 morning 分支）：把昨日候选改
    snapshot_date 为今日写入。该分支写入行的 logic_tags 同时打 'morning_reuse'
    与 '盘前复用' 标记，strategies/funnel_strategy/forward_stats.py 读库时按
    标记剔除并披露 excluded_morning_reuse，否则"改日期复制"会虚增前向收益样本量 n。
    （本 docstring 原写"不再支持 morning 模式"，与代码不一致，2026-10-14 更正。）

失败策略：写库/聚合异常一律 raise（非零退出），不再仅打日志吞掉。
"""
import json
import os, sys, math
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from datetime import date, timedelta, datetime, timezone
import pandas as pd
from psycopg2.extras import RealDictCursor
from loguru import logger

from core.db.connection import get_db_fresh
from core.db.candidates import write_candidates
from core.utils.env import load_project_env
from core.utils.trading_calendar import is_trading_day as _calendar_is_trading_day
from strategies.shared.board_rules import limit_pct as _limit_pct

load_project_env()

RUN_MODE = os.getenv('RUN_MODE', 'afternoon')
# ⚠ 经验阈值，未经校准（2026-10-13 参数审查）：25 分为人工设定，
# 未做分位数化/前向收益校准，换市场 regime 后通过率会漂移。
MIN_SELECT_SCORE = int(os.getenv('MIN_SELECT_SCORE', '25'))
MAX_SELECTED = 5
MIN_LIQUIDITY = 1e8
SOURCE = 'llm_multisource'


def _at_limit_up(ts_code: str, pct_chg: float) -> bool:
    """真实涨停判定（2026-11-26 修复）。

    旧代码用 9.5%/19.5% 近似，且漏掉北交所 30cm；现在按板块真实涨跌幅限制，
    留 0.5 个点容差（盘中 9.9% 未封板仍可买，封板 10% 才跳过）。
    """
    if pct_chg is None or pd.isna(pct_chg):
        return False
    return float(pct_chg) >= _limit_pct(ts_code) * 100 - 0.5


# 用集合判断，兼容多种命名
AFTERHOURS_MODES = {'afterhours', 'afternoon', 'evening'}

BEIJING_TZ = timezone(timedelta(hours=8))


def get_beijing_date():
    return datetime.now(BEIJING_TZ).date()


def is_trading_day(d):
    """判断是否为交易日。委托给 core.utils.trading_calendar，含节假日识别。"""
    return _calendar_is_trading_day(d)


def calc_price_levels(close, ts_code):
    """根据板块计算入场/止损/目标价"""
    if not close:
        return None
    code = ts_code.split('.')[0]
    is_kc_cy = code.startswith(('688','689','300','301','302','303'))
    
    if is_kc_cy:
        return {
            'entry_low': round(close * 0.985, 2),
            'entry_high': round(close * 1.015, 2),
            'stop_loss': round(close * 0.95, 2),
            'target_1': round(close * 1.08, 2),
            'target_2': round(close * 1.15, 2),
        }
    else:
        return {
            'entry_low': round(close * 0.99, 2),
            'entry_high': round(close * 1.01, 2),
            'stop_loss': round(close * 0.97, 2),
            'target_1': round(close * 1.05, 2),
            'target_2': round(close * 1.10, 2),
        }


def aggregate_today():
    now_beijing = datetime.now(BEIJING_TZ)
    today = get_beijing_date()
    # GitHub 定时任务可能被延迟到次日凌晨；以 daily_quotes 最新交易日为目标，
    # 避免因为“今天还没收盘”整批跳过，也避免把旧候选冒充今日数据。
    env_date = (os.getenv('TRADE_DATE') or '').strip()
    if env_date:
        try:
            today = date.fromisoformat(env_date)
        except ValueError:
            logger.warning(f"TRADE_DATE={env_date} 非法，忽略")
    else:
        try:
            _conn = get_db_fresh()
            _cur = _conn.cursor()
            _cur.execute("SELECT MAX(trade_date) FROM daily_quotes;")
            _latest = _cur.fetchone()[0]
            _cur.close()
            _conn.close()
            if _latest:
                today = _latest
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"读取 daily_quotes 最新交易日失败，回退今天: {exc}")

    if today > now_beijing.date():
        logger.warning(f"{today} 晚于当前日期，跳过")
        return
    if not is_trading_day(today):
        logger.warning(f"{today} 非交易日，跳过候选生成")
        return
    hour_min = now_beijing.hour * 100 + now_beijing.minute
    if today == now_beijing.date() and hour_min < 1510:
        logger.warning(f"当前时间 {now_beijing.strftime('%H:%M')} 早于 15:10，且目标日就是今天；跳过")
        return

    cutoff = today - timedelta(days=2)
    logger.info(f"=== 开始聚合，target={today}, now={now_beijing:%Y-%m-%d %H:%M}, cutoff={cutoff}, RUN_MODE={RUN_MODE} ===")

    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor(cursor_factory=RealDictCursor)

        cur.execute("""
        DELETE FROM daily_candidates
        WHERE snapshot_date = %s AND run_mode = %s AND source = %s;
        """, (today, RUN_MODE, SOURCE))
        deleted = cur.rowcount
        if deleted > 0:
            logger.info(f"将清空 {deleted} 条今天的旧候选数据（提交时机：write_candidates 成功后）")

        # 盘前模式（morning）：如果 extracted_recommendations 中没有足够的新鲜数据，
        # 回退到使用昨天 afternoon 模式的结果作为今日盘前参考
        fallback_to_afternoon = False
        if RUN_MODE == 'morning':
            yesterday = today - timedelta(days=1)
            cur.execute("""
                SELECT COUNT(*) as cnt FROM daily_candidates
                WHERE snapshot_date = %s AND run_mode = 'afternoon' AND source = %s AND selected = TRUE;
            """, (yesterday, SOURCE))
            row = cur.fetchone()
            afternoon_count = row['cnt'] if row else 0
            if afternoon_count > 0:
                logger.info(f"盘前模式：发现昨天 afternoon 有 {afternoon_count} 条选中候选，将作为今日盘前参考")
                fallback_to_afternoon = True
            else:
                logger.info(f"盘前模式：昨天 afternoon 无选中候选，继续正常聚合流程")

        cur.execute("SELECT MAX(trade_date) as max_date FROM daily_quotes;")
        row = cur.fetchone()
        latest_trade_date = row['max_date'] if row else None
        if not latest_trade_date:
            logger.error("daily_quotes 表为空，无法获取行情数据")
            cur.close()
            return
        logger.info(f"数据库最新交易日: {latest_trade_date}，使用此日期加载行情")

        cur.execute("""
            SELECT ts_code, close, pct_chg, turnover_rate, amount,
                   amplitude, volume_ratio, commission_ratio, large_order_net, main_force_net
            FROM daily_quotes WHERE trade_date=%s;
        """, (latest_trade_date,))
        quote_cache = {}
        for q in cur.fetchall():
            quote_cache[q['ts_code']] = {
                'close': float(q['close']) if q['close'] else None,
                'pct_chg': float(q['pct_chg']) if q['pct_chg'] else 0,
                'turnover_rate': float(q['turnover_rate']) if q['turnover_rate'] else 0,
                'amount': float(q['amount']) if q['amount'] else 0,
                'amplitude': float(q['amplitude']) if q['amplitude'] else 0,
                'volume_ratio': float(q['volume_ratio']) if q['volume_ratio'] else 0,
                'commission_ratio': float(q['commission_ratio']) if q['commission_ratio'] else 0,
                'large_order_net': float(q['large_order_net']) if q['large_order_net'] else 0,
                'main_force_net': float(q['main_force_net']) if q['main_force_net'] else 0,
            }
        logger.info(f"加载 {len(quote_cache)} 条行情到缓存 (trade_date={latest_trade_date})")
    
        # 加载股票名称缓存
        cur.execute("SELECT ts_code, stock_name FROM stock_basic_info;")
        name_cache = {r['ts_code']: r['stock_name'] for r in cur.fetchall()}
        logger.info(f"加载 {len(name_cache)} 条股票名称到缓存")

        # 加载强势股排名数据
        cur.execute("""
            SELECT ts_code, rank_type, rank_position, consecutive_days,
                   stage_chg_pct, cumulative_turnover, industry
            FROM strong_stock_rank WHERE trade_date=%s;
        """, (latest_trade_date,))
        strong_rank_cache = {}
        for r in cur.fetchall():
            ts = r['ts_code']
            if ts not in strong_rank_cache:
                strong_rank_cache[ts] = []
            strong_rank_cache[ts].append({
                'rank_type': r['rank_type'],
                'rank_position': r['rank_position'],
                'consecutive_days': r['consecutive_days'],
                'stage_chg_pct': r['stage_chg_pct'],
                'cumulative_turnover': r['cumulative_turnover'],
                'industry': r['industry'],
            })
        logger.info(f"加载 {len(strong_rank_cache)} 条强势股排名数据")

        # 加载机构预期数据
        cur.execute("""
            SELECT ts_code, forecast_year, institution_count, eps_mean,
                   eps_min, eps_max, industry_avg
            FROM earnings_forecast WHERE forecast_year = EXTRACT(YEAR FROM CURRENT_DATE);
        """)
        earnings_cache = {}
        for r in cur.fetchall():
            earnings_cache[r['ts_code']] = {
                'forecast_year': r['forecast_year'],
                'institution_count': r['institution_count'],
                'eps_mean': float(r['eps_mean']) if r['eps_mean'] else None,
                'eps_min': float(r['eps_min']) if r['eps_min'] else None,
                'eps_max': float(r['eps_max']) if r['eps_max'] else None,
                'industry_avg': float(r['industry_avg']) if r['industry_avg'] else None,
            }
        logger.info(f"加载 {len(earnings_cache)} 条机构预期数据")

        # 加载概念板块数据
        cur.execute("""
            SELECT concept_code, concept_name, pct_chg, turnover_rate,
                   lead_stock_code, lead_stock_name, stock_count
            FROM concept_board_quotes WHERE trade_date=%s;
        """, (latest_trade_date,))
        concept_cache = {}
        for r in cur.fetchall():
            concept_cache[r['concept_code']] = {
                'concept_name': r['concept_name'],
                'pct_chg': r['pct_chg'],
                'turnover_rate': r['turnover_rate'],
                'lead_stock_code': r['lead_stock_code'],
                'lead_stock_name': r['lead_stock_name'],
                'stock_count': r['stock_count'],
            }
        logger.info(f"加载 {len(concept_cache)} 条概念板块数据")

        # 加载概念成分股映射（反向查找股票所属概念）
        cur.execute("""
            SELECT ts_code, concept_code, concept_name
            FROM concept_membership;
        """)
        stock_concept_map = {}
        for r in cur.fetchall():
            ts = r['ts_code']
            if ts not in stock_concept_map:
                stock_concept_map[ts] = []
            stock_concept_map[ts].append({
                'concept_code': r['concept_code'],
                'concept_name': r['concept_name'],
            })
        logger.info(f"加载 {len(stock_concept_map)} 条概念成分股映射")

        # 加载PE/PB估值数据（从daily_quotes）
        cur.execute("""
            SELECT ts_code, pe_ratio, pb_ratio
            FROM daily_quotes WHERE trade_date=%s
              AND pe_ratio IS NOT NULL;
        """, (latest_trade_date,))
        valuation_cache = {}
        for r in cur.fetchall():
            valuation_cache[r['ts_code']] = {
                'pe_ratio': float(r['pe_ratio']) if r['pe_ratio'] else None,
                'pb_ratio': float(r['pb_ratio']) if r['pb_ratio'] else None,
            }
        logger.info(f"加载 {len(valuation_cache)} 条PE/PB估值数据")

        # 财务质量数据（评估日前已"法定披露"的最新报告期）
        # 2026-10-14 审查：原 SQL 只取 report_date DESC 最新一期，没有 as-of 过滤，
        # 会把评估日尚未披露的未来报告期喂给评分（前视偏差）。
        # 法定披露截止日近似：Q1(3-31)/年报(12-31)→次年4-30，半年(6-30)→8-31，Q3(9-30)→10-31
        cur.execute("""
            SELECT DISTINCT ON (ts_code)
                   ts_code, net_margin, gross_margin, debt_ratio,
                   revenue, net_profit, operating_cashflow, report_date
            FROM stock_fundamentals
            WHERE report_date <= %s
              AND CASE EXTRACT(MONTH FROM report_date)::int
                    WHEN 3  THEN make_date(EXTRACT(YEAR FROM report_date)::int, 4, 30)
                    WHEN 6  THEN make_date(EXTRACT(YEAR FROM report_date)::int, 8, 31)
                    WHEN 9  THEN make_date(EXTRACT(YEAR FROM report_date)::int, 10, 31)
                    WHEN 12 THEN make_date(EXTRACT(YEAR FROM report_date)::int + 1, 4, 30)
                    ELSE make_date(EXTRACT(YEAR FROM report_date)::int, 4, 30)
                  END <= %s
            ORDER BY ts_code, report_date DESC;
        """, (today, today))
        fundamentals_cache = {}
        for r in cur.fetchall():
            fundamentals_cache[r['ts_code']] = {
                'net_margin': float(r['net_margin']) if r['net_margin'] else None,
                'gross_margin': float(r['gross_margin']) if r['gross_margin'] else None,
                'debt_ratio': float(r['debt_ratio']) if r['debt_ratio'] else None,
                'revenue': float(r['revenue']) if r['revenue'] else None,
                'net_profit': float(r['net_profit']) if r['net_profit'] else None,
                'operating_cashflow': float(r['operating_cashflow']) if r['operating_cashflow'] else None,
                'report_date': str(r['report_date']) if r.get('report_date') else None,
            }
        logger.info(f"加载 {len(fundamentals_cache)} 条财务质量数据"
                    f"（as-of {today}，按法定披露截止日过滤）")

        # 加载上市时间（用于次新股过滤）
        cur.execute("""
            SELECT ts_code, list_date
            FROM stock_basic_info
            WHERE list_date IS NOT NULL;
        """)
        list_date_cache = {}
        for r in cur.fetchall():
            list_date_cache[r['ts_code']] = r['list_date']
        logger.info(f"加载 {len(list_date_cache)} 条上市时间数据")

        cur.execute("""
            SELECT
              e.ts_code, MAX(e.stock_name) AS stock_name,
              COUNT(*) AS mention_count,
              COUNT(DISTINCT
                CASE
                    WHEN e.source_name IN ('AKShare-龙虎榜', 'AKShare-涨停板') THEN 'capital'
                    WHEN e.source_name IN ('AKShare-个股研报', 'AKShare-机构调研',
                                            '东财-盈利预测', 'THS-盈利预测') THEN 'research'
                    WHEN e.source_name IN ('AKShare-财经新闻', 'AKShare-热点概念',
                                            '财联社-电报') THEN 'news'
                    WHEN e.source_name IN ('THS-强势股', 'THS-概念标签',
                                            'MootDX-实时行情', 'Tencent-行情补充') THEN 'market'
                    WHEN e.source_name IN ('巨潮-公告', 'MootDX-公告') THEN 'announcement'
                    ELSE 'other'
                END
              ) AS source_diversity,
              COUNT(DISTINCT e.source_name) AS source_count_raw,
              AVG(e.strength * COALESCE(e.confidence,0.5)) AS llm_score,
              ARRAY_AGG(DISTINCT e.logic_category) AS logic_tags,
              JSON_AGG(JSON_BUILD_OBJECT(
                'source', e.source_name, 'tier', COALESCE(fs.tier, 2), 'strength', e.strength,
                'logic', e.logic_summary, 'pub_time', e.pub_time
              )) AS sources
            FROM extracted_recommendations e
            LEFT JOIN feed_sources fs ON fs.name = e.source_name
            WHERE e.pub_time >= %s
              AND e.recommendation_type IN ('buy','strong_buy','watch')
              AND e.strength >= 2
              AND (
                -- 涨停板信号只看 24 小时内（昨日涨停今天不该当推荐依据）
                (e.source_name = 'AKShare-涨停板' AND e.pub_time >= NOW() - INTERVAL '20 hours')
                OR e.source_name != 'AKShare-涨停板'
              )
            GROUP BY e.ts_code
            HAVING COUNT(*) >= 1;
        """, (cutoff,))
        rows = cur.fetchall()
        logger.info(f"从 extracted_recommendations 查询到 {len(rows)} 条记录 (cutoff={cutoff})")

        candidates = []

        if rows:
            logger.info(f"从 LLM 提取到 {len(rows)} 只推荐")
            rows = [r for r in rows if r['ts_code'].endswith(('.SH', '.SZ'))]
            rows = [r for r in rows if not (r['stock_name'] and 'ST' in r['stock_name'].upper())]

            for r in rows:
                ts = r['ts_code']
            
                # 次新股过滤：上市<60天直接跳过（波动不可控）
                if ts in list_date_cache:
                    list_date = list_date_cache[ts]
                    if list_date and (today - list_date).days < 60:
                        logger.debug(f"{ts} 上市不足60天（次新股），跳过")
                        continue
            
                q = quote_cache.get(r['ts_code'])

                if not q or q.get('close') is None:
                    logger.debug(f"{r['ts_code']} 无行情，跳过")
                    continue

                close_price = float(q['close'])
                amount = float(q.get('amount') or 0)
                pct_chg = q.get('pct_chg') or 0
                turnover = q.get('turnover_rate') or 0
                amplitude = q.get('amplitude') or 0
                volume_ratio = q.get('volume_ratio') or 0
                commission_ratio = q.get('commission_ratio') or 0

                if pd.isna(close_price) or close_price <= 0:
                    continue
                large_order_net = q.get('large_order_net') or 0
                main_force_net = q.get('main_force_net') or 0

                if RUN_MODE in AFTERHOURS_MODES and _at_limit_up(ts, pct_chg):
                    logger.info(f"{ts} 今日已涨停 {pct_chg:.1f}%，盘后模式跳过（次日陷阱风险）")
                    continue

                # 根据信号源类型给不同流动性门槛
                sources_in_signal = [s.get('source', '') for s in (r['sources'] or [])]
                has_research = any('研报' in s for s in sources_in_signal)
                has_zt = any('涨停' in s for s in sources_in_signal)
            
                # 涨停板的票要求流动性高（盘中博弈），研报票可以降低门槛（中长线持有）
                if has_zt and not has_research:
                    min_liq = 1e8
                elif has_research:
                    min_liq = 5e7  # 研报票门槛降到 5000 万
                else:
                    min_liq = 1e8
            
                if amount < min_liq:
                    logger.debug(f"{r['ts_code']} 流动性不足 {amount/1e8:.2f}亿 (要求 {min_liq/1e8:.1f}亿)")
                    continue

                # 连续量化评分
                quant_score = 0
            
                # 涨幅：-3%到7%是连续函数，涨幅2%时加分最高
                if -3 < pct_chg < 7:
                    quant_score += 30 * (1 - abs(pct_chg - 2) / 5)
                elif 7 <= pct_chg < _limit_pct(ts) * 100 - 0.5:
                    quant_score += 10
            
                # 换手率：超过3%加分，连续函数，15%换手到顶
                if turnover > 0:
                    quant_score += min(30, turnover * 2)
            
                # 成交额：log函数，10亿对应40分
                if amount > 0:
                    quant_score += min(40, 10 * math.log10(amount / 1e8 + 1))

                # 涨停惩罚
                if pct_chg > _limit_pct(ts) * 100 - 0.5:
                    quant_score = max(0, quant_score - 30)

                # 振幅评分：3%-8%为活跃区间，加分
                if 3 <= amplitude <= 8:
                    quant_score += 10 * (1 - abs(amplitude - 5.5) / 2.5)
                elif amplitude > 8:
                    quant_score += 5  # 振幅过大，适度加分但低于最佳区间

                # 量比评分：量比>1.5表示放量，加分
                if volume_ratio > 1.5:
                    quant_score += min(15, (volume_ratio - 1.5) * 10)
                elif volume_ratio < 0.8:
                    quant_score -= 5  # 缩量，减分

                # 委比评分：委比>0表示买盘强，加分
                if commission_ratio > 0:
                    quant_score += min(10, commission_ratio / 10)
                elif commission_ratio < -20:
                    quant_score -= 5  # 卖盘压力大

                # 大单净量评分：大单净量>0表示主力买入
                # ⚠ 2026-10-13 审查：shared.quant_scorer 已对大单降权 50%
                #   （订单分类不可靠）；本内联副本按本次审查指令保持原权重，
                #   待分位数/前向收益校准后与 quant_scorer 同步口径。
                if large_order_net > 0:
                    quant_score += min(15, large_order_net * 5)
                elif large_order_net < -5:
                    quant_score -= 10  # 大单卖出，减分

                # 主力资金净流入评分 —— 已剔除（2026-10-13 审查）：
                # 控制当日涨跌幅后主力净流入无独立预测力（138万样本证伪），
                # 故不再给分，恒为 0。
                _ = main_force_net  # 不参与打分

                # 强势股加分
                if ts in strong_rank_cache:
                    strong_ranks = strong_rank_cache[ts]
                    # 取最高排名加分
                    best_rank_bonus = 0
                    for sr in strong_ranks:
                        pos = sr['rank_position'] or 999
                        if pos <= 10:
                            bonus = 20
                        elif pos <= 30:
                            bonus = 10
                        elif pos <= 50:
                            bonus = 5
                        else:
                            bonus = 0
                        best_rank_bonus = max(best_rank_bonus, bonus)
                
                    # 连续上涨天数加分
                    consecutive_days = max((sr['consecutive_days'] or 0) for sr in strong_ranks)
                    if consecutive_days >= 5:
                        best_rank_bonus += 10
                    elif consecutive_days >= 3:
                        best_rank_bonus += 5
                
                    quant_score += best_rank_bonus

                # 机构预期加分
                if ts in earnings_cache:
                    fc = earnings_cache[ts]
                    inst_count = fc['institution_count'] or 0
                    if inst_count >= 10:
                        quant_score += 15  # 多家机构覆盖
                    elif inst_count >= 5:
                        quant_score += 8
                
                    # EPS高于行业平均加分
                    if fc['eps_mean'] and fc['industry_avg'] and fc['industry_avg'] > 0:
                        eps_premium = (fc['eps_mean'] - fc['industry_avg']) / fc['industry_avg']
                        if eps_premium > 0.1:  # 高于行业10%
                            quant_score += 10
                        elif eps_premium > 0.05:
                            quant_score += 5

                # 概念板块加分
                if ts in stock_concept_map:
                    concepts = stock_concept_map[ts]
                    best_concept_bonus = 0
                    for c in concepts:
                        concept_data = concept_cache.get(c['concept_code'])
                        if concept_data:
                            concept_pct = concept_data['pct_chg'] or 0
                            if concept_pct > 3:
                                bonus = 10  # 热门概念
                            elif concept_pct > 1:
                                bonus = 5
                            else:
                                bonus = 0
                            best_concept_bonus = max(best_concept_bonus, bonus)
                    quant_score += best_concept_bonus

                # PE/PB估值评分：低估值加分，高估值扣分
                if ts in valuation_cache:
                    val = valuation_cache[ts]
                    pe = val['pe_ratio']
                    pb = val['pb_ratio']
                
                    # PE估值评分
                    if pe is not None:
                        if pe <= 0:
                            quant_score -= 20  # 亏损公司，大幅扣分
                        elif pe < 15:
                            quant_score += 15  # 低估值，加分
                        elif pe < 30:
                            quant_score += 5   # 合理估值，小幅加分
                        elif pe < 60:
                            pass               # 中等估值，不加分不减分
                        elif pe < 100:
                            quant_score -= 10  # 高估值，扣分
                        else:
                            quant_score -= 20  # 极高估值，大幅扣分

                    # PB估值评分
                    if pb is not None:
                        if pb <= 0:
                            quant_score -= 10  # 负PB（资不抵债），扣分
                        elif pb < 2:
                            quant_score += 10  # 低PB，加分
                        elif pb < 5:
                            quant_score += 3   # 合理PB，小幅加分
                        elif pb < 10:
                            pass               # 中等PB
                        else:
                            quant_score -= 10  # 高PB，扣分

                # 财务质量评分
                if ts in fundamentals_cache:
                    fin = fundamentals_cache[ts]
                
                    # 净利润率评分
                    net_margin = fin['net_margin']
                    if net_margin is not None:
                        if net_margin > 20:
                            quant_score += 10  # 高利润率，加分
                        elif net_margin > 10:
                            quant_score += 5
                        elif net_margin < 0:
                            quant_score -= 10  # 亏损，扣分
                
                    # 毛利率评分
                    gross_margin = fin['gross_margin']
                    if gross_margin is not None:
                        if gross_margin > 40:
                            quant_score += 8   # 高毛利率，加分
                        elif gross_margin > 20:
                            quant_score += 3
                        elif gross_margin < 10:
                            quant_score -= 5   # 低毛利率，扣分
                
                    # 资产负债率评分
                    debt_ratio = fin['debt_ratio']
                    if debt_ratio is not None:
                        if debt_ratio < 40:
                            quant_score += 5   # 低负债，加分
                        elif debt_ratio > 70:
                            quant_score -= 10  # 高负债，扣分
                
                    # 经营现金流评分
                    op_cashflow = fin['operating_cashflow']
                    net_profit = fin['net_profit']
                    if op_cashflow is not None and net_profit is not None and net_profit > 0:
                        # 经营现金流/净利润 > 1 表示盈利质量高
                        cashflow_ratio = op_cashflow / net_profit
                        if cashflow_ratio > 1.2:
                            quant_score += 8   # 盈利质量高，加分
                        elif cashflow_ratio < 0.5:
                            quant_score -= 5   # 盈利质量低，扣分

                consensus = min(r['source_diversity'] / 2.0, 1.0)
                llm_n = min(r['llm_score'] / 5.0, 1.0)
                # 提及次数加成
                mention_bonus = min(0.2, r['mention_count'] * 0.03)
                llm_n = min(1.0, llm_n + mention_bonus)
                quant_score = max(0, quant_score)  # 防止负分
                # 量化评分上限100，防止评分膨胀
                quant_n = min(quant_score / 100.0, 1.0)  # 上限1.0

                # 最终评分公式：引入温度系数防止满分扎堆
                # 当llm_n和quant_n都接近1时，final趋近但不到100
                if llm_n > 0 and quant_n > 0:
                    # 几何加权 * 共识因子 * 温度衰减
                    base = (llm_n ** 0.4) * (quant_n ** 0.6) * (0.5 + 0.5 * consensus)
                    # 温度衰减：高分段压缩，防止扎堆100
                    final = base * 100 * (1 - 0.15 * base * base)
                else:
                    final = 0

                has_lhb = any('龙虎榜' in (s.get('source') or '') for s in (r['sources'] or []))
                has_zt = any('涨停' in (s.get('source') or '') for s in (r['sources'] or []))
                if has_lhb and has_zt:
                    if RUN_MODE == 'morning':
                        logger.info(f"{r['ts_code']} 龙虎榜+涨停板共振，盘前模式直接过滤")
                        continue
                    elif RUN_MODE in AFTERHOURS_MODES:
                        final = final * 0.6
                        logger.debug(f"{r['ts_code']} 龙虎榜+涨停板共振，盘后降权 40%")

                candidates.append({
                    'ts_code': r['ts_code'], 'stock_name': name_cache.get(r['ts_code']) or r['stock_name'],
                    'mention_count': r['mention_count'], 'source_diversity': r['source_diversity'],
                    'consensus_score': consensus * 100, 'llm_score': llm_n * 100,
                    'quant_score': quant_score, 'final_score': final,
                    'logic_tags': r['logic_tags'], 'sources': r['sources'],
                    'close': close_price,
                    'pct_chg': pct_chg,
                    'turnover_rate': turnover,
                })
        else:
            logger.info("无 LLM 推荐数据，使用纯量化选股")
            cur.execute("""
                SELECT ts_code, close, pct_chg, turnover_rate, amount, volume,
                       amplitude, volume_ratio, commission_ratio, large_order_net, main_force_net
                FROM daily_quotes
                WHERE trade_date = %s
                  AND amount > 1e8
                  AND pct_chg BETWEEN -3 AND 7
                  AND turnover_rate > 3
                ORDER BY amount DESC
                LIMIT 50;
            """, (latest_trade_date,))
            quotes = cur.fetchall()

            for q in quotes:
                ts_code = q['ts_code']
                if not (ts_code.endswith('.SH') or ts_code.endswith('.SZ')):
                    continue

                # 次新股过滤：上市<60天直接跳过（波动不可控）
                if ts_code in list_date_cache:
                    list_date = list_date_cache[ts_code]
                    if list_date and (today - list_date).days < 60:
                        continue

                close_price = float(q['close']) if q['close'] is not None else None
                if close_price is None or close_price <= 0:
                    continue
                pct_chg = q['pct_chg'] or 0
                turnover = q['turnover_rate'] or 0
                amount = q['amount'] or 0
                amplitude = q['amplitude'] or 0
                volume_ratio = q['volume_ratio'] or 0
                commission_ratio = q['commission_ratio'] or 0
                large_order_net = q['large_order_net'] or 0
                main_force_net = q['main_force_net'] or 0

                # 盘后模式跳过涨停股（和LLM分支保持一致）
                if RUN_MODE in AFTERHOURS_MODES and _at_limit_up(ts_code, pct_chg):
                    continue

                # 连续量化评分（和LLM分支保持一致）
                quant_score = 0
            
                # 涨幅：-3%到7%是连续函数，涨幅2%时加分最高
                if -3 < pct_chg < 7:
                    quant_score += 30 * (1 - abs(pct_chg - 2) / 5)
                elif 7 <= pct_chg < _limit_pct(ts_code) * 100 - 0.5:
                    quant_score += 10
            
                # 换手率：超过3%加分，连续函数，15%换手到顶
                if turnover > 0:
                    quant_score += min(30, turnover * 2)
            
                # 成交额：log函数，10亿对应40分
                if amount > 0:
                    quant_score += min(40, 10 * math.log10(amount / 1e8 + 1))

                # 涨停惩罚
                if pct_chg > _limit_pct(ts_code) * 100 - 0.5:
                    quant_score = max(0, quant_score - 30)

                # 振幅评分：3%-8%为活跃区间，加分
                if 3 <= amplitude <= 8:
                    quant_score += 10 * (1 - abs(amplitude - 5.5) / 2.5)
                elif amplitude > 8:
                    quant_score += 5

                # 量比评分：量比>1.5表示放量，加分
                if volume_ratio > 1.5:
                    quant_score += min(15, (volume_ratio - 1.5) * 10)
                elif volume_ratio < 0.8:
                    quant_score -= 5

                # 委比评分：委比>0表示买盘强，加分
                if commission_ratio > 0:
                    quant_score += min(10, commission_ratio / 10)
                elif commission_ratio < -20:
                    quant_score -= 5

                # 大单净量评分：大单净量>0表示主力买入
                # ⚠ 2026-10-13 审查：同上，本内联副本保持原权重，待校准后同步。
                if large_order_net > 0:
                    quant_score += min(15, large_order_net * 5)
                elif large_order_net < -5:
                    quant_score -= 10

                # 主力资金净流入评分 —— 已剔除（2026-10-13 审查）：
                # 控制当日涨跌幅后主力净流入无独立预测力，恒为 0 分。
                _ = main_force_net  # 不参与打分

                # 强势股加分
                if ts_code in strong_rank_cache:
                    strong_ranks = strong_rank_cache[ts_code]
                    best_rank_bonus = 0
                    for sr in strong_ranks:
                        pos = sr['rank_position'] or 999
                        if pos <= 10:
                            bonus = 20
                        elif pos <= 30:
                            bonus = 10
                        elif pos <= 50:
                            bonus = 5
                        else:
                            bonus = 0
                        best_rank_bonus = max(best_rank_bonus, bonus)
                
                    consecutive_days = max((sr['consecutive_days'] or 0) for sr in strong_ranks)
                    if consecutive_days >= 5:
                        best_rank_bonus += 10
                    elif consecutive_days >= 3:
                        best_rank_bonus += 5
                
                    quant_score += best_rank_bonus

                # 机构预期加分
                if ts_code in earnings_cache:
                    fc = earnings_cache[ts_code]
                    inst_count = fc['institution_count'] or 0
                    if inst_count >= 10:
                        quant_score += 15
                    elif inst_count >= 5:
                        quant_score += 8
                
                    if fc['eps_mean'] and fc['industry_avg'] and fc['industry_avg'] > 0:
                        eps_premium = (fc['eps_mean'] - fc['industry_avg']) / fc['industry_avg']
                        if eps_premium > 0.1:
                            quant_score += 10
                        elif eps_premium > 0.05:
                            quant_score += 5

                # 概念板块加分
                if ts_code in stock_concept_map:
                    concepts = stock_concept_map[ts_code]
                    best_concept_bonus = 0
                    for c in concepts:
                        concept_data = concept_cache.get(c['concept_code'])
                        if concept_data:
                            concept_pct = concept_data['pct_chg'] or 0
                            if concept_pct > 3:
                                bonus = 10
                            elif concept_pct > 1:
                                bonus = 5
                            else:
                                bonus = 0
                            best_concept_bonus = max(best_concept_bonus, bonus)
                    quant_score += best_concept_bonus

                # PE/PB估值评分：低估值加分，高估值扣分
                if ts_code in valuation_cache:
                    val = valuation_cache[ts_code]
                    pe = val['pe_ratio']
                    pb = val['pb_ratio']
                
                    if pe is not None:
                        if pe <= 0:
                            quant_score -= 20
                        elif pe < 15:
                            quant_score += 15
                        elif pe < 30:
                            quant_score += 5
                        elif pe < 60:
                            pass
                        elif pe < 100:
                            quant_score -= 10
                        else:
                            quant_score -= 20

                    if pb is not None:
                        if pb <= 0:
                            quant_score -= 10
                        elif pb < 2:
                            quant_score += 10
                        elif pb < 5:
                            quant_score += 3
                        elif pb < 10:
                            pass
                        else:
                            quant_score -= 10

                # 财务质量评分
                if ts_code in fundamentals_cache:
                    fin = fundamentals_cache[ts_code]
                
                    net_margin = fin['net_margin']
                    if net_margin is not None:
                        if net_margin > 20:
                            quant_score += 10
                        elif net_margin > 10:
                            quant_score += 5
                        elif net_margin < 0:
                            quant_score -= 10
                
                    gross_margin = fin['gross_margin']
                    if gross_margin is not None:
                        if gross_margin > 40:
                            quant_score += 8
                        elif gross_margin > 20:
                            quant_score += 3
                        elif gross_margin < 10:
                            quant_score -= 5
                
                    debt_ratio = fin['debt_ratio']
                    if debt_ratio is not None:
                        if debt_ratio < 40:
                            quant_score += 5
                        elif debt_ratio > 70:
                            quant_score -= 10
                
                    op_cashflow = fin['operating_cashflow']
                    net_profit = fin['net_profit']
                    if op_cashflow is not None and net_profit is not None and net_profit > 0:
                        cashflow_ratio = op_cashflow / net_profit
                        if cashflow_ratio > 1.2:
                            quant_score += 8
                        elif cashflow_ratio < 0.5:
                            quant_score -= 5

                quant_score = max(0, quant_score)
                quant_n = min(quant_score / 100.0, 1.0)
                # 纯量化分支也使用温度衰减公式，与LLM分支一致
                base = quant_n * 0.9  # 无LLM信号，基础分打9折
                final = base * 100 * (1 - 0.15 * base * base)

                candidates.append({
                    'ts_code': ts_code, 'stock_name': name_cache.get(ts_code, ''),
                    'mention_count': 1, 'source_diversity': 1,
                    'consensus_score': 30.0, 'llm_score': 0,
                    'quant_score': quant_score, 'final_score': final,
                    'logic_tags': ['量化选股'], 'sources': [{'source': 'quant', 'tier': 2}],
                    'close': close_price,
                    'pct_chg': pct_chg,
                    'turnover_rate': turnover,
                })

        # 按 ts_code 去重，保留分数最高的版本
        seen = {}
        unique_candidates = []
        for c in candidates:
            ts = c['ts_code']
            if ts not in seen or c['final_score'] > seen[ts]['final_score']:
                seen[ts] = c
        unique_candidates = list(seen.values())
    
        unique_candidates.sort(key=lambda x: x['final_score'], reverse=True)
        candidates = unique_candidates
        logger.info(f"去重排序后候选池: {len(candidates)} 只")
        for c in candidates[:10]:
            logger.info(f"  {c['ts_code']} {c['stock_name'] or '?'} final={c['final_score']:.1f} llm={c['llm_score']:.0f} quant={c['quant_score']:.0f} consensus={c['consensus_score']:.2f}")

        if RUN_MODE == 'intraday':
            filtered = []
            for c in candidates:
                ts = c['ts_code']
                pct = c.get('pct_chg', 0)
                limit_pct = _limit_pct(ts) * 100

                if _at_limit_up(ts, pct):
                    logger.debug(f"{ts} 已涨停 {pct}%，盘中跳过")
                    continue

                if 4 < pct < limit_pct - 0.5 and c.get('turnover_rate', 0) > 5:
                    # 2026-11-26 修复：原先 final_score *= 1.2 会把已归一化的
                    # 综合分推过 100 上限，与 MIN_SELECT_SCORE 阈值口径不一致。
                    # 改为同量纲加分（+5 分，封顶 100），并同步 quant_score。
                    c['final_score'] = min(100.0, float(c.get('final_score') or 0) + 5.0)
                    c['quant_score'] = c['final_score']
                    if 'logic_tags' not in c:
                        c['logic_tags'] = []
                    c['logic_tags'].append('准涨停')

                filtered.append(c)
            candidates = filtered
            logger.info(f"盘中模式过滤后剩余 {len(candidates)} 只候选")

        qualified = [c for c in candidates if c['final_score'] >= MIN_SELECT_SCORE]

        # 盘前模式回退：如果正常聚合无合格候选，但昨天 afternoon 有选中候选，
        # 则将昨天的选中候选复制为今天的盘前参考
        if RUN_MODE == 'morning' and fallback_to_afternoon and not qualified:
            yesterday = today - timedelta(days=1)
            cur.execute("""
                SELECT * FROM daily_candidates
                WHERE snapshot_date = %s AND run_mode = 'afternoon' AND source = %s AND selected = TRUE
                ORDER BY final_score DESC;
            """, (yesterday, SOURCE))
            afternoon_selected = cur.fetchall()
            if afternoon_selected:
                logger.info(f"盘前回退：将昨天 afternoon 的 {len(afternoon_selected)} 条选中候选复制为今日 morning 参考")
                items = []
                for c in afternoon_selected:
                    item = dict(c)
                    item['snapshot_date'] = today
                    item['run_mode'] = 'morning'
                    # 添加回退标记（2026-10-14：'morning_reuse' 供 forward_stats
                    # 在读库侧识别并剔除，避免"改日期复制"虚增前向收益样本量）
                    if 'logic_tags' not in item or not item['logic_tags']:
                        item['logic_tags'] = []
                    tags = item['logic_tags']
                    if isinstance(tags, str):
                        try:
                            tags = json.loads(tags)
                        except Exception:
                            tags = []
                    if 'morning_reuse' not in tags:
                        tags.append('morning_reuse')
                    if '盘前复用' not in tags:
                        tags.append('盘前复用')
                    item['logic_tags'] = tags
                    item['entry_note'] = 'morning_reuse'
                    items.append(item)
                n = write_candidates(items, today, source=SOURCE, run_mode=RUN_MODE, conn=conn)
                _persist_llm_scan_stats(today, len(afternoon_selected), len(afternoon_selected), len(afternoon_selected), conn)
                cur.close()
                logger.info(f"盘前回退完成，写入 {n} 条记录 (snapshot_date={today})")
                return

        if not qualified:
            logger.warning(f"无候选股达到阈值 {MIN_SELECT_SCORE}")
            observation = candidates[:10]
            for c in observation:
                c['selected'] = False
                c['position_pct'] = 0
                levels = calc_price_levels(c.get('close'), c['ts_code'])
                if levels:
                    c.update(levels)
            n = write_candidates(observation, today, source=SOURCE, run_mode=RUN_MODE, conn=conn)
            cur.close()
            logger.info(f"写入 {n} 条观察记录到 daily_candidates (snapshot_date={today})")
            return

        selected_list = qualified[:MAX_SELECTED]
        logger.info(f"合格 {len(qualified)} 只，选中 {len(selected_list)} 只")
        for c in selected_list:
            logger.info(f"  选中: {c['ts_code']} {c['stock_name']} final={c['final_score']:.1f}")

        items = []
        for c in qualified[:15]:
            is_selected = c in selected_list
            levels = calc_price_levels(c['close'], c['ts_code'])
            c['selected'] = is_selected
            # 仓位随共识度缩放：共识100→8%，共识50→4%
            c['position_pct'] = round(0.08 * c.get('consensus_score', 50) / 100, 4) if is_selected else 0
            if levels:
                c.update(levels)
            items.append(c)

        n = write_candidates(items, today, source=SOURCE, run_mode=RUN_MODE, conn=conn)
        _persist_llm_scan_stats(today, len(candidates), len(qualified), len(selected_list), conn)
        cur.close()
        logger.info(f"候选池生成完毕，snapshot_date={today}，共写入 {n} 条记录")
    except Exception as e:
        # 2026-10-14 审查：写库/聚合失败此前只打日志（吞掉异常），CI 会 0 退出
        # 并让页面以为"今日无候选"。现在记录后重新抛出，保证非零退出。
        logger.error(f"aggregate_today 失败: {e}")
        raise
    finally:
        if conn and not conn.closed:
            conn.close()


def _persist_llm_scan_stats(snapshot_date, total_candidates, total_qualified, total_selected, conn):
    """将 LLM 多源聚合统计写入 strategy_scans，供 HTML 报告渲染"""
    try:
        cur = conn.cursor()
        filter_stats = {
            "多源聚合后": total_candidates,
            "综合评分≥阈值": total_qualified,
            "精选标记": total_selected,
        }
        cur.execute("""
            INSERT INTO strategy_scans
                (snapshot_date, strategy, total_scanned, total_passed, filter_stats)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (snapshot_date, strategy) DO UPDATE SET
                total_scanned = EXCLUDED.total_scanned,
                total_passed  = EXCLUDED.total_passed,
                filter_stats  = EXCLUDED.filter_stats;
        """, (
            snapshot_date, SOURCE, total_candidates, total_selected,
            json.dumps(filter_stats, ensure_ascii=False),
        ))
        conn.commit()
        cur.close()
    except Exception as e:
        logger.warning(f"扫描统计写入失败: {e}")


if __name__ == '__main__':
    aggregate_today()
