"""行情数据每日采集 - AKShare 全市场为主，BaoStock/Tushare/yfinance 为备用"""
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
import re
import time
from datetime import datetime, date, timedelta, timezone
import pandas as pd
from psycopg2.extras import execute_values
from loguru import logger

from core.db.connection import get_db_fresh
from core.utils.env import load_project_env
from core.utils.ts_code import pure_to_ts_code
from core.utils.trading_calendar import is_trading_day as _calendar_is_trading_day

load_project_env()

# 北京时间时区
BEIJING_TZ = timezone(timedelta(hours=8))

# 延迟 cron 补采时，把全链路的“今天”钉到目标交易日，
# 否则东财快照/龙虎榜/北向/Tushare 会各写各的日期。
_TARGET_DATE = None


def get_beijing_date():
    """获取北京时间日期（解决 GitHub Actions UTC 时区问题）。

    __main__ 中补采历史交易日时会设置 _TARGET_DATE，使所有数据源写入同一天。
    """
    return _TARGET_DATE or datetime.now(BEIJING_TZ).date()


def is_trading_day(d):
    """判断是否为交易日。委托给 core.utils.trading_calendar，含节假日识别。"""
    return _calendar_is_trading_day(d)


def _derive_pre_close(close, pct_chg):
    """由收盘价与交易所口径涨跌幅推导昨收：pre_close = close / (1 + pct_chg/100)。

    仅在 close 与 pct_chg 均有效且分母非零时返回，否则 None（避免污染）。
    """
    try:
        if close is None or pct_chg is None:
            return None
        if pd.isna(close) or pd.isna(pct_chg):
            return None
        denom = 1 + float(pct_chg) / 100.0
        if denom == 0:
            return None
        val = float(close) / denom
        return round(val, 3) if val > 0 else None
    except Exception:
        return None


def _volume_shares(volume, amount, price):
    """把成交量统一成股。

    东财快照成交量单位=手，新浪/BaoStock=股，且新浪中文快照与东财
    同走中文列分支、无法靠列名区分。故按 amount/(volume*price) 比值
    自适应判定：≈100 为手（×100），≈1 为股（原样）；比值异常时
    按股原样返回并靠下游 vwap 断言暴露，不猜。
    """
    try:
        if volume is None or pd.isna(volume):
            return None
        vol = int(volume)
        if vol <= 0:
            return vol
        amt = float(amount) if amount is not None and not pd.isna(amount) else 0.0
        px = float(price) if price is not None and not pd.isna(price) else 0.0
        if amt > 0 and px > 0:
            ratio = amt / (vol * px)
            if ratio > 20:  # 手：真实比值≈100
                return vol * 100
        return vol
    except Exception:
        return None

def ensure_market_tables():
    sql = """
    CREATE TABLE IF NOT EXISTS daily_quotes (
        ts_code VARCHAR(20),
        trade_date DATE,
        open NUMERIC(10,3), high NUMERIC(10,3), low NUMERIC(10,3), close NUMERIC(10,3),
        volume BIGINT, amount NUMERIC(20,2),
        pct_chg FLOAT, turnover_rate FLOAT,
        PRIMARY KEY (ts_code, trade_date)
    );
    -- pre_close（昨收）为后续新增列：老表无此列，用幂等 ALTER 补齐。
    -- 限制：AKShare 现货快照不直接给出昨收，主源路径用 close/(1+pct_chg/100) 推导
    -- （涨跌幅为交易所口径，除权日可能有舍入误差）；BaoStock/Tushare 直接取
    -- preclose/pre_close 原始字段；yfinance 取前一交易日未复权收盘。
    ALTER TABLE daily_quotes ADD COLUMN IF NOT EXISTS pre_close FLOAT;
    
    CREATE TABLE IF NOT EXISTS lhb_detail (
        id BIGSERIAL PRIMARY KEY,
        trade_date DATE, ts_code VARCHAR(20), stock_name VARCHAR(50),
        reason TEXT, buy_amt NUMERIC(20,2), sell_amt NUMERIC(20,2),
        net_amt NUMERIC(20,2), is_inst BOOLEAN,
        CONSTRAINT lhb_unique UNIQUE (trade_date, ts_code, reason)
    );
    CREATE INDEX IF NOT EXISTS idx_lhb_date ON lhb_detail(trade_date DESC, ts_code);
    
    CREATE TABLE IF NOT EXISTS hsgt_individual (
        ts_code VARCHAR(20), trade_date DATE,
        hold_shares BIGINT, hold_market_cap NUMERIC(20,2),
        net_buy_amount NUMERIC(20,2),
        PRIMARY KEY (ts_code, trade_date)
    );
    
    CREATE TABLE IF NOT EXISTS concept_membership (
        ts_code VARCHAR(20), concept_code VARCHAR(20), concept_name VARCHAR(100),
        update_date DATE, PRIMARY KEY (ts_code, concept_code)
    );
    """
    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()
        cur.execute(sql); conn.commit()
        cur.close()
    finally:
        if conn and not conn.closed:
            conn.close()


def fetch_with_akshare_full():
    """全 A 股一次性快照 - 东财源优先（含换手率），新浪源兜底

    2026-10-19 A2 修复: 原为新浪源优先，但 akshare>=1.18 的新浪快照
    （stock_zh_a_spot）改为中文列且不再提供“换手率”列（2026-06 起新浪源
    每次成功 → 东财源再未被触发），导致 daily_quotes.turnover_rate 自
    2026-06 起恒 NULL → 预筛过滤器2（mktcap 由 close*volume/turnover_rate
    推导）恒空 → main_uptrend A 层降级全市场。东财源提供“换手率”，故改为
    东财优先、新浪兜底；兜底源若缺换手率，下游
    _supplement_with_tushare_daily_basic 仍会 COALESCE 补缺。
    """
    import akshare as ak

    df = None

    logger.info("AKShare 全市场快照（东财源）...")
    for attempt in range(3):
        try:
            df = ak.stock_zh_a_spot_em()
            if df is not None and not df.empty:
                logger.info(f"东财源成功: {len(df)} 条")
                break
        except Exception as e:
            if attempt < 2:
                wait = 2 * (attempt + 1)
                logger.warning(f"AKShare 东财源失败 (尝试 {attempt+1}/3), 等待 {wait}s: {e}")
                time.sleep(wait)
            else:
                logger.warning(f"AKShare 东财源最终失败，切换新浪: {e}")
                df = None
                break

    if df is None or df.empty:
        logger.info("AKShare 全市场快照（新浪源兜底）...")
        try:
            # akshare>=1.20.46 把 stock_zh_a_spot 改名为 stock_zh_a_spot_sina；
            # 不兼容旧名会导致东财限流时唯一兜底也失效，行情连续多日不更新。
            sina_fn = getattr(ak, 'stock_zh_a_spot_sina', None) or getattr(ak, 'stock_zh_a_spot', None)
            if sina_fn is None:
                logger.error("AKShare 无可用新浪快照接口")
                return None
            df = sina_fn()
            if df is not None and not df.empty:
                logger.info(f"新浪源成功({sina_fn.__name__}): {len(df)} 条")
        except Exception as e:
            logger.error(f"AKShare 新浪源失败: {e}")
            return None

    if df is None or df.empty:
        logger.warning("AKShare 所有源均返回空")
        return None

    # 中文列名（东财/新浪现行快照均含“最新价”）走中文分支；老版新浪英文列走 else。
    # 注: 新浪中文快照无“换手率”列 → r.get('换手率')=None，由下游 tushare 补。
    is_em = '最新价' in df.columns
    code_col = '代码' if is_em else 'code'

    logger.info(f"解析 {len(df)} 条原始数据 (is_em={is_em}, code_col={code_col})")
    logger.debug(f"可用列: {list(df.columns)}")

    rows = []
    today = get_beijing_date()
    skipped_prefix = 0
    skipped_price = 0
    debug_count = 0
    for _, r in df.iterrows():
        raw_code = str(r.get(code_col, '') or '')
        # 清理代码：去掉 sh./sz. 前缀，只保留数字
        code = re.sub(r'[^0-9]', '', raw_code).zfill(6)
        if debug_count < 5:
            logger.debug(f"代码解析: raw={raw_code!r} cleaned={code!r} valid={code.startswith(('6', '688', '000', '001', '002', '003', '300', '301', '302', '303'))}")
            debug_count += 1
        if not code or not (code.startswith(('6', '688', '000', '001', '002', '003', '300', '301', '302', '303'))):
            skipped_prefix += 1
            continue
        ts = pure_to_ts_code(code)

        if is_em:
            latest = r.get('最新价')
            if not latest or pd.isna(latest) or latest == 0:
                skipped_price += 1
                continue
            rows.append((
                ts, today,
                r.get('今开'), r.get('最高'), r.get('最低'), latest,
                _volume_shares(r.get('成交量'), r.get('成交额'), latest),
                r.get('成交额'),
                r.get('涨跌幅'), r.get('换手率'),
                _derive_pre_close(latest, r.get('涨跌幅')),
            ))
        else:
            latest = r.get('trade')
            if not latest or pd.isna(latest) or latest == 0:
                skipped_price += 1
                continue
            rows.append((
                ts, today,
                r.get('open'), r.get('high'), r.get('low'), latest,
                int(r.get('volume', 0)) if pd.notna(r.get('volume')) else None,
                r.get('amount'),
                r.get('changepercent'), r.get('turnoverratio'),
                _derive_pre_close(latest, r.get('changepercent')),
            ))

    logger.info(f"解析完成: {len(rows)} 条有效, 跳过前缀{skipped_prefix}, 跳过价格{skipped_price}")
    return rows


def _supplement_turnover_with_tencent(rows, batch_size=60) -> int:
    """腾讯 qt.gtimg.cn 批量补换手率（f38, 百分数）。

    2026-10-19 A2 修复兜底: 新浪快照 2026-06 起不再提供“换手率”列；东财
    akshare 源用 82.push2 子域（本机连接重置，裸域亦被限流）→ rows 中
    turnover_rate(index 9) 为 None 的行由腾讯源补全，单位与库口径一致（%）。
    连续 3 批失败即熔断（保留现状，不拖垮整条采集链）。
    """
    import urllib.request

    missing = [i for i, r in enumerate(rows) if r[9] is None]
    if not missing:
        return 0

    def _qt_code(ts: str):
        code, _, ex = ts.partition(".")
        ex = (ex or "").upper()
        return (ex.lower() + code) if ex in ("SH", "SZ", "BJ") else None

    filled = 0
    fail_streak = 0
    for start in range(0, len(missing), batch_size):
        idxs = missing[start:start + batch_size]
        qs = [q for q in (_qt_code(str(rows[i][0])) for i in idxs) if q]
        if not qs:
            continue
        try:
            req = urllib.request.Request(
                "https://qt.gtimg.cn/q=" + ",".join(qs),
                headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                text = resp.read().decode("gbk", errors="replace")
        except Exception as e:
            fail_streak += 1
            logger.warning(f"腾讯源换手率批次失败 ({fail_streak}/3): {e}")
            if fail_streak >= 3:
                logger.warning("腾讯源连续失败，熔断换手率补充（保持现状）")
                break
            continue
        fail_streak = 0
        by_code = {}
        for line in text.split(";"):
            if "=" not in line:
                continue
            _, val = line.split("=", 1)
            f = val.strip().strip('"').split("~")
            if len(f) > 38 and f[2]:
                try:
                    to = float(f[38])
                except ValueError:
                    continue
                if 0.0 < to < 100.0:            # 换手率合理域（%）
                    by_code[f[2]] = to
        for i in idxs:
            code = str(rows[i][0]).partition(".")[0]
            if code in by_code:
                rows[i] = rows[i][:9] + (by_code[code],) + rows[i][10:]
                filled += 1
        time.sleep(0.05)                         # 轻微限速，避免触发对方风控
    if filled:
        logger.info(f"腾讯源补充换手率: {filled}/{len(missing)} 条")
    return filled


def fetch_with_baostock():
    """用 BaoStock 获取 A 股核心股票行情（兜底）"""
    import baostock as bs

    logger.info("使用 BaoStock 获取 A 股行情数据（兜底）...")

    lg = bs.login()
    if lg.error_code != '0':
        logger.warning(f"BaoStock 登录失败: {lg.error_msg}")
        return None

    try:
        today_str = get_beijing_date().strftime('%Y-%m-%d')

        major_codes = [
            'sh.600519', 'sh.601318', 'sh.600036', 'sh.601166', 'sh.600887',
            'sh.601398', 'sh.601288', 'sh.601939', 'sh.601988', 'sh.601628',
            'sh.600030', 'sh.601688', 'sh.601888', 'sh.601012', 'sh.603259',
            'sh.600276', 'sh.603288', 'sh.600900', 'sh.601899', 'sh.601088',
            'sz.000858', 'sz.000333', 'sz.002594', 'sz.000651', 'sz.002415',
            'sz.000725', 'sz.002714', 'sz.000001', 'sz.000002', 'sz.002475',
            'sz.300750', 'sz.300059', 'sz.000568', 'sz.002304', 'sz.002352',
        ]

        rows = []
        for code in major_codes:
            try:
                rs = bs.query_history_k_data_plus(
                    code,
                    "date,code,open,high,low,close,preclose,volume,amount,turn",
                    start_date=today_str, end_date=today_str,
                    frequency="d", adjustflag="3"
                )

                if rs.error_code != '0' or not rs.next():
                    continue

                row_data = rs.get_row_data()
                if not row_data or len(row_data) < 10:
                    continue

                ts_code = code[3:] + ('.SH' if code.startswith('sh.') else '.SZ')

                rows.append((
                    ts_code,
                    pd.to_datetime(row_data[0]).date(),
                    float(row_data[2]) if row_data[2] else None,   # open
                    float(row_data[3]) if row_data[3] else None,   # high
                    float(row_data[4]) if row_data[4] else None,   # low
                    float(row_data[5]) if row_data[5] else None,   # close
                    int(float(row_data[7])) if row_data[7] else None,  # volume
                    float(row_data[8]) if row_data[8] else None,   # amount
                    None,                                          # pct_chg
                    float(row_data[9]) if row_data[9] else None,   # turnover_rate
                    float(row_data[6]) if row_data[6] else None,   # pre_close
                ))
            except Exception as e:
                logger.debug(f"BaoStock {code} 失败: {e}")
                continue

        logger.info(f"BaoStock 获取到 {len(rows)} 条行情数据")
        return rows if rows else None

    except Exception as e:
        logger.warning(f"BaoStock 获取失败: {e}")
        return None
    finally:
        bs.logout()


def fetch_with_tushare():
    """用 Tushare 获取 A 股全市场行情（备用）"""
    import tushare as ts

    token = os.getenv('TUSHARE_TOKEN')
    if not token:
        logger.warning("TUSHARE_TOKEN 未设置，跳过 Tushare")
        return None

    logger.info("使用 Tushare 获取 A 股行情数据...")
    ts.set_token(token)
    pro = ts.pro_api()

    today_str = get_beijing_date().strftime('%Y%m%d')

    try:
        df = pro.daily(trade_date=today_str)
    except Exception as e:
        logger.warning(f"Tushare daily 获取失败: {e}")
        try:
            yesterday = get_beijing_date() - timedelta(days=1)
            df = pro.daily(trade_date=yesterday.strftime('%Y%m%d'))
        except Exception as e2:
            logger.warning(f"Tushare 备用日期也失败: {e2}")
            return None

    if df is None or df.empty:
        logger.warning("Tushare 返回空数据")
        return None

    logger.info(f"Tushare 获取到 {len(df)} 条行情数据")

    rows = []
    for _, r in df.iterrows():
        vol_raw = r.get('vol')
        amt_raw = r.get('amount')
        rows.append((
            r.get('ts_code'),
            pd.to_datetime(r.get('trade_date')).date(),
            r.get('open'), r.get('high'), r.get('low'), r.get('close'),
            int(vol_raw * 100) if pd.notna(vol_raw) and vol_raw else None,
            amt_raw * 1000 if pd.notna(amt_raw) and amt_raw else None,
            r.get('pct_chg'), None,
            r.get('pre_close') if pd.notna(r.get('pre_close')) else None,
        ))

    return rows


def fetch_with_yfinance():
    """用 yfinance 获取 A 股行情（最后兜底）"""
    import yfinance as yf

    logger.info("使用 yfinance 获取 A 股行情数据...")

    major_stocks = [
        '600519.SS', '601318.SS', '600036.SS', '601166.SS', '600887.SS',
        '601398.SS', '601288.SS', '601939.SS', '601988.SS', '601628.SS',
        '000858.SZ', '000333.SZ', '002594.SZ', '000651.SZ', '002415.SZ',
        '000725.SZ', '002714.SZ', '000001.SZ', '000002.SZ', '002475.SZ',
        '300750.SZ', '300059.SZ', '000568.SZ', '002304.SZ', '002352.SZ',
    ]

    rows = []
    today = get_beijing_date()

    for code in major_stocks:
        try:
            ticker = yf.Ticker(code)
            # auto_adjust=False：返回未复权价（Open/High/Low/Close 为原始价，
            # 另有 Adj Close 列）。避免与 AKShare/BaoStock 等不复权源混写。
            hist = ticker.history(period='2d', auto_adjust=False)
            if hist.empty:
                continue
            latest = hist.iloc[-1]
            prev = hist.iloc[-2] if len(hist) > 1 else latest

            pct_chg = ((latest['Close'] - prev['Close']) / prev['Close'] * 100) if prev['Close'] > 0 else 0.0

            rows.append((
                code.replace('.SS', '.SH').replace('.SZ', '.SZ'),
                today,
                float(latest['Open']), float(latest['High']),
                float(latest['Low']), float(latest['Close']),
                int(latest['Volume']), float(latest['Volume'] * latest['Close']),
                float(pct_chg), None,
                float(prev['Close']),
            ))
        except Exception as e:
            logger.debug(f"yfinance {code} 失败: {e}")
            continue

    logger.info(f"yfinance 获取到 {len(rows)} 条行情数据")
    return rows


def fetch_daily_quotes_today():
    """全市场当日行情快照 - AKShare 优先

    数据源优先级：AKShare（主源）→ BaoStock → Tushare → yfinance（兜底）。
    写入策略：主源（AKShare）对同日已有行执行 COALESCE 更新；兜底源仅插入
    缺失行（ON CONFLICT DO NOTHING），避免低优先级源覆盖主源数据。
    """
    rows = None
    source = None

    # 1. AKShare 全市场（首选，5300+ 只）
    rows = fetch_with_akshare_full()
    if rows:
        source = 'akshare'

    # 2. BaoStock 写死列表（兜底）
    if not rows:
        rows = fetch_with_baostock()
        if rows:
            source = 'baostock'

    # 3. Tushare（兜底）
    if not rows:
        try:
            rows = fetch_with_tushare()
            if rows:
                source = 'tushare'
        except ModuleNotFoundError:
            pass

    # 4. yfinance（最后）
    if not rows:
        try:
            rows = fetch_with_yfinance()
            if rows:
                source = 'yfinance'
        except ModuleNotFoundError:
            pass

    if not rows or not source:
        logger.error("所有数据源均失败")
        return

    # 2026-10-19 A2 修复: 主源缺换手率（新浪快照 2026-06 起无该列）→ 腾讯源兜底补
    if any(r[9] is None for r in rows):
        _supplement_turnover_with_tencent(rows)

    # 主源（AKShare）可更新已有行；兜底源仅插入缺失行
    is_primary = (source == 'akshare')

    if is_primary:
        conflict_sql = """
            INSERT INTO daily_quotes (ts_code, trade_date, open, high, low, close, volume, amount, pct_chg, turnover_rate, pre_close)
            VALUES %s
            ON CONFLICT (ts_code, trade_date) DO UPDATE SET
                open=COALESCE(EXCLUDED.open, daily_quotes.open),
                high=COALESCE(EXCLUDED.high, daily_quotes.high),
                low=COALESCE(EXCLUDED.low, daily_quotes.low),
                close=COALESCE(EXCLUDED.close, daily_quotes.close),
                volume=COALESCE(EXCLUDED.volume, daily_quotes.volume),
                amount=COALESCE(EXCLUDED.amount, daily_quotes.amount),
                pct_chg=COALESCE(EXCLUDED.pct_chg, daily_quotes.pct_chg),
                turnover_rate=COALESCE(EXCLUDED.turnover_rate, daily_quotes.turnover_rate),
                pre_close=COALESCE(EXCLUDED.pre_close, daily_quotes.pre_close);
        """
    else:
        conflict_sql = """
            INSERT INTO daily_quotes (ts_code, trade_date, open, high, low, close, volume, amount, pct_chg, turnover_rate, pre_close)
            VALUES %s
            ON CONFLICT (ts_code, trade_date) DO NOTHING;
        """

    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()
        execute_values(cur, conflict_sql, rows)
        conn.commit()
        logger.info(f"daily_quotes 入库[{source}{'/主源' if is_primary else '/兜底仅补缺'}]: {len(rows)} 条")
        cur.close()
    except Exception as e:
        logger.error(f"daily_quotes 入库失败: {e}")
    finally:
        if conn and not conn.closed:
            conn.close()

    _supplement_with_tushare_daily_basic()


def _supplement_with_tushare_daily_basic():
    """用 Tushare daily_basic 补充 turnover_rate/volume_ratio/pe/pb 等字段"""
    token = os.getenv('TUSHARE_TOKEN')
    if not token:
        logger.debug("TUSHARE_TOKEN 未设置，跳过 daily_basic 补充")
        return

    try:
        import tushare as ts
    except ImportError:
        logger.debug("tushare 未安装，跳过 daily_basic 补充")
        return

    today = get_beijing_date()
    date_str = today.strftime('%Y%m%d')

    try:
        ts.set_token(token)
        pro = ts.pro_api()
        df = pro.daily_basic(trade_date=date_str,
                             fields='ts_code,trade_date,turnover_rate,volume_ratio,pe,pb')
    except Exception as e:
        logger.warning(f"Tushare daily_basic 补充失败: {e}")
        return

    if df is None or df.empty:
        logger.debug("Tushare daily_basic 返回空数据")
        return

    logger.info(f"Tushare daily_basic 返回 {len(df)} 条，补充 turnover_rate/volume_ratio/PE/PB")

    # 批量更新：先写入临时表，再 JOIN UPDATE，避免逐行 UPDATE
    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()

        # 准备批量数据
        batch = []
        for _, r in df.iterrows():
            ts_code = r.get('ts_code')
            if not ts_code:
                continue
            tr = r.get('turnover_rate')
            vr = r.get('volume_ratio')
            pe = r.get('pe')
            pb = r.get('pb')
            batch.append((ts_code, today, tr, vr, pe, pb))

        if not batch:
            cur.close()
            return

        # 创建临时表
        cur.execute("""
            CREATE TEMP TABLE _tmp_daily_basic (
                ts_code VARCHAR(20), trade_date DATE,
                turnover_rate FLOAT, volume_ratio FLOAT,
                pe_ratio FLOAT, pb_ratio FLOAT
            ) ON COMMIT DROP;
        """)
        execute_values(cur, """
            INSERT INTO _tmp_daily_basic VALUES %s
        """, batch)

        # 批量 JOIN UPDATE
        cur.execute("""
            UPDATE daily_quotes dq
            SET turnover_rate = COALESCE(t.turnover_rate, dq.turnover_rate),
                volume_ratio = COALESCE(t.volume_ratio, dq.volume_ratio),
                pe_ratio = COALESCE(t.pe_ratio, dq.pe_ratio),
                pb_ratio = COALESCE(t.pb_ratio, dq.pb_ratio)
            FROM _tmp_daily_basic t
            WHERE dq.ts_code = t.ts_code
              AND dq.trade_date = t.trade_date
              AND (dq.turnover_rate IS NULL OR dq.volume_ratio IS NULL
                   OR dq.pe_ratio IS NULL OR dq.pb_ratio IS NULL);
        """)
        updated = cur.rowcount
        conn.commit()
        cur.close()
        logger.info(f"Tushare daily_basic 补充: {updated} 条更新")
    except Exception as e:
        logger.warning(f"Tushare daily_basic 入库失败: {e}")
    finally:
        if conn and not conn.closed:
            conn.close()


def _compute_volume_ratio_sql():
    """用SQL计算回填 volume_ratio = 今日成交量 / 过去5日平均成交量"""
    today = get_beijing_date()
    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()
        cur.execute("""
            UPDATE daily_quotes dq
            SET volume_ratio = CASE
                WHEN avg_vol > 0 THEN ROUND(dq.volume::numeric / avg_vol, 2)
                ELSE NULL
            END
            FROM (
                SELECT ts_code, AVG(volume) as avg_vol
                FROM daily_quotes
                WHERE trade_date < %s
                  AND trade_date >= %s - INTERVAL '10 days'
                  AND volume IS NOT NULL AND volume > 0
                GROUP BY ts_code
                HAVING COUNT(*) >= 3
            ) sub
            WHERE dq.ts_code = sub.ts_code
              AND dq.trade_date = %s
              AND dq.volume IS NOT NULL AND dq.volume > 0
              AND dq.volume_ratio IS NULL;
        """, (today, today, today))
        updated = cur.rowcount
        conn.commit()
        cur.close()
        if updated > 0:
            logger.info(f"SQL计算 volume_ratio: {updated} 条")
    except Exception as e:
        logger.warning(f"SQL计算 volume_ratio 失败: {e}")
    finally:
        if conn and not conn.closed:
            conn.close()


def _compute_amplitude_sql():
    """用SQL计算回填 amplitude = (最高-最低)/昨收 * 100"""
    today = get_beijing_date()
    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()
        cur.execute("""
            UPDATE daily_quotes dq
            SET amplitude = CASE
                WHEN prev_close > 0 THEN ROUND((dq.high - dq.low) / prev_close * 100, 2)
                ELSE NULL
            END
            FROM (
                SELECT ts_code, close as prev_close
                FROM daily_quotes
                WHERE trade_date = (
                    SELECT MAX(trade_date) FROM daily_quotes
                    WHERE trade_date < %s
                )
            ) sub
            WHERE dq.ts_code = sub.ts_code
              AND dq.trade_date = %s
              AND dq.high IS NOT NULL AND dq.low IS NOT NULL
              AND dq.amplitude IS NULL;
        """, (today, today))
        updated = cur.rowcount
        conn.commit()
        cur.close()
        if updated > 0:
            logger.info(f"SQL计算 amplitude: {updated} 条")
    except Exception as e:
        logger.warning(f"SQL计算 amplitude 失败: {e}")
    finally:
        if conn and not conn.closed:
            conn.close()


def fetch_lhb_today():
    """龙虎榜"""
    today_str = get_beijing_date().strftime('%Y%m%d')
    try:
        import akshare as ak
        df = ak.stock_lhb_detail_em(start_date=today_str, end_date=today_str)
    except Exception as e:
        try:
            err_msg = str(e)
        except Exception:
            err_msg = repr(e)
        logger.warning(f"lhb skipped: {err_msg}")
        return
    if df is None:
        logger.warning("lhb: 接口返回 None")
        return
    if not hasattr(df, 'empty') or df.empty:
        logger.info("lhb: 无数据")
        return
    col_code = next((c for c in ['代码', '股票代码', 'code'] if c in df.columns), None)
    col_name = next((c for c in ['名称', '股票名称', 'name'] if c in df.columns), None)
    col_reason = next((c for c in ['上榜原因', '解读', 'reason'] if c in df.columns), None)
    col_net = next((c for c in ['龙虎榜净买额', '净买额', '净额'] if c in df.columns), None)
    if not col_code:
        logger.warning(f"lhb: 找不到代码列，可用列: {list(df.columns)}")
        return
    rows = []
    for _, r in df.iterrows():
        try:
            code = str(r.get(col_code, '') or '').zfill(6)
            if not code or code == 'nan' or len(code) < 4:
                continue
            ts = pure_to_ts_code(code)
            name = r.get(col_name, '') or '' if col_name else ''
            reason = r.get(col_reason, '') or '' if col_reason else ''
            net = r.get(col_net, 0) or 0 if col_net else 0
            rows.append((get_beijing_date(), ts, name, reason, 0, 0, net, False))
        except Exception as e:
            logger.debug(f"lhb row error: {e}")
            continue
    if not rows:
        return
    conn = None
    try:
        conn = get_db_fresh()
        cur = conn.cursor()
        execute_values(cur, """
            INSERT INTO lhb_detail (trade_date, ts_code, stock_name, reason, buy_amt, sell_amt, net_amt, is_inst)
            VALUES %s
            ON CONFLICT ON CONSTRAINT lhb_unique DO NOTHING;
        """, rows)
        conn.commit()
        logger.info(f"lhb: {len(rows)} rows")
        cur.close()
    except Exception as e:
        logger.error(f"lhb 入库失败: {e}")
    finally:
        if conn and not conn.closed:
            conn.close()


def fetch_hsgt_top10():
    """北向资金 top10"""
    try:
        import akshare as ak
        df = ak.stock_hsgt_hold_stock_em(market='北向', indicator='今日排行')
    except Exception as e:
        logger.warning(f"hsgt skipped: {e}")
        return
    if df is None or (hasattr(df, 'empty') and df.empty):
        logger.info("hsgt: 无数据")
        return
    col_code = next((c for c in ['代码', '股票代码', 'code'] if c in df.columns), None)
    col_mktcap = next((c for c in ['今日持股市值', '持股市值', '持有市值', 'hold_market_cap'] if c in df.columns), None)
    col_shares = next((c for c in ['今日持股数量', '持股数量', '持股', 'hold_shares'] if c in df.columns), None)
    col_net = next((c for c in ['今日增仓', '增仓', '净买入', 'net_buy'] if c in df.columns), None)
    rows = []
    for _, r in df.iterrows():
        code = str(r.get(col_code, '') or '').zfill(6) if col_code else ''
        if not code or code == '000000':
            continue
        ts = pure_to_ts_code(code)
        mktcap = float(r.get(col_mktcap, 0) or 0) if col_mktcap else 0
        shares = int(float(r.get(col_shares, 0) or 0)) if col_shares else 0
        net = float(r.get(col_net, 0) or 0) if col_net else 0
        rows.append((ts, get_beijing_date(), shares, mktcap, net))
    if rows:
        conn = None
        try:
            conn = get_db_fresh()
            cur = conn.cursor()
            execute_values(cur, """
                INSERT INTO hsgt_individual (ts_code, trade_date, hold_shares, hold_market_cap, net_buy_amount)
                VALUES %s
                ON CONFLICT (ts_code, trade_date) DO UPDATE SET
                hold_shares=COALESCE(EXCLUDED.hold_shares, hsgt_individual.hold_shares),
                hold_market_cap=COALESCE(EXCLUDED.hold_market_cap, hsgt_individual.hold_market_cap),
                net_buy_amount=COALESCE(EXCLUDED.net_buy_amount, hsgt_individual.net_buy_amount);
            """, rows)
            conn.commit()
            logger.info(f"hsgt: {len(rows)} rows")
            cur.close()
        except Exception as e:
            logger.error(f"hsgt 入库失败: {e}")
        finally:
            if conn and not conn.closed:
                conn.close()


if __name__ == '__main__':
    _now_bj = datetime.now(BEIJING_TZ)
    _cutoff_bj = _now_bj.replace(hour=15, minute=5, second=0, microsecond=0)

    if _now_bj >= _cutoff_bj:
        # 正常盘后运行：采当天（若当天非交易日则回退到最近交易日）
        target = get_beijing_date()
        if not is_trading_day(target):
            target -= timedelta(days=1)
            while not is_trading_day(target):
                target -= timedelta(days=1)
    else:
        # GitHub cron 常延迟 11 小时到次日凌晨才触发；此时“今天”还没收盘，
        # 不能拒绝整批任务（否则 daily_quotes 会连续多日停在旧日期），
        # 改为补采最近一个已经收盘的交易日。
        target = _now_bj.date() - timedelta(days=1)
        while not is_trading_day(target):
            target -= timedelta(days=1)
        logger.warning(
            f"北京时间 {_now_bj.strftime('%H:%M:%S')} 未到收盘 15:05，"
            f"按延迟 cron 补采已收盘交易日 {target}（不用盘中半根K线覆盖）"
        )

    _TARGET_DATE = target
    logger.info(f"行情采集目标交易日: {target}")
    
    import concurrent.futures
    ensure_market_tables()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        f1 = executor.submit(fetch_daily_quotes_today)
        f2 = executor.submit(fetch_lhb_today)
        f3 = executor.submit(fetch_hsgt_top10)
        f1.result()
        f2.result()
        f3.result()

    _compute_volume_ratio_sql()
    _compute_amplitude_sql()
