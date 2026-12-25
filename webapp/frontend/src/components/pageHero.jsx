import React, { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import {
  Alarm, AnimCard, CountNum, CurveDraw, Falls, FunnelAnim, Gauge, HBars, HeatDots,
  HistBars, OrbitAI, ParticleFlow, RadarDims, ScaleBalance, Spark, Steps, Thermo,
  Tug, reducedMotion, RED, GREEN,
} from './anim.jsx'

/** 全平台细节页动画头：每页顶部一目了然动画条，真实接口数据，
 * 估算/暂无明示；原表格保留在下方作下钻详情。动画可关。 */

const yi = (v) => (v == null ? '暂无' : `${(v / 1e8).toFixed(1)}亿`)
const pct = (v) => (v == null ? '暂无' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`)

function useData(kind) {
  const [d, setD] = useState({})
  useEffect(() => {
    let alive = true
    const get = (key, path, params) =>
      api.get(path, params).then((v) => { if (alive) setD((s) => ({ ...s, [key]: v })) }).catch(() => {})
    const frame = () => get('frame', '/cockpit/frame')
    const pub = () => get('pub', '/public/overview')
    if (['radar', 'stock', 'dashboard'].includes(kind)) { frame(); pub() }
    if (kind === 'funnel') { get('funnel', '/recommend/funnel'); pub() }
    if (kind === 'strategy') { get('strategies', '/strategies'); pub(); frame() }
    if (kind === 'marketenv') { get('env', '/market-env'); frame() }
    if (kind === 'review') { get('sent', '/sentiment/history', { days: 180 }); pub() }
    if (kind === 'anomaly') { get('anom', '/anomaly/dashboard'); get('events', '/anomaly/events', { page: 1, size: 1 }) }
    if (kind === 'ladder') { get('ladder', '/limit-ladder'); frame() }
    if (kind === 'holdings') get('hold', '/holdings/summary')
    if (kind === 'simulation') get('sim', '/simulation/summary')
    if (kind === 'watchlist') get('watch', '/watchlists/default')
    if (kind === 'fundflow') { get('flow', '/info/fund-flow/sectors', { sector_type: 'industry' }); frame() }
    if (kind === 'dragontiger') get('lhb', '/dragon-tiger/seat-rank', { days: 20 })
    if (['industry', 'concept'].includes(kind)) frame()
    if (kind === 'index') get('idx', '/index/summary')
    if (kind === 'global') get('glob', '/market-data/global/quotes', { symbols: 'DJI,IXIC,INX,HSI,N225' })
    return () => { alive = false }
  }, [kind])
  return d
}

export default function PageHero({ kind, title }) {
  const d = useData(kind)
  const [animate, setAnimate] = useState(() => !reducedMotion())
  const f = d.frame; const br = f?.breadth; const senti = f?.sentiment
  const radar = d.pub?.radar; const grades = radar?.grade_counts || {}
  const flows = [...(f?.flows || [])].sort((a, b) => b.net_inflow - a.net_inflow)
  const hist = [...(d.pub?.history?.items || [])].reverse()
  const cards = []

  if (kind === 'radar' || kind === 'dashboard') {
    cards.push(
      <AnimCard key="fn" label="雷达漏斗" sub={`交易日 ${radar?.trade_date || '暂无'}`}>
        <FunnelAnim animate={animate} stages={[
          { label: '全市场', n: radar?.universe }, { label: '初筛', n: radar?.screened },
          { label: '评分', n: radar?.scored }, { label: '观察池', n: radar?.watchlist },
        ]} />
      </AnimCard>,
      <AnimCard key="gr" label="评级分布" sub="S/A/B/C/D 真实计数">
        <HBars animate={animate} rows={['S', 'A', 'B', 'C', 'D'].map((g) => ({
          label: `${g}级`, n: grades[g] || 0, color: g === 'S' ? RED : g === 'A' ? '#ffb84d' : '#3b82f6',
        }))} />
      </AnimCard>,
      <AnimCard key="ai" label="AI 复核" sub="观察池待分析">
        <OrbitAI n={radar?.watchlist || 0} animate={animate} />
      </AnimCard>,
      <AnimCard key="tu" label="涨跌广度" sub={`涨停 ${br?.limit_up ?? '暂无'} · 跌停 ${br?.limit_down ?? '暂无'}`}>
        <Tug up={br?.up || 0} down={br?.down || 0} animate={animate} />
      </AnimCard>,
      <AnimCard key="g" label="市场情绪" sub={senti?.mood || ''}><Gauge score={senti?.score} animate={animate} />
        <div className="text-center text-xl font-bold">{senti?.score ?? '暂无'}</div></AnimCard>,
      <AnimCard key="th" label="量能温度计" sub="全市场成交额"><Thermo fillPct={senti?.amount_ratio ? Math.min(100, senti.amount_ratio * 55) : (br?.amount ? Math.min(100, (br.amount / 2e12) * 100) : 0)} animate={animate} /><div className="text-center text-sm font-bold">{br?.amount ? `${(br.amount / 1e12).toFixed(2)} 万亿` : '暂无'}</div></AnimCard>,
      <AnimCard key="pf" label="板块资金粒子" sub="主力净流入估算，红入绿出">
        <ParticleFlow animate={animate} height={200} items={flows.slice(0, 4).concat(flows.slice(-4)).map((x) => ({ ...x, net: x.net_inflow }))} />
      </AnimCard>,
      <AnimCard key="rd" label="情绪六维"><RadarDims dims={senti?.dims || []} animate={animate} /></AnimCard>,
    )
  }
  if (kind === 'funnel') {
    const models = radar?.model_counts || {}
    cards.push(
      <AnimCard key="m" label="平台甄选策略命中" sub={`报告日 ${d.funnel?.report_date || '暂无'} · 观察名单非买入推荐`}>
        <HBars animate={animate} rows={Object.entries(models).map(([k, v]) => ({ label: k, n: v, color: '#a78bfa' }))} />
      </AnimCard>,
      <AnimCard key="fn" label="雷达漏斗" sub="全市场→观察池">
        <FunnelAnim animate={animate} stages={[
          { label: '全市场', n: radar?.universe }, { label: '初筛', n: radar?.screened },
          { label: '评分', n: radar?.scored }, { label: '观察池', n: radar?.watchlist },
        ]} />
      </AnimCard>,
      <AnimCard key="gr" label="评级分布">
        <HBars animate={animate} rows={['S', 'A', 'B', 'C', 'D'].map((g) => ({ label: `${g}级`, n: grades[g] || 0, color: g === 'S' ? RED : '#3b82f6' }))} />
      </AnimCard>,
      <AnimCard key="cand" label="各策略候选数" sub="真实报告计数">
        <HBars animate={animate} rows={(d.funnel?.strategies || []).map((x) => ({ label: (x.name || '').replace(/^[^\u4e00-\u9fa5]+/, '').slice(0, 8), n: x.candidate_count || 0, color: '#ffb84d' }))} />
      </AnimCard>,
    )
  }
  if (kind === 'strategy') {
    const items = d.strategies?.items || []
    const active = items.filter((s) => s.enabled).length
    cards.push(
      <AnimCard key="h" label="策略池热力" sub={`活跃 ${active} · 停用 ${items.length - active}`}>
        <HeatDots active={active} inactive={items.length - active} animate={animate} />
      </AnimCard>,
      <AnimCard key="fam" label="策略家族" sub="真实计数">
        <HBars animate={animate} rows={Object.entries(items.reduce((m, s) => ({ ...m, [s.family || '其他']: (m[s.family || '其他'] || 0) + 1 }), {}))
          .map(([k, v]) => ({ label: k, n: v, color: '#38bdf8' }))} />
      </AnimCard>,
      <AnimCard key="run" label="最近运行" sub={items.find((s) => s.last_run)?.last_run?.run_date || '暂无'}>
        <div className="py-6 text-center text-4xl font-extrabold text-slate-100">
          <CountNum value={items.filter((s) => s.last_run).length} animate={animate} />
          <span className="text-sm text-slate-400"> / {items.length} 已运行</span>
        </div>
      </AnimCard>,
    )
  }
  if (kind === 'stock') {
    cards.push(
      <AnimCard key="ai" label="AI 分析池" sub="观察池真实计数"><OrbitAI n={radar?.watchlist || 0} animate={animate} /></AnimCard>,
      <AnimCard key="g" label="市场情绪" sub={senti?.mood || ''}><Gauge score={senti?.score} animate={animate} />
        <div className="text-center text-xl font-bold">{senti?.score ?? '暂无'}</div></AnimCard>,
      <AnimCard key="tu" label="涨跌广度"><Tug up={br?.up || 0} down={br?.down || 0} animate={animate} /></AnimCard>,
      <AnimCard key="gr" label="评级分布">
        <HBars animate={animate} rows={['S', 'A', 'B', 'C', 'D'].map((g) => ({ label: `${g}级`, n: grades[g] || 0, color: g === 'S' ? RED : '#3b82f6' }))} />
      </AnimCard>,
    )
  }
  if (kind === 'marketenv' || kind === 'index') {
    const idx = d.env?.indexes || d.idx?.indexes || d.idx?.items || []
    cards.push(
      <AnimCard key="g" label="情绪仪表" sub={senti?.mood || ''}><Gauge score={senti?.score} animate={animate} />
        <div className="text-center text-xl font-bold">{senti?.score ?? '暂无'}</div></AnimCard>,
      <AnimCard key="r" label="情绪六维"><RadarDims dims={senti?.dims || []} animate={animate} /></AnimCard>,
      <AnimCard key="i" label="指数涨跌" sub="真实涨跌幅">
        <HBars animate={animate} fmt={(v) => pct(v)} rows={idx.slice(0, 6).map((x) => ({
          label: x.name, n: x.pct_chg, color: x.pct_chg >= 0 ? RED : GREEN,
        }))} />
      </AnimCard>,
      <AnimCard key="tu" label="涨跌广度"><Tug up={br?.up || 0} down={br?.down || 0} animate={animate} /></AnimCard>,
    )
  }
  if (kind === 'review') {
    const sent = d.sent?.items || []
    cards.push(
      <AnimCard key="s" label="情绪历史" sub={`样本 ${sent.length} 日，缺口如实`}>
        <CurveDraw pts={sent.map((x) => x.score)} animate={animate} /></AnimCard>,
      <AnimCard key="d1" label="事后 d1 均值" sub={`样本 ${hist.reduce((s, h) => s + (h.n_d1 || 0), 0)} 只次，样本小勿当胜率`}>
        <CurveDraw pts={hist.map((h) => (h.avg_d1 == null ? null : h.avg_d1 * 100))} animate={animate} /></AnimCard>,
      <AnimCard key="d2" label="事后 d2/d3" sub="真实均值 %">
        <HBars animate={animate} fmt={(v) => `${Number(v).toFixed(2)}%`} rows={[
          { label: 'd1', n: (hist.at(-1)?.avg_d1 ?? 0) * 100, color: RED },
          { label: 'd2', n: (hist.at(-1)?.avg_d2 ?? 0) * 100, color: '#ffb84d' },
          { label: 'd3', n: (hist.at(-1)?.avg_d3 ?? 0) * 100, color: '#38bdf8' },
        ]} />
      </AnimCard>,
    )
  }
  if (kind === 'anomaly') {
    const sec = d.anom?.sectors?.industry || {}
    cards.push(
      <AnimCard key="in" label="行业净流入" sub="算法估算">
        <HBars animate={animate} fmt={yi} rows={(sec.inflow || []).slice(0, 5).map((x) => ({ label: x.name, n: x.main_net, color: RED, extra: x.leader || '' }))} />
      </AnimCard>,
      <AnimCard key="out" label="行业净流出" sub="算法估算">
        <HBars animate={animate} fmt={yi} rows={(sec.outflow || []).slice(0, 5).map((x) => ({ label: x.name, n: x.main_net, color: GREEN, extra: x.leader || '' }))} />
      </AnimCard>,
      <AnimCard key="ev" label="异动事件" sub={d.anom?.as_of || ''}>
        <div className="py-6 text-center text-4xl font-extrabold text-amber-300">
          <CountNum value={d.events?.total ?? d.events?.items?.length ?? 0} animate={animate} />
        </div>
      </AnimCard>,
      <AnimCard key="tu" label="涨跌广度">
        <Tug up={d.anom?.breadth?.up || 0} down={d.anom?.breadth?.down || 0} animate={animate} />
      </AnimCard>,
      <AnimCard key="pf" label="行业资金粒子" sub="净流入估算，红入绿出">
        <ParticleFlow animate={animate} height={200} items={[...(sec.inflow || []).slice(0, 4), ...(sec.outflow || []).slice(0, 4)].map((x) => ({ ...x, net: x.main_net }))} />
      </AnimCard>,
    )
  }
  if (kind === 'ladder') {
    const tiers = d.ladder?.tiers || []
    cards.push(
      <AnimCard key="st" label="连板阶梯" sub={`交易日 ${d.ladder?.trade_date || '暂无'}`}>
        <Steps tiers={tiers} animate={animate} />
      </AnimCard>,
      <AnimCard key="top" label="最高板" sub={tiers[0]?.members?.[0]?.name || '暂无'}>
        <div className="py-6 text-center text-5xl font-extrabold text-[#ff5a5a]">
          <CountNum value={tiers[0]?.streak || 0} animate={animate} /><span className="text-base">连板</span>
        </div>
      </AnimCard>,
      <AnimCard key="fall" label="跌停瀑布" sub={`跌停 ${br?.limit_down ?? '暂无'} 家`}>
        <Falls animate={animate} /><Alarm danger={(br?.limit_down || 0) > (br?.limit_up || 0)} />
      </AnimCard>,
      <AnimCard key="tu" label="涨跌停对比">
        <ScaleBalance buyW={br?.limit_up || 0} sellW={br?.limit_down || 0} buyLabel={`涨停 ${br?.limit_up ?? ''}`} sellLabel={`跌停 ${br?.limit_down ?? ''}`} animate={animate} />
      </AnimCard>,
    )
  }
  if (kind === 'holdings' || kind === 'simulation' || kind === 'watchlist') {
    const s = d.hold || d.sim || {}
    const total = s.total_value ?? s.total_assets ?? s.market_value
    const pnl = s.total_pnl ?? s.pnl ?? s.float_pnl
    const count = s.count ?? s.positions_count ?? d.watch?.items?.length ?? d.watch?.count
    cards.push(
      <AnimCard key="v" label={kind === 'watchlist' ? '自选数量' : '总资产'} sub="真实账户数据">
        <div className="py-6 text-center text-4xl font-extrabold text-slate-100">
          {kind === 'watchlist' ? <CountNum value={count || 0} animate={animate} /> : yi(total)}
        </div>
      </AnimCard>,
      <AnimCard key="p" label="盈亏天平" sub={pnl == null ? '暂无' : yi(pnl)}>
        <ScaleBalance buyW={Math.max(0, pnl || 0)} sellW={Math.max(0, -(pnl || 0))}
          buyLabel="盈利" sellLabel="亏损" animate={animate} />
      </AnimCard>,
      <AnimCard key="c" label="持仓/自选只数">
        <HeatDots active={Math.min(64, count || 0)} inactive={0} animate={animate} />
      </AnimCard>,
    )
  }
  if (kind === 'fundflow' || kind === 'industry' || kind === 'concept') {
    cards.push(
      <AnimCard key="pf" label="板块资金粒子" sub="主力净流入算法估算，红入绿出">
        <ParticleFlow animate={animate} height={240} items={flows.slice(0, 5).concat(flows.slice(-5)).map((x) => ({
          ...x, net: x.net_inflow,
        }))} />
      </AnimCard>,
      <AnimCard key="in" label="净流入 Top5" sub="估算">
        <HBars animate={animate} fmt={yi} rows={flows.slice(0, 5).map((x) => ({ label: x.name, n: x.net_inflow, color: RED }))} />
      </AnimCard>,
      <AnimCard key="out" label="净流出 Top5" sub="估算">
        <HBars animate={animate} fmt={yi} rows={flows.slice(-5).reverse().map((x) => ({ label: x.name, n: x.net_inflow, color: GREEN }))} />
      </AnimCard>,
      <AnimCard key="tu" label="涨跌广度"><Tug up={br?.up || 0} down={br?.down || 0} animate={animate} /></AnimCard>,
      <AnimCard key="g" label="市场情绪" sub={senti?.mood || ''}><Gauge score={senti?.score} animate={animate} />
        <div className="text-center text-xl font-bold">{senti?.score ?? '暂无'}</div></AnimCard>,
    )
  }
  if (kind === 'dragontiger') {
    const seats = d.lhb?.items || d.lhb?.seats || []
    cards.push(
      <AnimCard key="seat" label="席位净买入排行" sub="近20日真实龙虎榜">
        <HBars animate={animate} fmt={yi} rows={seats.slice(0, 6).map((x) => ({
          label: x.seat_name || x.name || '席位', n: x.net_amount ?? x.net_buy ?? 0, color: RED,
        }))} />
      </AnimCard>,
      <AnimCard key="bal" label="席位买卖天平" sub="近20日净额合计">
        <ScaleBalance buyW={seats.reduce((a, x) => a + Math.max(0, x.net_amount ?? x.net_buy ?? 0), 0)}
          sellW={seats.reduce((a, x) => a + Math.max(0, -(x.net_amount ?? x.net_buy ?? 0)), 0)}
          buyLabel="净买" sellLabel="净卖" animate={animate} />
      </AnimCard>,
      <AnimCard key="n" label="上榜席位">
        <div className="py-6 text-center text-4xl font-extrabold"><CountNum value={seats.length} animate={animate} /></div>
      </AnimCard>,
    )
  }
  if (kind === 'global') {
    const qs = d.glob?.items || d.glob?.quotes || []
    cards.push(
      <AnimCard key="g" label="全球指数涨跌" sub="真实行情">
        <HBars animate={animate} fmt={(v) => pct(v)} rows={qs.slice(0, 6).map((x) => ({
          label: x.name || x.symbol, n: x.pct_chg ?? x.change_pct ?? 0,
          color: (x.pct_chg ?? x.change_pct ?? 0) >= 0 ? RED : GREEN,
        }))} />
      </AnimCard>,
      <AnimCard key="sp" label="走势描绘" sub="涨跌幅序列">
        <Spark pts={qs.map((x) => x.pct_chg ?? x.change_pct ?? 0)} up={(qs[0]?.pct_chg ?? 0) >= 0} animate={animate} height={80} />
      </AnimCard>,
    )
  }
  if (!cards.length) return null
  return (
    <section className={`mb-4 ${animate ? '' : 'anim-paused'}`}>
      <div className="mb-2 flex items-center gap-3">
        <span className="text-sm font-semibold text-slate-200">{title || '一目了然'}</span>
        <span className="text-[16px] text-slate-500">动画总览 · 下方为详情</span>
        <button className="glass ml-auto rounded-full px-3 py-1 text-[16px] text-slate-300"
          onClick={() => setAnimate(!animate)}>{animate ? '暂停动画' : '开启动画'}</button>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">{cards}</div>
    </section>
  )
}
