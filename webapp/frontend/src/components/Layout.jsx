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
  const map = { ok: ['bg-emerald-500', '服务正常'], down: ['bg-rose-500', '服务不可达'], checking: ['bg-neutral-300', '检测中'] }
  const [dot, text] = map[state]
  return <span className="hidden items-center gap-1.5 text-[11px] text-neutral-400 lg:inline-flex"><span className={`size-1.5 rounded-full ${dot}`} />{text}</span>
}

/** Linear 极简风布局：浅色、细边框、克制留白，无玻璃/光斑/深色切换。 */
export default function Layout({ children }) {
  const location = useLocation()
  useEffect(() => { document.documentElement.classList.remove('dark'); document.documentElement.style.colorScheme = 'light' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }) }, [location.pathname])
  const linkCls = (to) => `flex items-center rounded-md px-2.5 py-[5px] text-[13px] leading-5 transition-colors ${isNavActive(to, location.pathname) ? 'bg-neutral-100 font-medium text-neutral-900' : 'text-neutral-500 hover:bg-neutral-50 hover:text-neutral-900'}`
  return (
    <div className="min-h-dvh bg-[#fafafa] text-neutral-900">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[208px] flex-col border-r border-neutral-200 bg-white md:flex">
        <div className="flex h-12 items-center gap-2 px-4">
          <Logo size={24} className="shrink-0" />
          <span className="text-[13px] font-semibold tracking-tight">投研平台</span>
        </div>
        <nav className="thin-scroll flex-1 overflow-y-auto px-3 pb-4">
          {NAV.map((g) => (
            <div key={g.group} className="mt-4 first:mt-1">
              <p className="px-2.5 pb-1 text-[11px] font-medium text-neutral-400">{g.group}</p>
              <ul className="space-y-px">{g.items.map((i) => <li key={i.to}><NavLink to={i.to} end className={linkCls(i.to)}>{i.label}</NavLink></li>)}</ul>
            </div>
          ))}
        </nav>
        <div className="border-t border-neutral-100 px-4 py-3"><HealthDot /></div>
      </aside>
      <div className="md:pl-[208px]">
        <header className="sticky top-0 z-20 border-b border-neutral-200 bg-white/90 backdrop-blur">
          <div className="flex h-12 items-center justify-between px-4 md:px-6">
            <span className="flex items-center gap-2 text-[13px] font-semibold md:hidden"><Logo size={22} />投研平台</span>
            <span className="hidden text-[13px] text-neutral-500 md:block">短线雷达 · 观察池 · AI 分析</span>
            <HealthDot />
          </div>
          <nav className="thin-scroll flex gap-1 overflow-x-auto px-3 pb-2 md:hidden">
            {NAV.flatMap((g) => g.items).map((i) => <NavLink key={i.to} to={i.to} end className={`${linkCls(i.to)} whitespace-nowrap`}>{i.label}</NavLink>)}
          </nav>
        </header>
        <main className="mx-auto w-full max-w-[1280px] px-4 py-6 md:px-6">{children}</main>
        <footer className="border-t border-neutral-200 px-4 py-4 text-center text-[11px] text-neutral-400">{FOOTER_NOTE}</footer>
      </div>
      <ToastHost />
    </div>
  )
}
