import React, { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../lib/api.js'
import { fmtAmount, fmtPct } from '../lib/format.js'

/** 大盘驾驶舱 MVP：结论卡 + 四灯 + 板块资金粒子流 + 情绪/量能/热力图。
 * 数据 /api/v1/cockpit/frame，60 秒刷新；失败保留上帧并明示时间，不白屏不编造。 */

const TIPS = {
  flow: '主力净流入 = 大单买入 − 大单卖出（东财算法估算，不是真实账户数据），≈大资金态度',
  seal: '封板率 = 触及涨停后封住的比例，越高说明追涨资金越坚决',
  streak: '连板 = 连续涨停天数，最高板代表短线资金的风险偏好',
  volume: '量能 = 今日成交额折算全天后与 20 日均额的比值，>1 放量、<1 缩量',
}
const Tip = ({ k }) => (
  <span title={TIPS[k]} className="ml-1 cursor-help text-slate-500" aria-label={TIPS[k]}>?</span>
)
const tone = (v) => (v == null || v === 0 ? 'text-slate-400' : v > 0 ? 'text-rose-400' : 'text-emerald-400')
const LIGHT = { green: '#34d399', yellow: '#fbbf24', red: '#f87171' }

function ParticleFlow({ flows, animate }) {
  const ref = useRef(null)
  const dataRef = useRef(flows)
  dataRef.current = flows
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    let raf = 0
    let particles = []
    const resize = () => {
      const r = canvas.parentElement.getBoundingClientRect()
      canvas.width = Math.max(320, r.width) * devicePixelRatio
      canvas.height = 360 * devicePixelRatio
      canvas.style.width = '100%'
      canvas.style.height = '360px'
    }
    resize()
    window.addEventListener('resize', resize)
    const spawn = (w, h) => {
      const list = dataRef.current.slice(0, 18)
      if (!list.length) return
      const maxAbs = Math.max(...list.map((f) => Math.abs(f.net_inflow)), 1)
      const cap = w / devicePixelRatio < 640 ? 300 : 600
      particles = []
      list.forEach((f, i) => {
        const n = Math.max(2, Math.round((Math.abs(f.net_inflow) / maxAbs) * 40))
        const y = ((i + 0.5) / list.length) * h
        for (let j = 0; j < n && particles.length < cap; j += 1) {
          particles.push({
            f, y, t: Math.random(),
            speed: 0.0016 + (Math.abs(f.net_inflow) / maxAbs) * 0.004,
            r: (1 + (Math.abs(f.net_inflow) / maxAbs) * 2.4) * devicePixelRatio,
            jitter: (Math.random() - 0.5) * 10 * devicePixelRatio,
          })
        }
      })
    }
    const draw = () => {
      const w = canvas.width
      const h = canvas.height
      const list = dataRef.current.slice(0, 18)
      ctx.clearRect(0, 0, w, h)
      ctx.font = `${12 * devicePixelRatio}px sans-serif`
      // 左：全市场节点
      ctx.fillStyle = 'rgba(148,163,184,.9)'
      ctx.beginPath(); ctx.arc(56 * devicePixelRatio, h / 2, 26 * devicePixelRatio, 0, 7); ctx.fill()
      ctx.fillStyle = '#0b1220'; ctx.textAlign = 'center'
      ctx.fillText('全市场', 56 * devicePixelRatio, h / 2 + 4 * devicePixelRatio)
      list.forEach((f, i) => {
        const y = ((i + 0.5) / list.length) * h
        const x = w - 150 * devicePixelRatio
        ctx.strokeStyle = f.net_inflow >= 0 ? 'rgba(244,63,94,.18)' : 'rgba(16,185,129,.18)'
        ctx.lineWidth = Math.max(1, Math.min(10, Math.abs(f.net_inflow) / 3e8)) * devicePixelRatio
        ctx.beginPath(); ctx.moveTo(82 * devicePixelRatio, h / 2)
        ctx.bezierCurveTo(w * 0.45, h / 2, w * 0.55, y, x, y); ctx.stroke()
        ctx.fillStyle = 'rgba(226,232,240,.95)'; ctx.textAlign = 'left'
        ctx.fillText(`${f.name} ${f.net_inflow >= 0 ? '+' : ''}${(f.net_inflow / 1e8).toFixed(0)}亿`, x + 8 * devicePixelRatio, y + 4 * devicePixelRatio)
      })
      if (animate && !document.hidden) {
        if (!particles.length) spawn(w, h)
        particles.forEach((p) => {
          p.t += p.speed * (p.f.net_inflow >= 0 ? 1 : -1)
          if (p.t > 1) p.t = 0
          if (p.t < 0) p.t = 1
          const x0 = 82 * devicePixelRatio; const x1 = w - 150 * devicePixelRatio
          const x = x0 + (x1 - x0) * p.t
          const y = h / 2 + (p.y - h / 2) * (p.t * p.t * (3 - 2 * p.t)) + p.jitter * Math.sin(p.t * 6)
          ctx.fillStyle = p.f.net_inflow >= 0 ? 'rgba(251,113,133,.85)' : 'rgba(52,211,153,.85)'
          ctx.beginPath(); ctx.arc(x, y, p.r, 0, 7); ctx.fill()
        })
        raf = requestAnimationFrame(draw)
      }
    }
    draw()
    const iv = animate ? setInterval(() => { particles = [] }, 60000) : null
    return () => { cancelAnimationFrame(raf); window.removeEventListener('resize', resize); if (iv) clearInterval(iv) }
  }, [animate, flows])
  return <canvas ref={ref} className="block w-full" role="img" aria-label="板块资金流向粒子图" />
}

export default function CockpitPage() {
  const [frame, setFrame] = useState(null)
  const [error, setError] = useState(null)
  const [beginner, setBeginner] = useState(true)
  const [animate, setAnimate] = useState(true)
  const [showTable, setShowTable] = useState(false)
  const [openLight, setOpenLight] = useState(null)

  useEffect(() => {
    let alive = true
    const load = async () => {
      if (document.hidden) return
      try {
        const d = await api.get('/cockpit/frame')
        if (alive) { setFrame(d); setError(null) }
      } catch (e) {
        if (alive) setError(e.message || '请求失败')
      }
    }
    load()
    const iv = setInterval(load, 60000)
    return () => { alive = false; clearInterval(iv) }
  }, [])

  const flows = useMemo(() => [...(frame?.flows || [])].sort((a, b) => b.net_inflow - a.net_inflow), [frame])
  const br = frame?.breadth
  const senti = frame?.sentiment
  const ladder = frame?.ladder

  if (!frame && !error) return <div className="p-6 text-slate-400">驾驶舱加载中…</div>
  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4" style={{ background: 'transparent' }}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold text-slate-100">大盘驾驶舱</h1>
        <span className="text-xs text-slate-400">
          {frame?.scope} · 数据时间 {frame?.as_of || frame?.generated_at || '暂无'}
          {frame?.degraded?.length ? ` · 部分数据暂无（${frame.degraded.join('/')}）` : ''}
        </span>
        <div className="ml-auto flex gap-2 text-xs">
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setBeginner(!beginner)}>
            {beginner ? '小白模式开' : '专业模式'}
          </button>
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setAnimate(!animate)}>
            {animate ? '关动画' : '开动画'}
          </button>
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setShowTable(!showTable)}>
            {showTable ? '看动画' : '看表格'}
          </button>
        </div>
      </div>
      {error && <div className="glass rounded-xl p-3 text-sm text-amber-300">刷新失败（{error}），以下为上一帧数据，时间见上方。</div>}

      {beginner && (
        <section className="glass rounded-2xl p-5">
          <div className="text-xs text-slate-400">一句话看懂今天</div>
          <p className="mt-1 text-lg leading-relaxed text-slate-100">{frame?.conclusion || '数据暂无'}</p>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(frame?.lights || []).map((l) => (
              <button key={l.key} className="glass rounded-xl p-3 text-left" onClick={() => setOpenLight(openLight === l.key ? null : l.key)}>
                <span className="inline-block h-3 w-3 rounded-full" style={{ background: LIGHT[l.level] || '#94a3b8' }} />
                <span className="ml-2 text-sm text-slate-200">{l.label}</span>
                {openLight === l.key && <div className="mt-2 text-xs leading-relaxed text-slate-400">{l.basis}</div>}
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="glass rounded-2xl p-5">
        <h2 className="text-base font-medium text-slate-100">钱往哪走：全市场 → 板块<Tip k="flow" /></h2>
        <p className="mt-1 text-xs text-slate-400">{frame?.flow_note}；红=净流入、绿=净流出，线越粗金额越大。</p>
        {!flows.length && <p className="py-8 text-center text-slate-400">板块资金流暂无，稍后自动重试。</p>}
        {flows.length > 0 && !showTable && <ParticleFlow flows={flows} animate={animate} />}
        {flows.length > 0 && showTable && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-slate-400"><th className="py-1">板块</th><th>涨跌幅</th><th>主力净流入（估算）</th><th>涨/跌家数</th></tr></thead>
              <tbody>
                {flows.map((f) => (
                  <tr key={f.code} className="border-t border-white/5">
                    <td className="py-1.5 text-slate-200">{f.name}</td>
                    <td className={tone(f.pct_chg)}>{fmtPct(f.pct_chg)}</td>
                    <td className={tone(f.net_inflow)}>{fmtAmount(f.net_inflow)}</td>
                    <td className="text-slate-400">{f.up_count ?? '—'}/{f.down_count ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid gap-4 md:grid-cols-3">
        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">情绪仪表</h2>
          {senti?.score != null ? (
            <>
              <div className="mt-2 text-4xl font-semibold text-slate-100">{senti.score}<span className="text-base text-slate-400"> / 100 · {senti.level}</span></div>
              <div className="mt-3 h-2 rounded-full bg-white/10">
                <div className="h-2 rounded-full bg-gradient-to-r from-emerald-400 via-amber-400 to-rose-500" style={{ width: `${Math.min(100, senti.score)}%` }} />
              </div>
              <p className="mt-3 text-sm text-slate-300">
                涨停 {br?.limit_up ?? '—'} 家 · 跌停 {br?.limit_down ?? '—'} 家 · 封板率<Tip k="seal" /> {br?.seal_rate != null ? `${(br.seal_rate * 100).toFixed(0)}%` : '暂无'}
              </p>
              <p className="mt-1 text-sm text-slate-300">
                最高连板<Tip k="streak" /> {ladder?.max_streak ?? '—'} 板
                {ladder?.tiers?.length ? `（${ladder.tiers.map((t) => `${t.streak}板${t.count}家`).join('、')}）` : ''}
              </p>
            </>
          ) : <p className="py-6 text-slate-400">情绪数据暂无</p>}
        </section>

        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">量能温度计<Tip k="volume" /></h2>
          {br?.amount ? (
            <>
              <div className="mt-2 text-3xl font-semibold text-slate-100">{fmtAmount(br.amount)}</div>
              <p className="mt-2 text-sm text-slate-300">
                {senti?.amount_ratio != null
                  ? `折算全天为 20 日均额的 ${senti.amount_ratio.toFixed(2)} 倍，${senti.amount_ratio >= 1.1 ? '放量，真金白银进场' : senti.amount_ratio < 0.85 ? '缩量，资金观望' : '量能平稳'}`
                  : '暂无均额对比'}
              </p>
              <p className="mt-1 text-sm text-slate-300">上涨 {br.up ?? '—'} 家 / 下跌 {br.down ?? '—'} 家</p>
            </>
          ) : <p className="py-6 text-slate-400">量能数据暂无</p>}
        </section>

        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">主要指数</h2>
          <ul className="mt-2 space-y-1.5 text-sm">
            {(frame?.indexes || []).map((i) => (
              <li key={i.name} className="flex justify-between">
                <span className="text-slate-300">{i.name}</span>
                <span className={tone(i.pct_chg)}>{fmtPct(i.pct_chg)}</span>
              </li>
            ))}
            {!frame?.indexes?.length && <li className="text-slate-400">指数数据暂无</li>}
          </ul>
        </section>
      </div>

      <section className="glass rounded-2xl p-5">
        <h2 className="text-base font-medium text-slate-100">板块热力图（行业资金流榜，颜色=平均涨跌幅）</h2>
        <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-6">
          {(frame?.heat || []).map((h) => {
            const p = h.pct_chg ?? 0
            const bg = p >= 0 ? `rgba(244,63,94,${Math.min(0.75, 0.12 + p * 0.12)})` : `rgba(16,185,129,${Math.min(0.75, 0.12 - p * 0.12)})`
            return (
              <div key={h.code} className="rounded-lg p-2 text-center" style={{ background: bg }} title={`${h.name} ${fmtPct(h.pct_chg)}`}>
                <div className="truncate text-xs text-slate-100">{h.name}</div>
                <div className="text-xs text-slate-100">{fmtPct(h.pct_chg)}</div>
              </div>
            )
          })}
          {!frame?.heat?.length && <p className="col-span-full py-6 text-center text-slate-400">热力图数据暂无</p>}
        </div>
      </section>

      <p className="pb-4 text-center text-xs text-slate-500">
        本页仅提供数据辅助分析，不构成投资建议；主力净流入为算法估算口径。{frame?.scope}。
      </p>
    </div>
  )
}
