/** 通用 UI 原语：卡片、区块标题、状态、表格骨架、分页等。 */
import React from 'react'
import { Link } from 'react-router-dom'

export function Card({ className = '', children, ...rest }) {
  return (
    <section
      className={`glass rounded-[28px] p-6 sm:p-7 ${className}`}
      {...rest}
    >
      {children}
    </section>
  )
}

export function SectionHeader({ icon = null, title, subtitle, action = null, badge = null }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-3">
        {icon ? (
          <div className="rounded-2xl bg-brand-500/15 p-2.5 text-brand-300 shadow-[inset_0_1px_0_rgba(255,255,255,0.25)]">
            {icon}
          </div>
        ) : null}
        <div>
          <h2 className="text-lg font-extrabold tracking-tight text-slate-50">{title}</h2>
          {subtitle ? (
            <p className="mt-1.5 text-sm text-slate-400">{subtitle}</p>
          ) : null}
        </div>
      </div>
      <div className="flex items-center gap-2">
        {badge}
        {action}
      </div>
    </div>
  )
}

export function Spinner({ label = '加载中' }) {
  return (
    <div className="flex min-h-36 items-center justify-center gap-2.5 text-base text-slate-400">
      <svg className="size-5 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
        <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      {label}
    </div>
  )
}

export function EmptyState({ text = '暂无数据', hint = null }) {
  return (
    <div className="flex min-h-32 flex-col items-center justify-center gap-1.5 rounded-[28px] border border-dashed border-white/15 bg-white/[0.02] px-5 py-8 text-center">
      <p className="text-base text-slate-300">{text}</p>
      {hint ? <p className="text-sm text-slate-400">{hint}</p> : null}
    </div>
  )
}

export function ErrorState({ error, onRetry = null, text = null }) {
  const msg = text || (error && error.message) || '请求失败，请稍后重试'
  return (
    <div className="rounded-[20px] border border-rose-500/30 bg-rose-500/10 px-5 py-4 text-base text-rose-200">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>{msg}</span>
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-xl border border-rose-400/40 px-4 py-2 text-[16px] font-semibold hover:bg-rose-500/20"
          >
            重试
          </button>
        ) : null}
      </div>
    </div>
  )
}

/** 数据块统一三态：loading / error / empty */
export function AsyncBlock({ loading, error, empty, onRetry, loadingLabel, emptyText, emptyHint, children }) {
  if (loading) return <Spinner label={loadingLabel || '数据加载中'} />
  if (error) return <ErrorState error={error} onRetry={onRetry} />
  if (empty) return <EmptyState text={emptyText || '暂无数据'} hint={emptyHint} />
  return children
}

export function Badge({ tone = 'slate', children, className = '' }) {
  const tones = {
    slate: 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300',
    blue: 'border-brand-200 bg-brand-50 text-brand-700 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-300',
    emerald: 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300',
    rose: 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300',
    amber: 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-300',
  }
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-[14px] font-semibold ${tones[tone] || tones.slate} ${className}`}>
      {children}
    </span>
  )
}

export function Button({ variant = 'primary', size = 'md', loading = false, className = '', children, ...rest }) {
  const variants = {
    primary:
      'bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 text-white shadow-[0_14px_32px_-10px_rgba(56,189,248,0.8),inset_0_1px_0_rgba(255,255,255,0.45)] hover:brightness-110 disabled:opacity-60',
    secondary:
      'glass text-slate-100 hover:text-white',
    ghost:
      'text-slate-300 hover:bg-white/[0.08] hover:text-white',
    danger:
      'bg-rose-600 text-white hover:bg-rose-700 disabled:bg-rose-400',
  }
  const sizes = {
    sm: 'px-4 py-2 text-sm',
    md: 'px-6 py-3 text-base',
  }
  return (
    <button
      type="button"
      disabled={loading || rest.disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-[16px] font-semibold transition-all hover:-translate-y-px disabled:cursor-not-allowed disabled:opacity-70 ${variants[variant]} ${sizes[size]} ${className}`}
      {...rest}
    >
      {loading ? (
        <svg className="size-3.5 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.3" strokeWidth="3" />
          <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
        </svg>
      ) : null}
      {children}
    </button>
  )
}

export function Tabs({ tabs, value, onChange, className = '' }) {
  return (
    <div className={`glass flex flex-wrap gap-1.5 rounded-[20px] p-1.5 ${className}`}>
      {tabs.map((t) => {
        const key = t.value ?? t
        const label = t.label ?? t
        const active = key === value
        return (
          <button
            key={key}
            type="button"
            onClick={() => onChange(key)}
            className={`rounded-[14px] px-4 py-2.5 text-sm font-semibold transition-all ${
              active
                ? 'bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 text-white shadow-[0_10px_26px_-8px_rgba(56,189,248,0.85)]'
                : 'text-slate-400 hover:bg-white/[0.06] hover:text-white'
            }`}
          >
            {label}
          </button>
        )
      })}
    </div>
  )
}

export function Select({ value, onChange, options = [], className = '', ...rest }) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={`glass rounded-[16px] px-4 py-2.5 text-sm text-slate-100 outline-none focus:border-sky-400/70 ${className}`}
      {...rest}
    >
      {options.map((o) => (
        <option key={o.value ?? o} value={o.value ?? o}>
          {o.label ?? o}
        </option>
      ))}
    </select>
  )
}

export function Pagination({ page, pageSize, total, onChange }) {
  const pages = Math.max(1, Math.ceil((total || 0) / (pageSize || 20)))
  if (pages <= 1) return null
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 pt-4 text-sm text-slate-400">
      <span>
        第 {page} / {pages} 页 · 共 {total} 条
      </span>
      <div className="flex gap-2">
        <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => onChange(page - 1)}>
          上一页
        </Button>
        <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onChange(page + 1)}>
          下一页
        </Button>
      </div>
    </div>
  )
}

export function StatTile({ label, value, sub = null, tone = null, className = '' }) {
  return (
    <div className={`glass rounded-[24px] p-5 sm:p-6 ${className}`}>
      <p className="text-sm font-medium text-slate-400">{label}</p>
      <p className={`mt-1.5 text-2xl font-black tabular-nums ${tone || 'text-slate-50'}`}>{value}</p>
      {sub ? <p className="mt-1 text-sm text-slate-400">{sub}</p> : null}
    </div>
  )
}

export function PageShell({ title, subtitle, actions = null, children }) {
  return (
    <div className="fade-in-up space-y-5 sm:space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="display-title text-2xl font-extrabold tracking-tight sm:text-[28px]">{title}</h1>
          {subtitle ? <p className="mt-2 max-w-3xl text-base text-slate-400">{subtitle}</p> : null}
        </div>
        {actions}
      </header>
      {children}
    </div>
  )
}

export function TextLink({ to, children }) {
  return (
    <Link
      to={to}
      className="inline-flex items-center gap-1.5 text-base font-semibold text-sky-300 hover:text-sky-200"
    >
      {children}
    </Link>
  )
}
