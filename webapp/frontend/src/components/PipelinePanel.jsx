import React, { useEffect, useState } from 'react'
import { api } from '../lib/api.js'

/** 串联融合流水线：雷达筛选 → 环境定仓上限 → 博主共振校验 → 回填裁判+DSR。
 * 不是参数拼凑；无策略被证明正期望前只给上限与校验，不给买卖点。需登录。 */
const pct = (v) => (v == null ? '暂无' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`)

export default function PipelinePanel() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let alive = true
    const load = () => api.get('/cockpit/pipeline')
      .then((x) => alive && (setD(x), setErr(null)))
      .catch((e) => alive && setErr(e.status === 401 ? '登录后查看串联流水线' : (e.message || '加载失败')))
    load()
    const t = setInterval(load, 120000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  return (
    <section className="glass glass-card relative overflow-hidden rounded-2xl p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="kicker !text-[13px]">串联融合流水线 · PIPELINE</h2>
        <span className="text-sm text-slate-200">雷达筛选 → 环境定仓 → 共振校验 → 回填裁判</span>
        {d && <span className="ml-auto font-mono text-[13px] text-slate-300">{d.trade_date || ''} · 试错记账 {d.trials} 次</span>}
      </div>
      {err && !d && <p className="mt-3 text-[13px] text-slate-400">{err}</p>}
      {d && (
        <>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {d.steps.map((s) => (
              <div key={s.key} className="rounded-xl bg-white/[0.04] p-3">
                <div className="text-[13px] font-semibold text-sky-200">{s.label}</div>
                <div className="mt-1 text-[13px] leading-relaxed text-slate-300">{s.detail}</div>
              </div>
            ))}
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-[13px]">
              <thead><tr className="text-slate-400">
                <th className="py-1 pr-2">#</th><th className="py-1 pr-2">候选</th>
                <th className="py-1 pr-2">六维分</th><th className="py-1 pr-2">共振校验</th><th className="py-1">串联结论</th>
              </tr></thead>
              <tbody>
                {d.candidates.map((c) => (
                  <tr key={c.ts_code} className="border-t border-white/[0.06] text-slate-200">
                    <td className="py-1.5 pr-2 font-mono">{c.rank}</td>
                    <td className="py-1.5 pr-2">{c.name} <span className="font-mono text-slate-400">{String(c.ts_code || '').slice(0, 6)}</span></td>
                    <td className="py-1.5 pr-2 font-mono">{c.score ?? '—'} {c.grade || ''}</td>
                    <td className="py-1.5 pr-2">{c.resonance?.state || '暂无'}
                      <span className="font-mono text-slate-400"> 买{c.resonance?.buy_weight ?? 0}/卖{c.resonance?.sell_weight ?? 0}</span></td>
                    <td className="py-1.5">{c.gate}</td>
                  </tr>
                ))}
                {!d.candidates.length && <tr><td colSpan={5} className="py-2 text-slate-400">观察池暂无</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-3">
            {['d1', 'd2', 'd3'].map((k) => {
              const j = d.judge[k] || {}
              return (
                <div key={k} className="rounded-xl bg-white/[0.04] p-3 text-[13px] text-slate-300">
                  <span className="font-semibold text-slate-100">{k} 裁判</span>
                  <span className="font-mono"> n={j.n} 均值{pct(j.mean)} t={j.t ?? '—'} DSR={j.dsr ?? '—'}</span>
                  <div className="mt-1">{j.verdict}</div>
                </div>
              )
            })}
          </div>
          <p className="mt-2 text-[12px] text-slate-500">{d.disclaimer}；DSR 为 iid 近似，试错数取记账下限，真实门槛只高不低。</p>
        </>
      )}
    </section>
  )
}
