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
  const map = { ok: ['bg-emerald-400', 'LIVE'], down: ['bg-rose-500', 'DOWN'], checking: ['bg-slate-500', '···'] }
  const [dot, text] = map[state]
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-[0.2em] text-slate-400">
      <span className={`size-1.5 animate-pulse rounded-full ${dot}`} />{text}
    </span>
  )
}

const DOCK = [
  { label: '大屏', to: '/screen' },
  { label: '雷达', to: '/strategy' },
  { label: '策略', to: '/strategy/pool' },
  { label: '账户', to: '/holdings' },
]

/**
 * 全站外壳 v3：编辑式终端风（参考 Linear/Vercel 极简 + 报纸索引排版）。
 * 无侧栏、无悬浮胶囊：顶部细线状态栏 + 编号索引导航（全部入口平铺、当前项下划线），
 * 背景细网格，数字等宽。手机底部直角 Dock + 全功能面板。
 */
export default function Layout({ children }) {
  const location = useLocation()
  const [moreOpen, setMoreOpen] = useState(false)
  useEffect(() => { document.documentElement.classList.add('dark'); document.documentElement.style.colorScheme = 'dark' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }); setMoreOpen(false) }, [location.pathname])
  const flat = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.group })))
  const current = flat.find((i) => isNavActive(i.to, location.pathname))

  return (
    <div className="relative min-h-dvh overflow-x-clip bg-[#070a12] text-slate-100 [background-image:linear-gradient(rgba(148,163,184,0.045)_1px,transparent_1px),linear-gradient(90deg,rgba(148,163,184,0.045)_1px,transparent_1px)] [background-size:44px_44px]">
      <header className="sticky top-0 z-30 border-b border-white/10 bg-[#070a12]/90 backdrop-blur-md">
        <div className="mx-auto flex h-12 w-full max-w-[1500px] items-center gap-4 px-4 md:px-6">
          <NavLink to="/screen" className="flex shrink-0 items-baseline gap-2.5">
            <Logo size={22} className="translate-y-1 shrink-0" />
            <span className="text-[15px] font-extrabold tracking-tight text-slate-50">投研平台</span>
            <span className="hidden font-mono text-[9px] tracking-[0.3em] text-amber-300/90 sm:inline">QUANT / TERMINAL</span>
          </NavLink>
          <span className="hidden font-mono text-[11px] text-slate-500 lg:inline">
            {current ? `${current.group} / ${current.label}` : location.pathname}
          </span>
          <span className="ml-auto"><HealthDot /></span>
        </div>
        {/* 编号索引导航：全部入口平铺，不藏下拉 */}
        <nav className="mx-auto hidden w-full max-w-[1500px] items-stretch gap-0 overflow-x-auto px-4 md:flex md:px-6">
          {NAV.map((g) => (
            <div key={g.group} className="flex items-stretch border-l border-white/[0.07] first:border-l-0">
              <span className="flex items-center px-2.5 font-mono text-[9px] tracking-[0.25em] text-slate-600">{g.group}</span>
              {g.items.map((i) => {
                const idx = flat.findIndex((f) => f.to === i.to) + 1
                const active = isNavActive(i.to, location.pathname)
                return (
                  <NavLink key={i.to} to={i.to} end
                    className={`relative flex items-baseline gap-1 px-2.5 py-2 text-[13px] transition-colors ${active ? 'font-bold text-slate-50' : 'text-slate-400 hover:text-slate-100'}`}>
                    <span className={`font-mono text-[9px] ${active ? 'text-amber-300' : 'text-slate-600'}`}>{String(idx).padStart(2, '0')}</span>
                    {i.label}
                    {active && <span className="absolute inset-x-2 bottom-0 h-[2px] bg-amber-300" />}
                  </NavLink>
                )
              })}
            </div>
          ))}
        </nav>
      </header>

      <main key={location.pathname} className="fade-in-up relative mx-auto w-full max-w-[1500px] px-4 pb-24 pt-5 md:px-6 md:pb-10 md:pt-7">{children}</main>
      <footer className="relative border-t border-white/10 px-4 py-4 pb-24 text-center font-mono text-[10px] tracking-wider text-slate-600 md:pb-4">{FOOTER_NOTE}</footer>

      {moreOpen && (
        <div className="fixed inset-0 z-40 bg-black/70 md:hidden" onClick={() => setMoreOpen(false)}>
          <div className="absolute inset-x-0 bottom-16 border-t border-white/15 bg-[#0a0f1a] p-4" onClick={(e) => e.stopPropagation()}>
            {NAV.map((g) => (
              <div key={g.group} className="mt-3 first:mt-0">
                <p className="pb-1 font-mono text-[9px] tracking-[0.3em] text-slate-600">{g.group}</p>
                <div className="grid grid-cols-3 gap-px bg-white/10">
                  {g.items.map((i) => (
                    <NavLink key={i.to} to={i.to} end
                      className={`bg-[#0a0f1a] px-2 py-2.5 text-center text-[13px] ${isNavActive(i.to, location.pathname) ? 'font-bold text-amber-300' : 'text-slate-300'}`}>
                      {i.label}
                    </NavLink>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <nav className="fixed inset-x-0 bottom-0 z-40 border-t border-white/15 bg-[#070a12]/95 backdrop-blur-md md:hidden">
        <div className="grid grid-cols-5">
          {DOCK.map((i) => {
            const active = isNavActive(i.to, location.pathname)
            return (
              <NavLink key={i.to} to={i.to} end className={`relative py-3 text-center text-[13px] ${active ? 'font-bold text-slate-50' : 'text-slate-400'}`}>
                {i.label}
                {active && <span className="absolute inset-x-4 top-0 h-[2px] bg-amber-300" />}
              </NavLink>
            )
          })}
          <button type="button" onClick={() => setMoreOpen(!moreOpen)} className={`relative py-3 text-center text-[13px] ${moreOpen ? 'font-bold text-amber-300' : 'text-slate-400'}`}>全部</button>
        </div>
      </nav>
      <ToastHost />
    </div>
  )
}
