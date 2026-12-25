import React, { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { NAV, FOOTER_NOTE, isNavActive } from '../lib/nav.js'
import { ToastHost } from '../lib/toast.jsx'
import { api } from '../lib/api.js'
import Logo from './Logo.jsx'

function HealthDot() {
  const [state, setState] = useState('checking')
  useEffect(() => {
    let alive = true
    const check = () => api.get('/health').then((d) => alive && setState(d?.status === 'ok' ? 'ok' : 'down')).catch(() => alive && setState('down'))
    check(); const id = setInterval(check, 60000)
    return () => { alive = false; clearInterval(id) }
  }, [])
  const map = { ok: ['bg-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.9)]', '实时在线'], down: ['bg-rose-500 shadow-[0_0_12px_rgba(244,63,94,0.9)]', '连接异常'], checking: ['bg-slate-500', '连接中'] }
  const [dot, text] = map[state]
  return (
    <span className="glass inline-flex items-center gap-2 rounded-full px-4 py-2 text-[14px] font-medium text-slate-300">
      <span className={`size-2.5 animate-pulse rounded-full ${dot}`} />{text}
    </span>
  )
}

const DOCK = [
  { label: '大屏', to: '/screen' },
  { label: '雷达', to: '/strategy' },
  { label: '策略', to: '/strategy/pool' },
  { label: '账户', to: '/holdings' },
]


/** 外部版粒子场（内部版减半密度）：五色辉光点，红上飘绿下沉，110px 内连线；氛围非资金流。 */
function ParticleField({ animate }) {
  const ref = React.useRef(null)
  useEffect(() => {
    if (!animate) return undefined
    const canvas = ref.current; if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    const colors = ['#f6465d', '#2ebd85', '#2dd4bf', '#38bdf8', '#f0b90b']
    let w = 0; let h = 0; let raf = 0; let pts = []
    const resize = () => {
      w = canvas.width = window.innerWidth; h = canvas.height = window.innerHeight
      const n = w < 640 ? 22 : 44
      pts = Array.from({ length: n }, (_, i) => ({
        x: Math.random() * w, y: Math.random() * h,
        vx: (Math.random() - 0.5) * 0.22, vy: (i % 5 === 0 ? -1 : i % 5 === 1 ? 1 : (Math.random() - 0.5)) * 0.18,
        r: 1 + Math.random() * 1.8, c: colors[i % 5], ph: Math.random() * Math.PI * 2,
      }))
    }
    const tick = (t) => {
      ctx.clearRect(0, 0, w, h)
      for (const a of pts) {
        a.x += a.vx; a.y += a.vy
        if (a.x < 0) a.x = w; if (a.x > w) a.x = 0; if (a.y < 0) a.y = h; if (a.y > h) a.y = 0
      }
      for (let i = 0; i < pts.length; i += 1) for (let j = i + 1; j < pts.length; j += 1) {
        const a = pts[i]; const b = pts[j]; const dx = a.x - b.x; const dy = a.y - b.y; const d2 = dx * dx + dy * dy
        if (d2 < 110 * 110) {
          ctx.strokeStyle = `rgba(90,160,230,${0.14 * (1 - Math.sqrt(d2) / 110)})`
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke()
        }
      }
      for (const a of pts) {
        const tw = 0.55 + 0.45 * Math.sin(t / 900 + a.ph)
        ctx.globalAlpha = tw; ctx.fillStyle = a.c; ctx.shadowColor = a.c; ctx.shadowBlur = 8
        ctx.beginPath(); ctx.arc(a.x, a.y, a.r, 0, Math.PI * 2); ctx.fill()
      }
      ctx.globalAlpha = 1; ctx.shadowBlur = 0
      raf = requestAnimationFrame(tick)
    }
    resize(); raf = requestAnimationFrame(tick)
    window.addEventListener('resize', resize)
    return () => { cancelAnimationFrame(raf); window.removeEventListener('resize', resize) }
  }, [animate])
  if (!animate) return null
  return <canvas ref={ref} aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 opacity-[0.85]" />
}

/**
 * 全站外壳 v5：外部版雷达终端风（深空蓝黑+蓝色玻璃+青角标+粒子/网格/扫描线）。
 * 原 v4 说明：：Liquid Glass + Aceternity 光效 + 大字排版。
 * 与编辑式终端 / 顶部胶囊 / 左侧栏全然不同：
 * 顶部是高挑的玻璃穹顶——大字报式巨字品牌 + 极光光晕，
 * 导航是整排大号玻璃磁贴（17px、圆角 18、当前项渐变发光），全部入口平铺不藏下拉；
 * 背景极光光斑缓慢漂移，卡片带鼠标聚光（spotlight 委托）。
 * 手机：巨字品牌缩排 + 底部悬浮玻璃 Dock + 全功能玻璃面板。
 */
export default function Layout({ children }) {
  const location = useLocation()
  const [moreOpen, setMoreOpen] = useState(false)
  const [animate, setAnimate] = useState(() => {
    try { return localStorage.getItem('qd.animate') !== 'off' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches } catch { return true }
  })
  const toggleAnimate = () => setAnimate((v) => { try { localStorage.setItem('qd.animate', v ? 'off' : 'on') } catch {} return !v })
  useEffect(() => { document.documentElement.classList.add('dark'); document.documentElement.style.colorScheme = 'dark' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }); setMoreOpen(false) }, [location.pathname])
  const flat = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.group })))
  const current = flat.find((i) => isNavActive(i.to, location.pathname))

  return (
    <div className={`relative min-h-dvh overflow-x-clip text-slate-100 ${animate ? "" : "anim-paused"}`}>
      {/* 外部版四层背景：网格 + 粒子 + 扫描线（光晕在 body） */}
      <div aria-hidden="true" className="bg-grid pointer-events-none fixed inset-0 z-0" />
      <ParticleField animate={animate} />
      {animate ? <div aria-hidden="true" className="scanline" /> : null}

      <header className="liquid-glass-surface sticky top-0 z-30 border-b border-white/[0.12] bg-[#0a1220]/78 shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_18px_44px_-24px_rgba(0,0,0,0.8)]">
        <div className="relative mx-auto w-full max-w-[1560px] px-4 pb-3 pt-4 md:px-7 md:pb-4 md:pt-5">
          <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
            <NavLink to="/screen" className="flex items-center gap-3.5">
              <span className="glass grid size-12 shrink-0 place-items-center rounded-[14px] md:size-14">
                <Logo size={34} />
              </span>
              <span className="leading-none">
                <span className="display-title block text-xl font-extrabold leading-tight">投研平台</span>
                <span className="mt-1 block text-[13px] font-semibold tracking-[0.34em] text-teal-300/90">QUANT RESEARCH</span>
              </span>
            </NavLink>
            <span className="mb-1 hidden text-[16px] text-slate-400 lg:inline">
              {current ? <>{current.group} <span className="text-slate-600">/</span> <span className="font-semibold text-slate-100">{current.label}</span></> : location.pathname}
            </span>
            <span className="mb-1 ml-auto"><HealthDot /></span>
          </div>

          {/* 大号玻璃磁贴导航：全部入口平铺 */}
          <nav aria-label="主导航" className="mt-4 hidden flex-wrap items-stretch gap-2 md:flex">
            {NAV.map((g) => (
              <div key={g.group} className="flex items-stretch gap-2">
                <span className="flex items-center px-1 text-[13px] font-bold tracking-[0.22em] text-slate-500">{g.group}</span>
                {g.items.map((i) => {
                  const active = isNavActive(i.to, location.pathname)
                  return (
                    <NavLink key={i.to} to={i.to} end
                      className={active
                        ? 'rounded-[14px] border border-teal-300/50 bg-gradient-to-br from-sky-500/25 to-teal-400/20 px-4 py-2.5 text-[15px] font-bold text-white shadow-[0_0_20px_-4px_rgba(45,212,191,0.55)] transition-transform hover:-translate-y-0.5'
                        : 'glass rounded-[14px] px-4 py-2.5 text-[15px] font-medium text-slate-300 transition-all hover:-translate-y-0.5 hover:border-sky-300/40 hover:text-white'}>
                      {i.label}
                    </NavLink>
                  )
                })}
              </div>
            ))}
          </nav>
        </div>
      </header>

      <main key={location.pathname} className="fade-in-up relative mx-auto w-full max-w-[1560px] px-4 pb-32 pt-6 md:px-7 md:pb-14 md:pt-9">{children}</main>
      <footer className="relative px-4 pb-32 pt-2 text-center text-[14px] text-slate-500 md:pb-10">{FOOTER_NOTE}</footer>

      {moreOpen && (
        <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm md:hidden" onClick={() => setMoreOpen(false)}>
          <div className="glass glass-card absolute inset-x-3 bottom-28 max-h-[68dvh] overflow-y-auto rounded-[18px] bg-[#0a1220]/94 p-5" onClick={(e) => e.stopPropagation()}>
            {NAV.map((g) => (
              <div key={g.group} className="mt-5 first:mt-0">
                <p className="pb-2.5 text-[14px] font-bold tracking-[0.24em] text-slate-500">{g.group}</p>
                <div className="grid grid-cols-2 gap-2.5">
                  {g.items.map((i) => {
                    const active = isNavActive(i.to, location.pathname)
                    return (
                      <NavLink key={i.to} to={i.to} end
                        className={active
                          ? 'rounded-[14px] border border-teal-300/50 bg-gradient-to-br from-sky-500/25 to-teal-400/20 px-4 py-3 text-center text-[15px] font-bold text-white shadow-[0_0_18px_-4px_rgba(45,212,191,0.55)]'
                          : 'rounded-[14px] border border-[rgba(130,180,240,0.16)] bg-[rgba(120,170,230,0.05)] px-4 py-3 text-center text-[15px] text-slate-200'}>
                        {i.label}
                      </NavLink>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      {/* 手机悬浮玻璃 Dock */}
      <nav aria-label="快捷导航" className="glass fixed inset-x-3 bottom-4 z-40 rounded-[18px] bg-[#0a1220]/90 px-2 py-2 md:hidden">
        <div className="grid grid-cols-5 gap-1">
          {DOCK.map((i) => {
            const active = isNavActive(i.to, location.pathname)
            return (
              <NavLink key={i.to} to={i.to} end
                className={active
                  ? 'rounded-[14px] border border-teal-300/50 bg-gradient-to-br from-sky-500/25 to-teal-400/20 py-2.5 text-center text-[15px] font-bold text-white'
                  : 'rounded-[14px] py-2.5 text-center text-[15px] text-slate-300'}>
                {i.label}
              </NavLink>
            )
          })}
          <button type="button" onClick={() => setMoreOpen(!moreOpen)}
            className={moreOpen
              ? 'rounded-[14px] bg-white/[0.14] py-2.5 text-center text-[15px] font-bold text-white'
              : 'rounded-[14px] py-2.5 text-center text-[15px] text-slate-300'}>全部</button>
        </div>
      </nav>
      <button type="button" onClick={toggleAnimate} aria-pressed={animate}
        className="glass fixed bottom-24 right-3 z-40 rounded-full px-3.5 py-1.5 text-xs text-slate-300 hover:text-white md:bottom-5 md:right-5">
        动画{animate ? '开' : '关'}
      </button>
      <ToastHost />
    </div>
  )
}
