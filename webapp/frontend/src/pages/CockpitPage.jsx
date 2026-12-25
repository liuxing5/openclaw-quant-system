import React, { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../lib/api.js'
import { fmtAmount, fmtPct } from '../lib/format.js'

/** 大盘驾驶舱 MVP：结论卡 + 四灯 + 板块资金粒子流 + 情绪/量能/热力图。
 * 数据 /api/v1/cockpit/frame，60 秒刷新；失败保留上帧并明示时间，不白屏不编造。 */

const TIPS = {
  flow: '主力净流入 = 大单买入 − 大单卖出（新浪算法估算，不是真实账户数据），≈大资金态度',
  seal: '封板率 = 触及涨停后封住的比例，越高说明追涨资金越坚决',
  streak: '连板 = 连续涨停天数，最高板代表短线资金的风险偏好',
  volume: '量能 = 今日成交额折算全天后与 20 日均额的比值，>1 放量、<1 缩量',
}
const Tip = ({ k }) => (
  <span title={TIPS[k]} className="ml-1 cursor-help text-slate-500" aria-label={TIPS[k]}>?</span>
)
const tone = (v) => (v == null || v === 0 ? 'text-slate-400' : v > 0 ? 'text-rose-400' : 'text-emerald-400')
const LIGHT = { green: '#34d399', yellow: '#fbbf24', red: '#f87171' }

function ParticleFlow({ flows, animate, onPick, leftLabel = '全市场', height = 360, capDesktop = 600 }) {
  const ref = useRef(null)
  const dataRef = useRef(flows)
  dataRef.current = flows
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return undefined
    const ctx = canvas.getContext('2d')
    let raf = 0
    let particles = []
    const resize = () => {
      const r = canvas.parentElement.getBoundingClientRect()
      canvas.width = Math.max(320, r.width) * devicePixelRatio
      canvas.height = height * devicePixelRatio
      canvas.style.width = '100%'
      canvas.style.height = `${height}px`
    }
    resize()
    window.addEventListener('resize', resize)
    const spawn = (w, h) => {
      const list = dataRef.current.slice(0, 18)
      if (!list.length) return
      const maxAbs = Math.max(...list.map((f) => Math.abs(f.net_inflow)), 1)
      const cap = w / devicePixelRatio < 640 ? Math.min(300, capDesktop) : capDesktop
      particles = []
      list.forEach((f, i) => {
        const n = Math.max(2, Math.round((Math.abs(f.net_inflow) / maxAbs) * 40))
        const y = ((i + 0.5) / list.length) * h
        for (let j = 0; j < n && particles.length < cap; j += 1) {
          particles.push({
            f, y, t: Math.random(),
            speed: 0.0016 + (Math.abs(f.net_inflow) / maxAbs) * 0.004,
            r: (1 + (Math.abs(f.net_inflow) / maxAbs) * 2.4) * devicePixelRatio,
            jitter: (Math.random() - 0.5) * 10 * devicePixelRatio,
          })
        }
      })
    }
    const draw = () => {
      const w = canvas.width
      const h = canvas.height
      const list = dataRef.current.slice(0, 18)
      ctx.clearRect(0, 0, w, h)
      ctx.font = `${12 * devicePixelRatio}px sans-serif`
      // 左：全市场节点
      ctx.fillStyle = 'rgba(148,163,184,.9)'
      ctx.beginPath(); ctx.arc(56 * devicePixelRatio, h / 2, 26 * devicePixelRatio, 0, 7); ctx.fill()
      ctx.fillStyle = '#0b1220'; ctx.textAlign = 'center'
      ctx.fillText(leftLabel, 56 * devicePixelRatio, h / 2 + 4 * devicePixelRatio)
      list.forEach((f, i) => {
        const y = ((i + 0.5) / list.length) * h
        const x = w - 150 * devicePixelRatio
        ctx.strokeStyle = f.net_inflow >= 0 ? 'rgba(244,63,94,.18)' : 'rgba(16,185,129,.18)'
        ctx.lineWidth = Math.max(1, Math.min(10, Math.abs(f.net_inflow) / 3e8)) * devicePixelRatio
        ctx.beginPath(); ctx.moveTo(82 * devicePixelRatio, h / 2)
        ctx.bezierCurveTo(w * 0.45, h / 2, w * 0.55, y, x, y); ctx.stroke()
        ctx.fillStyle = 'rgba(226,232,240,.95)'; ctx.textAlign = 'left'
        ctx.fillText(`${f.name} ${f.net_inflow >= 0 ? '+' : ''}${(f.net_inflow / 1e8).toFixed(0)}亿`, x + 8 * devicePixelRatio, y + 4 * devicePixelRatio)
      })
      if (animate && !document.hidden) {
        if (!particles.length) spawn(w, h)
        particles.forEach((p) => {
          p.t += p.speed * (p.f.net_inflow >= 0 ? 1 : -1)
          if (p.t > 1) p.t = 0
          if (p.t < 0) p.t = 1
          const x0 = 82 * devicePixelRatio; const x1 = w - 150 * devicePixelRatio
          const x = x0 + (x1 - x0) * p.t
          const y = h / 2 + (p.y - h / 2) * (p.t * p.t * (3 - 2 * p.t)) + p.jitter * Math.sin(p.t * 6)
          ctx.fillStyle = p.f.net_inflow >= 0 ? 'rgba(251,113,133,.85)' : 'rgba(52,211,153,.85)'
          ctx.beginPath(); ctx.arc(x, y, p.r, 0, 7); ctx.fill()
        })
        raf = requestAnimationFrame(draw)
      }
    }
    draw()
    const iv = animate ? setInterval(() => { particles = [] }, 60000) : null
    return () => { cancelAnimationFrame(raf); window.removeEventListener('resize', resize); if (iv) clearInterval(iv) }
  }, [animate, flows])
  const click = (e) => {
    if (!onPick) return
    const r = e.currentTarget.getBoundingClientRect()
    const list = dataRef.current.slice(0, 18)
    const idx = Math.floor(((e.clientY - r.top) / r.height) * list.length)
    if (list[idx]) onPick(list[idx])
  }
  return <canvas ref={ref} onClick={click} className="block w-full cursor-pointer" role="img" aria-label="资金流向粒子图" />
}

function MiniLine({ pts, label }) {
  const w = 600; const h = 90
  const min = Math.min(...pts); const max = Math.max(...pts); const span = max - min || 1
  const d = pts.map((v, i) => `${(i / (pts.length - 1)) * w},${h - 6 - ((v - min) / span) * (h - 12)}`).join(' ')
  return (
    <div className="mt-3">
      <div className="text-xs text-slate-400">{label}（{min.toFixed(2)} ~ {max.toFixed(2)}）</div>
      <svg viewBox={`0 0 ${w} ${h}`} className="mt-1 w-full" role="img" aria-label={label}>
        <polyline points={d} fill="none" stroke="#fb7185" strokeWidth="1.6" />
      </svg>
    </div>
  )
}

export default function CockpitPage() {
  const [frame, setFrame] = useState(null)
  const [error, setError] = useState(null)
  const [beginner, setBeginner] = useState(true)
  const [animate, setAnimate] = useState(true)
  const [showTable, setShowTable] = useState(false)
  const [openLight, setOpenLight] = useState(null)
  const [sector, setSector] = useState(null) // {code,name,...}
  const [sectorData, setSectorData] = useState(null)
  const [stock, setStock] = useState(null) // {symbol,name}
  const [stockData, setStockData] = useState(null)
  const [drillErr, setDrillErr] = useState(null)
  const [bloggers, setBloggers] = useState(null)
  const pickSector = async (f) => {
    setSector(f); setStock(null); setStockData(null); setSectorData(null); setDrillErr(null)
    try { setSectorData(await api.get(`/cockpit/sector/${f.code}`)) } catch (e) { setDrillErr(e.message || '板块个股加载失败') }
  }
  const pickStock = async (st) => {
    setStock(st); setStockData(null); setDrillErr(null)
    try { setStockData(await api.get(`/cockpit/stock/${st.symbol}`)) } catch (e) { setDrillErr(e.message || '个股详情加载失败') }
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
    }
    load()
    api.get('/cockpit/bloggers').then((d) => { if (alive) setBloggers(d) }).catch(() => {})
    const iv = setInterval(load, 60000)
    return () => { alive = false; clearInterval(iv) }
  }, [])

  const flows = useMemo(() => [...(frame?.flows || [])].sort((a, b) => b.net_inflow - a.net_inflow), [frame])
  const br = frame?.breadth
  const senti = frame?.sentiment
  const ladder = frame?.ladder

  if (!frame && !error) return <div className="p-6 text-slate-400">驾驶舱加载中…</div>
  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4" style={{ background: 'transparent' }}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold text-slate-100">大盘驾驶舱</h1>
        <span className="text-xs text-slate-400">
          {frame?.scope} · 数据时间 {frame?.as_of || frame?.generated_at || '暂无'}
          {frame?.degraded?.length ? ` · 部分数据暂无（${frame.degraded.join('/')}）` : ''}
        </span>
        <div className="ml-auto flex gap-2 text-xs">
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setBeginner(!beginner)}>
            {beginner ? '小白模式开' : '专业模式'}
          </button>
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setAnimate(!animate)}>
            {animate ? '关动画' : '开动画'}
          </button>
          <button className="glass rounded-lg px-3 py-1.5 text-slate-200" onClick={() => setShowTable(!showTable)}>
            {showTable ? '看动画' : '看表格'}
          </button>
        </div>
      </div>
      {error && <div className="glass rounded-xl p-3 text-sm text-amber-300">刷新失败（{error}），以下为上一帧数据，时间见上方。</div>}

      {beginner && (
        <section className="glass rounded-2xl p-5">
          <div className="text-xs text-slate-400">一句话看懂今天</div>
          <p className="mt-1 text-lg leading-relaxed text-slate-100">{frame?.conclusion || '数据暂无'}</p>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(frame?.lights || []).map((l) => (
              <button key={l.key} className="glass rounded-xl p-3 text-left" onClick={() => setOpenLight(openLight === l.key ? null : l.key)}>
                <span className="inline-block h-3 w-3 rounded-full" style={{ background: LIGHT[l.level] || '#94a3b8' }} />
                <span className="ml-2 text-sm text-slate-200">{l.label}</span>
                {openLight === l.key && <div className="mt-2 text-xs leading-relaxed text-slate-400">{l.basis}</div>}
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="glass rounded-2xl p-5">
        <h2 className="text-base font-medium text-slate-100">钱往哪走：全市场 → 板块<Tip k="flow" /></h2>
        <p className="mt-1 text-xs text-slate-400">{frame?.flow_note}；红=净流入、绿=净流出，线越粗金额越大。</p>
        {!flows.length && <p className="py-8 text-center text-slate-400">板块资金流暂无，稍后自动重试。</p>}
        {flows.length > 0 && !showTable && <ParticleFlow flows={flows} animate={animate} onPick={pickSector} />}
        {flows.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {flows.map((f) => (
              <button key={f.code} onClick={() => pickSector(f)}
                className={`rounded-lg px-2 py-1 text-xs ${sector?.code === f.code ? 'bg-rose-500/30 text-slate-50' : 'glass text-slate-300'}`}>
                {f.name} {f.net_inflow >= 0 ? '净流入' : '净流出'} {fmtAmount(Math.abs(f.net_inflow))}
              </button>
            ))}
          </div>
        )}
        <p className="mt-1 text-xs text-slate-500">点板块看里面哪只股票在进钱、哪只在出钱。</p>
        {flows.length > 0 && showTable && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-slate-400"><th className="py-1">板块（点开下钻）</th><th>涨跌幅</th><th>流入</th><th>流出</th><th>净流入（估算）</th><th>领涨股</th></tr></thead>
              <tbody>
                {flows.map((f) => (
                  <tr key={f.code} className="cursor-pointer border-t border-white/5 hover:bg-white/5" onClick={() => pickSector(f)}>
                    <td className="py-1.5 text-slate-200">{f.name}</td>
                    <td className={tone(f.pct_chg)}>{fmtPct(f.pct_chg)}</td>
                    <td className="text-rose-300">{fmtAmount(f.in_amount)}</td>
                    <td className="text-emerald-300">{fmtAmount(f.out_amount)}</td>
                    <td className={tone(f.net_inflow)}>{fmtAmount(f.net_inflow)}</td>
                    <td className="text-slate-300">{f.lead_stock_name || '—'} {f.lead_pct_chg != null ? fmtPct(f.lead_pct_chg) : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>


      {sector && (
        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">{sector.name}：钱细到个股</h2>
          {beginner && <p className="mt-1 text-sm leading-relaxed text-slate-300">
            这个板块今天主力流入 {fmtAmount(sector.in_amount)}、流出 {fmtAmount(sector.out_amount)}，
            净{sector.net_inflow >= 0 ? '流入' : '流出'} {fmtAmount(Math.abs(sector.net_inflow))}（估算）；
            板块平均{sector.pct_chg >= 0 ? '涨' : '跌'} {fmtPct(sector.pct_chg)}，领涨是 {sector.lead_stock_name || '暂无'}。
            下面左边是进钱最多的股票，右边是出钱最多的，点任意一只看详情。
          </p>}
          {drillErr && <p className="mt-2 text-sm text-amber-300">{drillErr}，稍后重试。</p>}
          {!sectorData && !drillErr && <p className="py-6 text-slate-400">加载板块个股中…</p>}
          {sectorData && !sectorData.ok && <p className="py-6 text-slate-400">该板块个股资金流暂无。</p>}
          {sectorData?.ok && !showTable && (
            <ParticleFlow
              flows={[...sectorData.inflow.slice(0, 8), ...sectorData.outflow.slice(0, 8)]}
              animate={animate} onPick={pickStock} leftLabel={sector.name.slice(0, 4)}
              height={320} capDesktop={400} />
          )}
          {sectorData?.ok && (
            <div className="mt-3 grid gap-4 md:grid-cols-2">
              {[['主力净流入 Top', sectorData.inflow], ['主力净流出 Top', sectorData.outflow]].map(([title, list]) => (
                <div key={title}>
                  <h3 className="text-sm text-slate-300">{title}</h3>
                  <ul className="mt-1 divide-y divide-white/5 text-sm">
                    {list.map((st) => (
                      <li key={st.symbol}>
                        <button className="flex w-full items-center gap-2 py-1.5 text-left hover:bg-white/5" onClick={() => pickStock(st)}>
                          <span className="min-w-0 flex-1 truncate text-slate-200">{st.name} <span className="text-xs text-slate-500">{st.code}</span></span>
                          <span className={tone(st.pct_chg)}>{fmtPct(st.pct_chg)}</span>
                          <span className="text-xs text-rose-300">入{fmtAmount(st.in_amount)}</span>
                          <span className="text-xs text-emerald-300">出{fmtAmount(st.out_amount)}</span>
                          <span className={tone(st.net_inflow)}>{fmtAmount(st.net_inflow)}</span>
                        </button>
                      </li>
                    ))}
                    {!list.length && <li className="py-2 text-slate-400">暂无</li>}
                  </ul>
                </div>
              ))}
            </div>
          )}
          <p className="mt-2 text-xs text-slate-500">{sectorData?.note || ''} 数据时间 {sectorData?.generated_at || ''}</p>
        </section>
      )}

      {stock && (
        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">{stock.name} {stock.code} 详情</h2>
          {!stockData && !drillErr && <p className="py-6 text-slate-400">加载个股详情中…</p>}
          {stockData?.flow && beginner && <p className="mt-1 text-sm leading-relaxed text-slate-300">
            今天主力流入 {fmtAmount(stockData.flow.in_amount)}、流出 {fmtAmount(stockData.flow.out_amount)}，
            净{stockData.flow.net_inflow >= 0 ? '流入' : '流出'} {fmtAmount(Math.abs(stockData.flow.net_inflow))}（估算），
            股价{stockData.flow.pct_chg >= 0 ? '涨' : '跌'} {fmtPct(stockData.flow.pct_chg)}。
            {sector ? `它占${sector.name}板块净额的 ${sector.net_inflow ? Math.abs(stockData.flow.net_inflow / sector.net_inflow * 100).toFixed(0) : '—'}%。` : ''}
            {stockData.blogger_note}。
          </p>}
          {stockData?.minute?.length > 1 && <MiniLine pts={stockData.minute.map((m) => m.price)} label="分时价格（腾讯）" />}
          {stockData && !(stockData.minute?.length > 1) && <p className="mt-2 text-sm text-slate-400">分时数据暂无。</p>}
          {stockData?.flow?.tiers && (
            <div className="mt-3 overflow-x-auto"><table className="w-full text-sm">
              <thead><tr className="text-left text-slate-400"><th className="py-1">单子大小</th><th>流入</th><th>流出</th><th>净额</th></tr></thead>
              <tbody>{Object.entries(stockData.flow.tiers).map(([k, v]) => (
                <tr key={k} className="border-t border-white/5">
                  <td className="py-1.5 text-slate-200">{k}</td>
                  <td className="text-rose-300">{fmtAmount(v.in)}</td>
                  <td className="text-emerald-300">{fmtAmount(v.out)}</td>
                  <td className={tone((v.in || 0) - (v.out || 0))}>{fmtAmount((v.in || 0) - (v.out || 0))}</td>
                </tr>))}</tbody>
            </table></div>
          )}
          {stockData?.bloggers?.actions?.length > 0 && (
            <div className="mt-3">
              <h3 className="text-sm text-slate-300">博主动作（雷达同步 {stockData.bloggers.asof || ''}）</h3>
              <ul className="mt-1 divide-y divide-white/5 text-sm">
                {stockData.bloggers.actions.map((a, i) => (
                  <li key={i} className="flex flex-wrap gap-x-2 py-1.5">
                    <span className={a.side === 'buy' ? 'text-rose-300' : 'text-emerald-300'}>{a.side === 'buy' ? '买入' : '卖出'}</span>
                    <span className="text-slate-200">{a.display_name}</span>
                    <span className="text-xs text-slate-500">权重{a.weight} · {a.date} {a.timing === 'postclose' ? '盘后晒单' : a.timing === 'pre' ? '盘前发帖' : '盘中发帖'}{a.t_est ? ' · 时间估算' : ''}{a.source ? ` · ${a.source}` : ''}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {stockData?.flow_curve?.length > 1
            ? <MiniLine pts={stockData.flow_curve.map((c) => c.net / 1e8)} label="主力净额采样曲线（亿）" />
            : <p className="mt-2 text-xs text-slate-500">{stockData?.flow_curve_note || ''}</p>}
          <p className="mt-2 text-xs text-slate-500">{stockData?.note || ''} 数据时间 {stockData?.generated_at || ''}</p>
        </section>
      )}

      <section className="glass rounded-2xl p-5">
        <h2 className="text-base font-medium text-slate-100">博主共振（24 账号动作 · 一期审计权重）</h2>
        {bloggers?.ok ? (
          <>
            <p className="mt-1 text-xs text-slate-400">数据时间 {bloggers.asof} · 交易日 {bloggers.trade_date}；加权强度已对游资名未核实降权、双号合并，盘后晒单不算事前信号。</p>
            <ul className="mt-2 divide-y divide-white/5 text-sm">
              {bloggers.rows.map((r) => (
                <li key={r.code} className="py-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-slate-100">{r.name} <span className="text-xs text-slate-500">{r.code}</span></span>
                    <span className="text-rose-300">买 {r.buy_n} 人 / 加权 {r.buy_weight}</span>
                    <span className="text-emerald-300">卖 {r.sell_n} 人 / 加权 {r.sell_weight}</span>
                    {r.suspect_cluster && <span className="text-xs text-amber-300">含疑似同源账号，未核实</span>}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    {r.actions.map((a) => `${a.display_name}${a.side === 'buy' ? '买' : '卖'}（${a.timing === 'postclose' ? '盘后晒单' : a.timing === 'pre' ? '盘前' : '盘中'}${a.t_est ? '·估时' : ''}）`).join('、')}
                  </div>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-slate-500">{bloggers.note}</p>
          </>
        ) : <p className="py-4 text-sm text-slate-400">{bloggers?.note || '博主动作加载中…'}</p>}
      </section>

      <div className="grid gap-4 md:grid-cols-3">
        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">情绪仪表</h2>
          {senti?.score != null ? (
            <>
              <div className="mt-2 text-4xl font-semibold text-slate-100">{senti.score}<span className="text-base text-slate-400"> / 100 · {senti.level}</span></div>
              <div className="mt-3 h-2 rounded-full bg-white/10">
                <div className="h-2 rounded-full bg-gradient-to-r from-emerald-400 via-amber-400 to-rose-500" style={{ width: `${Math.min(100, senti.score)}%` }} />
              </div>
              <p className="mt-3 text-sm text-slate-300">
                涨停 {br?.limit_up ?? '—'} 家 · 跌停 {br?.limit_down ?? '—'} 家 · 封板率<Tip k="seal" /> {br?.seal_rate != null ? `${(br.seal_rate * 100).toFixed(0)}%` : '暂无'}
              </p>
              <p className="mt-1 text-sm text-slate-300">
                最高连板<Tip k="streak" /> {ladder?.max_streak ?? '—'} 板
                {ladder?.tiers?.length ? `（${ladder.tiers.map((t) => `${t.streak}板${t.count}家`).join('、')}）` : ''}
              </p>
            </>
          ) : <p className="py-6 text-slate-400">情绪数据暂无</p>}
        </section>

        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">量能温度计<Tip k="volume" /></h2>
          {br?.amount ? (
            <>
              <div className="mt-2 text-3xl font-semibold text-slate-100">{fmtAmount(br.amount)}</div>
              <p className="mt-2 text-sm text-slate-300">
                {senti?.amount_ratio != null
                  ? `折算全天为 20 日均额的 ${senti.amount_ratio.toFixed(2)} 倍，${senti.amount_ratio >= 1.1 ? '放量，真金白银进场' : senti.amount_ratio < 0.85 ? '缩量，资金观望' : '量能平稳'}`
                  : '暂无均额对比'}
              </p>
              <p className="mt-1 text-sm text-slate-300">上涨 {br.up ?? '—'} 家 / 下跌 {br.down ?? '—'} 家</p>
            </>
          ) : <p className="py-6 text-slate-400">量能数据暂无</p>}
        </section>

        <section className="glass rounded-2xl p-5">
          <h2 className="text-base font-medium text-slate-100">主要指数</h2>
          <ul className="mt-2 space-y-1.5 text-sm">
            {(frame?.indexes || []).map((i) => (
              <li key={i.name} className="flex justify-between">
                <span className="text-slate-300">{i.name}</span>
                <span className={tone(i.pct_chg)}>{fmtPct(i.pct_chg)}</span>
              </li>
            ))}
            {!frame?.indexes?.length && <li className="text-slate-400">指数数据暂无</li>}
          </ul>
        </section>
      </div>

      <section className="glass rounded-2xl p-5">
        <h2 className="text-base font-medium text-slate-100">板块热力图（行业资金流榜，颜色=平均涨跌幅）</h2>
        <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-5 lg:grid-cols-6">
          {(frame?.heat || []).map((h) => {
            const p = h.pct_chg ?? 0
            const bg = p >= 0 ? `rgba(244,63,94,${Math.min(0.75, 0.12 + p * 0.12)})` : `rgba(16,185,129,${Math.min(0.75, 0.12 - p * 0.12)})`
            return (
              <div key={h.code} className="rounded-lg p-2 text-center" style={{ background: bg }} title={`${h.name} ${fmtPct(h.pct_chg)}`}>
                <div className="truncate text-xs text-slate-100">{h.name}</div>
                <div className="text-xs text-slate-100">{fmtPct(h.pct_chg)}</div>
              </div>
            )
          })}
          {!frame?.heat?.length && <p className="col-span-full py-6 text-center text-slate-400">热力图数据暂无</p>}
        </div>
      </section>

      <p className="pb-4 text-center text-xs text-slate-500">
        本页仅提供数据辅助分析，不构成投资建议；主力净流入为算法估算口径。{frame?.scope}。
      </p>
    </div>
  )
}
