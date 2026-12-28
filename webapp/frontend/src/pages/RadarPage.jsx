/**
 * 短线爆发雷达（/strategy）—— 1~3 日强势股作战面板。
 *
 * 四层漏斗在一页内呈现：
 *   第一层 市场情绪过滤（市场状态 / 情绪分 / 风险等级 / 仓位建议）
 *   第二层 短线机会发现（21 个有效策略信号 + 11 个不参与策略的说明）
 *   第三层 100 分综合评分（六维拆解 + 风险扣分 → S/A/B/C 评级）
 *   第四层 观察价与风险（突破型 / 趋势回踩型 / 放量启动型）
 *
 * 另含：历史跟踪（次日/3 日真实表现）、历史回测（单策略 / 组合 / 分数分层）、策略池。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react'
import PageHero from '../components/pageHero.jsx'
import BackfillPanel from '../components/BackfillPanel.jsx'
import { Link } from 'react-router-dom'
import {
  AsyncBlock,
  Badge,
  Button,
  Card,
  EmptyState,
  PageShell,
  SectionHeader,
  Select,
  Spinner,
  StatTile,
  Tabs,
  TextLink,
} from '../components/ui.jsx'
import { api, useApi } from '../lib/api.js'
import { fmtAmount, fmtDateTime, fmtNum, fmtPct, pctTone, ratioPct } from '../lib/format.js'
import { toast } from '../lib/toast.jsx'

const STAGE_OPTIONS = [
  { value: 'auto', label: '最新（盘中今日 / 收盘定稿）' },
  { value: 'final', label: '收盘定稿（15:00 后）' },
  { value: 'confirm', label: '盘前确认（14:50-15:00）' },
  { value: 'pre', label: '盘中初筛（14:30-14:50）' },
]

const STATE_TONE = { 偏强: 'rose', 震荡: 'amber', 偏弱: 'emerald', 退潮: 'blue' }
const GRADE_TONE = { S: 'rose', A: 'amber', B: 'blue', C: 'slate', D: 'slate' }
const RISK_TONE = { 高: 'rose', 中: 'amber', 低: 'emerald' }
const MODEL_TONE = { A: 'blue', B: 'emerald', C: 'amber' }
const LEVEL_TONE = { high: 'rose', medium: 'amber', low: 'slate' }

const scoreTone = (v) => {
  const n = Number(v)
  if (n >= 85) return 'text-rose-600 dark:text-rose-400'
  if (n >= 75) return 'text-amber-600 dark:text-amber-400'
  if (n >= 65) return 'text-brand-600 dark:text-brand-400'
  return 'text-slate-500 dark:text-slate-400'
}

/* ------------------------------------------------------------------ 榜单行 */

function ScoreBadge({ grade, score }) {
  return (
    <div className="flex items-center gap-1.5">
      <Badge tone={GRADE_TONE[grade] || 'slate'}>{grade} · {fmtNum(score, 1)}</Badge>
    </div>
  )
}

function WatchTable({ items, selected, onSelect }) {
  if (!items || !items.length) {
    return (
      <Card>
        <EmptyState text="当日暂无满足条件的观察标的" hint="宁缺毋滥：市场情绪偏弱时观察池可能为空" />
      </Card>
    )
  }
  return (
    <Card className="flex h-full flex-col">
      <SectionHeader
        title="今日观察池（按综合评分排序）"
        subtitle="点击任意行查看右侧分析卡"
        badge={<Badge tone="rose">观察 {items.length} 只</Badge>}
      />
      <div className="-mx-1 mt-3 flex-1 overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-xs">
        <thead>
          <tr className="border-b border-slate-200 text-left text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
            <th className="px-2 py-2 font-medium">#</th>
            <th className="px-2 py-2 font-medium">标的</th>
            <th className="px-2 py-2 text-right font-medium">收盘 / 涨跌</th>
            <th className="px-2 py-2 font-medium">评分</th>
            <th className="px-2 py-2 font-medium">模型</th>
            <th className="px-2 py-2 font-medium">命中策略</th>
            <th className="px-2 py-2 text-right font-medium">观察区间 / 失效位</th>
            <th className="px-2 py-2 font-medium">次日验证</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => {
            const active = selected === it.ts_code
            const fwdText =
              it.entry_status === 'ok' && it.d1_ret !== null && it.d1_ret !== undefined
                ? `T+1 ${fmtPct(it.d1_ret * 100, 2)}`
                : it.entry_status === '开盘涨停'
                  ? '开盘涨停·未成交'
                  : it.entry_status === '停牌'
                    ? '停牌'
                    : '待验证'
            return (
              <tr
                key={it.ts_code}
                onClick={() => onSelect(it.ts_code)}
                className={`cursor-pointer border-b border-slate-100 transition-colors dark:border-slate-800/80 ${
                  active
                    ? 'bg-brand-50/70 dark:bg-brand-500/10'
                    : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                }`}
              >
                <td className="px-2 py-2.5 tabular-nums text-slate-400">{it.rank}</td>
                <td className="px-2 py-2.5">
                  <div className="flex items-center gap-1.5 whitespace-nowrap">
                    <span className="font-semibold text-slate-900 dark:text-slate-100">{it.name}</span>
                    {it.risk_level === '高' ? <Badge tone="rose">风险高</Badge> : null}
                  </div>
                  <div className="mt-0.5 whitespace-nowrap text-[11px] text-slate-400">
                    {it.ts_code}
                    {it.industry ? ` · ${it.industry}` : ''}
                  </div>
                </td>
                <td className="px-2 py-2.5 text-right tabular-nums">
                  <div className="font-medium text-slate-800 dark:text-slate-100">{fmtNum(it.close, 2)}</div>
                  <div className={pctTone(it.pct_chg)}>{fmtPct(it.pct_chg, 2)}</div>
                </td>
                <td className="px-2 py-2.5">
                  <ScoreBadge grade={it.grade} score={it.score} />
                </td>
                <td className="px-2 py-2.5">
                  <span title={it.model_label || ''}>
                    <Badge tone={MODEL_TONE[it.model] || 'slate'} className="whitespace-nowrap">
                      {it.model}
                      {it.model_label ? ` ${String(it.model_label).replace(/型$/, '')}` : ''}
                    </Badge>
                  </span>
                </td>
                <td className="px-2 py-2.5">
                  <div className="flex max-w-[130px] flex-wrap gap-1">
                    {(it.tags || []).slice(0, 2).map((t) => (
                      <span key={t} className="whitespace-nowrap rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        {t}
                      </span>
                    ))}
                    {it.hit_count > 2 ? <span className="text-[10px] text-slate-400">+{it.hit_count - 2}</span> : null}
                  </div>
                </td>
                <td className="px-2 py-2.5 text-right tabular-nums">
                  <div className="whitespace-nowrap text-slate-600 dark:text-slate-300">
                    {fmtNum(it.obs_low, 2)} ~ {fmtNum(it.obs_high, 2)}
                  </div>
                  <div className="mt-0.5 whitespace-nowrap text-[11px] text-emerald-700 dark:text-emerald-400">
                    失效 {fmtNum(it.invalidation, 2)}
                  </div>
                </td>
                <td className={`whitespace-nowrap px-2 py-2.5 tabular-nums ${it.entry_status === 'ok' && it.d1_ret !== null ? pctTone(it.d1_ret * 100) : 'text-slate-400'}`}>
                  {fwdText}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-[11px] text-slate-400 dark:border-slate-800">
        <span>观察区间 / 失效位为结构参考，不保证成交；接近涨停或一字板请勿追高。</span>
        <Link to="/strategy/pool" className="text-brand-600 hover:text-brand-700 dark:text-brand-400">
          策略池（旧）→
        </Link>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ 个股分析卡 */

function DimBars({ dims }) {
  return (
    <div className="space-y-2">
      {(dims || []).map((d) => {
        const pct = d.max ? Math.max(0, Math.min(100, (Number(d.score || 0) / d.max) * 100)) : 0
        return (
          <div key={d.key}>
            <div className="flex items-center justify-between text-[11px]">
              <span className="font-medium text-slate-700 dark:text-slate-200">{d.label}</span>
              <span className="tabular-nums text-slate-500 dark:text-slate-400">
                {fmtNum(d.score, 2)} / {fmtNum(d.max, 0)}
              </span>
            </div>
            <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div className="h-full rounded-full bg-brand-500" style={{ width: `${pct}%` }} />
            </div>
            <p className="mt-0.5 text-[16px] leading-6 text-slate-400 dark:text-slate-500">{d.detail}</p>
          </div>
        )
      })}
    </div>
  )
}

function PlanCard({ plan }) {
  if (!plan) return null
  const items = [
    { label: '当前收盘', value: fmtNum(plan.close, 2) },
    { label: '参考观察区间', value: `${fmtNum(plan.obs_low, 2)} ~ ${fmtNum(plan.obs_high, 2)}`, tone: 'text-brand-600 dark:text-brand-400' },
    { label: '参考观察价', value: fmtNum(plan.watch_price, 2) },
    { label: '结构失效位', value: fmtNum(plan.invalidation, 2), tone: 'text-emerald-700 dark:text-emerald-400' },
    { label: '预期目标位', value: fmtNum(plan.target_price, 2) },
    { label: 'ATR14', value: fmtNum(plan.atr14, 2) },
    { label: '下行风险', value: ratioPct(plan.risk_pct, 1), tone: 'text-emerald-700 dark:text-emerald-400' },
    { label: '预期空间', value: ratioPct(plan.upside_pct, 1), tone: 'text-rose-600 dark:text-rose-400' },
    { label: '盈亏比', value: plan.rr === null || plan.rr === undefined ? '—' : fmtNum(plan.rr, 2) },
  ]
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={MODEL_TONE[plan.model] || 'slate'}>模型 {plan.model} · {plan.model_label}</Badge>
        {plan.breakout_level ? <span className="text-[16px] text-slate-500">突破位 {fmtNum(plan.breakout_level, 2)}</span> : null}
      </div>
      <div className="mt-3 grid grid-cols-3 gap-2">
        {items.map((it) => (
          <div key={it.label} className="rounded-lg border border-slate-200 bg-slate-50/60 px-2 py-1.5 dark:border-slate-700 dark:bg-slate-800/40">
            <p className="text-[14px] text-slate-400">{it.label}</p>
            <p className={`mt-0.5 text-xs font-semibold tabular-nums ${it.tone || 'text-slate-800 dark:text-slate-100'}`}>{it.value}</p>
          </div>
        ))}
      </div>
      <ul className="mt-3 space-y-1 text-xs leading-7 text-slate-600 dark:text-slate-300">
        {(plan.reasons || []).map((r, i) => (
          <li key={i}>· {r}</li>
        ))}
      </ul>
      {plan.note ? <p className="mt-2 text-[16px] leading-6 text-slate-400 dark:text-slate-500">{plan.note}</p> : null}
    </div>
  )
}

function ForwardCard({ forward }) {
  if (!forward) return null
  const status = forward.entry_status
  const rows = [
    { label: 'T+1 收益', value: forward.d1_ret },
    { label: 'T+2 收益', value: forward.d2_ret },
    { label: 'T+3 收益', value: forward.d3_ret },
    { label: '3日最大浮盈', value: forward.max_up_3d },
    { label: '3日最大回撤', value: forward.max_dd_3d },
  ]
  const statusText =
    status === 'ok'
      ? `T+1 开盘 ${fmtNum(forward.entry_price, 2)} 可成交${forward.entry_limit_up ? '（T+1 涨停）' : ''}`
      : status === '开盘涨停'
        ? 'T+1 开盘涨停，买不进（不计入收益）'
        : status === '停牌'
          ? 'T+1 停牌，无法入场'
          : '待下一交易日验证'
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge tone={status === 'ok' ? 'emerald' : status ? 'amber' : 'slate'}>{statusText}</Badge>
        {forward.entry_date ? <span className="text-[11px] text-slate-400">入场日 {forward.entry_date}</span> : null}
        {forward.exit_deferred ? (
          <Badge tone="amber">
            {forward.d3_ret === null || forward.d3_ret === undefined
              ? 'T+3 跌停卖不出，待 T+4 开盘确认退出（未计入已完成收益）'
              : 'T+3 跌停顺延至 T+4 开盘卖出'}
          </Badge>
        ) : null}
      </div>
      <div className="mt-2 grid grid-cols-5 gap-1.5">
        {rows.map((r) => (
          <div key={r.label} className="rounded-lg border border-slate-200 bg-slate-50/60 px-1.5 py-1.5 text-center dark:border-slate-700 dark:bg-slate-800/40">
            <p className="text-[10px] text-slate-400">{r.label}</p>
            <p className={`mt-0.5 text-xs font-semibold tabular-nums ${r.value === null || r.value === undefined ? 'text-slate-400' : pctTone(r.value * 100)}`}>
              {r.value === null || r.value === undefined ? '—' : fmtPct(r.value * 100, 2)}
            </p>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11px] text-slate-400">
        真实成交口径：T+1 开盘价入场，开盘涨停买不进，跌停顺延至次日开盘卖出，双边成本 0.25%。
      </p>
    </div>
  )
}

function CandidateDetail({ data, loading, error, onRetry }) {
  if (loading && !data) {
    return (
      <Card>
        <Spinner label="加载个股分析卡…" />
      </Card>
    )
  }
  if (error) {
    return (
      <Card>
        <AsyncBlock loading={false} error={error} onRetry={onRetry}>
          {null}
        </AsyncBlock>
      </Card>
    )
  }
  if (!data || !data.candidate) {
    return (
      <Card>
        <EmptyState text="点击左侧榜单中的标的查看六维拆解与观察价" />
      </Card>
    )
  }
  const c = data.candidate
  return (
    <div className="flex h-full flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">{c.name}</h2>
              <span className="text-xs text-slate-400">{c.ts_code}</span>
              <Badge tone="slate">{c.industry}</Badge>
              <Badge tone={GRADE_TONE[c.grade] || 'slate'}>{c.grade} · {c.grade_label}</Badge>
            </div>
            <div className="mt-1.5 flex flex-wrap items-baseline gap-2">
              <span className="text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-100">{fmtNum(c.close, 2)}</span>
              <span className={`text-sm font-semibold ${pctTone(c.pct_chg)}`}>{fmtPct(c.pct_chg, 2)}</span>
              <span className="text-[11px] text-slate-400">
                换手 {fmtNum(c.turnover_rate, 1)}% · 量比 {fmtNum(c.vr, 2)} · 成交 {fmtAmount(c.amount)}
              </span>
            </div>
          </div>
          <div className="text-right">
            <p className="text-[11px] text-slate-400">综合评分（{data.trade_date}）</p>
            <p className={`text-3xl font-bold tabular-nums ${scoreTone(c.score)}`}>{fmtNum(c.score, 1)}</p>
            <p className="text-[11px] text-slate-400">
              六维合计 {fmtNum((c.dims || []).reduce((s, d) => s + Number(d.score || 0), 0), 1)} − 扣分 {fmtNum(c.deduction, 1)}
            </p>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <TextLink to={`/stock-analysis/${c.ts_code}`}>查看完整个股分析 →</TextLink>
          {c.risk_level ? <Badge tone={RISK_TONE[c.risk_level] || 'slate'}>风险等级 {c.risk_level}</Badge> : null}
          {c.is_lu ? <Badge tone="rose">今日涨停</Badge> : null}
        </div>
      </Card>

      <Card>
        <SectionHeader title="六维评分拆解" subtitle="板块强度 20 + 相对强度 20 + 量价配合 20 + 短线动量 15 + 趋势结构 15 + 价格位置 10" />
        <div className="mt-3">
          <DimBars dims={c.dims} />
        </div>
        {Number(c.deduction) > 0 ? (
          <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-[11px] text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            风险扣分 −{fmtNum(c.deduction, 1)} 分（冲高回落 / 跳空 / 涨幅过大 / 板块偏弱 / 接近涨停 / 乖离过高 / 换手过热 / 一字板等）
          </p>
        ) : null}
      </Card>
    </div>
  )
}

/* 选中标的的三块详情：入选原因 / 观察条件 / 1~3 日表现验证（位于最终观察池下方） */
function CandidateDetails({ data }) {
  if (!data || !data.candidate) return null
  const c = data.candidate
  const fwd = data.forward || {}
  const history = data.history || []
  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <div className="xl:col-span-6">
        <Card>
          <SectionHeader title="入选原因 · 命中策略与依据" subtitle={`共命中 ${c.hit_count} 个有效信号（策略池 21 个有效 + 11 个不参与）`} />
          <div className="mt-3 space-y-2">
            {(c.strategies || []).length ? (
              c.strategies.map((s) => (
                <div key={s.code} className="rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 dark:border-slate-700 dark:bg-slate-800/40">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">{s.name}</span>
                    <span className="text-[14px] text-slate-400">{s.code}</span>
                  </div>
                  <p className="mt-0.5 text-xs leading-7 text-slate-600 dark:text-slate-300">{s.evidence}</p>
                </div>
              ))
            ) : (
              <p className="text-xs text-slate-400">未命中策略池信号，仅按综合评分入选</p>
            )}
          </div>
        </Card>
      </div>

      <div className="xl:col-span-6">
        <Card>
          <SectionHeader title="观察条件 · 观察价与风险" subtitle="三种价格模型自动匹配：A 突破型 / B 趋势回踩型 / C 放量启动型" />
          <div className="mt-3">
            <PlanCard plan={c.plan} />
          </div>
          <div className="mt-4">
            <p className="mb-2 text-[16px] font-semibold text-slate-600 dark:text-slate-300">风险提示</p>
            {(c.risk_notes || []).length ? (
              <div className="space-y-1.5">
                {c.risk_notes.map((n, i) => (
                  <div key={i} className="flex items-start gap-2 text-xs leading-7">
                    <Badge tone={LEVEL_TONE[n.level] || 'slate'}>{n.level === 'high' ? '高' : n.level === 'medium' ? '中' : '低'}</Badge>
                    <span className="text-slate-600 dark:text-slate-300">{n.text}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-emerald-600 dark:text-emerald-400">暂无额外风险提示</p>
            )}
          </div>
        </Card>
      </div>

      <div className="xl:col-span-12">
        <Card>
          <SectionHeader title="1~3 日表现验证" subtitle="入选后的真实可成交表现，用于持续检验评分是否有效" />
          <div className="mt-3">
            <ForwardCard forward={fwd} />
          </div>
          {history.length > 1 ? (
            <div className="mt-4">
              <p className="mb-2 text-[11px] font-semibold text-slate-600 dark:text-slate-300">历史入选记录</p>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[460px] text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-left text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                      <th className="py-1.5 pr-2 font-medium">日期</th>
                      <th className="py-1.5 pr-2 font-medium">评分</th>
                      <th className="py-1.5 pr-2 text-right font-medium">T+1</th>
                      <th className="py-1.5 pr-2 text-right font-medium">T+2</th>
                      <th className="py-1.5 pr-2 text-right font-medium">T+3</th>
                      <th className="py-1.5 text-right font-medium">3日最大回撤</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.trade_date} className="border-b border-slate-100 dark:border-slate-800/80">
                        <td className="py-1.5 pr-2 tabular-nums text-slate-600 dark:text-slate-300">{h.trade_date}</td>
                        <td className="py-1.5 pr-2"><Badge tone={GRADE_TONE[h.grade] || 'slate'}>{h.grade} · {fmtNum(h.score, 1)}</Badge></td>
                        <td className={`py-1.5 pr-2 text-right tabular-nums ${h.d1_ret === null || h.d1_ret === undefined ? 'text-slate-400' : pctTone(h.d1_ret * 100)}`}>
                          {h.d1_ret === null || h.d1_ret === undefined ? '—' : fmtPct(h.d1_ret * 100, 2)}
                        </td>
                        <td className={`py-1.5 pr-2 text-right tabular-nums ${h.d2_ret === null || h.d2_ret === undefined ? 'text-slate-400' : pctTone(h.d2_ret * 100)}`}>
                          {h.d2_ret === null || h.d2_ret === undefined ? '—' : fmtPct(h.d2_ret * 100, 2)}
                        </td>
                        <td className={`py-1.5 pr-2 text-right tabular-nums ${h.d3_ret === null || h.d3_ret === undefined ? 'text-slate-400' : pctTone(h.d3_ret * 100)}`}>
                          {h.d3_ret === null || h.d3_ret === undefined ? '—' : fmtPct(h.d3_ret * 100, 2)}
                        </td>
                        <td className={`py-1.5 text-right tabular-nums ${h.max_dd_3d === null || h.max_dd_3d === undefined ? 'text-slate-400' : pctTone(h.max_dd_3d * 100)}`}>
                          {h.max_dd_3d === null || h.max_dd_3d === undefined ? '—' : fmtPct(h.max_dd_3d * 100, 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </Card>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ 历史跟踪 */

function HistoryTab({ days, onDaysChange }) {
  const { data, loading, error, reload } = useApi(() => api.get('/radar/history', { days }), [days])
  return (
    <Card>
      <SectionHeader
        title="每日扫描记录与观察池事后表现"
        subtitle="每个交易日收盘定稿后都会落库；次日开盘入场后的真实表现自动回填，用于持续验证"
        action={
          <Select
            value={String(days)}
            onChange={(v) => onDaysChange(Number(v))}
            options={[
              { value: '15', label: '近 15 个交易日' },
              { value: '30', label: '近 30 个交易日' },
              { value: '60', label: '近 60 个交易日' },
            ]}
          />
        }
      />
      <div className="mt-4">
        <AsyncBlock loading={loading} error={error} onRetry={reload} empty={!data || !(data.items || []).length} emptyText="暂无历史记录" emptyHint="点击右上角「重新扫描」生成当日快照">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                  <th className="py-2 pr-2 font-medium">交易日</th>
                  <th className="py-2 pr-2 font-medium">市场状态</th>
                  <th className="py-2 pr-2 text-right font-medium">扫描 / 预筛</th>
                  <th className="py-2 pr-2 text-right font-medium">观察池</th>
                  <th className="py-2 pr-2 text-right font-medium">可成交</th>
                  <th className="py-2 pr-2 text-right font-medium">次日均收益</th>
                  <th className="py-2 pr-2 text-right font-medium">3日均收益</th>
                  <th className="py-2 pr-2 text-right font-medium">次日胜率</th>
                  <th className="py-2 pr-2 text-right font-medium">3日胜率</th>
                  <th className="py-2 pr-2 text-right font-medium">3日最大浮盈</th>
                  <th className="py-2 text-right font-medium">3日最大回撤</th>
                </tr>
              </thead>
              <tbody>
                {(data?.items || []).map((h) => (
                  <tr key={h.trade_date} className="border-b border-slate-100 dark:border-slate-800/80">
                    <td className="py-2 pr-2 tabular-nums text-slate-700 dark:text-slate-200">{h.trade_date}</td>
                    <td className="py-2 pr-2">
                      <Badge tone={STATE_TONE[h.market_state] || 'slate'}>{h.market_state || '—'} · {fmtNum(h.market_score, 0)}</Badge>
                    </td>
                    <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{h.scanned_cnt} / {h.prefiltered_cnt}</td>
                    <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{h.watch_n || h.watch_cnt}</td>
                    <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{h.tradable_n}</td>
                    <td className={`py-2 pr-2 text-right tabular-nums ${h.avg_d1 === null ? 'text-slate-400' : pctTone(h.avg_d1 * 100)}`}>
                      {h.avg_d1 === null || h.avg_d1 === undefined ? '待验证' : fmtPct(h.avg_d1 * 100, 2)}
                    </td>
                    <td className={`py-2 pr-2 text-right tabular-nums ${h.avg_d3 === null ? 'text-slate-400' : pctTone(h.avg_d3 * 100)}`}>
                      {h.avg_d3 === null || h.avg_d3 === undefined ? '—' : fmtPct(h.avg_d3 * 100, 2)}
                    </td>
                    <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {h.win1 === null || h.win1 === undefined ? '—' : ratioPct(h.win1, 0)}
                    </td>
                    <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {h.win3 === null || h.win3 === undefined ? '—' : ratioPct(h.win3, 0)}
                    </td>
                    <td className={`py-2 pr-2 text-right tabular-nums ${h.avg_max_up === null || h.avg_max_up === undefined ? 'text-slate-400' : pctTone(h.avg_max_up * 100)}`}>
                      {h.avg_max_up === null || h.avg_max_up === undefined ? '—' : fmtPct(h.avg_max_up * 100, 2)}
                    </td>
                    <td className={`py-2 text-right tabular-nums ${h.avg_max_dd === null || h.avg_max_dd === undefined ? 'text-slate-400' : pctTone(h.avg_max_dd * 100)}`}>
                      {h.avg_max_dd === null || h.avg_max_dd === undefined ? '—' : fmtPct(h.avg_max_dd * 100, 2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </AsyncBlock>
      </div>
    </Card>
  )
}

/* ------------------------------------------------------------------ 历史回测 */

function MetricsTable({ rows, showRank }) {
  if (!rows || !rows.length) return <EmptyState text="暂无数据" />
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[820px] text-xs">
        <thead>
          <tr className="border-b border-slate-200 text-left text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
            {showRank ? <th className="py-2 pr-2 font-medium">#</th> : null}
            <th className="py-2 pr-2 font-medium">分组</th>
            <th className="py-2 pr-2 text-right font-medium">样本</th>
            <th className="py-2 pr-2 text-right font-medium">可成交</th>
            <th className="py-2 pr-2 text-right font-medium">次日</th>
            <th className="py-2 pr-2 text-right font-medium">2日</th>
            <th className="py-2 pr-2 text-right font-medium">3日</th>
            <th className="py-2 pr-2 text-right font-medium">次日胜率</th>
            <th className="py-2 pr-2 text-right font-medium">3日胜率</th>
            <th className="py-2 pr-2 text-right font-medium">3日最大浮盈</th>
            <th className="py-2 pr-2 text-right font-medium">3日最大回撤</th>
            <th className="py-2 pr-2 text-right font-medium">盈亏比</th>
            <th className="py-2 text-right font-medium">最大连亏</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.key} className="border-b border-slate-100 dark:border-slate-800/80">
              {showRank ? <td className="py-2 pr-2 tabular-nums text-slate-400">{i + 1}</td> : null}
              <td className="py-2 pr-2">
                <div className="font-medium text-slate-800 dark:text-slate-100">{r.label}</div>
                <div className="text-[10px] text-slate-400">{r.key}</div>
              </td>
              <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{r.n_all}</td>
              <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                {r.n_entry}
                {r.n_limit_up_open > 0 ? <span className="text-[10px] text-amber-600 dark:text-amber-400">（涨停未成交 {r.n_limit_up_open}）</span> : null}
              </td>
              <td className={`py-2 pr-2 text-right tabular-nums ${r.avg_d1 === null ? 'text-slate-400' : pctTone(r.avg_d1 * 100)}`}>
                {r.avg_d1 === null ? '—' : fmtPct(r.avg_d1 * 100, 2)}
              </td>
              <td className={`py-2 pr-2 text-right tabular-nums ${r.avg_d2 === null ? 'text-slate-400' : pctTone(r.avg_d2 * 100)}`}>
                {r.avg_d2 === null ? '—' : fmtPct(r.avg_d2 * 100, 2)}
              </td>
              <td className={`py-2 pr-2 text-right tabular-nums font-medium ${r.avg_d3 === null ? 'text-slate-400' : pctTone(r.avg_d3 * 100)}`}>
                {r.avg_d3 === null ? '—' : fmtPct(r.avg_d3 * 100, 2)}
              </td>
              <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                {r.win1 === null ? '—' : ratioPct(r.win1, 0)}
              </td>
              <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                {r.win3 === null ? '—' : ratioPct(r.win3, 0)}
              </td>
              <td className={`py-2 pr-2 text-right tabular-nums ${r.avg_max_up === null ? 'text-slate-400' : pctTone(r.avg_max_up * 100)}`}>
                {r.avg_max_up === null ? '—' : fmtPct(r.avg_max_up * 100, 2)}
              </td>
              <td className={`py-2 pr-2 text-right tabular-nums ${r.avg_max_dd === null ? 'text-slate-400' : pctTone(r.avg_max_dd * 100)}`}>
                {r.avg_max_dd === null ? '—' : fmtPct(r.avg_max_dd * 100, 2)}
              </td>
              <td className="py-2 pr-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                {r.payoff === null ? '—' : fmtNum(r.payoff, 2)}
              </td>
              <td className="py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">{r.max_consec_loss}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function BacktestTab() {
  const list = useApi(() => api.get('/radar/backtests'), [])
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [running, setRunning] = useState(false)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')

  const loadDetail = useCallback(async (id) => {
    setDetailLoading(true)
    try {
      const d = await api.get(`/radar/backtests/${id}`)
      setDetail(d)
    } catch (e) {
      toast.error(e.message || '加载回测详情失败')
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    const items = list.data?.items || []
    if (items.length && !detail) loadDetail(items[0].id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.data])

  const runBacktest = async () => {
    setRunning(true)
    try {
      const body = {}
      if (start) body.start = start
      if (end) body.end = end
      const res = await api.post('/radar/backtests/run', body)
      setDetail(res)
      list.reload()
      toast.success('回测完成', `已生成 ${Object.keys(res?.tests || {}).length} 组验证结果`)
    } catch (e) {
      toast.error(e.message || '回测失败')
    } finally {
      setRunning(false)
    }
  }

  const summary = detail?.summary
  const tests = detail?.tests || {}
  const mono = summary?.monotonicity

  return (
    <div className="space-y-4">
      <Card>
        <SectionHeader
          title="历史回测验证（生命线）"
          subtitle="真实可成交口径：T+1 开盘入场、开盘涨停买不进、跌停顺延卖出、停牌剔除、双边成本 0.25%、point-in-time 数据"
          action={
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="date"
                value={start}
                onChange={(e) => setStart(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                aria-label="开始日期"
              />
              <span className="text-xs text-slate-400">至</span>
              <input
                type="date"
                value={end}
                onChange={(e) => setEnd(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                aria-label="结束日期"
              />
              <Button size="sm" loading={running} onClick={runBacktest}>
                {running ? '回测运行中（约 1 分钟）…' : '运行回测'}
              </Button>
            </div>
          }
        />
        <p className="mt-2 text-[16px] leading-7 text-slate-400">
          默认区间为最近 20 个交易日（自动留出 3 个交易日计算 T+3 收益）；A 单策略 21 组、B 策略组合 7 组、C 分数分层 10 组。
        </p>
        {running ? (
          <div className="mt-3">
            <Spinner label="正在物化多日面板并聚合指标，请稍候…" />
          </div>
        ) : null}
        {list.data?.items?.length ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {list.data.items.slice(0, 8).map((b) => (
              <button
                key={b.id}
                type="button"
                onClick={() => loadDetail(b.id)}
                className={`rounded-lg border px-2.5 py-1.5 text-left text-[11px] transition-colors ${
                  detail?.id === b.id
                    ? 'border-brand-400 bg-brand-50 text-brand-700 dark:border-brand-500/40 dark:bg-brand-500/10 dark:text-brand-300'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
                }`}
              >
                <div className="font-medium">{b.d_start} ~ {b.d_end}</div>
                <div className="text-[10px] text-slate-400">{fmtDateTime(b.created_at)} · {(Number(b.elapsed_ms) / 1000).toFixed(0)}s</div>
              </button>
            ))}
          </div>
        ) : null}
      </Card>

      {detailLoading ? (
        <Card><Spinner label="加载回测详情…" /></Card>
      ) : null}

      {summary ? (
        <>
          <Card>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
              <StatTile label="回测区间" value={`${summary.d_start} ~ ${summary.d_end}`} sub={`数据截至 ${summary.d_data_end} · ${summary.days} 个交易日`} />
              <StatTile label="候选样本" value={fmtNum(summary.total_rows, 0)} sub={`可成交 ${fmtNum(summary.tradable_rows, 0)} 条`} />
              <StatTile label="交易成本" value={`${(Number(summary.cost) * 100).toFixed(2)}%`} sub="买卖双边合计" />
              <StatTile
                label="分数单调性"
                value={mono?.grade_monotonic === true ? '通过' : mono?.grade_monotonic === false ? '未通过' : '样本不足'}
                sub="S ≥ A ≥ B ≥ C 的 3 日收益"
                tone={mono?.grade_monotonic === true ? 'text-rose-600 dark:text-rose-400' : 'text-amber-600 dark:text-amber-400'}
              />
              <StatTile
                label="排名单调性"
                value={mono?.rank_monotonic === true ? '通过' : mono?.rank_monotonic === false ? '未通过' : '样本不足'}
                sub="榜单前 5 / 10 / 15 名"
                tone={mono?.rank_monotonic === true ? 'text-rose-600 dark:text-rose-400' : 'text-amber-600 dark:text-amber-400'}
              />
            </div>
            <div className="mt-3 rounded-lg border border-brand-200 bg-brand-50/70 px-3 py-2 text-xs leading-7 text-brand-800 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-200">
              <span className="font-semibold">结论：</span>
              {mono?.conclusion || '—'}
            </div>
          </Card>

          <Card>
            <SectionHeader title="C. 分数分层验证" subtitle="分数越高，1~3 日收益是否真的越好？" />
            <div className="mt-3">
              <MetricsTable rows={tests.C || []} />
            </div>
          </Card>

          <Card>
            <SectionHeader title="A. 单策略验证" subtitle="21 个有效策略各自命中后的表现（按 3 日平均收益排序）" />
            <div className="mt-3">
              <MetricsTable rows={tests.A || []} showRank />
            </div>
          </Card>

          <Card>
            <SectionHeader title="B. 策略组合验证" subtitle="典型组合是否比单策略更稳" />
            <div className="mt-3">
              <MetricsTable rows={tests.B || []} showRank />
            </div>
          </Card>
        </>
      ) : !running && !detailLoading ? (
        <Card>
          <EmptyState text="尚未运行回测" hint="点击上方「运行回测」，约 1 分钟后生成 A/B/C 三组验证结果" />
        </Card>
      ) : null}
    </div>
  )
}

/* ------------------------------------------------------------------ 策略池 */

function PoolTab() {
  const { data, loading, error, reload } = useApi(() => api.get('/radar/strategies'), [])
  const items = data?.items || []
  const active = items.filter((s) => s.active)
  const inactive = items.filter((s) => !s.active)
  return (
    <div className="space-y-4">
      <Card>
        <SectionHeader
          title="策略池（32 个旧策略重组）"
          subtitle={`${data?.active ?? 0} 个策略作为有效信号参与发现与解释；${data?.inactive ?? 0} 个不参与并说明原因。评分由六维综合分统一决定，不再直接加总旧策略分。`}
          badge={data?.trade_date ? <Badge tone="slate">命中统计：{data.trade_date}</Badge> : null}
        />
        <AsyncBlock loading={loading} error={error} onRetry={reload} empty={!items.length}>
          <div className="mt-4">
            <p className="mb-2 text-[11px] font-semibold text-slate-600 dark:text-slate-300">有效信号（{active.length}）</p>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {active.map((s) => (
                <div key={s.code} className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800/40">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">{s.name}</span>
                    <Badge tone="blue">{s.family_label}</Badge>
                  </div>
                  <div className="mt-1 text-[10px] text-slate-400">{s.code}</div>
                  <div className="mt-2 flex items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
                    <span>当日命中 <b className="tabular-nums text-slate-700 dark:text-slate-200">{s.hits}</b></span>
                    <span>观察池 <b className="tabular-nums text-slate-700 dark:text-slate-200">{s.watch_hits}</b></span>
                    <span>均分 <b className="tabular-nums text-slate-700 dark:text-slate-200">{s.avg_score === null ? '—' : fmtNum(s.avg_score, 1)}</b></span>
                  </div>
                </div>
              ))}
            </div>
            <p className="mb-2 mt-5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">不参与（{inactive.length}）</p>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {inactive.map((s) => (
                <div key={s.code} className="rounded-lg border border-dashed border-slate-200 bg-slate-50/60 p-3 dark:border-slate-700 dark:bg-slate-800/30">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">{s.name}</span>
                    <Badge tone="slate">{s.family_label}</Badge>
                  </div>
                  <div className="mt-1 text-[14px] text-slate-400">{s.code}</div>
                  <p className="mt-1.5 text-[16px] leading-6 text-slate-500 dark:text-slate-400">{s.reason}</p>
                </div>
              ))}
            </div>
          </div>
        </AsyncBlock>
      </Card>
      <Card>
        <SectionHeader title="旧策略池入口" subtitle="原有 32 个策略的参数、运行记录与命中明细仍保留在策略池页面" />
        <div className="mt-2">
          <TextLink to="/strategy/pool">前往策略池 →</TextLink>
        </div>
      </Card>
    </div>
  )
}

/* ------------------------------------------------------------------ 评分说明 */

function GuideTab({ meta }) {
  if (!meta) return null
  const weights = meta.weights || {}
  const dims = meta.dim_labels || {}
  const bands = meta.score_bands || []
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <SectionHeader title="100 分综合评分（六维）" subtitle="满分 100，风险扣分单独扣减；不直接加总旧策略分数，同一信息不重复计分" />
        <div className="mt-3 space-y-2">
          {Object.entries(weights).map(([k, v]) => (
            <div key={k} className="flex items-center gap-2">
              <span className="w-24 shrink-0 text-xs text-slate-600 dark:text-slate-300">{dims[k] || k}</span>
              <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div className="h-full rounded-full bg-brand-500" style={{ width: `${(Number(v) / 20) * 100}%` }} />
              </div>
              <span className="w-8 shrink-0 text-right text-xs tabular-nums text-slate-500">{fmtNum(v, 0)}</span>
            </div>
          ))}
        </div>
        <div className="mt-4 space-y-1.5 text-[16px] leading-7 text-slate-500 dark:text-slate-400">
          <p>· 板块强度 20：板块涨幅排名、板块上涨家数占比、板块成交额放大、板块内相对位置</p>
          <p>· 个股相对强度 20：5 日 / 10 日相对大盘与行业的超额收益</p>
          <p>· 量价配合 20：量比、换手率、量能放大倍数、收盘位置（K 线实体位置）</p>
          <p>· 短线动量 15：3 日 / 5 日涨幅、逼近或突破 20 日高点、近 20 日涨停次数</p>
          <p>· 趋势结构 15：MA5 / MA10 / MA20 多头排列、MA20 斜率、EMA20 上方</p>
          <p>· 价格位置 10：距 60 日高点距离、20 日累计涨幅、MA20 乖离率</p>
        </div>
      </Card>

      <Card>
        <SectionHeader title="评级与处置" subtitle="阈值是初始参数，会依据历史回测单调性校准" />
        <div className="mt-3 space-y-2">
          {bands.map((b) => (
            <div key={b.grade} className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 dark:border-slate-700 dark:bg-slate-800/40">
              <Badge tone={GRADE_TONE[b.grade] || 'slate'}>{b.grade}</Badge>
              <div className="min-w-0">
                <p className="text-xs font-medium text-slate-800 dark:text-slate-100">
                  {b.min}~{b.max} 分 · {b.label}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">{b.action}</p>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <SectionHeader title="风险扣分与硬过滤" subtitle="风险不能被动量掩盖：先硬过滤，再单独扣分并在分析卡中逐条提示" />
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <p className="text-[16px] font-semibold text-slate-600 dark:text-slate-300">硬过滤（不进入评分）</p>
            <ul className="mt-1 space-y-1 text-[16px] leading-7 text-slate-500 dark:text-slate-400">
              <li>· ST / *ST / 退市整理 / 名称含退</li>
              <li>· 上市不足 60 个交易日（次新股）</li>
              <li>· 停牌、无行情、数据异常（涨跌幅超板块限制）</li>
              <li>· 成交额低于 1 亿、收盘价低于 2 元</li>
            </ul>
          </div>
          <div>
            <p className="text-[16px] font-semibold text-slate-600 dark:text-slate-300">扣分项</p>
            <ul className="mt-1 space-y-1 text-[16px] leading-7 text-slate-500 dark:text-slate-400">
              <li>· 放量冲高回落 −5；跳空高开 ≥5% −3</li>
              <li>· 5 日涨幅 ≥30% 或近 20 日 ≥3 次涨停 −5</li>
              <li>· 板块走弱或排名后 30% −4</li>
              <li>· 乖离率过高（高于 MA20 20%）−3</li>
              <li>· 收盘接近涨停 −2；换手率 &gt;25% −2</li>
              <li>· 一字板 −2（并提示无法成交）</li>
            </ul>
          </div>
        </div>
      </Card>

      <Card>
        <SectionHeader title="观察价三种模型 & 涨跌停规则" subtitle={`规则版本 ${meta.rule_version || '—'}（沪深主板 ST 自 ${meta.st_reform_date || '2026-07-06'} 起 10%）`} />
        <div className="mt-3 space-y-2 text-[16px] leading-7 text-slate-600 dark:text-slate-300">
          <p><b>A 突破型</b>：突破 20/60 日高点后，观察区间 = 突破位上方 1.5% 与现价 −1.2×ATR 的较高者，上沿不超过现价 +3%；失效位 = 突破位下方 3%（或现价 −2.2×ATR 取较高者）。</p>
          <p><b>B 趋势回踩型</b>：回踩 EMA10 / EMA20 / MA20 附近 ±0.3~0.5×ATR；失效位 = 近期 10 日波段低点与 EMA20 的较低者下方约 1.5%，并限制最大风险 10%。</p>
          <p><b>C 放量启动型</b>：启动日收盘价 / 密集成交区（VWAP）附近，等回踩企稳，不追高开；失效位 = 启动日低点与 VWAP 的较低者下方 3%。</p>
          <p>· ATR14 = 14 日平均真实波幅；目标位 = 现价 + 2×ATR（若 60 日高点在上方则取 60 日高点 ×1.02）。</p>
          <p>· 涨跌停：主板 10%、创业板 / 科创板 20%、北交所 30%；沪深主板 ST 2026-07-06 前 5%、之后 10%；创业板 / 科创板新股前 5 日不设涨跌幅，北交所首日不设，主板首日 +44% / −36%。</p>
          <p className="text-slate-400">以上均为研究参考，不构成交易指令，不保证成交价与收益。</p>
        </div>
      </Card>

      <Card className="lg:col-span-2">
        <SectionHeader title="每日运行节奏" subtitle="三个时点各记录数据时间，历史阶段按 stage 分键保存，不会用收盘数据倒填盘中判断" />
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          {(meta.stages || []).map((s) => (
            <div key={s.code} className="rounded-lg border border-slate-200 bg-slate-50/60 p-3 dark:border-slate-700 dark:bg-slate-800/40">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">{s.label}</span>
                <span className="text-[16px] tabular-nums text-slate-400">{s.time}</span>
              </div>
              <p className="mt-1 text-[16px] leading-6 text-slate-500 dark:text-slate-400">{s.note}</p>
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}

/* ------------------------------------------------------------------ V2.0 五层布局 */

const INTRADAY_STAGES = [
  { value: 'pre', time: '14:30', label: '初筛' },
  { value: 'confirm', time: '14:50', label: '确认' },
  { value: 'final', time: '15:00', label: '定稿' },
]

// 第四层：回测关注的 1~3 日持有期指标与稳健性检查
const BACKTEST_METRICS = ['T+1', 'T+2', 'T+3', '结算覆盖率', '收益分布', '回测单调性']

// 第五层：研究工具入口
const RESEARCH_TOOLS = [
  { key: 'history', label: '历史跟踪', desc: '观察池逐日真实表现' },
  { key: 'pool', label: '策略池', desc: '32 个旧策略重组结果' },
  { key: 'guide', label: '评分说明', desc: '六维权重与评级口径' },
  { key: 'backtest', label: '完整回测', desc: '单策略 / 组合 / 分层验证' },
]

function LayerCard({ step, title, note, badge, children, className = '' }) {
  return (
    <section className={`rounded-xl border border-slate-200 p-4 dark:border-slate-700/70 ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            <span className="text-slate-400">{step}</span> {title}
          </h2>
          {note ? <p className="mt-1 text-[11px] text-slate-400">{note}</p> : null}
        </div>
        {badge}
      </div>
      {children}
    </section>
  )
}

// 第一层：市场环境（截图为浅底块，四个并列指标，状态大字号 + 风险徽章）
function FirstLayerCard({ market }) {
  const [expanded, setExpanded] = useState(false)
  if (!market) return null
  const m = market.metrics || {}
  const state = market.state || '—'
  const risk = market.risk_level === '高' ? '偏高' : (market.risk_level || '—')
  const cards = [
    {
      label: '上涨家数',
      value: `${m.up_count ?? '—'}`,
      sub: `占比 ${ratioPct(m.breadth, 1)} · 下跌 ${m.down_count ?? '—'}`,
      color: Number(m.breadth) >= 0.5 ? 'text-rose-600 dark:text-rose-400' : '',
    },
    {
      label: '涨停 / 跌停',
      value: `${m.lu_count ?? '—'} / ${m.ld_count ?? '—'}`,
      sub: `涨停 5 日均 ${fmtNum(m.lu_ma5, 0)} 家`,
    },
    {
      label: '两市成交额',
      value: fmtAmount(m.total_amount),
      sub: `5 日均 ${fmtAmount(m.amt_ma5)}${m.amount_ratio ? ` · ${ratioPct(m.amount_ratio, 0)}` : ''}`,
    },
    {
      label: '平均涨跌幅',
      value: fmtPct(m.m_ret, 2),
      sub: `样本 ${fmtNum(m.total_stocks, 0)} 只`,
      color: pctTone(m.m_ret),
    },
  ]
  const subRows = [
    { label: '等权指数', value: m.eq_index, max: 0 },
    { label: '上涨占比', value: m.breadth, max: 1 },
    { label: '涨停家数', value: m.lu_count, max: 100 },
  ]
  return (
    <LayerCard
      step="第一层"
      title="市场环境"
      note="大盘趋势 · 涨跌家数 · 涨停情况 · 成交额 → 决定今日是否允许做多"
      badge={
        <div className="flex items-center gap-1.5">
          <Badge tone={RISK_TONE[market.risk_level] || 'slate'}>风险{risk}</Badge>
          {market.trade_date ? <span className="text-[11px] text-slate-400">{market.trade_date}</span> : null}
        </div>
      }
      className="bg-slate-50/70 dark:bg-slate-800/40"
    >
      <div className="mt-3 flex flex-wrap items-baseline gap-2">
        <span className="text-2xl font-bold text-slate-900 dark:text-slate-100">{state}</span>
        <span className="text-lg font-semibold tabular-nums text-slate-600 dark:text-slate-300">
          · {fmtNum(market.score ?? 0, 0)} 分
        </span>
      </div>
      {market.position_advice ? <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{market.position_advice}</p> : null}
      <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {cards.map((c) => (
          <div key={c.label}>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">{c.label}</p>
            <p className={`mt-1 text-lg font-semibold tabular-nums ${c.color || 'text-slate-900 dark:text-slate-100'}`}>{c.value}</p>
            <p className="mt-0.5 text-[11px] text-slate-400">{c.sub}</p>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="mt-3 text-[11px] font-medium text-brand-600 hover:underline dark:text-brand-400"
      >
        {expanded ? '收起市场因子详情 ↑' : '展开市场因子详情 ↓'}
      </button>
      {expanded ? (
        <div className="mt-3 grid gap-4 border-t border-slate-200 pt-3 dark:border-slate-700 lg:grid-cols-3">
          <div className="space-y-1.5">
            {subRows.map((r) => (
              <div key={r.label} className="flex items-center gap-2 text-[11px]">
                <span className="w-16 shrink-0 text-slate-500">{r.label}</span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                  <div
                    className="h-full rounded-full bg-brand-500"
                    style={{ width: `${Math.max(0, Math.min(100, (Number(r.value || 0) / r.max) * 100))}%` }}
                  />
                </div>
                <span className="w-10 text-right tabular-nums text-slate-600 dark:text-slate-300">{fmtNum(r.value, 1)}</span>
              </div>
            ))}
          </div>
          <div>
            <p className="text-[16px] font-semibold text-slate-600 dark:text-slate-300">读数</p>
            <ul className="mt-1 space-y-0.5 text-xs leading-7 text-slate-600 dark:text-slate-300">
              {(market.drivers || []).map((t, i) => <li key={i}>· {t}</li>)}
            </ul>
          </div>
          <div>
            <p className="text-[16px] font-semibold text-slate-600 dark:text-slate-300">风险提示</p>
            <ul className="mt-1 space-y-0.5 text-xs leading-7 text-amber-700 dark:text-amber-300">
              {(market.warnings || []).length
                ? market.warnings.map((t, i) => <li key={i}>· {t}</li>)
                : <li className="text-slate-400">· 无显著风险信号</li>}
            </ul>
          </div>
        </div>
      ) : null}
    </LayerCard>
  )
}

// 第二层：盘中演变（三个时点阶段，点击切换 stage；stats 为当前阶段数量）
function IntradayLayerCard({ stage, onStageChange, stats, dataTime, dataSource }) {
  return (
    <LayerCard
      step="第二层"
      title="盘中演变"
      note="阶段候选数量、排名变化、入选和淘汰原因；三次快照分别留痕，不用收盘数据倒填盘中判断"
      badge={dataTime ? <span className="text-[11px] text-slate-400">快照 {fmtDateTime(dataTime)}</span> : null}
    >
      <div className="mt-3 flex flex-wrap gap-2">
        {INTRADAY_STAGES.map((s) => {
          const active = stage === s.value
          return (
            <button
              key={s.value}
              type="button"
              onClick={() => onStageChange(s.value)}
              className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                active
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300'
                  : 'border-slate-200 bg-slate-50 text-slate-500 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300'
              }`}
            >
              {s.time} {s.label}
            </button>
          )
        })}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400">
        <span>扫描 <b className="tabular-nums text-slate-700 dark:text-slate-200">{fmtNum(stats.scanned_cnt, 0)}</b></span>
        <span>预筛通过 <b className="tabular-nums text-slate-700 dark:text-slate-200">{fmtNum(stats.prefiltered_cnt, 0)}</b></span>
        <span>评分通过 <b className="tabular-nums text-slate-700 dark:text-slate-200">{fmtNum(stats.qualified_cnt, 0)}</b></span>
        <span>重点观察 <b className="tabular-nums text-rose-600 dark:text-rose-400">{fmtNum(stats.watch_cnt, 0)}</b></span>
        {dataSource ? <span>数据源 {dataSource === 'daily' ? '日线定稿' : '盘中快照'}</span> : null}
        <span>沪深两市口径（主板/创业板/科创板），不含北交所</span>
      </div>
    </LayerCard>
  )
}

/* ------------------------------------------------------------------ 页面 */

export default function RadarPage() {
  const [date, setDate] = useState('')
  const [stage, setStage] = useState('auto')
  const [selected, setSelected] = useState(null)
  const [scanning, setScanning] = useState(false)
  const [histDays, setHistDays] = useState(30)
  const [activeModule, setActiveModule] = useState('') // 第五层研究工具当前展开项

  const home = useApi(() => api.get('/radar/home', { date: date || undefined, stage }), [date, stage])
  const data = home.data

  // 切换日期/阶段后，榜单第一只自动选中
  useEffect(() => {
    const list = data?.watch || []
    if (!list.length) {
      setSelected(null)
      return
    }
    if (!selected || !list.some((x) => x.ts_code === selected)) {
      setSelected(list[0].ts_code)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])

  const detail = useApi(
    () => (selected ? api.get(`/radar/candidate/${selected}`, { date: data?.trade_date || undefined, stage: data?.stage || 'final' }) : Promise.resolve(null)),
    [selected, data?.trade_date, stage],
    { enabled: Boolean(selected) },
  )

  const openModule = (key) => {
    setActiveModule((cur) => (cur === key ? '' : key))
    // 展开后滚动到研究工具区，避免用户还要手动下翻
    window.setTimeout(() => {
      document.getElementById('radar-research')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }, 60)
  }

  const dateOptions = useMemo(() => {
    const ds = data?.dates || []
    const opts = ds.map((d) => ({ value: d, label: d }))
    if (data?.trade_date && !ds.includes(data.trade_date)) opts.unshift({ value: data.trade_date, label: data.trade_date })
    return [{ value: '', label: '最新交易日' }, ...opts]
  }, [data])

  const rescan = async () => {
    setScanning(true)
    try {
      await api.post('/radar/scan', { date: data?.trade_date || undefined, stage: data?.stage || 'final', refresh: (data?.stage || 'final') !== 'final' })
      toast.success('扫描完成，已更新当日快照')
      home.reload()
      if (selected) detail.reload()
    } catch (e) {
      toast.error(e.message || '扫描失败')
    } finally {
      setScanning(false)
    }
  }

  const stats = data?.stats || {}
  const meta = data?.meta || {}
  const watch = data?.watch || []

  return (
    <PageShell
      title="短线强势股雷达"
      subtitle="1~3日观察 · 市场环境 · 盘中演变 · 历史验证"
      actions={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Badge tone="emerald">V2.0布局规划</Badge>
          <Select value={stage} onChange={(v) => { setStage(v); setDate('') }} options={STAGE_OPTIONS} />
          <Select value={date} onChange={setDate} options={dateOptions} />
          <Button variant="secondary" size="sm" loading={scanning} onClick={rescan}>
            {scanning ? '沪深两市扫描中…' : '重新扫描'}
          </Button>
        </div>
      }
    >
      <PageHero kind="radar" />
      <BackfillPanel />
      <AsyncBlock
        loading={home.loading && !data}
        error={home.error}
        onRetry={home.reload}
        empty={!home.loading && data?.empty}
        emptyText={stage === 'final' ? '暂无行情数据' : `暂无${STAGE_OPTIONS.find((x) => x.value === stage)?.label || '盘中'}快照`}
        emptyHint={
          stage === 'final'
            ? '确认 daily_quotes 已更新后再试'
            : '盘中阶段由自动任务在交易日 14:30（初筛）/ 14:50（确认）生成，仅当日盘中可补扫'
        }
        loadingLabel="正在计算市场情绪与当日榜单（首次约 20 秒）…"
      >
        {data ? (
          <div className="space-y-4">
            {/* 第一层：市场环境 */}
            <FirstLayerCard market={data.market} />

            {/* 第二层：盘中演变 */}
            <IntradayLayerCard
              stage={stage}
              onStageChange={(v) => { setStage(v); setDate('') }}
              stats={stats}
              dataTime={data.data_time}
              dataSource={data.data_source}
            />

            {/* 第三层：最终观察池（左排名表 / 右分析卡 + 选中标的详情） */}
            <LayerCard
              step="第三层"
              title="最终观察池"
              note="左侧：排名表（股票 / 价格 / 评分 / 模型 / 风险 / 验证状态）　右侧：个股分析卡（个股概览 + 六维评分拆解）"
              badge={<Badge tone="rose">观察 {watch.length} 只</Badge>}
            >
              <div className="mt-4 grid items-start gap-4 xl:grid-cols-12">
                <div className="xl:col-span-7">
                  <WatchTable items={watch} selected={selected} onSelect={setSelected} />
                </div>
                <div className="xl:col-span-5">
                  <CandidateDetail
                    data={detail.data}
                    loading={detail.loading}
                    error={detail.error}
                    onRetry={detail.reload}
                  />
                </div>
              </div>

              {/* 选中标的详情：入选原因 / 观察条件 / 1~3 日表现验证 */}
              {detail.data?.candidate ? (
                <div className="mt-4 border-t border-slate-100 pt-4 dark:border-slate-800">
                  <p className="mb-3 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                    选中标的详情 · {detail.data.candidate.name}（{detail.data.candidate.ts_code}）
                  </p>
                  <CandidateDetails data={detail.data} />
                </div>
              ) : null}
            </LayerCard>

            {/* 第四层：历史跟踪与回测 */}
            <LayerCard
              step="第四层"
              title="历史跟踪与回测"
              note="1~3 日持有期真实表现、结算覆盖率、收益分布与评分单调性验证"
              badge={stats.elapsed_ms ? <span className="text-[11px] text-slate-400">扫描耗时 {(Number(stats.elapsed_ms) / 1000).toFixed(1)}s</span> : null}
            >
              <div className="mt-3 flex flex-wrap gap-2">
                {BACKTEST_METRICS.map((label) => (
                  <button
                    key={label}
                    type="button"
                    onClick={() => openModule('backtest')}
                    className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-600 transition-colors hover:border-brand-300 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300"
                  >
                    {label}
                  </button>
                ))}
              </div>
            </LayerCard>

            {/* 第五层：研究工具 */}
            <div id="radar-research">
              <LayerCard
                step="第五层"
                title="研究工具"
                note="历史跟踪 / 策略池 / 评分说明 / 完整回测，点击展开"
              >
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap gap-2">
                    {RESEARCH_TOOLS.map((tool) => {
                      const active = activeModule === tool.key
                      return (
                        <button
                          key={tool.key}
                          type="button"
                          title={tool.desc}
                          onClick={() => openModule(tool.key)}
                          className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                            active
                              ? 'border-brand-300 bg-brand-50 text-brand-700 dark:border-brand-500/40 dark:bg-brand-500/10 dark:text-brand-300'
                              : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-brand-300 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-300'
                          }`}
                        >
                          {active ? `✓ ${tool.label}` : tool.label}
                        </button>
                      )
                    })}
                  </div>
                  {activeModule ? (
                    <span className="text-[11px] text-slate-400">
                      已展开：{RESEARCH_TOOLS.find((t) => t.key === activeModule)?.label}
                      <button
                        type="button"
                        onClick={() => setActiveModule('')}
                        className="ml-2 rounded border border-slate-200 px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        收起
                      </button>
                    </span>
                  ) : null}
                </div>

                {activeModule ? (
                  <div className="mt-4 border-t border-slate-100 pt-4 dark:border-slate-800">
                    {activeModule === 'history' ? <HistoryTab days={histDays} onDaysChange={setHistDays} /> : null}
                    {activeModule === 'backtest' ? <BacktestTab /> : null}
                    {activeModule === 'pool' ? <PoolTab /> : null}
                    {activeModule === 'guide' ? <GuideTab meta={meta} /> : null}
                  </div>
                ) : null}
              </LayerCard>
            </div>
          </div>
        ) : null}
      </AsyncBlock>
    </PageShell>
  )
}
