import React, { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { fmtAmount, fmtPct } from '../lib/format.js'

/** 盘中大资金异动实时监测：10 秒轮询 /cockpit/bigmoney。
 * 口径明示：腾讯全市场快照差分 + 东财 3 秒聚合逐笔（非 Level-2、非席位）；
 * 席位只有盘后龙虎榜。已涨停/涨幅过高标跟不上/风险高，只观察不荐股。 */

const levelCls = {
  limit_up: 'bg-[#f6465d]/20 text-[#ff8fa0]',
  hot: 'bg-amber-400/20 text-amber-300',
  risen: 'bg-sky-400/20 text-sky-300',
  watch: 'bg-[#2ebd85]/20 text-[#7dffc9]',
}

export default function BigMoneyPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [ago, setAgo] = useState(0)

  useEffect(() => {
    let alive = true
    let fetchedAt = 0
    const load = async () => {
      if (document.hidden) return
      try {
        const d = await api.get('/cockpit/bigmoney')
        if (alive) { setData(d); setErr(null); fetchedAt = Date.now() }
      } catch (e) {
        if (alive) setErr(e.message || '请求失败')
      }
    }
    load()
    const iv = setInterval(load, 10000)
    const tick = setInterval(() => { if (fetchedAt) setAgo(Math.round((Date.now() - fetchedAt) / 1000)) }, 1000)
    return () => { alive = false; clearInterval(iv); clearInterval(tick) }
  }, [])

  const events = data?.events || []
  const hist = data?.history
  const lhb = data?.lhb

  return (
    <section id="bigmoney" className="glass rounded-2xl p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold text-slate-100">
          大资金异动 · {data?.trading ? '盘中实时' : '非交易时段'}
        </h2>
        <span className={`rounded-full px-2 py-0.5 text-xs ${data?.trading ? 'bg-[#f6465d]/20 text-[#ff8fa0]' : 'bg-slate-500/20 text-slate-400'}`}>
          {data?.trading ? '● LIVE 10秒刷新' : '收盘口径'}
        </span>
        <span className="text-[13px] text-slate-400">
          {data ? <>数据 {data.snapshot_as_of || data.as_of} · {ago}秒前更新 · 快照{data.snapshot_count ?? '暂无'}只
            {data.tick_fetch_ms_avg ? ` · 逐笔抓取均${data.tick_fetch_ms_avg}ms（${data.tick_ok}/${data.candidate_n}只成功）` : ''}</> : '加载中…'}
        </span>
      </div>
      <p className="mt-1 text-[13px] text-slate-400">
        {data?.note || '腾讯全市场快照差分筛候选 + 东财3秒聚合逐笔确认大单；营业部席位盘中不公开，只有盘后龙虎榜。'}
      </p>
      {err && <p className="mt-2 text-sm text-amber-300">刷新失败（{err}），显示上一帧。</p>}

      {events.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-400">
          {data ? '当前无达到阈值的异动（3分钟买盘净额≥300万 / 大单合计≥100万 / 短窗成交增量≥1000万）' : '异动加载中…'}
        </p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th className="py-1 pr-2 font-normal">股票</th>
                <th className="py-1 pr-2 font-normal">现价/涨幅</th>
                <th className="py-1 pr-2 font-normal">3分钟买盘净额</th>
                <th className="py-1 pr-2 font-normal">大单买入</th>
                <th className="py-1 pr-2 font-normal">短窗成交增量</th>
                <th className="py-1 pr-2 font-normal">触发原因</th>
                <th className="py-1 font-normal">能不能跟</th>
              </tr>
            </thead>
            <tbody>
              {events.map((e) => (
                <tr key={e.ts_code} className="border-t border-white/5">
                  <td className="py-1.5 pr-2">
                    <span className="font-medium text-slate-100">{e.name}</span>
                    <span className="ml-1 text-xs text-slate-500">{e.code}</span>
                    <span className="ml-1 text-xs text-slate-500">分{e.score}</span>
                  </td>
                  <td className="py-1.5 pr-2 text-slate-200">
                    {e.price ?? '暂无'} <span className="text-[#f6465d]">{fmtPct(e.pct_chg)}</span>
                  </td>
                  <td className="py-1.5 pr-2 text-[#ff8fa0]">{e.net_buy_3m != null ? fmtAmount(e.net_buy_3m) : '逐笔暂无'}</td>
                  <td className="py-1.5 pr-2 text-slate-200">{e.big_buy_3m ? fmtAmount(e.big_buy_3m) : '—'}</td>
                  <td className="py-1.5 pr-2 text-slate-200">{e.delta_amount != null ? fmtAmount(e.delta_amount) : '首轮无差分'}</td>
                  <td className="py-1.5 pr-2 text-[13px] text-slate-400">{e.reasons.join('；')}</td>
                  <td className="py-1.5">
                    <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs ${levelCls[e.follow_level] || levelCls.watch}`}>
                      {e.follow_label}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-3 grid gap-3 text-[13px] text-slate-400 md:grid-cols-2">
        <div>
          <span className="text-slate-300">盘后龙虎榜对账</span>（最新一期 {lhb?.date || '暂无'}，{lhb?.stock_n ?? '—'}只上榜）
          {lhb?.matched_today_events?.length ? (
            <ul className="mt-1 space-y-1">
              {lhb.matched_today_events.map((m) => (
                <li key={m.code}>
                  {m.name} {m.code} 昨日席位净买 {fmtAmount(m.net_total)}：
                  {m.seats.map((s) => `${s.seat} ${fmtAmount(s.net)}`).join('；')}
                </li>
              ))}
            </ul>
          ) : <span> · 今日异动股昨日均未上榜</span>}
          <div>{lhb?.note}</div>
        </div>
        <div>
          <span className="text-slate-300">次日溢价回填</span>
          {hist?.n_filled ? (
            <> · 已回填{hist.n_filled}条：次日开盘均{hist.next_open?.avg_pct}%（胜率{hist.next_open?.win_rate}%）
              / 最高均{hist.next_high?.avg_pct}% / 收盘均{hist.next_close?.avg_pct}%（扣0.25%成本）</>
          ) : <> · 已记录{hist?.n_events ?? 0}条事件，次日数据未到，暂无回填</>}
          <div>{hist?.note}</div>
        </div>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        数据源：{data?.source?.snapshot}；{data?.source?.tick}；{data?.source?.seat}。观察名单，不构成投资建议。
      </p>
    </section>
  )
}
