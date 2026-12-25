import React, { useEffect, useRef, useState } from 'react'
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
  const map = { ok: ['bg-emerald-400', '服务正常'], down: ['bg-rose-500', '服务不可达'], checking: ['bg-slate-500', '检测中'] }
  const [dot, text] = map[state]
  return <span className="hidden items-center gap-1.5 text-[11px] text-slate-400 lg:inline-flex"><span className={`size-1.5 rounded-full ${dot}`} />{text}</span>
}

const DOCK = [
  { label: '大屏', to: '/screen' },
  { label: '雷达', to: '/strategy' },
  { label: '策略', to: '/strategy/pool' },
  { label: '账户', to: '/holdings' },
]

/** 全站外壳：顶部悬浮玻璃导航 + 手机底部 Dock，与公开页同套深色玻璃。 */
export default function Layout({ children }) {
  const location = useLocation()
  const [openGroup, setOpenGroup] = useState(null)
  const [moreOpen, setMoreOpen] = useState(false)
  const navRef = useRef(null)
  useEffect(() => { document.documentElement.classList.add('dark'); document.documentElement.style.colorScheme = 'dark' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }); setOpenGroup(null); setMoreOpen(false) }, [location.pathname])
  useEffect(() => {
    const onClick = (e) => { if (navRef.current && !navRef.current.contains(e.target)) setOpenGroup(null) }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [])
  const pillCls = (active) => `rounded-full px-3.5 py-1.5 text-[13px] leading-5 transition-all ${active ? 'bg-gradient-to-r from-brand-600/90 to-brand-500/70 font-semibold text-white shadow-lg shadow-brand-600/25' : 'text-slate-300 hover:bg-white/[0.07] hover:text-white'}`
  const groupActive = (g) => g.items.some((i) => isNavActive(i.to, location.pathname))
  return (
    <div className="relative min-h-dvh overflow-x-clip bg-[#080d17] text-slate-100">
      <div className="liquid-orb -top-32 right-[8%] size-96 bg-brand-600/25" aria-hidden="true" />
      <div className="liquid-orb left-[-6rem] top-1/3 size-80 bg-amber-500/10" aria-hidden="true" />
      <header className="sticky top-3 z-30 mx-auto w-[min(1440px,calc(100%-1.5rem))]">
        <div ref={navRef} className="relative flex h-14 items-center gap-3 rounded-2xl border border-white/10 bg-[#0b1220]/75 px-4 shadow-xl shadow-black/30 backdrop-blur-xl">
          <NavLink to="/screen" className="flex shrink-0 items-center gap-2.5">
            <Logo size={28} className="shrink-0 drop-shadow-[0_6px_18px_rgba(37,99,235,0.45)]" />
            <span className="leading-tight">
              <span className="block text-[14px] font-bold tracking-tight text-slate-50">投研平台</span>
              <span className="hidden text-[9px] font-medium tracking-[0.22em] text-amber-300/90 sm:block">QUANT RESEARCH</span>
            </span>
          </NavLink>
          <nav className="mx-auto hidden items-center gap-1 rounded-full border border-white/[0.07] bg-white/[0.03] p-1 md:flex">
            {NAV.map((g) => (
              <div key={g.group} className="relative" onMouseEnter={() => setOpenGroup(g.group)}>
                <button type="button" onClick={() => setOpenGroup(openGroup === g.group ? null : g.group)} className={pillCls(groupActive(g))}>{g.group}</button>
                {openGroup === g.group && (
                  <div className="absolute left-1/2 top-[calc(100%+10px)] w-44 -translate-x-1/2 rounded-2xl border border-white/10 bg-[#0b1220]/95 p-1.5 shadow-2xl shadow-black/50 backdrop-blur-xl">
                    {g.items.map((i) => (
                      <NavLink key={i.to} to={i.to} end className={`block rounded-xl px-3 py-2 text-[13px] transition-all ${isNavActive(i.to, location.pathname) ? 'bg-gradient-to-r from-brand-600/80 to-brand-500/60 font-semibold text-white' : 'text-slate-300 hover:bg-white/[0.06] hover:text-white'}`}>{i.label}</NavLink>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </nav>
          <span className="ml-auto md:ml-0"><HealthDot /></span>
        </div>
      </header>
      <main key={location.pathname} className="fade-in-up relative mx-auto w-full max-w-[1440px] px-4 pb-24 pt-6 md:px-6 md:pb-10 md:pt-8">{children}</main>
      <footer className="relative border-t border-white/10 px-4 py-4 pb-24 text-center text-[11px] text-slate-500 md:pb-4">{FOOTER_NOTE}</footer>
      {moreOpen && (
        <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm md:hidden" onClick={() => setMoreOpen(false)}>
          <div className="absolute inset-x-3 bottom-24 rounded-3xl border border-white/10 bg-[#0b1220]/95 p-4 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            {NAV.map((g) => (
              <div key={g.group} className="mt-3 first:mt-0">
                <p className="px-1 pb-1.5 text-[11px] font-medium tracking-wider text-slate-500">{g.group}</p>
                <div className="flex flex-wrap gap-1.5">
                  {g.items.map((i) => <NavLink key={i.to} to={i.to} end className={pillCls(isNavActive(i.to, location.pathname))}>{i.label}</NavLink>)}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <nav className="fixed inset-x-3 bottom-3 z-40 md:hidden">
        <div className="flex items-center justify-around rounded-3xl border border-white/10 bg-[#0b1220]/85 px-2 py-2 shadow-2xl shadow-black/50 backdrop-blur-xl">
          {DOCK.map((i) => (
            <NavLink key={i.to} to={i.to} end className={pillCls(isNavActive(i.to, location.pathname))}>{i.label}</NavLink>
          ))}
          <button type="button" onClick={() => setMoreOpen(!moreOpen)} className={pillCls(moreOpen)}>更多</button>
        </div>
      </nav>
      <ToastHost />
    </div>
  )
}
