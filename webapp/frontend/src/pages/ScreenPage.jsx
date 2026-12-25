import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api.js'
import { fmtAmount, fmtPct } from '../lib/format.js'
import {
  Alarm, AnimCard, CountNum, CurveDraw, Falls, FunnelAnim, Gauge, HBars, HeatDots,
  HistBars, OrbitAI, ParticleFlow, RadarDims, ScaleBalance, Spark, Steps, Thermo,
  Tug, reducedMotion,
} from '../components/anim.jsx'

/** 投研大屏：全平台模块融合一屏，每模块一个动画视觉格，点击进详情页。
 * 数据：/cockpit/frame（市场六维）+ /public/overview（雷达/策略/事后聚合）
 * + /cockpit/bloggers（登录）+ /anomaly/events（异动计数），60 秒刷新，
 * 失败保留上帧明示时间；估算/暂无明示，不编造。 */

const tone = (v) => (v == null || v === 0 ? 'text-slate-400' : v > 0 ? 'text-[#ff5a5a]' : 'text-[#2fd67c]')

export default function ScreenPage() {
  const navigate = useNavigate()
  const [frame, setFrame] = useState(null)
  const [pub, setPub] = useState(null)
  const [bloggers, setBloggers] = useState(null)
  const [anomaly, setAnomaly] = useState(null)
  const [error, setError] = useState(null)
  const [animate, setAnimate] = useState(() => !reducedMotion())

  useEffect(() => {
    let alive = true
    const load = async () => {
      if (document.hidden) return
      try {
        const [f, p] = await Promise.all([api.get('/cockpit/frame'), api.get('/public/overview')])
        if (alive) { setFrame(f); setPub(p); setError(null) }
      } catch (e) {
        if (alive) setError(e.message || '请求失败')
      }
      api.get('/cockpit/bloggers').then((d) => { if (alive) setBloggers(d) }).catch(() => {})
      api.get('/anomaly/events', { page: 1, size: 1 }).then((d) => { if (alive) setAnomaly(d) }).catch(() => {})
    }
    load()
    const iv = setInterval(load, 60000)
    return () => { alive = false; clearInterval(iv) }
  }, [])

  const flows = useMemo(() => [...(frame?.flows || [])].sort((a, b) => b.net_inflow - a.net_inflow), [frame])
  const br = frame?.breadth
  const senti = frame?.sentiment
  const ladder = frame?.ladder
  const verdict = frame?.verdict
  const radar = pub?.radar
  const history = pub?.history?.items || []
  const strategies = pub?.strategies
  const topIn = flows.find((f) => f.net_inflow > 0)
  const topOut = [...flows].reverse().find((f) => f.net_inflow < 0)
  const ld = br?.limit_down ?? 0
  const lu = br?.limit_up ?? 0
  const ratio = senti?.amount_ratio
  const thermoFill = ratio != null ? Math.min(100, (ratio / 1.5) * 100)
    : (br?.amount ? Math.min(100, (br.amount / 2e12) * 100) : 0)
  const blogRows = bloggers?.rows || []
  const buyW = blogRows.reduce((s, r) => s + (r.buy_weight || 0), 0)
  const sellW = blogRows.reduce((s, r) => s + (r.sell_weight || 0), 0)
  const topBuy = [...blogRows].sort((a, b) => b.buy_weight - a.buy_weight)[0]
  const topSell = [...blogRows].sort((a, b) => b.sell_weight - a.sell_weight)[0]
  const histAsc = [...history].reverse()
  const d1Pts = histAsc.map((h) => (h.avg_d1 == null ? null : h.avg_d1 * 100))
  const d1N = histAsc.reduce((s, h) => s + (h.n_d1 || 0), 0)
  const grades = radar?.grade_counts || {}
  const models = radar?.model_counts || {}

  if (!frame && !pub && !error) return <div className="p-6 text-slate-400">大屏加载中…</div>
  return (
    <div className={`mx-auto max-w-[1500px] p-3 sm:p-4 ${animate ? '' : 'anim-paused'}`}>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold text-slate-100">投研大屏</h1>
        <span className="text-xs text-slate-400">
          {frame?.scope || pub?.scope} · 市场 {frame?.as_of || '暂无'} · 雷达 {radar?.trade_date || '暂无'}
          {frame?.degraded?.length ? ` · 部分暂无（${frame.degraded.join('/')}）` : ''}
        </span>
        <button className="glass ml-auto rounded-full px-4 py-1.5 text-xs text-slate-200" onClick={() => setAnimate(!animate)}>
          {animate ? '暂停动画' : '播放动画'}
        </button>
      </div>
      {error && <div className="glass mb-3 rounded-xl p-3 text-sm text-amber-300">刷新失败（{error}），以下为上一帧，时间见上方。</div>}

      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {/* 市场定性 */}
        <button onClick={() => navigate('/cockpit')}
          className={`${verdict?.tone === 'hot' ? 'anim-hero-hot' : 'anim-hero'} relative col-span-2 overflow-hidden rounded-2xl border border-white/10 p-4 text-left`}>
          <div className="text-[11px] tracking-[0.12em] text-slate-400">今日定性 · 大盘驾驶舱</div>
          <div className="text-4xl font-extrabold tracking-wide text-slate-50 [text-shadow:0_0_26px_rgba(80,180,255,.55)] sm:text-5xl">
            {verdict?.label || radar?.market_state || '数据暂无'}
          </div>
          <div className="mt-2 text-xs leading-relaxed text-slate-300">
            {br?.amount ? <>成交 <b className="text-slate-50">{fmtAmount(br.amount)}</b></> : '成交暂无'}
            {topIn && <> · 钱躲{topIn.name} <span className="text-[#ff5a5a]">+{(topIn.net_inflow / 1e8).toFixed(1)}亿</span>（估算）</>}
            {topOut && <> · {topOut.name}抽血 <span className="text-[#2fd67c]">{(topOut.net_inflow / 1e8).toFixed(1)}亿</span></>}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{verdict?.basis} · 点击进驾驶舱 ›</div>
        </button>

        <AnimCard label="风险警报" onClick={() => navigate('/limit-ladder')}
          sub={lu ? `跌停 = 涨停 ${(ld / lu).toFixed(1)}×` : '涨停暂无'}>
          <Alarm danger={ld >= Math.max(30, lu * 2)} />
          <div className="text-center">
            <CountNum value={br?.limit_down} animate={animate} className="text-4xl font-extrabold text-[#2fd67c]" />
            <span className="ml-1 text-xs text-slate-400">跌停</span>
          </div>
        </AnimCard>

        <AnimCard label="量能水位" onClick={() => navigate('/market-env')}
          sub={ratio != null ? `折算全天 = 20日均额 ${ratio.toFixed(2)} 倍` : '20日对比暂无'}>
          <Thermo fillPct={thermoFill} animate={animate} />
          <div className="text-center text-xs text-slate-400">
            <CountNum value={br?.amount ? br.amount / 1e12 : null} decimals={2} animate={animate} className="text-xl font-bold text-[#ffd166]" /> 万亿
          </div>
        </AnimCard>

        {/* 资金流 */}
        <AnimCard label="资金流向 · 粒子=净额（估算）" className="col-span-2 row-span-2"
          onClick={() => navigate('/cockpit')} sub="点击进驾驶舱下钻板块→个股">
          {flows.length
            ? <ParticleFlow animate={animate} height={300} items={flows.map((f) => ({ ...f, net: f.net_inflow }))} />
            : <div className="py-16 text-center text-sm text-slate-400">板块资金流暂无</div>}
        </AnimCard>

        <AnimCard label="情绪仪表" onClick={() => navigate('/market-env')}
          sub={senti ? `${senti.level || ''} · 封板率 ${br?.seal_rate != null ? `${(br.seal_rate * 100).toFixed(0)}%` : '暂无'}` : '情绪暂无'}>
          <Gauge score={senti?.score} animate={animate} />
          <div className="text-center">
            <CountNum value={senti?.score} decimals={1} animate={animate} className="text-3xl font-extrabold text-[#ffb84d]" />
          </div>
        </AnimCard>

        <AnimCard label="情绪六维雷达" onClick={() => navigate('/market-env')}
          sub={senti?.dims ? `最弱 ${([...senti.dims].sort((a, b) => a.value - b.value)[0] || {}).label || ''}` : '六维暂无'}>
          <RadarDims dims={senti?.dims} animate={animate} />
        </AnimCard>

        {/* 雷达漏斗 */}
        <AnimCard label={`短线雷达漏斗 · ${radar?.trade_date || ''}`} className="col-span-2"
          onClick={() => navigate('/strategy')}
          sub={radar ? `市场分 ${radar.market_score ?? '—'} · 状态 ${radar.market_state || '—'} · 观察池 ${radar.watch_cnt ?? '—'} 只` : '雷达数据暂无'}>
          <FunnelAnim animate={animate} stages={radar ? [
            { label: '扫描池', n: radar.scanned_cnt },
            { label: '预筛', n: radar.prefiltered_cnt },
            { label: '合格', n: radar.qualified_cnt },
            { label: '观察池', n: radar.watch_cnt },
          ] : []} />
        </AnimCard>

        <AnimCard label="六维评分评级分布" onClick={() => navigate('/strategy')}
          sub="S/A 才是观察池候选，D 级直接淘汰">
          <HBars animate={animate}
            rows={['S', 'A', 'B', 'C', 'D'].map((g) => ({
              label: `${g} 级`, n: grades[g] ?? 0,
              color: { S: '#ff3b3b', A: '#ff7a5a', B: '#ffb84d', C: '#3b82f6', D: '#475569' }[g],
            }))}
            fmt={(v) => `${v}只`} />
        </AnimCard>

        <AnimCard label="AI 分析 · 待复核" onClick={() => navigate('/stock-analysis')}
          sub="光点=雷达观察池，点击进个股 AI 分析">
          <OrbitAI n={radar?.watch_cnt || 0} animate={animate} />
        </AnimCard>

        <AnimCard label="涨跌两军对垒" className="col-span-2" onClick={() => navigate('/index')}>
          <Tug up={br?.up} down={br?.down} animate={animate} />
        </AnimCard>

        <AnimCard label="涨跌分布" className="col-span-2" onClick={() => navigate('/dashboard')}>
          <HistBars histogram={br?.histogram} animate={animate} />
          <div className="h-4" />
        </AnimCard>

        {/* 策略池 */}
        <AnimCard label="策略池" onClick={() => navigate('/strategy/pool')}
          sub={strategies ? `共 ${strategies.total_strategies} 个 · 近${strategies.window_days}日运行 ${strategies.runs_30d} 次 · 命中 ${strategies.total_hits_30d}` : '策略数据暂无'}>
          <HeatDots active={radar?.active_strategies || 0} inactive={radar?.inactive_strategies || 0} animate={animate} />
          <div className="mt-2 text-xs text-slate-400">
            <span className="text-[#ff8a8a]">■ 活跃 {radar?.active_strategies ?? '—'}</span>
            <span className="ml-3 text-slate-500">■ 停用 {radar?.inactive_strategies ?? '—'}</span>
          </div>
        </AnimCard>

        <AnimCard label="六策略漏斗 · 模型分布" onClick={() => navigate('/funnel')}
          sub="观察池按模型来源分布，点击看六策略详情">
          <HBars animate={animate}
            rows={Object.entries(models).map(([k, v]) => ({
              label: `模型 ${k}`, n: v, color: '#38bdf8',
            }))}
            fmt={(v) => `${v}只`} />
          {!Object.keys(models).length && <div className="py-4 text-center text-sm text-slate-400">暂无</div>}
        </AnimCard>

        <AnimCard label="事后表现 · 观察池 d1 均值%" className="col-span-2" onClick={() => navigate('/review')}
          sub={`近${history.length}日 · d1 样本 ${d1N} 只次 · T+1开盘入场已扣成本，样本小不代表胜率`}>
          <CurveDraw pts={d1Pts} animate={animate} />
        </AnimCard>

        <AnimCard label="连板阶梯" onClick={() => navigate('/limit-ladder')}
          sub={`最高 ${ladder?.max_streak ?? '—'} 板 · 炸板 ${br?.broken ?? '—'} 家`}>
          <Steps tiers={ladder?.tiers} animate={animate} />
        </AnimCard>

        <AnimCard label="跌停瀑布" onClick={() => navigate('/limit-ladder')}
          sub={<>跌≥7% <b className="text-[#2fd67c]">{(br?.histogram || []).filter((x) => ['跌≥7%', '跌停'].includes(x.label)).reduce((s, x) => s + x.count, 0) || '暂无'}</b> 家</>}>
          <Falls animate={animate} />
        </AnimCard>

        <AnimCard label="指数 · 收盘曲线" onClick={() => navigate('/index')} sub={`近${Math.max(0, ...(frame?.indexes || []).map((i) => (i.curve || []).length))}日收盘真实值，末点今日实时`}>
          <div className="mt-1 space-y-1">
            {(frame?.indexes || []).map((i) => (
              <div key={i.name} className="flex items-center gap-2 text-[13px]">
                <span className="w-16 shrink-0 truncate text-slate-300">{i.name}</span>
                <Spark pts={i.curve} up={(i.pct_chg || 0) >= 0} animate={animate} />
                <b className={`w-16 shrink-0 text-right ${tone(i.pct_chg)}`}>{fmtPct(i.pct_chg)}</b>
              </div>
            ))}
            {!frame?.indexes?.length && <div className="py-6 text-center text-sm text-slate-400">指数暂无</div>}
          </div>
        </AnimCard>

        <AnimCard label={`博主共振 · ${bloggers?.trade_date || ''}`} onClick={() => navigate('/cockpit')}
          sub={bloggers?.ok ? `加权买 ${buyW.toFixed(1)} / 卖 ${sellW.toFixed(1)} · 含晒单已降权` : (bloggers?.note || '博主动作加载中…')}>
          {bloggers?.ok ? (
            <ScaleBalance animate={animate} buyW={buyW} sellW={sellW}
              buyLabel={topBuy?.buy_weight ? `买 ${topBuy.name}${topBuy.buy_n}人` : '买 —'}
              sellLabel={topSell?.sell_weight ? `卖 ${topSell.name}${topSell.sell_n}人` : '卖 —'} />
          ) : <div className="py-10 text-center text-sm text-slate-400">暂无</div>}
        </AnimCard>

        <AnimCard label="资金异动" onClick={() => navigate('/anomaly')}
          sub={anomaly ? `今日事件 ${anomaly.total ?? '—'} 条 · ${anomaly.as_of || anomaly.trade_date || ''}` : '异动数据暂无'}>
          <div className="flex h-32 items-end justify-center gap-1.5 pb-2">
            {Object.entries(anomaly?.by_kind || {}).slice(0, 10).map(([k, v], i) => {
              const max = Math.max(...Object.values(anomaly.by_kind || {}), 1)
              return (
                <div key={k} title={`${k} ${v}`} className="w-4 rounded-t bg-gradient-to-t from-sky-700 to-sky-300"
                  style={{ height: `${Math.max(8, (v / max) * 100)}%`, transition: animate ? `height 1.1s ease ${i * 0.08}s` : 'none' }} />
              )
            })}
            {!anomaly?.by_kind && <div className="pb-10 text-sm text-slate-400">暂无</div>}
          </div>
          <div className="text-center">
            <CountNum value={anomaly?.total} animate={animate} className="text-3xl font-extrabold text-sky-300" />
            <span className="ml-1 text-xs text-slate-400">条事件</span>
          </div>
        </AnimCard>

        <AnimCard label="交易与复盘" onClick={() => navigate('/holdings')} sub="持仓 · 模拟 · 自选 · 每日复盘">
          <div className="grid grid-cols-2 gap-2 pt-2 text-center text-sm">
            {[['持仓账户', '/holdings'], ['模拟账户', '/simulation/account'], ['自选股', '/watchlist'], ['每日复盘', '/review']].map(([label, to]) => (
              <span key={to} role="button" tabIndex={0}
                onClick={(e) => { e.stopPropagation(); navigate(to) }}
                onKeyDown={(e) => { if (e.key === 'Enter') navigate(to) }}
                className="glass cursor-pointer rounded-xl px-2 py-4 text-slate-200 transition hover:border-white/30">
                <span className={`mr-1 inline-block h-2 w-2 rounded-full bg-sky-300 ${animate ? 'anim-pulse-dot' : ''}`} />
                {label}
              </span>
            ))}
          </div>
        </AnimCard>
      </div>

      <p className="pb-4 pt-3 text-center text-[11px] text-slate-500">
        主力净流入为算法估算、非真实账户 · 博主含未核实账号已降权标注 · 北向/概念资金暂无可靠源 ·
        {frame?.scope || pub?.scope} · 不构成投资建议
      </p>
    </div>
  )
}
