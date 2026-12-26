import React, { useEffect, useRef, useState } from 'react'

/** 全动画大屏共享视觉组件：每维度一种动画，文字只留标签+关键数字。
 * 数据全部由调用方传入真实接口值；估算/暂无由调用方明示，本文件不编造。 */

export const RED = '#f6465d'
export const GREEN = '#2ebd85'
export const AMBER = '#f0b90b'
export const reducedMotion = () =>
  typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches

export function CountNum({ value, decimals = 0, animate = true, className = '' }) {
  const [shown, setShown] = useState(animate ? 0 : value)
  const prev = useRef(0)
  useEffect(() => {
    if (value == null || Number.isNaN(Number(value))) return undefined
    if (!animate) { setShown(value); prev.current = value; return undefined }
    const from = prev.current
    const to = Number(value)
    const t0 = performance.now()
    let raf = 0
    const f = (t) => {
      const p = Math.min(1, (t - t0) / 1400)
      const e = 1 - Math.pow(1 - p, 3)
      setShown(from + (to - from) * e)
      if (p < 1) raf = requestAnimationFrame(f)
      else prev.current = to
    }
    raf = requestAnimationFrame(f)
    return () => cancelAnimationFrame(raf)
  }, [value, animate])
  if (value == null || Number.isNaN(Number(value))) return <span className={className}>暂无</span>
  return (
    <span className={className}>
      {Number(shown).toLocaleString('zh-CN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}
    </span>
  )
}

export function AnimCard({ label, sub, children, onClick, className = '' }) {
  const Tag = onClick ? 'button' : 'section'
  return (
    <Tag
      onClick={onClick}
      className={`glass glass-card relative overflow-hidden rounded-2xl p-3 text-left sm:p-4 ${onClick ? 'cursor-pointer transition hover:border-white/30' : ''} ${className}`}
    >
      <div className="kicker !text-[13px]">{label}</div>
      {children}
      {sub && <div className="mt-1.5 text-[13px] leading-relaxed text-slate-300">{sub}</div>}
      {onClick && <div className="absolute right-3 top-3 text-[13px] text-slate-400">详情 ›</div>}
    </Tag>
  )
}

function useCanvas(draw, deps, height) {
  const ref = useRef(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    let raf = 0
    let alive = true
    const render = (t) => {
      if (!alive) return
      const dpr = Math.min(2, devicePixelRatio || 1)
      const wCss = canvas.clientWidth || canvas.parentElement?.clientWidth || 300
      canvas.width = wCss * dpr
      canvas.height = height * dpr
      canvas.style.height = `${height}px`
      const cont = draw(ctx, canvas.width, canvas.height, t)
      if (cont) raf = requestAnimationFrame(render)
    }
    raf = requestAnimationFrame(render)
    return () => { alive = false; cancelAnimationFrame(raf) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return ref
}

/** 情绪仪表：指针扫到分数 */
export function Gauge({ score, animate = true, height = 118 }) {
  const ref = useCanvas((ctx, w, h, t) => {
    const p = animate ? Math.min(1, (t % 100000) / 1600) : 1
    const e = 1 - Math.pow(1 - Math.min(1, p), 3)
    const cx = w / 2; const cy = h * 0.94; const R = Math.min(w * 0.38, h * 0.88)
    ctx.clearRect(0, 0, w, h)
    ctx.lineWidth = Math.max(8, w * 0.045); ctx.lineCap = 'round'
    ctx.strokeStyle = '#22375a'
    ctx.beginPath(); ctx.arc(cx, cy, R, Math.PI, 2 * Math.PI); ctx.stroke()
    const frac = Math.max(0, Math.min(1, (score || 0) / 100)) * e
    ctx.strokeStyle = score >= 60 ? RED : score >= 40 ? AMBER : GREEN
    ctx.beginPath(); ctx.arc(cx, cy, R, Math.PI, Math.PI + Math.PI * frac); ctx.stroke()
    const na = Math.PI + Math.PI * frac
    ctx.strokeStyle = '#fff'; ctx.lineWidth = 3
    ctx.beginPath(); ctx.moveTo(cx, cy)
    ctx.lineTo(cx + Math.cos(na) * R * 0.82, cy + Math.sin(na) * R * 0.82); ctx.stroke()
    ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(cx, cy, 5, 0, 7); ctx.fill()
    return animate && p < 1
  }, [score, animate], height)
  return <canvas ref={ref} className="block w-full" role="img" aria-label={`情绪分 ${score ?? '暂无'}`} />
}

/** 六维雷达：动画展开 */
export function RadarDims({ dims, animate = true, height = 150 }) {
  const key = (dims || []).map((d) => d.value).join(',')
  const ref = useCanvas((ctx, w, h, t) => {
    const list = dims || []
    if (!list.length) return false
    const p = animate ? Math.min(1, (t % 100000) / 1500) : 1
    const e = 1 - Math.pow(1 - Math.min(1, p), 3)
    const cx = w / 2; const cy = h / 2; const R = Math.min(w, h) * 0.34
    ctx.clearRect(0, 0, w, h)
    const pt = (i, r) => {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / list.length
      return [cx + Math.cos(a) * r, cy + Math.sin(a) * r]
    }
    for (let ring = 1; ring <= 3; ring += 1) {
      ctx.strokeStyle = 'rgba(140,170,210,.25)'; ctx.beginPath()
      list.forEach((_, i) => { const [x, y] = pt(i, (R * ring) / 3); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y) })
      ctx.closePath(); ctx.stroke()
    }
    ctx.beginPath()
    list.forEach((d, i) => {
      const [x, y] = pt(i, (R * Math.max(0, Math.min(100, d.value || 0))) / 100 * e)
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)
    })
    ctx.closePath()
    ctx.fillStyle = 'rgba(255,184,77,.32)'; ctx.fill()
    ctx.strokeStyle = AMBER; ctx.lineWidth = 2; ctx.stroke()
    ctx.font = `${Math.max(13, w * 0.042)}px sans-serif`; ctx.textAlign = 'center'
    list.forEach((d, i) => {
      const [x, y] = pt(i, R + 16)
      ctx.fillStyle = '#9db4d2'
      ctx.fillText((d.label || '').slice(0, 4), x, y)
      ctx.fillStyle = '#e8eef7'
      ctx.font = `bold ${Math.max(13, w * 0.042)}px sans-serif`
      ctx.fillText(d.value == null ? '—' : String(Math.round(d.value)), x, y + Math.max(14, w * 0.045))
      ctx.font = `${Math.max(13, w * 0.042)}px sans-serif`
    })
    return animate && p < 1
  }, [key, animate], height)
  return <canvas ref={ref} className="block w-full" role="img" aria-label="情绪六维雷达" />
}

/** 涨跌两军对垒条 */
export function Tug({ up, down, animate = true }) {
  const total = (up || 0) + (down || 0)
  const upPct = total ? (up / total) * 100 : 50
  const [w, setW] = useState(animate ? 50 : upPct)
  useEffect(() => {
    if (!animate) { setW(upPct); return undefined }
    const id = requestAnimationFrame(() => setW(upPct))
    return () => cancelAnimationFrame(id)
  }, [upPct, animate])
  return (
    <div>
      <div className="mt-3 flex h-9 overflow-hidden rounded-lg">
        <div style={{ width: `${w}%`, transition: animate ? 'width 1.6s cubic-bezier(.2,.9,.3,1)' : 'none' }}
          className="bg-gradient-to-r from-red-900 to-[#f6465d]" />
        <div style={{ width: `${100 - w}%`, transition: animate ? 'width 1.6s cubic-bezier(.2,.9,.3,1)' : 'none' }}
          className="bg-gradient-to-r from-[#2ebd85] to-emerald-900" />
      </div>
      <div className="mt-1 flex items-baseline justify-between font-extrabold">
        <span className="text-2xl text-[#f6465d]">▲ <CountNum value={up} animate={animate} /></span>
        <span className="text-[13px] font-normal text-slate-300">上涨 {total ? upPct.toFixed(1) : '—'}%</span>
        <span className="text-2xl text-[#2ebd85]"><CountNum value={down} animate={animate} /> ▼</span>
      </div>
    </div>
  )
}

const HIST_COLORS = ['#ff3b3b', '#f6465d', '#ff7a5a', '#ff9a76', '#ffb199', '#8fa3bd',
  '#7dffc9', '#2ebd85', '#17a85c', '#0d8a46', '#065f2e']

/** 涨跌分布直方图：柱子生长 */
export function HistBars({ histogram, animate = true }) {
  const list = histogram || []
  const max = Math.max(...list.map((x) => x.count || 0), 1)
  const [on, setOn] = useState(!animate)
  useEffect(() => {
    if (!animate) { setOn(true); return undefined }
    const id = requestAnimationFrame(() => setOn(true))
    return () => cancelAnimationFrame(id)
  }, [animate])
  if (!list.length) return <div className="py-8 text-center text-sm text-slate-400">分布暂无</div>
  return (
    <div className="mt-6 flex h-24 items-end gap-1 sm:gap-1.5">
      {list.map((b, i) => (
        <div key={b.label} className="relative flex-1 rounded-t"
          style={{
            height: on ? `${Math.max(3, ((b.count || 0) / max) * 100)}%` : '0%',
            background: HIST_COLORS[i] || '#8fa3bd',
            transition: animate ? 'height 1.3s cubic-bezier(.2,.9,.3,1)' : 'none',
          }}
          title={`${b.label} ${b.count} 家`}>
          <i className="absolute -top-5 left-1/2 -translate-x-1/2 whitespace-nowrap text-[12px] not-italic text-slate-200">{b.count}</i>
          <em className="absolute -bottom-5 left-1/2 -translate-x-1/2 whitespace-nowrap text-[11px] not-italic text-slate-400">{b.label}</em>
        </div>
      ))}
    </div>
  )
}

/** 连板阶梯 */
export function Steps({ tiers, animate = true }) {
  const list = [...(tiers || [])].sort((a, b) => a.streak - b.streak)
  const [on, setOn] = useState(!animate)
  useEffect(() => {
    if (!animate) { setOn(true); return undefined }
    const id = requestAnimationFrame(() => setOn(true))
    return () => cancelAnimationFrame(id)
  }, [animate])
  if (!list.length) return <div className="py-8 text-center text-sm text-slate-400">梯队暂无</div>
  const maxStreak = Math.max(...list.map((t) => t.streak || 1), 1)
  return (
    <div className="mb-5 mt-6 flex h-24 items-end gap-2">
      {list.map((t) => (
        <div key={t.streak} className="relative flex-1 rounded-t-md bg-gradient-to-b from-[#ff7a5a] to-red-800"
          style={{
            height: on ? `${18 + (t.streak / maxStreak) * 78}%` : '0%',
            transition: animate ? 'height 1.2s ease' : 'none',
          }}>
          <i className="absolute -top-6 left-1/2 -translate-x-1/2 whitespace-nowrap text-[13px] not-italic text-slate-100">{t.count}家</i>
          <em className="absolute -bottom-6 left-1/2 -translate-x-1/2 whitespace-nowrap text-[12px] not-italic text-slate-400">{t.streak}板</em>
        </div>
      ))}
    </div>
  )
}

/** 跌停瀑布：绿色雨线 */
export function Falls({ animate = true, density = 70, height = 118 }) {
  const drops = useRef(null)
  if (!drops.current) {
    drops.current = Array.from({ length: density }, () => ({
      x: Math.random(), y: Math.random(), s: 0.004 + Math.random() * 0.01, l: 8 + Math.random() * 22,
    }))
  }
  const ref = useCanvas((ctx, w, h) => {
    ctx.clearRect(0, 0, w, h)
    ctx.strokeStyle = 'rgba(47,214,124,.75)'; ctx.lineWidth = 2; ctx.lineCap = 'round'
    drops.current.forEach((d) => {
      ctx.beginPath(); ctx.moveTo(d.x * w, d.y * h); ctx.lineTo(d.x * w, d.y * h + d.l); ctx.stroke()
      if (animate) { d.y += d.s; if (d.y > 1) { d.y = -0.05; d.x = Math.random() } }
    })
    return animate && !document.hidden
  }, [animate], height)
  return <canvas ref={ref} className="block w-full" role="img" aria-label="跌停瀑布" />
}

/** 量能温度计 */
export function Thermo({ fillPct, animate = true }) {
  const [h, setH] = useState(animate ? 0 : fillPct)
  useEffect(() => {
    if (!animate) { setH(fillPct); return undefined }
    const id = requestAnimationFrame(() => setH(fillPct))
    return () => cancelAnimationFrame(id)
  }, [fillPct, animate])
  return (
    <div className="relative mx-auto my-2 h-28 w-11 overflow-hidden rounded-full border-2 border-[#33507e] bg-[#0b1626]">
      <div className="absolute bottom-0 left-0 right-0 bg-gradient-to-t from-[#ff7a3d] to-[#ffd166]"
        style={{ height: `${Math.max(0, Math.min(100, h || 0))}%`, transition: animate ? 'height 1.8s ease' : 'none' }}>
        <div className="anim-wave absolute -top-2 left-[-20%] h-4 w-[140%] rounded-[50%] bg-white/25" />
      </div>
    </div>
  )
}

/** 风险警报灯 */
export function Alarm({ danger = true }) {
  return <div className={`${danger ? 'anim-alarm' : 'anim-alarm-calm'} mx-auto my-2 h-14 w-14 rounded-full`} role="img" aria-label={danger ? '风险警报' : '风险平稳'} />
}

/** 指数迷你线描绘（真实收盘曲线） */
export function Spark({ pts, up, animate = true, height = 24 }) {
  const list = (pts || []).filter((v) => v != null && Number.isFinite(Number(v)))
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const len = el.getTotalLength ? el.getTotalLength() : 160
    el.style.strokeDasharray = String(len)
    el.style.strokeDashoffset = animate ? String(len) : '0'
    el.style.transition = 'none'
    const id = requestAnimationFrame(() => {
      el.style.transition = animate ? 'stroke-dashoffset 1.8s ease' : 'none'
      el.style.strokeDashoffset = '0'
    })
    return () => cancelAnimationFrame(id)
  }, [list.join(','), animate])
  if (list.length < 2) return <span className="text-[13px] text-slate-400">曲线暂无</span>
  const w = 88; const h = 26
  const min = Math.min(...list); const max = Math.max(...list); const span = max - min || 1
  const points = list.map((v, i) => `${(i / (list.length - 1)) * w},${h - 3 - ((v - min) / span) * (h - 6)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} height={height} className="min-w-0 flex-1" role="img" aria-label="近30日收盘曲线">
      <polyline ref={ref} points={points} fill="none" stroke={up ? RED : GREEN} strokeWidth="2" />
    </svg>
  )
}

/** 资金粒子流：中心全市场，右红流入、左绿流出，粒子密度/线粗=净额 */
export function ParticleFlow({ items, centerLabel = '全市场', animate = true, onPick, height = 300, cap = 400 }) {
  const dataRef = useRef(items)
  dataRef.current = items
  const particles = useRef([])
  const ref = useCanvas((ctx, w, h, t) => {
    const list = dataRef.current || []
    ctx.clearRect(0, 0, w, h)
    const cx = w / 2; const cy = h / 2
    const inflow = list.filter((x) => x.net > 0).slice(0, 5)
    const outflow = list.filter((x) => x.net < 0).slice(0, 5)
    const nodes = [
      ...inflow.map((x, i) => ({ ...x, x: w * 0.82, y: h * (0.1 + i * (0.8 / Math.max(1, inflow.length - 1 || 1))) })),
      ...outflow.map((x, i) => ({ ...x, x: w * 0.18, y: h * (0.1 + i * (0.8 / Math.max(1, outflow.length - 1 || 1))) })),
    ]
    const maxAbs = Math.max(...nodes.map((n) => Math.abs(n.net)), 1)
    const pulse = 16 + (animate ? Math.sin(t / 300) * 3 : 0)
    const gr = ctx.createRadialGradient(cx, cy, 0, cx, cy, pulse * 3)
    gr.addColorStop(0, 'rgba(120,200,255,.95)'); gr.addColorStop(1, 'rgba(120,200,255,0)')
    ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(cx, cy, pulse * 3, 0, 7); ctx.fill()
    ctx.fillStyle = '#dff2ff'; ctx.font = `bold ${Math.max(15, w * 0.032)}px sans-serif`; ctx.textAlign = 'center'
    ctx.fillText(centerLabel, cx, cy + 5)
    nodes.forEach((nd) => {
      const mx = (cx + nd.x) / 2; const my = (cy + nd.y) / 2 - h * 0.07
      ctx.strokeStyle = nd.net > 0 ? 'rgba(255,90,90,.35)' : 'rgba(47,214,124,.35)'
      ctx.lineWidth = Math.max(1.2, (Math.abs(nd.net) / maxAbs) * 7)
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.quadraticCurveTo(mx, my, nd.x, nd.y); ctx.stroke()
      ctx.fillStyle = nd.net > 0 ? '#ff8fa0' : '#7dffc9'
      ctx.font = `${Math.max(13, w * 0.028)}px sans-serif`
      ctx.fillText(`${nd.name} ${nd.net > 0 ? '+' : ''}${(nd.net / 1e8).toFixed(1)}亿`, nd.x, nd.y - 10)
      const capNow = w < 640 ? Math.min(300, cap) : cap
      if (animate && !document.hidden && Math.random() < (Math.abs(nd.net) / maxAbs) * 0.85 && particles.current.length < capNow) {
        particles.current.push({ nd, p: 0, s: 0.006 + Math.random() * 0.008 })
      }
    })
    particles.current = particles.current.filter((p) => p.p <= 1)
    particles.current.forEach((p) => {
      if (animate) p.p += p.s
      const q = p.nd.net > 0 ? p.p : 1 - p.p
      const mt = 1 - q
      const mx = (cx + p.nd.x) / 2; const my = (cy + p.nd.y) / 2 - h * 0.07
      const px = mt * mt * cx + 2 * mt * q * mx + q * q * p.nd.x
      const py = mt * mt * cy + 2 * mt * q * my + q * q * p.nd.y
      ctx.fillStyle = p.nd.net > 0 ? '#f6465d' : GREEN
      ctx.beginPath(); ctx.arc(px, py, 3, 0, 7); ctx.fill()
    })
    return animate && !document.hidden
  }, [animate, centerLabel], height)
  const click = (e) => {
    if (!onPick) return
    const r = e.currentTarget.getBoundingClientRect()
    const list = dataRef.current || []
    const inflow = list.filter((x) => x.net > 0).slice(0, 5)
    const outflow = list.filter((x) => x.net < 0).slice(0, 5)
    const side = e.clientX - r.left > r.width / 2 ? inflow : outflow
    if (!side.length) return
    const idx = Math.min(side.length - 1, Math.max(0, Math.floor(((e.clientY - r.top) / r.height) * side.length)))
    onPick(side[idx])
  }
  return <canvas ref={ref} onClick={click} className={`block w-full ${onPick ? 'cursor-pointer' : ''}`} role="img" aria-label="资金流向粒子图" />
}

/** 博主买卖天平 */
export function ScaleBalance({ buyW = 0, sellW = 0, buyLabel, sellLabel, animate = true }) {
  const tilt = Math.max(-10, Math.min(10, (sellW - buyW) * 2.5))
  const buyR = 10 + Math.min(16, buyW * 5)
  const sellR = 10 + Math.min(16, sellW * 5)
  return (
    <svg viewBox="0 0 200 112" className="w-full" role="img" aria-label="博主买卖天平">
      <g className={animate ? 'anim-tilt' : ''} style={{ '--tilt': `${tilt}deg` }}>
        <line x1="25" y1="34" x2="175" y2="34" stroke="#8fa3bd" strokeWidth="3" />
        <circle cx="25" cy="54" r={buyR} fill={RED} opacity="0.9" />
        <circle cx="175" cy="54" r={sellR} fill={GREEN} opacity="0.9" />
        <text x="25" y="92" fill="#ff8fa0" fontSize="13" textAnchor="middle">{buyLabel}</text>
        <text x="175" y="92" fill="#7dffc9" fontSize="13" textAnchor="middle">{sellLabel}</text>
      </g>
      <polygon points="100,86 88,108 112,108" fill="#33507e" />
    </svg>
  )
}

/** 雷达漏斗：阶段条宽动画（对数刻度避免末端看不见） */
export function FunnelAnim({ stages, animate = true }) {
  const list = stages || []
  const max = Math.max(...list.map((s) => s.n || 0), 1)
  const [on, setOn] = useState(!animate)
  useEffect(() => {
    if (!animate) { setOn(true); return undefined }
    const id = requestAnimationFrame(() => setOn(true))
    return () => cancelAnimationFrame(id)
  }, [animate])
  if (!list.length) return <div className="py-8 text-center text-sm text-slate-400">雷达数据暂无</div>
  return (
    <div className="mt-2 space-y-1.5">
      {list.map((s, i) => {
        const pct = s.n ? Math.max(9, (Math.log10(s.n + 1) / Math.log10(max + 1)) * 100) : 4
        return (
          <div key={s.label} className="flex items-center gap-2 text-[13px]">
            <span className="w-12 shrink-0 text-right text-slate-300 sm:w-16">{s.label}</span>
            <div className="h-6 min-w-0 flex-1 overflow-hidden rounded-md bg-white/5">
              <div className="h-full rounded-md" style={{
                width: on ? `${pct}%` : '0%',
                background: `linear-gradient(90deg, rgba(59,130,246,${0.35 + i * 0.14}), rgba(255,90,90,${0.35 + i * 0.14}))`,
                transition: animate ? `width 1.2s cubic-bezier(.2,.9,.3,1) ${i * 0.15}s` : 'none',
              }} />
            </div>
            <b className="shrink-0 text-slate-100"><CountNum value={s.n} animate={animate} /></b>
          </div>
        )
      })}
    </div>
  )
}

/** 通用横条排行（评级/策略/个股资金） */
export function HBars({ rows, animate = true, onPick, fmt = (v) => v }) {
  const list = rows || []
  const max = Math.max(...list.map((r) => Math.abs(r.n || 0)), 1)
  const [on, setOn] = useState(!animate)
  useEffect(() => {
    if (!animate) { setOn(true); return undefined }
    const id = requestAnimationFrame(() => setOn(true))
    return () => cancelAnimationFrame(id)
  }, [animate, list.length])
  if (!list.length) return <div className="py-6 text-center text-sm text-slate-400">暂无</div>
  return (
    <div className="mt-2 space-y-1.5">
      {list.map((r) => {
        const Tag = onPick ? 'button' : 'div'
        return (
          <Tag key={r.label} onClick={onPick ? () => onPick(r) : undefined}
            className={`flex w-full items-center gap-2 text-left text-[13px] ${onPick ? 'cursor-pointer hover:opacity-80' : ''}`}>
            <span className="w-11 shrink-0 truncate text-right text-slate-200 sm:w-24" title={r.label}>{r.label}</span>
            <span className="h-5 min-w-0 flex-1 overflow-hidden rounded bg-white/5">
              <span className="block h-full rounded" style={{
                width: on ? `${Math.max(3, (Math.abs(r.n || 0) / max) * 100)}%` : '0%',
                background: r.color || '#3b82f6',
                transition: animate ? 'width 1.1s cubic-bezier(.2,.9,.3,1)' : 'none',
              }} />
            </span>
            <b className="shrink-0 whitespace-nowrap text-slate-100">{fmt(r.n)}</b>
            {r.extra && <span className="whitespace-nowrap text-slate-500">{r.extra}</span>}
          </Tag>
        )
      })}
    </div>
  )
}

/** 策略池热力点阵：活跃亮、停用暗 */
export function HeatDots({ active = 0, inactive = 0, animate = true }) {
  const total = Math.min(64, (active || 0) + (inactive || 0))
  return (
    <div className="mt-3 flex flex-wrap gap-1.5" role="img" aria-label={`活跃策略 ${active}，停用 ${inactive}`}>
      {Array.from({ length: total }, (_, i) => (
        <span key={i}
          className={`h-3.5 w-3.5 rounded ${i < active ? 'bg-[#f6465d]' : 'bg-slate-700'} ${animate && i < active ? 'anim-pulse-dot' : ''}`}
          style={{ animationDelay: `${(i % 8) * 0.22}s` }} />
      ))}
      {!total && <span className="text-sm text-slate-400">策略数据暂无</span>}
    </div>
  )
}

/** AI 分析光点轨道：光点数=待复核观察池（真实计数） */
export function OrbitAI({ n = 0, animate = true }) {
  const dots = Math.min(12, n || 0)
  return (
    <div className="relative mx-auto my-1 h-32 w-32" role="img" aria-label={`AI 待复核 ${n} 只`}>
      <div className="absolute inset-0 rounded-full border border-dashed border-sky-400/40" />
      <div className="absolute inset-[22%] rounded-full border border-sky-400/25" />
      <div className={`absolute inset-0 ${animate ? 'anim-orbit' : ''}`}>
        {Array.from({ length: dots }, (_, i) => {
          const a = (i / Math.max(1, dots)) * 2 * Math.PI
          return (
            <span key={i} className="absolute h-2.5 w-2.5 rounded-full bg-sky-300 shadow-[0_0_10px_2px_rgba(56,189,248,.7)]"
              style={{ left: `${50 + Math.cos(a) * 48}%`, top: `${50 + Math.sin(a) * 48}%`, transform: 'translate(-50%,-50%)' }} />
          )
        })}
      </div>
      <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 text-center">
        <div className="text-3xl font-extrabold text-sky-200">AI</div>
        <div className="text-[12px] text-slate-300">观察池 {n} 只</div>
      </div>
    </div>
  )
}

/** 事后表现曲线描绘（真实均值序列，null 已由调用方过滤并标注样本） */
export function CurveDraw({ pts, animate = true, height = 92 }) {
  const list = (pts || []).filter((v) => v != null && Number.isFinite(Number(v)))
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const len = el.getTotalLength ? el.getTotalLength() : 400
    el.style.strokeDasharray = String(len)
    el.style.strokeDashoffset = animate ? String(len) : '0'
    const id = requestAnimationFrame(() => {
      el.style.transition = animate ? 'stroke-dashoffset 2s ease' : 'none'
      el.style.strokeDashoffset = '0'
    })
    return () => cancelAnimationFrame(id)
  }, [list.join(','), animate])
  if (list.length < 2) return <div className="py-8 text-center text-sm text-slate-400">样本积累中，曲线暂无</div>
  const w = 320; const h = 100
  const min = Math.min(0, ...list); const max = Math.max(0, ...list); const span = max - min || 1
  const y = (v) => h - 6 - ((v - min) / span) * (h - 12)
  const points = list.map((v, i) => `${(i / (list.length - 1)) * w},${y(v)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ height }} className="w-full" role="img" aria-label="事后表现曲线">
      <line x1="0" x2={w} y1={y(0)} y2={y(0)} stroke="rgba(148,163,184,.4)" strokeDasharray="4 4" />
      <polyline ref={ref} points={points} fill="none" stroke={list[list.length - 1] >= 0 ? RED : GREEN} strokeWidth="2.5" />
      {list.map((v, i) => (
        <circle key={i} cx={(i / (list.length - 1)) * w} cy={y(v)} r="3" fill={v >= 0 ? RED : GREEN} />
      ))}
    </svg>
  )
}
