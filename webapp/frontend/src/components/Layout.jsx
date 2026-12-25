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

/**
 * 全站外壳 v4：Liquid Glass + Aceternity 光效 + 大字排版。
 * 与编辑式终端 / 顶部胶囊 / 左侧栏全然不同：
 * 顶部是高挑的玻璃穹顶——大字报式巨字品牌 + 极光光晕，
 * 导航是整排大号玻璃磁贴（17px、圆角 18、当前项渐变发光），全部入口平铺不藏下拉；
 * 背景极光光斑缓慢漂移，卡片带鼠标聚光（spotlight 委托）。
 * 手机：巨字品牌缩排 + 底部悬浮玻璃 Dock + 全功能玻璃面板。
 */
export default function Layout({ children }) {
  const location = useLocation()
  const [moreOpen, setMoreOpen] = useState(false)
  useEffect(() => { document.documentElement.classList.add('dark'); document.documentElement.style.colorScheme = 'dark' }, [])
  useEffect(() => { window.scrollTo({ top: 0 }); setMoreOpen(false) }, [location.pathname])
  // Aceternity spotlight：鼠标在玻璃卡上移动时写入 --mx/--my，CSS 径向光晕跟随
  useEffect(() => {
    let raf = 0
    const onMove = (e) => {
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        const el = e.target?.closest?.('.glass')
        if (!el) return
        const r = el.getBoundingClientRect()
        el.style.setProperty('--mx', `${e.clientX - r.left}px`)
        el.style.setProperty('--my', `${e.clientY - r.top}px`)
      })
    }
    document.addEventListener('pointermove', onMove, { passive: true })
    return () => { document.removeEventListener('pointermove', onMove); if (raf) cancelAnimationFrame(raf) }
  }, [])
  const flat = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.group })))
  const current = flat.find((i) => isNavActive(i.to, location.pathname))

  return (
    <div className="relative min-h-dvh overflow-x-clip text-slate-100">
      {/* 极光光斑层 */}
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="liquid-orb -top-40 right-[-6%] size-[34rem] bg-sky-500/35" />
        <div className="liquid-orb left-[-10%] top-[22%] size-[30rem] bg-violet-500/30 [animation-delay:-8s]" />
        <div className="liquid-orb bottom-[-18%] right-[16%] size-[26rem] bg-rose-500/20 [animation-delay:-16s]" />
      </div>

      <header className="liquid-glass-surface sticky top-0 z-30 border-b border-white/[0.12] bg-[#070b16]/72 shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_18px_44px_-24px_rgba(0,0,0,0.8)]">
        <div className="relative mx-auto w-full max-w-[1560px] px-4 pb-3 pt-4 md:px-7 md:pb-4 md:pt-5">
          <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
            <NavLink to="/screen" className="flex items-center gap-3.5">
              <span className="glass grid size-14 shrink-0 place-items-center rounded-[20px] md:size-16">
                <Logo size={34} />
              </span>
              <span className="leading-none">
                <span className="display-title block text-[34px] font-black leading-[1.05] md:text-[42px]">投研平台</span>
                <span className="mt-1 block text-[13px] font-semibold tracking-[0.34em] text-sky-300/90">QUANT RESEARCH</span>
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
                        ? 'rounded-[18px] bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 px-5 py-3 text-[17px] font-bold text-white shadow-[0_14px_34px_-10px_rgba(56,189,248,0.75),inset_0_1px_0_rgba(255,255,255,0.45)] transition-transform hover:-translate-y-0.5'
                        : 'glass rounded-[18px] px-5 py-3 text-[17px] font-medium text-slate-300 transition-all hover:-translate-y-0.5 hover:text-white'}>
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
          <div className="glass absolute inset-x-3 bottom-28 max-h-[68dvh] overflow-y-auto rounded-[28px] bg-[#0a101f]/92 p-5" onClick={(e) => e.stopPropagation()}>
            {NAV.map((g) => (
              <div key={g.group} className="mt-5 first:mt-0">
                <p className="pb-2.5 text-[14px] font-bold tracking-[0.24em] text-slate-500">{g.group}</p>
                <div className="grid grid-cols-2 gap-2.5">
                  {g.items.map((i) => {
                    const active = isNavActive(i.to, location.pathname)
                    return (
                      <NavLink key={i.to} to={i.to} end
                        className={active
                          ? 'rounded-[18px] bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 px-4 py-3.5 text-center text-[17px] font-bold text-white shadow-[0_12px_28px_-10px_rgba(56,189,248,0.8)]'
                          : 'rounded-[18px] border border-white/[0.12] bg-white/[0.05] px-4 py-3.5 text-center text-[17px] text-slate-200'}>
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
      <nav aria-label="快捷导航" className="glass fixed inset-x-3 bottom-4 z-40 rounded-[26px] bg-[#0a101f]/88 px-2 py-2 md:hidden">
        <div className="grid grid-cols-5 gap-1">
          {DOCK.map((i) => {
            const active = isNavActive(i.to, location.pathname)
            return (
              <NavLink key={i.to} to={i.to} end
                className={active
                  ? 'rounded-[18px] bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 py-3 text-center text-[17px] font-bold text-white shadow-[0_10px_24px_-8px_rgba(56,189,248,0.85)]'
                  : 'rounded-[18px] py-3 text-center text-[17px] text-slate-300'}>
                {i.label}
              </NavLink>
            )
          })}
          <button type="button" onClick={() => setMoreOpen(!moreOpen)}
            className={moreOpen
              ? 'rounded-[18px] bg-white/[0.14] py-3 text-center text-[17px] font-bold text-white'
              : 'rounded-[18px] py-3 text-center text-[17px] text-slate-300'}>全部</button>
        </div>
      </nav>
      <ToastHost />
    </div>
  )
}
