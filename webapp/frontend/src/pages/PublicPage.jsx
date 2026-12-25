import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Logo from '../components/Logo.jsx'
import { Spinner } from '../components/ui.jsx'
import { api } from '../lib/api.js'
import { fmtAmount, fmtNum, fmtPct, pctTone, ratioPct } from '../lib/format.js'

/**
 * 免登录公开落地页（推广入口）：短线雷达漏斗 + 六维评分 + 事后表现留痕
 * + AI 分析能力展示。只展示聚合统计与脱敏示例，
 * 个股名单、买卖点与完整雷达需注册登录后查看。
 */

/* ---------------- 匿名访问统计埋点 ----------------
 * 只上报随机 visitor/session id、路径、来源、设备类型与停留时长，
 * 不采集个人身份；上报失败静默忽略，绝不影响页面。 */
const ANALYTICS_URL = '/api/v1/analytics/collect'

function randomId() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID()
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

function storedId(storage, key) {
  try {
    let id = storage.getItem(key)
    if (!id) {
      id = randomId()
      storage.setItem(key, id)
    }
    return id
  } catch {
    return randomId() // 隐私模式等 storage 不可用时退化为临时 id
  }
}

function deviceType() {
  const ua = navigator.userAgent || ''
  if (/iPad|Tablet/i.test(ua)) return 'tablet'
  if (/Mobi|Android|iPhone|iPod/i.test(ua)) return 'mobile'
  return 'desktop'
}

function sendAnalytics(event, { durationSec = 0, target, beacon = false } = {}) {
  try {
    const payload = JSON.stringify({
      site: 'quant',
      event,
      visitor_id: storedId(window.localStorage, 'qd.analytics.visitor_id'),
      session_id: storedId(window.sessionStorage, 'qd.analytics.session_id'),
      path: window.location.pathname,
      referrer: document.referrer || '',
      device: deviceType(),
      duration_sec: Math.round(durationSec),
      target: target || '',
    })
    if (beacon && navigator.sendBeacon) {
      // text/plain 避免跨域预检；后端按 JSON 解析 body
      navigator.sendBeacon(ANALYTICS_URL, new Blob([payload], { type: 'text/plain' }))
      return
    }
    fetch(ANALYTICS_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: payload,
      keepalive: true,
    }).catch(() => {})
  } catch {
    /* 埋点失败不影响页面 */
  }
}

function useAnalytics() {
  useEffect(() => {
    const startedAt = Date.now()
    const elapsed = () => (Date.now() - startedAt) / 1000
    sendAnalytics('pageview')
    const timer = window.setInterval(
      () => sendAnalytics('heartbeat', { durationSec: elapsed() }),
      15000,
    )
    const finalBeat = () =>
      sendAnalytics('heartbeat', { durationSec: elapsed(), beacon: true })
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') finalBeat()
    }
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('beforeunload', finalBeat)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('beforeunload', finalBeat)
      finalBeat() // SPA 内跳走（如点注册）也上报最终停留
    }
  }, [])
}

/** 小数收益（0.0102）→ 带符号百分比（+1.02%） */
function signedRatio(v, digits = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—'
  const n = Number(v) * 100
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`
}

function Empty() {
  return <div className="py-6 text-center text-sm text-slate-500">暂无数据</div>
}

function Section({ title, sub, children }) {
  return (
    <section className="glass rounded-[28px] p-6 sm:p-7">
      <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-xl font-extrabold tracking-tight text-slate-50">{title}</h2>
        {sub ? <span className="text-xs text-slate-400">{sub}</span> : null}
      </div>
      {children}
    </section>
  )
}

function Cta({ children, target = 'register_cta' }) {
  return (
    <Link
      to="/register"
      onClick={() => sendAnalytics('click', { target })}
      className="inline-block rounded-[18px] bg-gradient-to-br from-sky-400 via-brand-500 to-violet-500 px-8 py-4 text-lg font-bold text-white shadow-[0_16px_38px_-10px_rgba(56,189,248,0.85),inset_0_1px_0_rgba(255,255,255,0.45)] transition hover:-translate-y-0.5 hover:brightness-110"
    >
      {children || '注册免费试用 →'}
    </Link>
  )
}

/* ---------------- Hero：雷达漏斗 ---------------- */

function Funnel({ radar }) {
  const steps = [
    { label: '评分池扫描', value: radar.scanned_cnt, desc: '硬过滤后逐只六维评分', color: 'from-sky-500 to-sky-400' },
    { label: '初筛通过', value: radar.prefiltered_cnt, desc: '流动性与形态初筛', color: 'from-cyan-500 to-teal-400' },
    { label: '合格候选', value: radar.qualified_cnt, desc: '六维评分达标', color: 'from-amber-500 to-orange-400' },
    { label: '进入观察池', value: radar.watch_cnt, desc: '只留最强的几只', color: 'from-rose-500 to-rose-400' },
  ].filter((s) => s.value != null)
  const max = Math.max(1, ...steps.map((s) => s.value))
  return (
    <div className="space-y-2.5">
      {steps.map((s, idx) => (
        <div key={s.label} className="flex items-center gap-3">
          <div className="w-20 shrink-0 text-right text-xs text-slate-400 sm:w-24 sm:text-sm">
            {s.label}
          </div>
          <div className="relative h-11 flex-1">
            <div
              className={`flex h-full items-center rounded-lg bg-gradient-to-r ${s.color} px-3 transition-all`}
              style={{ width: `${Math.max(16, Math.sqrt(s.value / max) * 100)}%` }}
            >
              <span className="text-lg font-extrabold tabular-nums text-white drop-shadow sm:text-xl">
                {s.value.toLocaleString('zh-CN')}
              </span>
            </div>
          </div>
          <div className="hidden w-36 shrink-0 text-xs text-slate-500 md:block">
            {idx > 0 && steps[idx - 1].value
              ? `淘汰 ${((1 - s.value / steps[idx - 1].value) * 100).toFixed(0)}% · `
              : ''}
            {s.desc}
          </div>
        </div>
      ))}
      <p className="pt-1 text-xs text-slate-500">
        条形宽度按平方根缩放以便看清末端；数字为 {radar.trade_date} 收盘定稿真实计数。沪深两市口径（主板/创业板/科创板），不含北交所。
      </p>
    </div>
  )
}

function Hero({ radar, market }) {
  const grades = radar?.grade_counts || {}
  const senti = market?.sentiment || {}
  return (
    <div className="glass relative overflow-hidden rounded-[36px] p-7 sm:p-10">
      <div className="pointer-events-none absolute -top-24 right-0 size-72 rounded-full bg-brand-500/20 blur-3xl" />
      <div className="relative">
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-rose-400/30 bg-rose-500/10 px-3 py-1 text-xs font-medium text-rose-300">
          <span className="relative flex size-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose-400 opacity-60" />
            <span className="relative inline-flex size-2 rounded-full bg-rose-400" />
          </span>
          1–3 日短线强势股雷达 · 每日收盘定稿
        </div>
        <h1 className="display-title max-w-4xl text-[40px] font-black leading-[1.12] sm:text-[56px]">
          {radar?.scanned_cnt ? (
            <>
              昨天沪深两市评分池 {radar.scanned_cnt.toLocaleString('zh-CN')} 只股票，
              <span className="bg-gradient-to-r from-amber-300 to-rose-400 bg-clip-text text-transparent">
                只留下 {radar.watch_cnt ?? '—'} 只进观察池
              </span>
            </>
          ) : (
            '沪深两市强势股，每日只留最强的几只'
          )}
        </h1>
        <p className="mt-4 max-w-2xl text-base leading-relaxed text-slate-300 sm:text-lg">
          不是荐股喊单：六维评分逐只打分、三种价格模型自动匹配、入选后 1–3 日表现
          全程留痕验证。名单与完整分析注册后查看，本页数据全部真实可查。
        </p>

        <div className="mt-6 grid gap-6 lg:grid-cols-[1.5fr_1fr]">
          {radar ? <Funnel radar={radar} /> : <Empty />}
          <div className="grid grid-cols-2 gap-3 self-start">
            <div className="glass rounded-[24px] p-5">
              <div className="text-xs text-slate-400">市场状态判定</div>
              <div className="mt-1 text-2xl font-extrabold text-amber-300">
                {radar?.market_state || '—'}
              </div>
              <div className="text-xs text-slate-400">
                {radar?.market_score != null ? `环境分 ${fmtNum(radar.market_score, 0)} / 100` : ''}
              </div>
            </div>
            <div className="glass rounded-[24px] p-5">
              <div className="text-xs text-slate-400">A 级强势股</div>
              <div className="mt-1 text-2xl font-extrabold text-rose-400">{grades.A ?? '—'} 只</div>
              <div className="text-xs text-slate-400">S 级 {grades.S ?? 0} 只 · 宁缺毋滥</div>
            </div>
            <div className="glass rounded-[24px] p-5">
              <div className="text-xs text-slate-400">今日市场情绪</div>
              <div className="mt-1 text-2xl font-extrabold text-slate-50">
                {senti.score != null ? senti.score : '—'}
              </div>
              <div className="text-xs text-slate-400">{senti.level || ''} · 涨停 {market?.breadth?.limit_up ?? '—'} / 跌停 {market?.breadth?.limit_down ?? '—'}</div>
            </div>
            <div className="glass rounded-[24px] p-5">
              <div className="text-xs text-slate-400">封板率</div>
              <div className="mt-1 text-2xl font-extrabold text-slate-50">
                {ratioPct(market?.breadth?.seal_rate, 0)}
              </div>
              <div className="text-xs text-slate-400">炸板 {market?.breadth?.broken ?? '—'} 只 · 成交 {fmtAmount(market?.breadth?.amount)}</div>
            </div>
          </div>
        </div>

        <div className="mt-7 flex flex-wrap items-center gap-4">
          <Cta target="register_hero">免费看今日观察池名单 →</Cta>
          <span className="text-xs text-slate-400">注册即享免费试用 · 不荐股、不喊单，只给数据与验证</span>
        </div>
      </div>
    </div>
  )
}

/* ---------------- 六维评分 + 三模型 + 评级分布 ---------------- */

const DIMENSIONS = [
  { name: '板块强度', weight: 20, desc: '所在板块是否当下主线' },
  { name: '相对强度', weight: 20, desc: '跑赢大盘与同板块的程度' },
  { name: '量价配合', weight: 20, desc: '放量上涨、缩量回调是否健康' },
  { name: '短线动量', weight: 15, desc: '近几日涨速与持续性' },
  { name: '趋势结构', weight: 15, desc: '均线多头排列与形态完整度' },
  { name: '价格位置', weight: 10, desc: '离前高/支撑的距离与空间' },
]

const MODELS = [
  { key: 'A', name: 'A 突破型', desc: '放量突破关键位，强势延续' },
  { key: 'B', name: 'B 趋势回踩型', desc: '趋势中回踩支撑，低吸观察' },
  { key: 'C', name: 'C 放量启动型', desc: '底部放量异动，启动初期' },
]

function ScoringSection({ radar }) {
  const grades = radar?.grade_counts || {}
  const models = radar?.model_counts || {}
  const gradeRows = ['S', 'A', 'B', 'C', 'D'].map((g) => ({ g, n: grades[g] ?? 0 }))
  const maxGrade = Math.max(1, ...gradeRows.map((r) => r.n))
  const gradeColor = {
    S: 'from-rose-500 to-rose-400',
    A: 'from-orange-500 to-amber-400',
    B: 'from-amber-500 to-yellow-400',
    C: 'from-sky-500 to-sky-400',
    D: 'from-slate-600 to-slate-500',
  }
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div>
        <h3 className="mb-3 text-sm font-semibold text-slate-200">每只股票六维打分，满分 100</h3>
        <div className="space-y-2">
          {DIMENSIONS.map((d) => (
            <div key={d.name} className="flex items-center gap-3 text-sm">
              <div className="w-20 shrink-0 text-slate-300">{d.name}</div>
              <div className="h-5 flex-1 overflow-hidden rounded bg-white/5">
                <div
                  className="flex h-full items-center justify-end rounded bg-gradient-to-r from-brand-600 to-brand-400 pr-2 text-[16px] font-bold text-white"
                  style={{ width: `${(d.weight / 20) * 100}%` }}
                >
                  {d.weight} 分
                </div>
              </div>
              <div className="hidden w-44 shrink-0 text-xs text-slate-500 xl:block">{d.desc}</div>
            </div>
          ))}
        </div>
        <div className="mt-4 grid grid-cols-3 gap-2">
          {MODELS.map((m) => (
            <div key={m.key} className="rounded-xl bg-white/5 p-3">
              <div className="text-sm font-semibold text-slate-100">{m.name}</div>
              <div className="mt-0.5 text-[16px] leading-snug text-slate-400">{m.desc}</div>
              <div className="mt-2 text-lg font-extrabold text-amber-300">
                {models[m.key] ?? '—'} <span className="text-xs font-normal text-slate-400">只入选</span>
              </div>
            </div>
          ))}
        </div>
      </div>
      <div>
        <h3 className="mb-3 text-sm font-semibold text-slate-200">
          评级分布{radar?.trade_date ? `（${radar.trade_date}）` : ''}：绝大多数股票被判 D 级淘汰
        </h3>
        <div className="space-y-2">
          {gradeRows.map(({ g, n }) => (
            <div key={g} className="flex items-center gap-3 text-sm">
              <div className="w-10 shrink-0 font-bold text-slate-200">{g} 级</div>
              <div className="h-6 flex-1">
                <div
                  className={`flex h-full min-w-10 items-center rounded bg-gradient-to-r ${gradeColor[g]} px-2 text-xs font-bold text-white`}
                  style={{ width: `${Math.max(6, Math.sqrt(n / maxGrade) * 100)}%` }}
                >
                  {n.toLocaleString('zh-CN')}
                </div>
              </div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-xs leading-relaxed text-slate-500">
          条形按平方根缩放。S/A/B 级按分排序进观察池——
          {radar?.scanned_cnt
            ? `昨天 ${radar.scanned_cnt.toLocaleString('zh-CN')} 只里只有 ${(grades.S ?? 0) + (grades.A ?? 0)} 只拿到 A 级以上。`
            : ''}
          评分细则与每只入选股的得分拆解，登录后逐项可查。
        </p>
      </div>
    </div>
  )
}

/* ---------------- 事后表现留痕 ---------------- */

function HistorySection({ history }) {
  const items = [...(history?.items || [])].reverse() // 旧 → 新
  if (!items.length) return <Empty />
  const withD1 = items.filter((it) => it.avg_d1 != null)
  const maxAbs = Math.max(0.01, ...withD1.map((it) => Math.abs(it.avg_d1)))
  const posDays = withD1.filter((it) => it.avg_d1 > 0).length
  const best = withD1.reduce((a, b) => (b.avg_d1 > (a?.avg_d1 ?? -Infinity) ? b : a), null)
  const worst = withD1.reduce((a, b) => (b.avg_d1 < (a?.avg_d1 ?? Infinity) ? b : a), null)
  return (
    <div>
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl bg-white/5 p-3">
          <div className="text-xs text-slate-400">近 {withD1.length} 日首个可卖日均收益为正</div>
          <div className="mt-1 text-xl font-extrabold text-slate-50">{posDays} 天</div>
        </div>
        <div className="rounded-xl bg-white/5 p-3">
          <div className="text-xs text-slate-400">最佳单日（首个可卖日均收益）</div>
          <div className="mt-1 text-xl font-extrabold text-rose-400">
            {best ? signedRatio(best.avg_d1) : '—'}
            <span className="ml-1 text-xs font-normal text-slate-400">{best?.trade_date?.slice(5)}</span>
          </div>
        </div>
        <div className="rounded-xl bg-white/5 p-3">
          <div className="text-xs text-slate-400">最差单日（不藏着）</div>
          <div className="mt-1 text-xl font-extrabold text-emerald-400">
            {worst ? signedRatio(worst.avg_d1) : '—'}
            <span className="ml-1 text-xs font-normal text-slate-400">{worst?.trade_date?.slice(5)}</span>
          </div>
        </div>
        <div className="rounded-xl bg-white/5 p-3">
          <div className="text-xs text-slate-400">验证口径</div>
          <div className="mt-1 text-sm font-semibold leading-snug text-slate-100">
            次日开盘入场 · 可成交样本
          </div>
        </div>
      </div>

      <div className="mb-1 text-xs text-slate-400">观察池首个可卖日平均收益（逐日，红涨绿跌）</div>
      <div className="flex items-stretch gap-1.5">
        {items.map((it) => {
          const v = it.avg_d1
          const h = v == null ? 0 : Math.max(6, (Math.abs(v) / maxAbs) * 64)
          return (
            <div key={it.trade_date} className="flex flex-1 flex-col items-center">
              <div className={`text-[14px] font-semibold ${pctTone(v)}`}>
                {v == null ? '待回填' : signedRatio(v, 1)}
              </div>
              <div className="flex h-[72px] w-full flex-col justify-end">
                {v != null && v > 0 ? (
                  <div className="w-full rounded-t bg-rose-500/80" style={{ height: `${h}px` }} />
                ) : null}
              </div>
              <div className="h-px w-full bg-white/20" />
              <div className="flex h-[72px] w-full flex-col justify-start">
                {v != null && v <= 0 ? (
                  <div className="w-full rounded-b bg-emerald-500/80" style={{ height: `${h}px` }} />
                ) : null}
              </div>
              <div className="mt-1 text-[14px] text-slate-500">{it.trade_date?.slice(5)}</div>
              <div className="text-[14px] text-slate-500">
                {it.win1 != null ? `胜率${ratioPct(it.win1, 0)}` : it.market_state || ''}
              </div>
            </div>
          )
        })}
      </div>

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead>
            <tr className="border-b border-white/10 text-left text-xs text-slate-400">
              <th className="py-2 pr-3 font-normal">日期</th>
              <th className="py-2 pr-3 font-normal">市场状态</th>
              <th className="py-2 pr-3 font-normal">扫描 / 合格 / 观察</th>
              <th className="py-2 pr-3 font-normal">首个可卖日均收益</th>
              <th className="py-2 pr-3 font-normal">首个可卖日胜率</th>
              <th className="py-2 pr-3 font-normal">3 日均收益</th>
              <th className="py-2 font-normal">3 日胜率</th>
            </tr>
          </thead>
          <tbody>
            {[...items].reverse().map((it) => (
              <tr key={it.trade_date} className="border-b border-white/5 text-slate-200">
                <td className="py-2 pr-3">{it.trade_date}</td>
                <td className="py-2 pr-3">{it.market_state || '—'}</td>
                <td className="py-2 pr-3 tabular-nums">
                  {it.scanned_cnt ?? '—'} / {it.qualified_cnt ?? '—'} / {it.watch_n ?? '—'}
                </td>
                <td className={`py-2 pr-3 font-semibold ${pctTone(it.avg_d1)}`}>{signedRatio(it.avg_d1)}</td>
                <td className="py-2 pr-3">{ratioPct(it.win1, 0)}</td>
                <td className={`py-2 pr-3 ${pctTone(it.avg_d3)}`}>{signedRatio(it.avg_d3)}</td>
                <td className="py-2">{ratioPct(it.win3, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs leading-relaxed text-slate-500">
        每个交易日收盘定稿落库，次日开盘入场后的真实表现自动回填——涨的跌的都留痕，
        这是检验评分是否有效的唯一标准。历史表现不代表未来收益。
      </p>
    </div>
  )
}

/* ---------------- AI 分析展示 ---------------- */

function AiSection({ market, radar }) {
  const br = market?.breadth || {}
  const senti = market?.sentiment || {}
  const reviewLines = [
    market
      ? `今日情绪 ${senti.score ?? '—'}（${senti.level || '—'}），上涨 ${br.up ?? '—'} 家 / 下跌 ${br.down ?? '—'} 家，涨停 ${br.limit_up ?? '—'}、跌停 ${br.limit_down ?? '—'}，封板率 ${ratioPct(br.seal_rate, 0)}。`
      : '今日市场数据暂无。',
    radar
      ? `雷达环境判定为「${radar.market_state || '—'}」（${radar.market_score != null ? fmtNum(radar.market_score, 0) : '—'} 分），${radar.scanned_cnt?.toLocaleString('zh-CN') ?? '—'} 只扫描后仅 ${radar.watch_cnt ?? '—'} 只进观察池，A 级 ${radar.grade_counts?.A ?? '—'} 只。`
      : '雷达数据暂无。',
    '环境偏弱时系统自动收紧入选门槛，宁可少选、不凑数——先控制回撤，再谈进攻。',
  ]
  const cards = [
    {
      tag: 'AI 多 Agent 会诊',
      title: '一只股票，多个 AI 角色交叉质证',
      body: [
        ['技术面 Agent', '趋势结构与量价配合评分，指出关键支撑/压力位置'],
        ['信息面 Agent', '公告与研报信号，识别事件驱动与雷区'],
        ['风险 Agent', '专门唱反调：ST、业绩、负债、公告雷区逐项排查，可一票否决'],
        ['综合结论', '多空证据加权汇总，给出观察条件而非买卖指令'],
      ],
      note: '脱敏示例：登录后对任意个股一键会诊',
    },
    {
      tag: 'AI 量价推演',
      title: '入选之后，明天可能怎么走？',
      body: [
        ['情景推演', '强势延续 / 冲高回落 / 破位下行三种互斥情景，触发条件写明'],
        ['观察条件', '三种价格模型（突破 / 回踩 / 放量启动）自动匹配观察价'],
        ['失效信号', '跌破哪个位置说明判断错了，提前写明，不事后找补'],
      ],
      note: '脱敏示例：规则推演强度分，非历史校准概率、非收益承诺',
    },
    {
      tag: 'AI 每日复盘',
      title: '收盘后自动生成当日复盘',
      body: reviewLines.map((t, i) => [`要点 ${i + 1}`, t]),
      note: '以上由今日真实聚合数据自动拼装，完整复盘登录后查看',
    },
  ]
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      {cards.map((c) => (
        <div key={c.tag} className="flex flex-col rounded-2xl border border-white/10 bg-gradient-to-b from-white/[0.05] to-transparent p-5">
          <div className="mb-2 inline-flex w-fit rounded-full bg-brand-500/15 px-2.5 py-0.5 text-xs font-semibold text-brand-300">
            {c.tag}
          </div>
          <h3 className="text-base font-bold text-slate-50">{c.title}</h3>
          <ul className="mt-3 flex-1 space-y-2.5">
            {c.body.map(([k, v]) => (
              <li key={k} className="text-sm leading-relaxed text-slate-300">
                <span className="font-semibold text-slate-100">{k}：</span>
                {v}
              </li>
            ))}
          </ul>
          <p className="mt-4 border-t border-white/5 pt-3 text-[16px] text-slate-500">{c.note}</p>
        </div>
      ))}
    </div>
  )
}

/* ---------------- 市场总览（精简）+ 策略池 ---------------- */

function MarketSection({ market }) {
  if (!market) return <Empty />
  const br = market.breadth || {}
  const hist = br.histogram || []
  const maxHist = Math.max(1, ...hist.map((h) => h.count || 0))
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {(market.indexes || []).slice(0, 6).map((i) => (
          <div key={i.ts_code} className="rounded-xl bg-white/5 px-4 py-3">
            <div className="text-xs text-slate-400">{i.name}</div>
            <div className="mt-1 text-lg font-semibold text-slate-100">{fmtNum(i.close)}</div>
            <div className={`text-sm font-medium ${pctTone(i.pct_chg)}`}>{fmtPct(i.pct_chg)}</div>
          </div>
        ))}
      </div>
      {hist.length ? (
        <div>
          <div className="mb-2 text-xs text-slate-400">
            涨跌幅分布（沪深两市口径，不含北交所）· 上涨 {br.up ?? '—'} / 下跌 {br.down ?? '—'} / 成交额 {fmtAmount(br.amount)}
          </div>
          <div className="flex items-end gap-1">
            {hist.map((h) => (
              <div key={h.label} className="flex flex-1 flex-col items-center gap-1">
                <div className="text-[14px] text-slate-400">{h.count}</div>
                <div
                  className={`w-full rounded-t ${h.label.startsWith('跌') || h.label === '平盘' ? 'bg-emerald-500/60' : 'bg-rose-500/70'}`}
                  style={{ height: `${Math.max(4, ((h.count || 0) / maxHist) * 64)}px` }}
                />
                <div className="text-[14px] leading-tight text-slate-500">{h.label}</div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}

function StrategySection({ strategies, radar }) {
  if (!strategies) return <Empty />
  const stats = [
    { label: '策略池总数', value: strategies.total_strategies ?? '—', sub: `有效 ${radar?.active_strategies ?? '—'} · 不参与 ${radar?.inactive_strategies ?? '—'}` },
    { label: `近 ${strategies.window_days || 30} 天跑批`, value: strategies.runs_30d ?? '—', sub: '每次命中全部留痕' },
    { label: '近 30 天总命中', value: strategies.total_hits_30d?.toLocaleString('zh-CN') ?? '—', sub: '多策略共振加权评分' },
    {
      label: '最近运行',
      value: strategies.last_run_at ? new Date(strategies.last_run_at).toLocaleDateString('zh-CN') : '—',
      sub: '单策略表现逐项验证',
    },
  ]
  return (
    <div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {stats.map((s) => (
          <div key={s.label} className="rounded-xl bg-white/5 px-4 py-3">
            <div className="text-xs text-slate-400">{s.label}</div>
            <div className="mt-1 text-2xl font-extrabold text-slate-50">{s.value}</div>
            <div className="text-[16px] text-slate-500">{s.sub}</div>
          </div>
        ))}
      </div>
      <p className="mt-3 text-sm leading-relaxed text-slate-400">
        每个策略单独验证命中后 1–3 日表现，失效的策略自动降权停用——策略池不是摆设，
        是用真实回填数据不断淘汰出来的。
      </p>
    </div>
  )
}

/* ---------------- 页面 ---------------- */

export default function PublicPage() {
  useAnalytics()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    api
      .get('/public/overview')
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e.message || '数据加载失败'))
    return () => {
      alive = false
    }
  }, [])

  const market = data?.market
  const radar = data?.radar

  return (
    <div className="relative min-h-screen overflow-hidden bg-[#080d17] text-slate-100">
      <div className="pointer-events-none absolute -left-40 top-0 size-[420px] rounded-full bg-brand-600/20 blur-3xl" />
      <div className="pointer-events-none absolute -right-40 bottom-0 size-[420px] rounded-full bg-amber-500/10 blur-3xl" />
      <div className="relative mx-auto max-w-6xl px-4 py-8">
        <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Logo />
            <div>
              <div className="text-lg font-semibold">投研平台</div>
              <div className="text-xs text-slate-400">A股短线强势股雷达 · AI 分析 · 策略池验证</div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <a
              href="https://x.com/liuxing331972"
              target="_blank"
              rel="noreferrer"
              className="text-sm text-slate-300 hover:text-white"
            >
              站长 X @liuxing331972
            </a>
            <Link to="/login" className="text-sm text-slate-300 hover:text-white">
              登录
            </Link>
            <Link
              to="/register"
              onClick={() => sendAnalytics('click', { target: 'register_header' })}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-500"
            >
              注册免费试用
            </Link>
          </div>
        </header>

        {error ? (
          <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 text-center text-sm text-rose-200">
            数据加载失败：{error}，请稍后刷新重试。
          </div>
        ) : !data ? (
          <div className="grid min-h-60 place-items-center">
            <Spinner label="正在加载雷达数据…" />
          </div>
        ) : (
          <div className="space-y-5">
            <Hero radar={radar} market={market} />
            <Section title="凭什么只留这几只？六维评分 + 评级淘汰" sub={radar ? `${radar.trade_date} 收盘定稿` : ''}>
              {radar ? <ScoringSection radar={radar} /> : <Empty />}
            </Section>
            <Section title="选得准不准？事后表现全程留痕" sub="近 10 个交易日 · 涨跌都公布">
              <HistorySection history={data.history} />
            </Section>
            <Section title="AI 分析：会诊、推演、复盘" sub="示例为脱敏展示，完整功能登录后使用">
              <AiSection market={market} radar={radar} />
            </Section>
            <Section title="策略池：30+ 策略互相验证、自动淘汰">
              <StrategySection strategies={data.strategies} radar={radar} />
            </Section>
            <Section
              title="今日市场总览"
              sub={market ? `${market.trade_date}${market.live ? ' · 盘中实时' : ' · 收盘数据'}` : ''}
            >
              <MarketSection market={market} />
            </Section>
          </div>
        )}

        <div className="mt-10 rounded-3xl border border-brand-400/20 bg-gradient-to-b from-brand-600/15 to-transparent p-8 text-center">
          <div className="text-xl font-extrabold sm:text-2xl">
            {radar?.watch_cnt
              ? `今日观察池 ${radar.watch_cnt} 只名单，注册免费看`
              : '今日观察池名单，注册免费看'}
          </div>
          <p className="mx-auto mt-2 max-w-xl text-sm leading-relaxed text-slate-300">
            完整雷达、六维评分拆解、AI 会诊与量价推演、每日复盘，免费试用全开放。
            先看数据和验证，再决定要不要留下来。
          </p>
          <div className="mt-5">
            <Cta target="register_bottom" />
          </div>
        </div>

        <footer className="mt-8 pb-4 text-center text-xs leading-relaxed text-slate-500">
          <div>{data?.disclaimer || '本平台仅提供数据辅助分析，不构成投资建议。股市有风险，投资需谨慎，操作盈亏自负。'}</div>
          <div className="mt-1">本站匿名统计访问量与停留时长，不采集个人身份信息。</div>
          <div className="mt-1">
            站长 X：
            <a
              href="https://x.com/liuxing331972"
              target="_blank"
              rel="noreferrer"
              className="text-slate-400 hover:text-slate-200"
            >
              @liuxing331972
            </a>
          </div>
        </footer>
      </div>
    </div>
  )
}
