/**
 * 六策略漏斗（/funnel）：原 GitHub Pages funnel.html 的平台原生版。
 * 数据走后端 /recommend/funnel 结构化解析（真实报告、日期明示），
 * 深色玻璃风格与全站一致；Pages 版保留为数据源与原版报告入口。
 */
import React, { useMemo, useState } from 'react'
import PageHero from '../components/pageHero.jsx'
import { useNavigate } from 'react-router-dom'
import { AsyncBlock, Badge, Card, PageShell, SectionHeader, Select, StatTile, Tabs } from '../components/ui.jsx'
import { api, useApi } from '../lib/api.js'

const num = (v) => {
  const n = Number(String(v ?? '').replace(/[^0-9.]/g, ''))
  return Number.isFinite(n) ? n : null
}

function StepsFunnel({ steps }) {
  const vals = steps.map((s) => num(s.pass)).filter((v) => v !== null)
  const max = Math.max(1, ...vals)
  if (!steps.length) return <p className="text-sm text-slate-400">暂无漏斗步骤数据</p>
  return (
    <div className="space-y-2">
      {steps.map((s, i) => {
        const v = num(s.pass)
        const w = v === null ? 4 : Math.max(4, Math.sqrt(v / max) * 100)
        return (
          <div key={i} className="grid grid-cols-[110px_1fr_auto] items-center gap-3 max-sm:grid-cols-[84px_1fr_auto]">
            <div className="truncate text-[13px] text-slate-300" title={s.name}>{s.name}</div>
            <div className="h-6 overflow-hidden rounded-md bg-white/5">
              <div className="flex h-full items-center rounded-md bg-gradient-to-r from-sky-500/70 to-violet-500/70 px-2 text-xs font-semibold text-white transition-all"
                style={{ width: `${w}%` }}>{s.pass || '—'}</div>
            </div>
            <div className="text-xs text-slate-500">{s.eliminated ? `淘汰 ${s.eliminated}` : ''}</div>
            {s.rule ? <div className="col-span-3 -mt-1 pl-[122px] text-xs text-slate-500 max-sm:pl-0">{s.rule}</div> : null}
          </div>
        )
      })}
    </div>
  )
}

function CandidateCard({ c, onOpen }) {
  return (
    <button onClick={() => onOpen(c.code)} className="glass w-full rounded-xl p-3 text-left transition hover:border-sky-400/40">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-semibold text-slate-100">{c.name || c.code}</span>
        <span className="text-xs text-slate-400">{c.code}</span>
      </div>
      {c.score ? <div className="mt-1 text-sm font-bold text-rose-300">{c.score}</div> : null}
      <div className="mt-2 grid grid-cols-3 gap-1 text-center text-xs">
        {[['入场', c.entry], ['止损', c.stop], ['目标', c.target]].map(([k, v]) => (
          <div key={k} className="rounded-md bg-white/5 py-1">
            <div className="text-slate-500">{k}</div><div className="font-medium text-slate-200">{v || '—'}</div>
          </div>
        ))}
      </div>
      {(c.tags?.length || c.path || c.source) ? (
        <div className="mt-2 flex flex-wrap gap-1">
          {c.path ? <Badge tone="blue">{c.path}</Badge> : null}
          {c.source ? <Badge>{c.source}</Badge> : null}
          {(c.tags || []).slice(0, 4).map((t) => <Badge key={t}>{t}</Badge>)}
        </div>
      ) : null}
    </button>
  )
}

export default function FunnelPage() {
  const navigate = useNavigate()
  const [date, setDate] = useState('')
  const [tab, setTab] = useState('all')
  const [q, setQ] = useState('')
  const datesQ = useApi(() => api.get('/recommend/dates'), [])
  const dataQ = useApi(() => api.get('/recommend/funnel', date ? { date } : {}), [date])
  const d = dataQ.data
  const strategies = d?.strategies || []
  const shown = useMemo(() => strategies.filter((s) => tab === 'all' || s.id === tab), [strategies, tab])
  const totalCand = strategies.reduce((a, s) => a + (s.candidate_count || 0), 0)
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })
  const isToday = d?.report_date === today

  return (
    <PageShell title="六策略漏斗" subtitle="八步隔夜 · 七步漏斗 · LLM多源 · 主升浪 · 回调买入 · 杨永兴版，同日横向对比"
      actions={(
        <div className="flex items-center gap-2">
          <Select value={date} onChange={setDate}
            options={[{ value: '', label: `最新报告${datesQ.data?.latest ? `（${datesQ.data.latest}）` : ''}` },
              ...(datesQ.data?.dates || []).slice().reverse().map((x) => ({ value: x, label: x }))]} />
          {d?.html_url ? <a className="text-sm text-sky-300 hover:underline" href={d.html_url} target="_blank" rel="noreferrer">原版报告 ↗</a> : null}
        </div>
      )}>
      <PageHero kind="funnel" />
      <AsyncBlock loading={dataQ.loading} error={dataQ.error} onRetry={dataQ.reload} empty={!d} emptyText="漏斗报告暂不可用">
        {d ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <StatTile label="报告日期" value={d.report_date || '—'} sub={isToday ? '今日报告' : '非今日，最新一期'} />
              <StatTile label="生成时间" value={(d.generated_at || '—').slice(11, 16) || '—'} sub={d.generated_at || ''} />
              <StatTile label="策略数" value={strategies.length} sub="同日横向对比" />
              <StatTile label="候选总数" value={totalCand} sub="各策略入选合计" />
            </div>
            {(d.banners || []).map((b, i) => <div key={i} className="rounded-xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-200">{b}</div>)}
            <div className="flex flex-wrap items-center gap-3">
              <Tabs value={tab} onChange={setTab} tabs={[{ value: 'all', label: '全部策略' },
                ...strategies.map((s) => ({ value: s.id, label: s.name.replace(/^[^\u4e00-\u9fa5]+/, '').slice(0, 10) }))]} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜代码/名称"
                className="ml-auto w-44 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-sm text-slate-200 outline-none focus:border-sky-400/50" />
            </div>
            {shown.map((s) => {
              const cands = (s.candidates || []).filter((c) => !q || c.code.includes(q) || (c.name || '').includes(q))
              return (
                <Card key={s.id} className="p-4">
                  <SectionHeader title={s.name} subtitle={s.updated ? `更新 ${s.updated}` : ''}
                    badge={<Badge tone={s.candidate_count ? 'rose' : 'slate'}>{s.candidate_count} 只候选</Badge>} />
                  {s.status === 'not_generated' ? <p className="mb-3 text-sm text-amber-300">该策略本期未生成，不以旧候选冒充。</p> : null}
                  {s.status === 'no_candidates' ? <p className="mb-3 text-sm text-slate-400">本期扫描无候选。</p> : null}
                  <div className="grid gap-5 lg:grid-cols-2">
                    <div><div className="mb-2 text-sm font-medium text-slate-300">筛选漏斗</div><StepsFunnel steps={s.steps || []} />
                      {(s.notes || []).map((n, i) => <p key={i} className="mt-2 text-xs text-slate-500">{n}</p>)}</div>
                    <div>
                      <div className="mb-2 text-sm font-medium text-slate-300">入选候选（点开个股分析）</div>
                      {cands.length ? (
                        <div className="grid gap-2 sm:grid-cols-2">
                          {cands.map((c) => <CandidateCard key={c.code} c={c} onOpen={(code) => navigate(`/stock-analysis/${code}`)} />)}
                        </div>
                      ) : <p className="text-sm text-slate-400">{q ? '无匹配候选' : '暂无候选'}</p>}
                    </div>
                  </div>
                  {s.backtest?.length ? (
                    <div className="mt-4 overflow-x-auto">
                      <table className="w-full text-left text-xs text-slate-300">
                        <thead><tr>{Object.keys(s.backtest[0]).map((h) => <th key={h} className="border-b border-white/10 px-2 py-1.5 text-slate-400">{h}</th>)}</tr></thead>
                        <tbody>{s.backtest.map((r, i) => <tr key={i}>{Object.values(r).map((v, j) => <td key={j} className="border-b border-white/5 px-2 py-1.5">{v}</td>)}</tr>)}</tbody>
                      </table>
                    </div>
                  ) : null}
                </Card>
              )
            })}
            <p className="text-xs text-slate-500">数据来源：每日策略流水线生成的漏斗报告（{d.source}），报告日 {d.report_date || '—'}；非今日数据已如实标注。仅供数据辅助分析，不构成投资建议。</p>
          </div>
        ) : null}
      </AsyncBlock>
    </PageShell>
  )
}
