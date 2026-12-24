import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Logo from '../components/Logo.jsx'
import { Spinner } from '../components/ui.jsx'
import { api } from '../lib/api.js'
import { fmtAmount, fmtNum, fmtPct, pctTone, ratioPct } from '../lib/format.js'

/**
 * 免登录公开落地页（推广入口）：只展示聚合统计，
 * 个股名单、买卖点与完整雷达需注册登录后查看。
 */

function Stat({ label, value, tone }) {
  return (
    <div className="rounded-xl bg-white/5 px-4 py-3">
      <div className="text-xs text-slate-400">{label}</div>
      <div className={`mt-1 text-xl font-semibold ${tone || 'text-slate-100'}`}>{value}</div>
    </div>
  )
}

function Section({ title, sub, children }) {
  return (
    <section className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
      <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold text-slate-100">{title}</h2>
        {sub ? <span className="text-xs text-slate-400">{sub}</span> : null}
      </div>
      {children}
    </section>
  )
}

function Empty() {
  return <div className="py-6 text-center text-sm text-slate-500">暂无数据</div>
}

function MarketSection({ market }) {
  if (!market) return <Empty />
  const br = market.breadth || {}
  const senti = market.sentiment || {}
  const hist = br.histogram || []
  const maxHist = Math.max(1, ...hist.map((h) => h.count || 0))
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {(market.indexes || []).slice(0, 6).map((i) => (
          <div key={i.ts_code} className="rounded-xl bg-white/5 px-4 py-3">
            <div className="text-xs text-slate-400">{i.name}</div>
            <div className="mt-1 text-lg font-semibold text-slate-100">{fmtNum(i.close)}</div>
            <div className={`text-sm ${pctTone(i.pct_chg)}`}>{fmtPct(i.pct_chg)}</div>
          </div>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
        <Stat label="上涨家数" value={br.up ?? '—'} tone="text-rose-400" />
        <Stat label="下跌家数" value={br.down ?? '—'} tone="text-emerald-400" />
        <Stat label="涨停" value={br.limit_up ?? '—'} tone="text-rose-400" />
        <Stat label="跌停" value={br.limit_down ?? '—'} tone="text-emerald-400" />
        <Stat label="炸板" value={br.broken ?? '—'} />
        <Stat label="封板率" value={ratioPct(br.seal_rate, 0)} />
        <Stat label="成交额" value={fmtAmount(br.amount)} />
        <Stat
          label="市场情绪"
          value={senti.score != null ? `${senti.score} ${senti.level || ''}` : '—'}
        />
      </div>
      {hist.length ? (
        <div>
          <div className="mb-2 text-xs text-slate-400">涨跌幅分布</div>
          <div className="flex items-end gap-1">
            {hist.map((h) => (
              <div key={h.label} className="flex flex-1 flex-col items-center gap-1">
                <div className="text-[10px] text-slate-400">{h.count}</div>
                <div
                  className="w-full rounded-t bg-brand-500/70"
                  style={{ height: `${Math.max(4, ((h.count || 0) / maxHist) * 72)}px` }}
                />
                <div className="text-[10px] leading-tight text-slate-500">{h.label}</div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}

function RadarSection({ radar }) {
  if (!radar) return <Empty />
  const grades = radar.grade_counts || {}
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="全市场扫描" value={radar.scanned_cnt ?? '—'} />
        <Stat label="初筛通过" value={radar.prefiltered_cnt ?? '—'} />
        <Stat label="合格候选" value={radar.qualified_cnt ?? '—'} />
        <Stat label="观察池" value={radar.watch_cnt ?? '—'} />
      </div>
      <div className="flex flex-wrap gap-2 text-sm text-slate-300">
        <span className="rounded-full bg-white/5 px-3 py-1">
          市场状态：{radar.market_state || '—'}
          {radar.market_score != null ? `（${fmtNum(radar.market_score, 0)} 分）` : ''}
        </span>
        {['S', 'A', 'B', 'C', 'D'].map((g) => (
          <span key={g} className="rounded-full bg-white/5 px-3 py-1">
            {g} 级 {grades[g] ?? 0}
          </span>
        ))}
        <span className="rounded-full bg-white/5 px-3 py-1">
          有效策略 {radar.active_strategies ?? '—'} 个
        </span>
      </div>
      <p className="text-sm text-slate-400">
        观察池个股名单、评分与观察价为登录功能，注册免费试用即可查看完整雷达。
      </p>
    </div>
  )
}

function HistorySection({ history }) {
  const items = history?.items || []
  if (!items.length) return <Empty />
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="border-b border-white/10 text-left text-xs text-slate-400">
            <th className="py-2 pr-3 font-normal">日期</th>
            <th className="py-2 pr-3 font-normal">市场状态</th>
            <th className="py-2 pr-3 font-normal">合格候选</th>
            <th className="py-2 pr-3 font-normal">观察池</th>
            <th className="py-2 pr-3 font-normal">次日均收益</th>
            <th className="py-2 pr-3 font-normal">次日胜率</th>
            <th className="py-2 pr-3 font-normal">3 日均收益</th>
            <th className="py-2 font-normal">3 日胜率</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.trade_date} className="border-b border-white/5 text-slate-200">
              <td className="py-2 pr-3">{it.trade_date}</td>
              <td className="py-2 pr-3">{it.market_state || '—'}</td>
              <td className="py-2 pr-3">{it.qualified_cnt ?? '—'}</td>
              <td className="py-2 pr-3">{it.watch_n ?? '—'}</td>
              <td className={`py-2 pr-3 ${pctTone(it.avg_d1)}`}>{fmtPct(it.avg_d1)}</td>
              <td className="py-2 pr-3">{ratioPct(it.win1, 0)}</td>
              <td className={`py-2 pr-3 ${pctTone(it.avg_d3)}`}>{fmtPct(it.avg_d3)}</td>
              <td className="py-2">{ratioPct(it.win3, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-xs text-slate-500">
        事后表现按观察池可交易样本统计，仅为历史数据记录，不代表未来收益。
      </p>
    </div>
  )
}

function StrategySection({ strategies }) {
  if (!strategies) return <Empty />
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <Stat label="策略总数" value={strategies.total_strategies ?? '—'} />
      <Stat label={`近 ${strategies.window_days || 30} 天跑批`} value={strategies.runs_30d ?? '—'} />
      <Stat label="近 30 天命中" value={strategies.total_hits_30d ?? '—'} />
      <Stat
        label="最近运行"
        value={
          strategies.last_run_at
            ? new Date(strategies.last_run_at).toLocaleDateString('zh-CN')
            : '—'
        }
      />
    </div>
  )
}

export default function PublicPage() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    api
      .get('/public/overview')
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e.message || '数据加载失败'))
    return () => {
      alive = false
    }
  }, [])

  const market = data?.market
  const radar = data?.radar

  return (
    <div className="relative min-h-screen overflow-hidden bg-[#080d17] text-slate-100">
      <div className="pointer-events-none absolute -left-40 top-0 size-[420px] rounded-full bg-brand-600/20 blur-3xl" />
      <div className="pointer-events-none absolute -right-40 bottom-0 size-[420px] rounded-full bg-amber-500/10 blur-3xl" />
      <div className="relative mx-auto max-w-6xl px-4 py-8">
        <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Logo />
            <div>
              <div className="text-lg font-semibold">投研平台</div>
              <div className="text-xs text-slate-400">A股短线强势股雷达 · 策略池 · 市场总览</div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <a
              href="https://x.com/liuxing331972"
              target="_blank"
              rel="noreferrer"
              className="text-sm text-slate-300 hover:text-white"
            >
              站长 X @liuxing331972
            </a>
            <Link to="/login" className="text-sm text-slate-300 hover:text-white">
              登录
            </Link>
            <Link
              to="/register"
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-500"
            >
              注册免费试用
            </Link>
          </div>
        </header>

        <div className="mb-8 text-center">
          <h1 className="text-2xl font-bold sm:text-3xl">每天收盘后，全市场强势股一网打尽</h1>
          <p className="mx-auto mt-3 max-w-2xl text-sm leading-relaxed text-slate-400">
            1–3 日短线雷达每日扫描全市场，30+ 策略组成策略池，观察池事后表现全程留痕。
            本页为免登录公开数据，个股名单与完整分析注册后查看。
          </p>
        </div>

        {error ? (
          <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 text-center text-sm text-rose-200">
            数据加载失败：{error}，请稍后刷新重试。
          </div>
        ) : !data ? (
          <div className="grid min-h-60 place-items-center">
            <Spinner label="正在加载公开数据…" />
          </div>
        ) : (
          <div className="space-y-5">
            <Section
              title="今日市场总览"
              sub={
                market
                  ? `${market.trade_date}${market.live ? ' · 盘中实时' : ' · 收盘数据'}`
                  : ''
              }
            >
              <MarketSection market={market} />
            </Section>
            <Section
              title="强势股雷达统计"
              sub={radar ? `${radar.trade_date} 收盘定稿` : ''}
            >
              <RadarSection radar={radar} />
            </Section>
            <Section title="观察池事后表现" sub="近 10 个交易日">
              <HistorySection history={data.history} />
            </Section>
            <Section title="策略池概览">
              <StrategySection strategies={data.strategies} />
            </Section>
          </div>
        )}

        <div className="mt-10 rounded-2xl border border-white/10 bg-white/[0.03] p-6 text-center">
          <div className="text-base font-semibold">想看今日观察池名单和完整雷达？</div>
          <p className="mt-2 text-sm text-slate-400">注册即享免费试用，完整功能开放体验。</p>
          <Link
            to="/register"
            className="mt-4 inline-block rounded-lg bg-brand-600 px-6 py-2.5 text-sm font-medium text-white hover:bg-brand-500"
          >
            注册免费试用
          </Link>
        </div>

        <footer className="mt-8 pb-4 text-center text-xs leading-relaxed text-slate-500">
          <div>{data?.disclaimer || '本平台仅提供数据辅助分析，不构成投资建议。股市有风险，投资需谨慎，操作盈亏自负。'}</div>
          <div className="mt-1">
            站长 X：
            <a
              href="https://x.com/liuxing331972"
              target="_blank"
              rel="noreferrer"
              className="text-slate-400 hover:text-slate-200"
            >
              @liuxing331972
            </a>
          </div>
        </footer>
      </div>
    </div>
  )
}
