import React, { useEffect, useState } from 'react'
import { Badge, Button, Card, SectionHeader } from './ui.jsx'
import { api, useApi } from '../lib/api.js'
import { fmtNum, fmtPct } from '../lib/format.js'

/**
 * AI 会诊大屏卡：少文字、全动画条，详情下钻。
 * - 规则会诊（技术35/信息25/风险20/技能20）是唯一计分口径；
 * - 融合解读：雷达六维 + 博主共振权重（仅聚合）+ 资金流估算（明示）+ 情绪；
 * - 多模型交叉会诊按需触发（llm=1），分歧逐模型标注，失败降级明示；
 * - 证据链/事后归因折叠下钻，每条带字段与时间戳。
 */
const SIGNAL = {
  buy: { label: '偏多', tone: 'rose', bar: 'bg-rose-500' },
  hold: { label: '中性', tone: 'slate', bar: 'bg-slate-400' },
  sell: { label: '偏空', tone: 'emerald', bar: 'bg-emerald-500' },
}
const DECISION = {
  buy: { label: '买入观察', tone: 'rose' },
  hold: { label: '观望', tone: 'amber' },
  sell: { label: '减仓', tone: 'emerald' },
}
const STANCE = {
  bullish: { label: '偏多', tone: 'rose' },
  neutral: { label: '中性', tone: 'slate' },
  bearish: { label: '偏空', tone: 'emerald' },
}

function Bar({ pct, className = 'bg-brand-500' }) {
  const [w, setW] = useState(0)
  const target = Math.max(0, Math.min(100, pct || 0))
  useEffect(() => {
    const id = requestAnimationFrame(() => setW(target))
    return () => cancelAnimationFrame(id)
  }, [target])
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/70 dark:bg-slate-700/60">
      <div className={`h-full rounded-full transition-all duration-700 ease-out ${className}`} style={{ width: `${w}%` }} />
    </div>
  )
}

function yi(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—'
  return `${(Number(v) / 1e8).toFixed(2)}亿`
}

function AgentTile({ a }) {
  const s = SIGNAL[a.signal] || SIGNAL.hold
  return (
    <div className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">{a.label}</p>
        <Badge tone={s.tone}>{s.label}</Badge>
      </div>
      <div className="mt-2"><Bar pct={a.score} className={s.bar} /></div>
      <p className="mt-1 text-[14px] text-slate-400">
        分 {fmtNum(a.score, 0)} · 置信度 {Math.round((a.confidence || 0) * 100)}%
      </p>
      <p className="mt-1 line-clamp-2 text-[14px] leading-6 text-slate-500 dark:text-slate-400">
        {(a.reasons || []).join(' · ')}
      </p>
    </div>
  )
}

function FusionPanel({ fusion }) {
  if (!fusion) return null
  const radar = fusion.radar
  const reso = fusion.blogger_resonance || {}
  const flow = fusion.money_flow || {}
  const senti = fusion.sentiment || {}
  const resoMax = Math.max(reso.buy_weight || 0, reso.sell_weight || 0, 0.01)
  const flowMax = Math.max(flow.in_amount || 0, flow.out_amount || 0, 1)
  return (
    <div className="mt-3">
      <p className="rounded-lg bg-brand-50 px-3 py-2 text-sm font-medium leading-6 text-brand-800 dark:bg-brand-500/10 dark:text-brand-200">
        {fusion.one_liner}
      </p>
      <p className="mt-1 text-[13px] text-slate-400">{fusion.one_liner_basis}</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
          <p className="text-[14px] text-slate-400">雷达六维 {radar ? `· ${radar.trade_date}` : ''}</p>
          {radar ? (
            <>
              <p className="mt-0.5 text-lg font-bold tabular-nums text-slate-800 dark:text-slate-100">
                {fmtNum(radar.score, 1)} <span className="text-xs font-semibold text-brand-500">{radar.grade}级</span>
              </p>
              <div className="mt-1 space-y-1">
                {(radar.dims || []).map((d) => (
                  <div key={d.key} className="flex items-center gap-1.5" title={d.detail || ''}>
                    <span className="w-14 shrink-0 text-[13px] text-slate-400">{d.label}</span>
                    <Bar pct={d.max ? (d.score / d.max) * 100 : 0} />
                    <span className="w-10 shrink-0 text-right text-[13px] tabular-nums text-slate-400">
                      {fmtNum(d.score, 1)}/{d.max}
                    </span>
                  </div>
                ))}
              </div>
            </>
          ) : <p className="mt-1 text-[14px] text-slate-400">暂无雷达快照（未进候选池）</p>}
        </div>

        <div className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
          <p className="text-[14px] text-slate-400">博主共振权重（审计权重·仅聚合）</p>
          {reso.actions ? (
            <>
              <div className="mt-2 space-y-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="w-8 text-[13px] text-rose-500">买入</span>
                  <Bar pct={((reso.buy_weight || 0) / resoMax) * 100} className="bg-rose-500" />
                  <span className="text-[14px] tabular-nums">{reso.buy_weight}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="w-8 text-[13px] text-emerald-500">卖出</span>
                  <Bar pct={((reso.sell_weight || 0) / resoMax) * 100} className="bg-emerald-500" />
                  <span className="text-[14px] tabular-nums">{reso.sell_weight}</span>
                </div>
              </div>
              <p className="mt-1.5 text-[13px] leading-6 text-slate-400">
                {reso.actions} 条动作 · 事前 {reso.timing?.pre || 0} / 盘中 {reso.timing?.intraday || 0} / 盘后晒单 {reso.timing?.postclose || 0}
              </p>
            </>
          ) : <p className="mt-1 text-[14px] text-slate-400">{reso.note}</p>}
        </div>

        <div className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
          <p className="text-[14px] text-slate-400">主力资金（新浪算法估算）</p>
          {flow.available ? (
            <>
              <p className={`mt-0.5 text-lg font-bold tabular-nums ${flow.net_inflow >= 0 ? 'text-rose-500' : 'text-emerald-500'}`}>
                {flow.net_inflow >= 0 ? '净流入 ' : '净流出 '}{yi(Math.abs(flow.net_inflow || 0))}
              </p>
              <div className="mt-1 space-y-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="w-8 text-[13px] text-rose-500">流入</span>
                  <Bar pct={((flow.in_amount || 0) / flowMax) * 100} className="bg-rose-400" />
                  <span className="text-[13px] tabular-nums text-slate-400">{yi(flow.in_amount)}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="w-8 text-[13px] text-emerald-500">流出</span>
                  <Bar pct={((flow.out_amount || 0) / flowMax) * 100} className="bg-emerald-400" />
                  <span className="text-[13px] tabular-nums text-slate-400">{yi(flow.out_amount)}</span>
                </div>
              </div>
            </>
          ) : <p className="mt-1 text-[14px] text-slate-400">{flow.note}</p>}
          <p className="mt-1 text-[13px] text-slate-400">估算口径，非真实账户数据</p>
        </div>

        <div className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
          <p className="text-[14px] text-slate-400">市场情绪 {senti.trade_date || ''}</p>
          {senti.available ? (
            <>
              <p className="mt-0.5 text-lg font-bold tabular-nums text-slate-800 dark:text-slate-100">
                {fmtNum(senti.score, 1)} <span className="text-xs font-semibold text-amber-500">{senti.level}</span>
              </p>
              <div className="mt-1"><Bar pct={senti.score} className="bg-amber-500" /></div>
              <p className="mt-1.5 line-clamp-2 text-[13px] leading-6 text-slate-400">{senti.hint}</p>
            </>
          ) : <p className="mt-1 text-[14px] text-slate-400">{senti.note}</p>}
        </div>
      </div>
    </div>
  )
}

function MultiModelPanel({ symbol, llmStatus }) {
  const [state, setState] = useState({ loading: false, data: null, error: null })
  const configured = llmStatus?.configured_count || 0
  async function run() {
    setState({ loading: true, data: null, error: null })
    try {
      const d = await api.get(`/stock-analysis/${encodeURIComponent(symbol)}/research`, { llm: 1 })
      setState({ loading: false, data: d.multi_model, error: null })
    } catch (e) {
      setState({ loading: false, data: null, error: '多模型会诊请求失败，已降级为上方规则会诊' })
    }
  }
  const mm = state.data
  return (
    <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[16px] font-semibold text-slate-500 dark:text-slate-400">
          多模型交叉会诊（免费 API · 只验证不改分）
          <span className="ml-2 font-normal text-slate-400">
            {configured
              ? (llmStatus.providers || []).map((p) => `${p.label}${p.configured ? '✓' : '未配置'}`).join(' · ')
              : '未配置 Key，触发后将明示降级'}
          </span>
        </p>
        <Button onClick={run} disabled={state.loading}>
          {state.loading ? '多模型会诊中…' : mm ? '重新会诊' : '启动多模型会诊'}
        </Button>
      </div>
      {state.error ? <p className="mt-2 text-[14px] text-amber-500">{state.error}</p> : null}
      {mm ? (
        <div className="mt-2">
          {mm.consensus ? (
            <p className={`text-[16px] font-medium ${mm.consensus.disagreement ? 'text-amber-500' : 'text-emerald-500'}`}>
              {mm.consensus.disagreement ? '⚠ 存在分歧：' : '✓ 方向一致：'}
              偏多 {mm.consensus.counts.bullish} / 中性 {mm.consensus.counts.neutral} / 偏空 {mm.consensus.counts.bearish}
              ，与规则结论一致 {mm.consensus.agree_with_rule}/{mm.consensus.ok_models}。{mm.consensus.note}
            </p>
          ) : null}
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            {(mm.models || []).map((m) => {
              const st = STANCE[m.stance]
              return (
                <div key={m.provider} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">{m.label}</p>
                    {m.status === 'ok' && st
                      ? <Badge tone={st.tone}>{st.label} {m.confidence}</Badge>
                      : <Badge tone="amber">降级</Badge>}
                  </div>
                  <p className="mt-0.5 truncate text-[13px] text-slate-400" title={m.actual_model || m.model}>
                    {m.actual_model || m.model}{m.latency_ms ? ` · ${(m.latency_ms / 1000).toFixed(1)}s` : ''}
                  </p>
                  {m.status === 'ok' ? (
                    <>
                      <p className="mt-1.5 text-[16px] leading-7 text-slate-600 dark:text-slate-300">{m.one_liner}</p>
                      {(m.key_points || []).map((k, i) => (
                        <p key={i} className="mt-0.5 text-[14px] leading-6 text-slate-400">· {k}</p>
                      ))}
                      {(m.risks || []).map((k, i) => (
                        <p key={`r${i}`} className="mt-0.5 text-[14px] leading-6 text-amber-500">风险：{k}</p>
                      ))}
                    </>
                  ) : <p className="mt-1.5 text-[14px] leading-6 text-amber-500">{m.error}</p>}
                </div>
              )
            })}
          </div>
          {(mm.degraded_reasons || []).length ? (
            <p className="mt-2 text-[14px] text-amber-500">降级明示：{mm.degraded_reasons.join('；')}</p>
          ) : null}
          <p className="mt-1 text-[13px] text-slate-400">{mm.note}{mm.cache ? ` · 缓存 ${mm.cache}` : ''}</p>
        </div>
      ) : null}
    </div>
  )
}

function DrillDown({ d }) {
  const chain = d.evidence_chain || []
  const attr = d.attribution || {}
  return (
    <div className="mt-3 space-y-2">
      <details className="rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-700">
        <summary className="cursor-pointer text-[16px] font-semibold text-slate-500 dark:text-slate-400">
          证据链（每条结论的字段与时间戳）· {chain.length} 条
        </summary>
        <ul className="mt-2 space-y-1.5">
          {chain.map((c, i) => (
            <li key={i} className="text-[14px] leading-6 text-slate-500 dark:text-slate-400">
              <span className="font-semibold text-slate-600 dark:text-slate-300">{c.claim}</span>
              {' — '}{c.value}
              <span className="text-slate-400">（{c.field} · {c.as_of || '时间未知'} · {c.source}）</span>
            </li>
          ))}
        </ul>
      </details>
      <details className="rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-700">
        <summary className="cursor-pointer text-[16px] font-semibold text-slate-500 dark:text-slate-400">
          事后复盘归因（事前雷达评分 vs 实际收益）
          {attr.summary ? ` · 近 ${attr.summary.n} 次可入场，T+3 胜率 ${Math.round(attr.summary.win3 * 100)}%，均收益 ${fmtPct(attr.summary.avg_d3_ret * 100, 2)}` : ''}
        </summary>
        {attr.note ? <p className="mt-2 text-[14px] text-slate-400">{attr.note}</p> : null}
        <ul className="mt-2 space-y-1.5">
          {(attr.items || []).map((it, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-x-2 text-[14px] leading-6 text-slate-500 dark:text-slate-400">
              <span className="tabular-nums">{it.trade_date}</span>
              <span>评分 {fmtNum(it.score, 1)}（{it.grade}级）</span>
              <span className={it.d3_ret === null || it.d3_ret === undefined ? '' : it.d3_ret >= 0 ? 'text-rose-500' : 'text-emerald-500'}>
                T+3 {it.d3_ret === null || it.d3_ret === undefined ? '未到期' : fmtPct(it.d3_ret * 100, 2)}
              </span>
              <span className="text-slate-400">{(it.tags || []).join('；')}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-[13px] text-slate-400">{attr.basis}{attr.summary ? `；${attr.summary.note}` : ''}</p>
      </details>
    </div>
  )
}

export default function AgentResearchCard({ symbol }) {
  const q = useApi(() => api.get(`/stock-analysis/${encodeURIComponent(symbol)}/research`), [symbol])
  if (!symbol) return null
  if (q.loading && !q.data) {
    return (
      <Card>
        <SectionHeader title="AI 多 Agent 会诊" subtitle="技术面 / 信息面 / 风险面 / 策略技能 / 决策" />
        <p className="mt-3 text-xs text-slate-400">会诊中…</p>
      </Card>
    )
  }
  if (!q.data) return null
  const d = q.data
  const dec = DECISION[d.decision?.type] || DECISION.hold
  const flags = d.risk_flags || []
  return (
    <Card>
      <SectionHeader
        title="AI 多 Agent 会诊"
        subtitle="技术 35% · 信息 25% · 风险 20% · 技能 20% · 规则可解释"
        badge={<Badge tone={dec.tone}>{dec.label}</Badge>}
      />
      <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-[14px] text-slate-400">综合评分</p>
          <p className={`mt-1 text-2xl font-bold tabular-nums ${d.decision?.score >= 60 ? 'text-rose-500' : d.decision?.score <= 40 ? 'text-emerald-500' : 'text-amber-500'}`}>
            {fmtNum(d.decision?.score, 1)}
          </p>
          <div className="mt-1.5"><Bar pct={d.decision?.score} className={d.decision?.score >= 60 ? 'bg-rose-500' : d.decision?.score <= 40 ? 'bg-emerald-500' : 'bg-amber-500'} /></div>
          <p className="mt-1 text-[14px] text-slate-400">置信度 {d.decision?.confidence || '—'}{d.decision?.disagreement ? ' · Agent 间有分歧' : ''}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-[14px] text-slate-400">操作建议</p>
          <p className="mt-1 text-sm font-semibold text-slate-700 dark:text-slate-200">{d.decision?.advice || '—'}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-[14px] text-slate-400">目标 / 止损</p>
          <p className="mt-1 text-sm font-semibold tabular-nums text-rose-500">{fmtNum(d.decision?.target, 2)}</p>
          <p className="text-[14px] tabular-nums text-emerald-500">止损 {fmtNum(d.decision?.stop, 2)}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
          <p className="text-[14px] text-slate-400">{d.decision?.veto ? '风险否决' : '推演强度分（非概率）'}</p>
          <p className="mt-1 text-sm font-semibold tabular-nums text-brand-500">{d.decision?.veto ? '已否决' : `${d.decision?.strength_score ?? d.decision?.probability ?? '—'}`}</p>
          {!d.decision?.veto ? <div className="mt-1.5"><Bar pct={d.decision?.strength_score ?? d.decision?.probability} /></div> : null}
        </div>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        {(d.agents || []).map((a) => <AgentTile key={a.agent} a={a} />)}
      </div>

      <FusionPanel fusion={d.fusion} />
      <MultiModelPanel symbol={symbol} llmStatus={d.llm_status} />

      <div className="mt-3 grid gap-3 xl:grid-cols-2">
        <div>
          <p className="text-[16px] font-semibold text-slate-500 dark:text-slate-400">策略技能</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {(d.skills || []).filter((s) => s.matched).map((s) => (
              <span key={s.skill} className="rounded-full bg-brand-50 px-2 py-1 text-[14px] text-brand-700 dark:bg-brand-500/10 dark:text-brand-300">
                {s.name}
              </span>
            ))}
            {!(d.skills || []).some((s) => s.matched) ? <span className="text-[14px] text-slate-400">没有匹配的策略技能</span> : null}
          </div>
        </div>
        <div>
          <p className="text-[16px] font-semibold text-slate-500 dark:text-slate-400">风险标记</p>
          <div className="mt-1.5 space-y-1">
            {flags.length ? flags.slice(0, 5).map((f, i) => (
              <p key={i} className={`text-[14px] ${f.severity === 'high' ? 'text-rose-500' : 'text-amber-500'}`}>
                [{f.category}] {f.description}
              </p>
            )) : <p className="text-[14px] text-emerald-500">未发现高优先级风险</p>}
          </div>
        </div>
      </div>

      <DrillDown d={d} />
      {d.data_limitations?.length ? (
        <p className="mt-2 text-[14px] text-amber-500">数据限制：{d.data_limitations.join('；')}</p>
      ) : null}
      <p className="mt-2 text-[13px] text-slate-400">{d.disclaimer} · 生成于 {d.generated_at}</p>
    </Card>
  )
}
