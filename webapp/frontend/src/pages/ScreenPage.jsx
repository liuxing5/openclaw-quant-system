import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api.js'
import BackfillPanel from '../components/BackfillPanel.jsx'
import PipelinePanel from '../components/PipelinePanel.jsx'
import BigMoneyPanel from '../components/BigMoneyPanel.jsx'
import { fmtAmount, fmtPct } from '../lib/format.js'
import {
  Alarm, AnimCard, CountNum, CurveDraw, Falls, FunnelAnim, Gauge, HBars, HeatDots,
  HistBars, OrbitAI, ParticleFlow, RadarDims, ScaleBalance, Spark, Steps, Thermo,
  Tug, reducedMotion,
} from '../components/anim.jsx'

/** 投研大屏（即驾驶舱，合并版）：全平台模块融合一屏，每模块一个动画视觉格，点击进详情页。
 * 数据：/cockpit/frame（市场六维）+ /public/overview（雷达/策略/事后聚合）
 * + /cockpit/bloggers（登录）+ /anomaly/events（异动计数），60 秒刷新，
 * 失败保留上帧明示时间；估算/暂无明示，不编造。 */

const symbolOf = (code) => (/^[69]/.test(code || '') ? `sh${code}` : `sz${code}`)
const tone = (v) => (v == null || v === 0 ? 'text-slate-400' : v > 0 ? 'text-[#f6465d]' : 'text-[#2ebd85]')

export default function ScreenPage() {
  const navigate = useNavigate()
  const [frame, setFrame] = useState(() => { try { return JSON.parse(sessionStorage.getItem('screen-frame')) } catch { return null } })
  const [pub, setPub] = useState(() => { try { return JSON.parse(sessionStorage.getItem('screen-pub')) } catch { return null } })
  const [bloggers, setBloggers] = useState(null)
  const [anomaly, setAnomaly] = useState(null)
  const [error, setError] = useState(null)
  const [animate, setAnimate] = useState(() => !reducedMotion())
  const [sector, setSector] = useState(null)
  const [sectorData, setSectorData] = useState(null)
  const [stock, setStock] = useState(null)
  const [stockData, setStockData] = useState(null)
  const [drillErr, setDrillErr] = useState(null)
  const pickSector = async (f) => {
    setSector(f); setStock(null); setStockData(null); setSectorData(null); setDrillErr(null)
    try { setSectorData(await api.get(`/cockpit/sector/${f.code}`)) } catch (e) { setDrillErr(e.message || '板块个股加载失败') }
    setTimeout(() => document.getElementById('drill')?.scrollIntoView({ behavior: 'smooth' }), 50)
  }
  const pickStock = async (st) => {
    const symbol = st.symbol || symbolOf(st.code)
    setStock({ ...st, symbol }); setStockData(null); setDrillErr(null)
    try { setStockData(await api.get(`/cockpit/stock/${symbol}`)) } catch (e) { setDrillErr(e.message || '个股详情加载失败') }
  }

  useEffect(() => {
    let alive = true
    const load = async () => {
      if (document.hidden) return
      try {
        const [f, p] = await Promise.all([api.get('/cockpit/frame'), api.get('/public/overview')])
        if (alive) { setFrame(f); setPub(p); setError(null)
          try { sessionStorage.setItem('screen-frame', JSON.stringify(f)); sessionStorage.setItem('screen-pub', JSON.stringify(p)) } catch {} }
      } catch (e) {
        if (alive) setError(e.message || '请求失败')
      }
      // 次要数据延后到首屏绘制后，不阻塞大屏主体
      setTimeout(() => { if (!alive) return
        api.get('/cockpit/bloggers').then((d) => { if (alive) setBloggers(d) }).catch(() => {})
        api.get('/anomaly/events', { page: 1, size: 1 }).then((d) => { if (alive) setAnomaly(d) }).catch(() => {})
      }, 600)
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
        <h1 className="display-title text-xl font-semibold">投研大屏</h1>
        <span className="text-sm text-slate-300">
          {frame?.scope || pub?.scope} · 市场 {frame?.data_note || frame?.as_of || '暂无'} · 雷达 {radar?.trade_date || '暂无'}
          {frame?.degraded?.length ? ` · 部分暂无（${frame.degraded.join('/')}）` : ''}
        </span>
        <button className="glass ml-auto rounded-full px-4 py-1.5 text-sm text-slate-100" onClick={() => setAnimate(!animate)}>
          {animate ? '暂停动画' : '播放动画'}
        </button>
      </div>
      {error && <div className="glass mb-3 rounded-xl p-3 text-sm text-amber-300">刷新失败（{error}），以下为上一帧，时间见上方。</div>}

      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {/* 市场定性 */}
        <section className={`${verdict?.tone === 'hot' ? 'anim-hero-hot' : 'anim-hero'} relative col-span-2 overflow-hidden rounded-2xl border border-white/10 p-4 text-left`}>
          <div className="kicker">{frame?.live ? '今日定性' : `${frame?.trade_date || ''} 定性（收盘）`} · VERDICT</div>
          <div className="relative text-4xl font-black tracking-wide text-slate-50 [text-shadow:0_0_26px_rgba(56,189,248,.45)] sm:text-5xl">
            {verdict?.label || radar?.market_state || '数据暂无'}
          </div>
          <div className="mt-2 text-sm leading-relaxed text-slate-200">
            {br?.amount ? <>成交 <b className="text-slate-50">{fmtAmount(br.amount)}</b></> : '成交暂无'}
            {topIn && <> · 钱躲{topIn.name} <span className="text-[#f6465d]">+{(topIn.net_inflow / 1e8).toFixed(1)}亿</span>（估算）</>}
            {topOut && <> · {topOut.name}抽血 <span className="text-[#2ebd85]">{(topOut.net_inflow / 1e8).toFixed(1)}亿</span></>}
          </div>
          <div className="mt-1 text-[13px] text-slate-400">{verdict?.basis}</div>
        </section>

        <AnimCard label="风险警报" onClick={() => navigate('/limit-ladder')}
          sub={lu ? `跌停 = 涨停 ${(ld / lu).toFixed(1)}×` : '涨停暂无'}>
          <Alarm danger={ld >= Math.max(30, lu * 2)} />
          <div className="text-center">
            <CountNum value={br?.limit_down} animate={animate} className="text-4xl font-extrabold text-[#2ebd85]" />
            <span className="ml-1 text-sm text-slate-300">跌停</span>
          </div>
        </AnimCard>

        <AnimCard label="量能水位" onClick={() => navigate('/market-env/history')}
          sub={ratio != null ? `${frame?.live ? '折算全天' : '全天成交额'} = 20日均额 ${ratio.toFixed(2)} 倍` : '20日对比暂无'}>
          <Thermo fillPct={thermoFill} animate={animate} />
          <div className="text-center text-sm text-slate-300">
            <CountNum value={br?.amount ? br.amount / 1e12 : null} decimals={2} animate={animate} className="text-2xl font-bold text-[#ffd166]" /> 万亿
          </div>
        </AnimCard>

        {/* 资金流 */}
        <AnimCard label="资金流向 · 粒子=净额（估算）· 点板块下钻个股" className="col-span-2 row-span-2"
          sub={sector ? `已选 ${sector.name}，个股层在下方` : frame?.flow_note}>
          {flows.length
            ? <ParticleFlow animate={animate} height={300} items={flows.map((f) => ({ ...f, net: f.net_inflow }))}
                onPick={(nd) => pickSector(flows.find((f) => f.code === nd.code) || nd)} />
            : <div className="py-16 text-center text-sm text-slate-400">{frame?.flow_note || '板块资金流暂无'}</div>}
          <div className="mt-1 flex flex-wrap gap-1.5">
            {flows.slice(0, 5).concat(flows.slice(-5)).map((f) => (
              <button key={f.code} onClick={() => pickSector(f)}
                className={`rounded-full border px-3 py-1.5 text-[13px] ${sector?.code === f.code ? 'bg-rose-500/30 text-slate-50' : 'border-white/15 text-slate-300'}`}>
                {f.name} {f.net_inflow >= 0 ? '+' : ''}{(f.net_inflow / 1e8).toFixed(1)}亿
              </button>
            ))}
          </div>
        </AnimCard>

        <AnimCard label="情绪仪表" onClick={() => navigate('/market-env/history')}
          sub={senti ? `${senti.level || ''} · 封板率 ${br?.seal_rate != null ? `${(br.seal_rate * 100).toFixed(0)}%` : '暂无'}` : '情绪暂无'}>
          <Gauge score={senti?.score} animate={animate} />
          <div className="text-center">
            <CountNum value={senti?.score} decimals={1} animate={animate} className="text-3xl font-extrabold text-[#f0b90b]" />
          </div>
        </AnimCard>

        <AnimCard label="情绪六维雷达" onClick={() => navigate('/market-env/history')}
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
              color: { S: '#ff3b3b', A: '#ff7a5a', B: '#f0b90b', C: '#3b82f6', D: '#475569' }[g],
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

        <AnimCard label="涨跌分布" className="col-span-2" onClick={() => navigate('/index')}>
          <HistBars histogram={br?.histogram} animate={animate} />
          <div className="h-4" />
        </AnimCard>

        {/* 策略池 */}
        <AnimCard label="策略池" onClick={() => navigate('/strategy/pool')}
          sub={strategies ? `共 ${strategies.total_strategies} 个 · 近${strategies.window_days}日运行 ${strategies.runs_30d} 次 · 命中 ${strategies.total_hits_30d}` : '策略数据暂无'}>
          <HeatDots active={radar?.active_strategies || 0} inactive={radar?.inactive_strategies || 0} animate={animate} />
          <div className="mt-2 text-sm text-slate-300">
            <span className="text-[#ff8fa0]">■ 活跃 {radar?.active_strategies ?? '—'}</span>
            <span className="ml-3 text-slate-500">■ 停用 {radar?.inactive_strategies ?? '—'}</span>
          </div>
        </AnimCard>

        <AnimCard label="平台甄选策略 · 模型分布" onClick={() => navigate('/funnel')}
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
          sub={<>跌≥7% <b className="text-[#2ebd85]">{(br?.histogram || []).filter((x) => ['跌≥7%', '跌停'].includes(x.label)).reduce((s, x) => s + x.count, 0) || '暂无'}</b> 家</>}>
          <Falls animate={animate} />
        </AnimCard>

        <AnimCard label="指数 · 收盘曲线" onClick={() => navigate('/index')} sub={`近${Math.max(0, ...(frame?.indexes || []).map((i) => (i.curve || []).length))}日收盘真实值，末点今日实时`}>
          <div className="mt-1 space-y-1">
            {(frame?.indexes || []).map((i) => (
              <div key={i.name} className="flex items-center gap-2 text-[15px]">
                <span className="w-16 shrink-0 truncate text-slate-300">{i.name}</span>
                <Spark pts={i.curve} up={(i.pct_chg || 0) >= 0} animate={animate} />
                <b className={`w-16 shrink-0 text-right ${tone(i.pct_chg)}`}>{fmtPct(i.pct_chg)}</b>
              </div>
            ))}
            {!frame?.indexes?.length && <div className="py-6 text-center text-sm text-slate-400">指数暂无</div>}
          </div>
        </AnimCard>

        <AnimCard label={`博主共振 · ${bloggers?.trade_date || ''}`} onClick={() => document.getElementById('blogger-rank')?.scrollIntoView({ behavior: 'smooth' })}
          sub={bloggers?.ok ? `加权买 ${buyW.toFixed(1)} / 卖 ${sellW.toFixed(1)} · 含晒单已降权` : (bloggers?.note || '博主动作加载中…')}>
          {bloggers?.ok ? (
            <ScaleBalance animate={animate} buyW={buyW} sellW={sellW}
              buyLabel={topBuy?.buy_weight ? `买 ${topBuy.name}${topBuy.buy_n}人` : '买 —'}
              sellLabel={topSell?.sell_weight ? `卖 ${topSell.name}${topSell.sell_n}人` : '卖 —'} />
          ) : <div className="py-10 text-center text-sm text-slate-400">暂无</div>}
        </AnimCard>

        <AnimCard label="资金异动" onClick={() => navigate('/anomaly')}
          sub={anomaly ? `${anomaly.trade_date || ''} 事件 ${anomaly.total ?? '—'} 条` : '异动数据暂无'}>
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
            <span className="ml-1 text-sm text-slate-300">条事件</span>
          </div>
        </AnimCard>

        <AnimCard label="交易与复盘" onClick={() => navigate('/holdings')} sub="持仓 · 模拟 · 自选 · 每日复盘">
          <div className="grid grid-cols-2 gap-2 pt-2 text-center text-base">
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

      {sector && (
        <section id="drill" className="glass mt-3 rounded-2xl p-4">
          <div className="flex flex-wrap items-baseline gap-2">
            <h2 className="text-base font-semibold text-slate-100">{sector.name} · 钱细到个股</h2>
            <span className="text-sm text-slate-300">
              流入 {fmtAmount(sector.in_amount)} · 流出 {fmtAmount(sector.out_amount)} ·
              净<span className={tone(sector.net_inflow)}>{fmtAmount(sector.net_inflow)}</span>（估算）·
              领涨 {sector.lead_stock_name || '暂无'} {sector.lead_pct_chg != null ? fmtPct(sector.lead_pct_chg) : ''}
            </span>
            <button className="ml-auto text-sm text-slate-300" onClick={() => { setSector(null); setSectorData(null); setStock(null); setStockData(null) }}>收起 ✕</button>
          </div>
          {drillErr && <p className="mt-2 text-sm text-amber-300">{drillErr}，稍后重试。</p>}
          {!sectorData && !drillErr && <p className="py-8 text-center text-slate-400">加载个股资金中…</p>}
          {sectorData && !sectorData.ok && <p className="py-8 text-center text-slate-400">该板块个股资金流暂无。</p>}
          {sectorData?.ok && (
            <>
              <ParticleFlow animate={animate} height={280} cap={400}
                centerLabel={sector.name.slice(0, 5)}
                items={[...sectorData.inflow.slice(0, 5), ...sectorData.outflow.slice(0, 5)]
                  .map((st) => ({ ...st, net: st.net_inflow }))}
                onPick={pickStock} />
              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <div className="text-sm text-[#ff8fa0]">净流入 Top · 点个股看详情</div>
                  <HBars animate={animate} onPick={pickStock}
                    rows={sectorData.inflow.map((st) => ({ ...st, label: st.name, n: st.net_inflow / 1e8, color: '#f6465d', extra: fmtPct(st.pct_chg) }))}
                    fmt={(v) => `+${v.toFixed(2)}亿`} />
                </div>
                <div>
                  <div className="text-sm text-[#7dffc9]">净流出 Top · 点个股看详情</div>
                  <HBars animate={animate} onPick={pickStock}
                    rows={sectorData.outflow.map((st) => ({ ...st, label: st.name, n: st.net_inflow / 1e8, color: '#2ebd85', extra: fmtPct(st.pct_chg) }))}
                    fmt={(v) => `${v.toFixed(2)}亿`} />
                </div>
              </div>
              <p className="mt-2 text-[13px] text-slate-400">{sectorData.note} · 数据时间 {sectorData.generated_at}</p>
            </>
          )}
        </section>
      )}

      {stock && (
        <section className="glass mt-3 rounded-2xl p-4">
          <div className="flex flex-wrap items-baseline gap-2">
            <h2 className="text-base font-semibold text-slate-100">{stock.name} {stock.code || stock.symbol?.slice(2)}</h2>
            {stockData?.flow && (
              <span className="text-sm text-slate-300">
                主力净<span className={tone(stockData.flow.net_inflow)}>{fmtAmount(stockData.flow.net_inflow)}</span>（估算）·
                <span className={tone(stockData.flow.pct_chg)}> {fmtPct(stockData.flow.pct_chg)}</span> · {stockData.blogger_note}
              </span>
            )}
            <button className="ml-auto text-sm text-slate-300" onClick={() => { setStock(null); setStockData(null) }}>收起 ✕</button>
          </div>
          {!stockData && !drillErr && <p className="py-8 text-center text-slate-400">加载个股详情中…</p>}
          {stockData && (
            <div className="mt-2 grid gap-4 md:grid-cols-2">
              <div>
                <div className="text-sm text-slate-300">分时价格（腾讯真实分时）</div>
                {stockData.minute?.length > 1
                  ? <div className="mt-2 flex h-24 items-center"><Spark height={88} animate={animate}
                      pts={stockData.minute.map((m) => m.price)}
                      up={(stockData.flow?.pct_chg || 0) >= 0} /></div>
                  : <p className="py-8 text-center text-sm text-slate-400">分时暂无</p>}
                <div className="text-[13px] text-slate-400">{stockData.flow_curve_note}</div>
              </div>
              <div>
                <div className="text-sm text-slate-300">单子拆分净额（估算）</div>
                {stockData.flow?.tiers ? (
                  <HBars animate={animate}
                    rows={Object.entries(stockData.flow.tiers).map(([k, v]) => {
                      const net = (v.in || 0) - (v.out || 0)
                      return { label: k, n: net / 1e8, color: net >= 0 ? '#f6465d' : '#2ebd85' }
                    })}
                    fmt={(v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}亿`} />
                ) : <p className="py-8 text-center text-sm text-slate-400">拆分暂无</p>}
                {stockData.bloggers?.actions?.length > 0 && (
                  <div className="mt-3 space-y-1 text-sm">
                    {stockData.bloggers.actions.map((a, i) => (
                      <div key={i} className="flex flex-wrap gap-x-2">
                        <span className={a.side === 'buy' ? 'text-[#ff8fa0]' : 'text-[#7dffc9]'}>{a.side === 'buy' ? '买入' : '卖出'}</span>
                        <span className="text-slate-200">{a.display_name}</span>
                        <span className="text-slate-500">权重{a.weight} · {a.date} {a.timing === 'postclose' ? '盘后晒单' : a.timing === 'pre' ? '盘前发帖' : '盘中发帖'}{a.t_est ? ' · 时间估算' : ''}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
          <p className="mt-2 text-[13px] text-slate-400">{stockData?.note} · 数据时间 {stockData?.generated_at || ''}</p>
        </section>
      )}

      {bloggers?.ok && blogRows.length > 0 && (
        <section id="blogger-rank" className="glass mt-3 rounded-2xl p-4">
          <h2 className="text-base font-semibold text-slate-100">博主共振榜 · 点个股看动作</h2>
          <HBars animate={animate}
            onPick={(r) => pickStock({ name: r.name, code: r.code })}
            rows={blogRows.slice(0, 10).map((r) => {
              const net = (r.buy_weight || 0) - (r.sell_weight || 0)
              return {
                ...r, label: r.name, n: net,
                color: net >= 0 ? '#f6465d' : '#2ebd85',
                extra: `买${r.buy_n}人/${r.buy_weight} 卖${r.sell_n}人/${r.sell_weight}${r.suspect_cluster ? ' · 疑似同源未核实' : ''}`,
              }
            })}
            fmt={(v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}`} />
          <p className="mt-2 text-[13px] text-slate-400">{bloggers.note} · 数据时间 {bloggers.asof}</p>
        </section>
      )}

      <div className="mt-3"><BigMoneyPanel /></div>
      <div className="mt-3"><PipelinePanel /></div>
      <div className="mt-3"><BackfillPanel items={history} /></div>

      <p className="pb-4 pt-3 text-center text-[13px] text-slate-400">
        主力净流入为算法估算、非真实账户 · 博主含未核实账号已降权标注 · 北向/概念资金暂无可靠源 ·
        {frame?.scope || pub?.scope} · 不构成投资建议
      </p>
    </div>
  )
}
