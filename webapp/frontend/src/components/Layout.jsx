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
  const map = { ok: ['bg-emerald-400', '服务正常'], down: ['bg-rose-500', '服务不可达'], checking: ['bg-slate-500', '检测中'] }
  const [dot, text] = map[state]
  return <span className="hidden items-center gap-1.5 text-[11px] text-slate-400 lg:inline-flex"><span className={`size-1.5 rounded-full ${dot}`} />{text}</span>
}

/** 全站外壳：与公开页 /public 同一套深色玻璃设计语言。 */
export default function Layout({ children }) {
  const location = useLocation()
  useEffect(() => { document.documentElement.classList.add('dark'); document.documentElement.style.colorScheme = 'dark' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }) }, [location.pathname])
  const linkCls = (to) => `flex items-center rounded-xl px-3 py-[7px] text-[13px] leading-5 transition-all ${isNavActive(to, location.pathname) ? 'bg-gradient-to-r from-brand-600/80 to-brand-500/60 font-semibold text-white shadow-lg shadow-brand-600/25' : 'text-slate-400 hover:bg-white/[0.05] hover:text-slate-100'}`
  return (
    <div className="relative min-h-dvh overflow-x-clip bg-[#080d17] text-slate-100">
      <div className="liquid-orb -top-32 right-[8%] size-96 bg-brand-600/25" aria-hidden="true" />
      <div className="liquid-orb left-[-6rem] top-1/3 size-80 bg-amber-500/10" aria-hidden="true" />
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[224px] flex-col border-r border-white/10 bg-[#0b1220]/80 backdrop-blur-xl md:flex">
        <div className="flex h-14 items-center gap-2.5 px-4">
          <Logo size={28} className="shrink-0 drop-shadow-[0_6px_18px_rgba(37,99,235,0.45)]" />
          <div className="leading-tight">
            <p className="text-[14px] font-bold tracking-tight text-slate-50">投研平台</p>
            <p className="text-[10px] font-medium tracking-[0.22em] text-amber-300/90">QUANT RESEARCH</p>
          </div>
        </div>
        <nav className="thin-scroll flex-1 overflow-y-auto px-3 pb-4">
          {NAV.map((g) => (
            <div key={g.group} className="mt-5 first:mt-2">
              <p className="px-3 pb-1.5 text-[11px] font-medium tracking-wider text-slate-500">{g.group}</p>
              <ul className="space-y-0.5">{g.items.map((i) => <li key={i.to}><NavLink to={i.to} end className={linkCls(i.to)}>{i.label}</NavLink></li>)}</ul>
            </div>
          ))}
        </nav>
        <div className="border-t border-white/10 px-4 py-3"><HealthDot /></div>
      </aside>
      <div className="relative md:pl-[224px]">
        <header className="sticky top-0 z-20 border-b border-white/10 bg-[#080d17]/80 backdrop-blur-xl">
          <div className="flex h-14 items-center justify-between px-4 md:px-6">
            <span className="flex items-center gap-2 text-[14px] font-bold md:hidden"><Logo size={24} />投研平台</span>
            <span className="hidden text-[13px] text-slate-400 md:block">短线雷达 · 观察池 · AI 分析</span>
            <HealthDot />
          </div>
          <nav className="thin-scroll flex gap-1 overflow-x-auto px-3 pb-2.5 md:hidden">
            {NAV.flatMap((g) => g.items).map((i) => <NavLink key={i.to} to={i.to} end className={`${linkCls(i.to)} whitespace-nowrap`}>{i.label}</NavLink>)}
          </nav>
        </header>
        <main key={location.pathname} className="fade-in-up mx-auto w-full max-w-[1280px] px-4 py-6 md:px-6 md:py-8">{children}</main>
        <footer className="border-t border-white/10 px-4 py-4 text-center text-[11px] text-slate-500">{FOOTER_NOTE}</footer>
      </div>
      <ToastHost />
    </div>
  )
}
