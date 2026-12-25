import React, { useEffect, useState } from 'react'
import { api } from '../lib/api.js'

/**
 * 选股事后回填面板（重点展示）。
 * 机制：T 日收盘后观察池落库 → T+1 开盘价入场（涨停/停牌买不进记不可入场）
 * → d1/d2/d3 = T+2/T+3/T+4 收盘收益逐日回填（跌停顺延、扣双边成本 0.25%）。
 * 数据：/public/overview history 聚合（真实回填结果，样本量明示）。
 */
const pct = (v) => (v == null ? '待回填' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`)
const tone = (v) => (v == null ? 'text-slate-500' : v >= 0 ? 'text-[#ff5a5a]' : 'text-[#2fd67c]')

export default function BackfillPanel({ items: itemsProp = null, compact = false }) {
  const [items, setItems] = useState(itemsProp)
  useEffect(() => { if (itemsProp) setItems(itemsProp) }, [itemsProp])
  useEffect(() => {
    if (itemsProp) return
    let alive = true
    api.get('/public/overview').then((d) => alive && setItems(d?.history?.items || [])).catch(() => alive && setItems([]))
    return () => { alive = false }
  }, [itemsProp])

  const rows = items || []
  const agg = ['d1', 'd2', 'd3'].map((k) => {
    const n = rows.reduce((s, r) => s + (r[`n_${k}`] || 0), 0)
    const avg = n ? rows.reduce((s, r) => s + (r[`avg_${k}`] || 0) * (r[`n_${k}`] || 0), 0) / n : null
    return { k, n, avg }
  })
  const win3n = rows.reduce((s, r) => s + (r.n_d3 || 0), 0)
  const win3 = win3n ? rows.reduce((s, r) => s + (r.win3 || 0) * (r.n_d3 || 0), 0) / win3n : null
  const pending = rows.filter((r) => (r.n_d3 || 0) < (r.watch_n || 0)).length
  const steps = ['T日选股落库', 'T+1开盘入场', 'd1回填', 'd2回填', 'd3回填']

  return (
    <section className="relative overflow-hidden rounded-none border border-amber-300/25 bg-gradient-to-br from-amber-400/[0.07] via-white/[0.02] to-transparent p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-extrabold tracking-tight text-slate-50">选股事后回填</h2>
        <span className="text-[16px] text-amber-200/90">选完不算数 · 逐日回填真实收益验算</span>
        <span className="ml-auto font-mono text-[16px] text-slate-400">近{rows.length}日 · {pending}日未回填满</span>
      </div>

      {/* 回填流水线 */}
      <div className="mt-3 flex items-center">
        {steps.map((s, i) => (
          <React.Fragment key={s}>
            <div className="flex flex-col items-center gap-1">
              <span className={`size-2.5 rounded-full ${i < 2 ? 'bg-slate-400' : 'animate-pulse bg-amber-300 shadow-[0_0_12px_rgba(252,211,77,.8)]'}`} />
              <span className="whitespace-nowrap text-[14px] text-slate-400">{s}</span>
            </div>
            {i < steps.length - 1 && <div className="mx-1 mb-4 h-px flex-1 bg-gradient-to-r from-slate-600 to-amber-300/60" />}
          </React.Fragment>
        ))}
      </div>

      {/* 聚合结果 */}
      <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {agg.map(({ k, n, avg }) => (
          <div key={k} className="border border-white/10 bg-black/25 px-3 py-2">
            <div className="font-mono text-[14px] uppercase tracking-widest text-slate-500">{k} 均值 · n={n}</div>
            <div className={`font-mono text-2xl font-extrabold ${tone(avg)}`}>{pct(avg)}</div>
          </div>
        ))}
        <div className="border border-white/10 bg-black/25 px-3 py-2">
          <div className="font-mono text-[14px] uppercase tracking-widest text-slate-500">d3 胜率 · n={win3n}</div>
          <div className="font-mono text-2xl font-extrabold text-slate-100">{win3 == null ? '待回填' : `${(win3 * 100).toFixed(1)}%`}</div>
        </div>
      </div>

      {/* 逐日回填进度 */}
      {!compact && (
        <div className="mt-3 space-y-1">
          {rows.slice(0, 6).map((r) => (
            <div key={r.trade_date} className="flex items-center gap-2 font-mono text-[16px]">
              <span className="w-[74px] shrink-0 text-slate-400">{r.trade_date}</span>
              <span className="hidden w-16 shrink-0 text-slate-500 sm:inline">观察{r.watch_n}只</span>
              {['d1', 'd2', 'd3'].map((k) => (
                <span key={k} className="flex min-w-0 flex-1 items-center gap-1.5">
                  <span className={`size-1.5 shrink-0 rounded-full ${(r[`n_${k}`] || 0) > 0 ? 'bg-amber-300' : 'bg-slate-700'}`} />
                  <span className={tone(r[`avg_${k}`])}>{k} {pct(r[`avg_${k}`])}</span>
                  <span className="hidden text-slate-600 md:inline">({r[`n_${k}`] || 0})</span>
                </span>
              ))}
            </div>
          ))}
          {rows.length === 0 && <p className="text-xs text-slate-500">回填数据暂无（接口未返回，不编造）。</p>}
        </div>
      )}
      <p className="mt-2 text-[14px] leading-relaxed text-slate-500">
        口径：T+1 开盘入场（开盘涨停/停牌记买不进，不计入分母），d1/d2/d3=T+2/T+3/T+4 收盘，退出日跌停顺延，已扣双边成本 0.25%。样本小，数字只作验算不代表胜率承诺。
      </p>
    </section>
  )
}
