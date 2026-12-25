import React, { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api.js'
import { fmtAmount, fmtPct } from '../lib/format.js'
import {
  Alarm, AnimCard, CountNum, Falls, Gauge, HBars, HistBars, ParticleFlow,
  RadarDims, ScaleBalance, Spark, Steps, Thermo, Tug, reducedMotion,
} from '../components/anim.jsx'

/** 大盘驾驶舱全动画版：每维度一种动画、零表格、文字只留标签+关键数字。
 * 数据 /api/v1/cockpit/frame 60 秒刷新，失败保留上帧明示时间；
 * 板块→个股下钻接真实个股资金接口；博主明细登录可见（接口 401 拦截）。 */

const tone = (v) => (v == null || v === 0 ? 'text-slate-400' : v > 0 ? 'text-[#ff5a5a]' : 'text-[#2fd67c]')
const symbolOf = (code) => (/^[69]/.test(code || '') ? `sh${code}` : `sz${code}`)

export default function CockpitPage() {
  const [frame, setFrame] = useState(null)
  const [error, setError] = useState(null)
  const [animate, setAnimate] = useState(() => !reducedMotion())
  const [sector, setSector] = useState(null)
  const [sectorData, setSectorData] = useState(null)
  const [stock, setStock] = useState(null)
  const [stockData, setStockData] = useState(null)
  const [drillErr, setDrillErr] = useState(null)
  const [bloggers, setBloggers] = useState(null)

  const pickSector = async (f) => {
    setSector(f); setStock(null); setStockData(null); setSectorData(null); setDrillErr(null)
    try { setSectorData(await api.get(`/cockpit/sector/${f.code}`)) } catch (e) { setDrillErr(e.message || '板块个股加载失败') }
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
        const d = await api.get('/cockpit/frame')
        if (alive) { setFrame(d); setError(null) }
      } catch (e) {
        if (alive) setError(e.message || '请求失败')
      }
      api.get('/cockpit/bloggers').then((d) => { if (alive) setBloggers(d) }).catch(() => {})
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
  const topIn = flows.find((f) => f.net_inflow > 0)
  const topOut = [...flows].reverse().find((f) => f.net_inflow < 0)
  const ld = br?.limit_down ?? 0
  const lu = br?.limit_up ?? 0
  const danger = ld >= Math.max(30, lu * 2)
  const amountYi = br?.amount ? br.amount / 1e12 : null
  const ratio = senti?.amount_ratio
  const thermoFill = ratio != null ? Math.min(100, (ratio / 1.5) * 100)
    : (br?.amount ? Math.min(100, (br.amount / 2e12) * 100) : 0)
  const blogRows = bloggers?.rows || []
  const buyW = blogRows.reduce((s, r) => s + (r.buy_weight || 0), 0)
  const sellW = blogRows.reduce((s, r) => s + (r.sell_weight || 0), 0)
  const topBuy = [...blogRows].sort((a, b) => b.buy_weight - a.buy_weight)[0]
  const topSell = [...blogRows].sort((a, b) => b.sell_weight - a.sell_weight)[0]

  if (!frame && !error) return <div className="p-6 text-slate-400">驾驶舱加载中…</div>
  return (
    <div className={`mx-auto max-w-[1500px] p-3 sm:p-4 ${animate ? '' : 'anim-paused'}`}>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold text-slate-100">大盘驾驶舱</h1>
        <span className="text-xs text-slate-400">
          {frame?.scope} · 数据时间 {frame?.as_of || frame?.generated_at || '暂无'}
          {frame?.degraded?.length ? ` · 部分暂无（${frame.degraded.join('/')}）` : ''}
        </span>
        <button className="glass ml-auto rounded-full px-4 py-1.5 text-xs text-slate-200" onClick={() => setAnimate(!animate)}>
          {animate ? '暂停动画' : '播放动画'}
        </button>
      </div>
      {error && <div className="glass mb-3 rounded-xl p-3 text-sm text-amber-300">刷新失败（{error}），以下为上一帧，时间见上方。</div>}

      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <section className={`${verdict?.tone === 'hot' ? 'anim-hero-hot' : 'anim-hero'} relative overflow-hidden rounded-2xl border border-white/10 p-4 col-span-2`}>
          <div className="text-[11px] tracking-[0.12em] text-slate-400">今日定性</div>
          <div className="text-4xl font-extrabold tracking-wide text-slate-50 [text-shadow:0_0_26px_rgba(80,180,255,.55)] sm:text-5xl">
            {verdict?.label || '数据暂无'}
          </div>
          <div className="mt-2 text-xs leading-relaxed text-slate-300">
            {br?.amount ? <>成交 <b className="text-slate-50">{fmtAmount(br.amount)}</b></> : '成交暂无'}
            {topIn && <> · 钱躲{topIn.name} <span className="text-[#ff5a5a]">+{(topIn.net_inflow / 1e8).toFixed(1)}亿</span>（估算）</>}
            {topOut && <> · {topOut.name}抽血 <span className="text-[#2fd67c]">{(topOut.net_inflow / 1e8).toFixed(1)}亿</span></>}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{verdict?.basis}</div>
        </section>

        <AnimCard label="风险警报" sub={lu ? `跌停 = 涨停 ${(ld / lu).toFixed(1)}×` : '涨停暂无'}>
          <Alarm danger={danger} />
          <div className="text-center">
            <CountNum value={br?.limit_down} animate={animate} className="text-4xl font-extrabold text-[#2fd67c]" />
            <span className="ml-1 text-xs text-slate-400">跌停</span>
          </div>
        </AnimCard>

        <AnimCard label="量能水位"
          sub={ratio != null ? `折算全天 = 20日均额 ${ratio.toFixed(2)} 倍` : '20日对比暂无'}>
          <Thermo fillPct={thermoFill} animate={animate} />
          <div className="text-center text-xs text-slate-400">
            <CountNum value={amountYi} decimals={2} animate={animate} className="text-xl font-bold text-[#ffd166]" /> 万亿
          </div>
        </AnimCard>

        <AnimCard label="资金流向 · 粒子=净额（新浪算法估算）· 点板块下钻个股"
          className="col-span-2 row-span-2"
          sub={sector ? `已选 ${sector.name}，个股层在下方` : frame?.flow_note}>
          {flows.length
            ? <ParticleFlow animate={animate} height={300}
                items={flows.map((f) => ({ ...f, net: f.net_inflow }))}
                onPick={(nd) => pickSector(flows.find((f) => f.code === nd.code) || nd)} />
            : <div className="py-16 text-center text-sm text-slate-400">板块资金流暂无，稍后自动重试</div>}
          <div className="mt-1 flex flex-wrap gap-1.5">
            {flows.slice(0, 5).concat(flows.slice(-5)).map((f) => (
              <button key={f.code} onClick={() => pickSector(f)}
                className={`rounded-full border px-2.5 py-1 text-[11px] ${sector?.code === f.code ? 'bg-rose-500/30 text-slate-50' : 'border-white/15 text-slate-300'}`}>
                {f.name} {f.net_inflow >= 0 ? '+' : ''}{(f.net_inflow / 1e8).toFixed(1)}亿
              </button>
            ))}
          </div>
        </AnimCard>

        <AnimCard label="情绪仪表"
          sub={senti ? `${senti.level || ''} · 封板率 ${br?.seal_rate != null ? `${(br.seal_rate * 100).toFixed(0)}%` : '暂无'}` : '情绪暂无'}>
          <Gauge score={senti?.score} animate={animate} />
          <div className="text-center">
            <CountNum value={senti?.score} decimals={1} animate={animate} className="text-3xl font-extrabold text-[#ffb84d]" />
          </div>
        </AnimCard>

        <AnimCard label="情绪六维雷达"
          sub={senti?.dims ? `最弱 ${( [...senti.dims].sort((a, b) => a.value - b.value)[0] || {}).label || ''} · 最强 ${( [...senti.dims].sort((a, b) => b.value - a.value)[0] || {}).label || ''}` : '六维暂无'}>
          <RadarDims dims={senti?.dims} animate={animate} />
        </AnimCard>

        <AnimCard label="涨跌两军对垒" className="col-span-2">
          <Tug up={br?.up} down={br?.down} animate={animate} />
        </AnimCard>

        <AnimCard label="涨跌分布" className="col-span-2">
          <HistBars histogram={br?.histogram} animate={animate} />
          <div className="h-4" />
        </AnimCard>

        <AnimCard label="连板阶梯" sub={`最高 ${ladder?.max_streak ?? '—'} 板 · 炸板 ${br?.broken ?? '—'} 家`}>
          <Steps tiers={ladder?.tiers} animate={animate} />
        </AnimCard>

        <AnimCard label="跌停瀑布"
          sub={<>跌≥7% <b className="text-[#2fd67c]">{(br?.histogram || []).filter((x) => ['跌≥7%', '跌停'].includes(x.label)).reduce((s, x) => s + x.count, 0) || '暂无'}</b> 家</>}>
          <Falls animate={animate} />
        </AnimCard>

        <AnimCard label="指数 · 收盘曲线" sub={`近${Math.max(0, ...(frame?.indexes || []).map((i) => (i.curve || []).length))}日收盘真实值，末点今日实时`}>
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

        <AnimCard label={`博主共振 · ${bloggers?.trade_date || ''}`}
          sub={bloggers?.ok ? `加权买 ${buyW.toFixed(1)} / 卖 ${sellW.toFixed(1)} · 含晒单已降权 · ${bloggers.asof || ''}` : (bloggers?.note || '博主动作加载中…')}>
          {bloggers?.ok ? (
            <ScaleBalance animate={animate} buyW={buyW} sellW={sellW}
              buyLabel={topBuy?.buy_weight ? `买 ${topBuy.name}${topBuy.buy_n}人` : '买 —'}
              sellLabel={topSell?.sell_weight ? `卖 ${topSell.name}${topSell.sell_n}人` : '卖 —'} />
          ) : <div className="py-10 text-center text-sm text-slate-400">暂无</div>}
        </AnimCard>
      </div>

      {sector && (
        <section className="glass mt-3 rounded-2xl p-4">
          <div className="flex flex-wrap items-baseline gap-2">
            <h2 className="text-base font-semibold text-slate-100">{sector.name} · 钱细到个股</h2>
            <span className="text-xs text-slate-400">
              流入 {fmtAmount(sector.in_amount)} · 流出 {fmtAmount(sector.out_amount)} ·
              净<span className={tone(sector.net_inflow)}>{fmtAmount(sector.net_inflow)}</span>（估算）·
              领涨 {sector.lead_stock_name || '暂无'} {sector.lead_pct_chg != null ? fmtPct(sector.lead_pct_chg) : ''}
            </span>
            <button className="ml-auto text-xs text-slate-400" onClick={() => { setSector(null); setSectorData(null); setStock(null); setStockData(null) }}>收起 ✕</button>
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
                  <div className="text-xs text-[#ff8a8a]">净流入 Top · 点个股看详情</div>
                  <HBars animate={animate} onPick={pickStock}
                    rows={sectorData.inflow.map((st) => ({ ...st, label: st.name, n: st.net_inflow / 1e8, color: '#ff5a5a', extra: fmtPct(st.pct_chg) }))}
                    fmt={(v) => `+${v.toFixed(2)}亿`} />
                </div>
                <div>
                  <div className="text-xs text-[#7ce8ab]">净流出 Top · 点个股看详情</div>
                  <HBars animate={animate} onPick={pickStock}
                    rows={sectorData.outflow.map((st) => ({ ...st, label: st.name, n: st.net_inflow / 1e8, color: '#2fd67c', extra: fmtPct(st.pct_chg) }))}
                    fmt={(v) => `${v.toFixed(2)}亿`} />
                </div>
              </div>
              <p className="mt-2 text-[11px] text-slate-500">{sectorData.note} · 数据时间 {sectorData.generated_at}</p>
            </>
          )}
        </section>
      )}

      {stock && (
        <section className="glass mt-3 rounded-2xl p-4">
          <div className="flex flex-wrap items-baseline gap-2">
            <h2 className="text-base font-semibold text-slate-100">{stock.name} {stock.code || stock.symbol?.slice(2)}</h2>
            {stockData?.flow && (
              <span className="text-xs text-slate-400">
                主力净<span className={tone(stockData.flow.net_inflow)}>{fmtAmount(stockData.flow.net_inflow)}</span>（估算）·
                <span className={tone(stockData.flow.pct_chg)}> {fmtPct(stockData.flow.pct_chg)}</span> · {stockData.blogger_note}
              </span>
            )}
            <button className="ml-auto text-xs text-slate-400" onClick={() => { setStock(null); setStockData(null) }}>收起 ✕</button>
          </div>
          {!stockData && !drillErr && <p className="py-8 text-center text-slate-400">加载个股详情中…</p>}
          {stockData && (
            <div className="mt-2 grid gap-4 md:grid-cols-2">
              <div>
                <div className="text-xs text-slate-400">分时价格（腾讯真实分时）</div>
                {stockData.minute?.length > 1
                  ? <div className="mt-2 flex h-24 items-center"><Spark height={88} animate={animate}
                      pts={stockData.minute.map((m) => m.price)}
                      up={(stockData.flow?.pct_chg || 0) >= 0} /></div>
                  : <p className="py-8 text-center text-sm text-slate-400">分时暂无</p>}
                <div className="text-[11px] text-slate-500">{stockData.flow_curve_note}</div>
              </div>
              <div>
                <div className="text-xs text-slate-400">单子拆分净额（估算）</div>
                {stockData.flow?.tiers ? (
                  <HBars animate={animate}
                    rows={Object.entries(stockData.flow.tiers).map(([k, v]) => {
                      const net = (v.in || 0) - (v.out || 0)
                      return { label: k, n: net / 1e8, color: net >= 0 ? '#ff5a5a' : '#2fd67c' }
                    })}
                    fmt={(v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}亿`} />
                ) : <p className="py-8 text-center text-sm text-slate-400">拆分暂无</p>}
                {stockData.bloggers?.actions?.length > 0 && (
                  <div className="mt-3 space-y-1 text-xs">
                    {stockData.bloggers.actions.map((a, i) => (
                      <div key={i} className="flex flex-wrap gap-x-2">
                        <span className={a.side === 'buy' ? 'text-[#ff8a8a]' : 'text-[#7ce8ab]'}>{a.side === 'buy' ? '买入' : '卖出'}</span>
                        <span className="text-slate-200">{a.display_name}</span>
                        <span className="text-slate-500">权重{a.weight} · {a.date} {a.timing === 'postclose' ? '盘后晒单' : a.timing === 'pre' ? '盘前发帖' : '盘中发帖'}{a.t_est ? ' · 时间估算' : ''}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
          <p className="mt-2 text-[11px] text-slate-500">{stockData?.note} · 数据时间 {stockData?.generated_at || ''}</p>
        </section>
      )}

      {bloggers?.ok && blogRows.length > 0 && (
        <section className="glass mt-3 rounded-2xl p-4">
          <h2 className="text-base font-semibold text-slate-100">博主共振榜 · 点个股看动作</h2>
          <HBars animate={animate}
            onPick={(r) => pickStock({ name: r.name, code: r.code })}
            rows={blogRows.slice(0, 10).map((r) => {
              const net = (r.buy_weight || 0) - (r.sell_weight || 0)
              return {
                ...r, label: r.name, n: net,
                color: net >= 0 ? '#ff5a5a' : '#2fd67c',
                extra: `买${r.buy_n}人/${r.buy_weight} 卖${r.sell_n}人/${r.sell_weight}${r.suspect_cluster ? ' · 疑似同源未核实' : ''}`,
              }
            })}
            fmt={(v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}`} />
          <p className="mt-2 text-[11px] text-slate-500">{bloggers.note} · 数据时间 {bloggers.asof}</p>
        </section>
      )}

      <p className="pb-4 pt-3 text-center text-[11px] text-slate-500">
        主力净流入为新浪算法估算、非真实账户 · 北向/概念资金暂无可靠源 · {frame?.scope} · 不构成投资建议
      </p>
    </div>
  )
}
