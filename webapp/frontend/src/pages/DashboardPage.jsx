import React from 'react'
import PageHero from '../components/pageHero.jsx'
import { Link } from 'react-router-dom'
import { api, useApi } from '../lib/api.js'
import { Spinner } from '../components/ui.jsx'

const num = (v, d = 0) => (v == null || Number.isNaN(Number(v)) ? '—' : Number(v).toLocaleString('zh-CN', { maximumFractionDigits: d, minimumFractionDigits: d }))
const pct = (v) => (v == null ? '—' : `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(2)}%`)
const tone = (v) => (Number(v) > 0 ? 'text-rose-400' : Number(v) < 0 ? 'text-emerald-400' : 'text-slate-400')

function Section({ title, sub, action, children }) {
  return (
    <section className="glass rounded-3xl p-5 sm:p-6">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 className="text-lg font-bold text-slate-50">{title}</h2>
          {sub ? <span className="text-xs text-slate-400">{sub}</span> : null}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

/** 今日首页：公开页叙事（大标题+漏斗+AI卡）与内部决策流融合，真实接口数据。 */
export default function DashboardPage() {
  const home = useApi(() => api.get('/radar/home', { stage: 'final' }), [])
  const pub = useApi(() => api.get('/public/overview'), [])
  const hist = useApi(() => api.get('/radar/history', { days: 10 }), [])
  const d = home.data, m = d?.market || {}, s = d?.stats || {}, watch = d?.watch || []
  const breadth = pub.data?.market?.breadth || {}, senti = pub.data?.market?.sentiment || {}
  const items = hist.data?.items || []
  if (home.loading && !d) return <Spinner label="正在加载今日雷达…" />

  const funnel = [
    { label: '评分池扫描', value: s.scanned_cnt, desc: '硬过滤后逐只六维评分', color: 'from-sky-500 to-sky-400' },
    { label: '初筛通过', value: s.prefiltered_cnt, desc: '流动性与形态初筛', color: 'from-cyan-500 to-teal-400' },
    { label: '合格候选', value: s.qualified_cnt, desc: '六维评分达标', color: 'from-amber-500 to-orange-400' },
    { label: '进入观察池', value: s.watch_cnt ?? watch.length, desc: '只留最强的几只', color: 'from-rose-500 to-rose-400' },
  ].filter((f) => f.value != null)
  const maxFunnel = Math.max(1, ...funnel.map((f) => f.value))
  const maxHist = Math.max(0.01, ...items.map((it) => Math.abs(Number(it.avg_d1) || 0)))

  return (
    <div className="space-y-5">
      <PageHero kind="dashboard" />
      {/* Hero：今日结论 + 漏斗 */}
      <div className="relative overflow-hidden rounded-3xl border border-white/10 bg-gradient-to-b from-white/[0.06] to-white/[0.02] p-6 sm:p-8">
        <div className="pointer-events-none absolute -top-24 right-0 size-72 rounded-full bg-brand-500/20 blur-3xl" />
        <div className="relative">
          <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-rose-400/30 bg-rose-500/10 px-3 py-1 text-xs font-medium text-rose-300">
            <span className="relative flex size-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose-400 opacity-60" />
              <span className="relative inline-flex size-2 rounded-full bg-rose-400" />
            </span>
            {d?.trade_date || ''} · 1–3 日短线强势股雷达
          </div>
          <h1 className="max-w-3xl text-3xl font-extrabold leading-tight sm:text-4xl">
            市场{m.state || '—'}{m.score !== undefined ? ` ${num(m.score)} 分` : ''}，
            <span className="bg-gradient-to-r from-amber-300 to-rose-400 bg-clip-text text-transparent">
              观察池只留 {watch.length} 只
            </span>
          </h1>
          {m.position_advice ? <p className="mt-3 max-w-2xl text-sm leading-relaxed text-slate-300 sm:text-base">{m.position_advice}</p> : null}

          <div className="mt-6 grid gap-6 lg:grid-cols-[1.5fr_1fr]">
            <div className="space-y-2.5">
              {funnel.map((f, idx) => (
                <div key={f.label} className="flex items-center gap-3">
                  <div className="w-20 shrink-0 text-right text-xs text-slate-400 sm:w-24 sm:text-sm">{f.label}</div>
                  <div className="relative h-11 flex-1">
                    <div
                      className={`grow-bar flex h-full items-center rounded-lg bg-gradient-to-r ${f.color} px-3`}
                      style={{ width: `${Math.max(16, Math.sqrt(f.value / maxFunnel) * 100)}%`, animationDelay: `${idx * 0.12}s` }}
                    >
                      <span className="text-lg font-extrabold tabular-nums text-white drop-shadow sm:text-xl">{num(f.value)}</span>
                    </div>
                  </div>
                  <div className="hidden w-36 shrink-0 text-xs text-slate-500 md:block">
                    {idx > 0 && funnel[idx - 1].value ? `淘汰 ${((1 - f.value / funnel[idx - 1].value) * 100).toFixed(0)}% · ` : ''}{f.desc}
                  </div>
                </div>
              ))}
              <Link to="/strategy" className="inline-block pt-1 text-xs font-medium text-brand-300 hover:text-brand-200">进入短线雷达看完整筛选 → · 沪深两市口径，不含北交所</Link>
            </div>
            <div className="grid grid-cols-2 gap-3 self-start">
              {[
                ['市场状态判定', m.state || '—', m.score !== undefined ? `环境分 ${num(m.score)} / 100` : '', 'text-amber-300'],
                ['今日市场情绪', senti.score !== undefined ? num(senti.score, 1) : '—', `${senti.level || ''} · 涨停 ${num(breadth.limit_up)} / 跌停 ${num(breadth.limit_down)}`, 'text-slate-50'],
                ['封板率', breadth.seal_rate !== undefined ? `${num(breadth.seal_rate, 1)}%` : '—', `炸板 ${num(breadth.broken)} 只`, 'text-slate-50'],
                ['成交额', breadth.amount ? `${num(breadth.amount / 1e8)} 亿` : '—', '沪深两市合计', 'text-slate-50'],
              ].map(([k, v, sub, cls]) => (
                <div key={k} className="rounded-2xl bg-white/5 p-4">
                  <div className="text-xs text-slate-400">{k}</div>
                  <div className={`mt-1 text-2xl font-extrabold tabular-nums ${cls}`}>{v}</div>
                  <div className="text-xs text-slate-400">{sub}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* 观察池真实名单 */}
      <Section title="今日观察池" sub="点击标的看个股分析与 AI 会诊">
        <div className="overflow-x-auto">
          {watch.length ? (
            <table className="w-full min-w-[720px] text-[13px]">
              <thead><tr className="border-b border-white/10 text-left text-[11px] text-slate-500">
                {['#', '标的', '收盘 / 涨跌', '评级 / 评分', '模型', '观察区间', '失效位'].map((h) => <th key={h} className="px-3 py-2.5 font-medium">{h}</th>)}
              </tr></thead>
              <tbody>{watch.map((it) => (
                <tr key={it.ts_code} className="border-b border-white/5 transition-colors last:border-0 hover:bg-white/[0.04]">
                  <td className="px-3 py-3 tabular-nums text-slate-500">{it.rank}</td>
                  <td className="px-3 py-3">
                    <Link to={`/stock-analysis/${it.ts_code}`} className="font-semibold text-slate-50 hover:text-brand-300">{it.name}</Link>
                    <span className="ml-2 text-[11px] text-slate-500">{it.ts_code}{it.industry ? ` · ${it.industry}` : ''}</span>
                  </td>
                  <td className="px-3 py-3 tabular-nums">{num(it.close, 2)} <span className={tone(it.pct_chg)}>{pct(it.pct_chg)}</span></td>
                  <td className="px-3 py-3 tabular-nums"><span className="rounded-md bg-rose-500/15 px-1.5 py-0.5 font-bold text-rose-300">{it.grade || '—'}</span> <span className="text-slate-300">{num(it.score, 1)}</span></td>
                  <td className="px-3 py-3 text-slate-400">{it.model}{it.model_label ? ` ${String(it.model_label).replace(/型$/, '')}` : ''}</td>
                  <td className="px-3 py-3 tabular-nums text-slate-400">{num(it.obs_low, 2)} ~ {num(it.obs_high, 2)}</td>
                  <td className="px-3 py-3 tabular-nums text-emerald-400">{num(it.invalidation, 2)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p className="py-10 text-center text-sm text-slate-500">当日暂无满足条件的观察标的，宁缺毋滥。</p>}
        </div>
      </Section>

      {/* AI 三卡 */}
      <div className="grid gap-5 md:grid-cols-3">
        {[
          ['AI 多 Agent 会诊', '技术 / 信息 / 风险三角色 + 综合结论', '点观察池任意标的，六维拆解与多角色结论一页看全。', watch[0] ? `/stock-analysis/${watch[0].ts_code}` : '/strategy'],
          ['AI 量价推演', '三种情景 + 失效信号', '强势延续、回踩确认、失效退出，触发条件写在明处。', '/strategy'],
          ['AI 每日复盘', '情绪 · 涨跌停 · 封板率 · 雷达判定', `今日情绪 ${senti.score !== undefined ? num(senti.score, 1) : '—'}（${senti.level || '—'}），涨停 ${num(breadth.limit_up)} / 跌停 ${num(breadth.limit_down)}，市场判定「${m.state || '—'}」。`, '/review'],
        ].map(([t, sub, desc, to]) => (
          <Link key={t} to={to} className="glass group rounded-3xl p-5 transition-all hover:border-brand-400/40 hover:bg-white/[0.05]">
            <h3 className="text-base font-bold text-slate-50">{t}</h3>
            <p className="mt-0.5 text-xs text-amber-300/90">{sub}</p>
            <p className="mt-2.5 text-sm leading-relaxed text-slate-400">{desc}</p>
            <span className="mt-3 inline-block text-xs font-medium text-brand-300 group-hover:text-brand-200">打开 →</span>
          </Link>
        ))}
      </div>

      {/* 事后留痕 */}
      <Section title="事后留痕" sub="近 10 个交易日 · 涨跌都公布" action={<Link className="text-xs font-medium text-brand-300 hover:text-brand-200" to="/review">每日复盘 →</Link>}>
        {items.length ? (
          <>
            <div className="flex h-28 items-end gap-2">
              {items.map((it) => {
                const v = Number(it.avg_d1) || 0
                return (
                  <div key={it.trade_date} className="flex flex-1 flex-col items-center gap-1.5" title={`${it.trade_date} 首个可卖日均收益 ${it.avg_d1 == null ? '待回填' : pct(it.avg_d1 * 100)}`}>
                    <span className={`text-[10px] tabular-nums ${tone(it.avg_d1)}`}>{it.avg_d1 == null ? '—' : pct(it.avg_d1 * 100)}</span>
                    <div className={`w-full max-w-10 rounded-t-md bg-gradient-to-t ${v >= 0 ? 'from-rose-600/70 to-rose-400' : 'from-emerald-600/70 to-emerald-400'}`}
                      style={{ height: `${Math.max(6, (Math.abs(v) / maxHist) * 72)}px` }} />
                    <span className="text-[10px] tabular-nums text-slate-500">{String(it.trade_date).slice(5)}</span>
                  </div>
                )
              })}
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[560px] text-[13px]">
                <thead><tr className="border-b border-white/10 text-left text-[11px] text-slate-500">
                  {['日期', '市场状态', '观察池', '首个可卖日均收益', '胜率'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}
                </tr></thead>
                <tbody>{items.map((it) => (
                  <tr key={it.trade_date} className="border-b border-white/5 last:border-0 hover:bg-white/[0.03]">
                    <td className="px-3 py-2 tabular-nums">{it.trade_date}</td>
                    <td className="px-3 py-2 text-slate-400">{it.market_state || '—'}</td>
                    <td className="px-3 py-2 tabular-nums">{num(it.watch_n ?? it.watch_cnt)}</td>
                    <td className={`px-3 py-2 tabular-nums ${tone(it.avg_d1)}`}>{it.avg_d1 == null ? '待回填' : pct(it.avg_d1 * 100)}</td>
                    <td className="px-3 py-2 tabular-nums">{it.win1 == null ? '—' : `${num(it.win1 * 100)}%`}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </>
        ) : <p className="py-10 text-center text-sm text-slate-500">暂无历史记录。</p>}
        <p className="mt-3 text-[11px] text-slate-500">观察区间 / 失效位为结构参考，不构成投资建议。</p>
      </Section>
    </div>
  )
}
