import React from 'react'
import { Link } from 'react-router-dom'
import { api, useApi } from '../lib/api.js'
import { Card, Spinner } from '../components/ui.jsx'
const num=(v,d=0)=>(v==null||Number.isNaN(Number(v))?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d,minimumFractionDigits:d}))
const pct=(v)=>(v==null?'—':`${Number(v)>0?'+':''}${Number(v).toFixed(2)}%`)
const tone=(v)=>(Number(v)>0?'text-rose-600':Number(v)<0?'text-emerald-600':'text-neutral-500')
/** 今日首页（决策流）：今日结论 → 雷达漏斗 → 观察池 → 事后留痕。真实接口数据。 */
export default function DashboardPage(){
  const home=useApi(()=>api.get('/radar/home',{stage:'final'}),[])
  const pub=useApi(()=>api.get('/public/overview'),[])
  const hist=useApi(()=>api.get('/radar/history',{days:10}),[])
  const d=home.data,m=d?.market||{},s=d?.stats||{},watch=d?.watch||[]
  const breadth=pub.data?.market?.breadth||{},senti=pub.data?.market?.sentiment||{}
  const items=hist.data?.items||[]
  if(home.loading&&!d)return <Spinner label="正在加载今日雷达…"/>
  const funnel=[['全市场扫描',s.scanned_cnt],['预筛通过',s.prefiltered_cnt],['评分合格',s.qualified_cnt],['观察池',s.watch_cnt??watch.length]]
  return(<div className="space-y-8">
    <section>
      <p className="text-[12px] text-neutral-400">{d?.trade_date||''} · 今日结论</p>
      <h1 className="mt-1 text-[28px] font-semibold leading-tight tracking-tight">市场{m.state||'—'}{m.score!==undefined?` ${num(m.score)} 分`:''}，观察池 {watch.length} 只</h1>
      {m.position_advice?<p className="mt-2 max-w-2xl text-[13px] leading-6 text-neutral-500">{m.position_advice}</p>:null}
      <div className="mt-5 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-neutral-200 bg-neutral-200 md:grid-cols-4">
        {[['情绪',senti.score!==undefined?`${num(senti.score,1)} ${senti.level||''}`:'—'],['涨停 / 跌停',`${num(breadth.limit_up)} / ${num(breadth.limit_down)}`],['封板率',breadth.seal_rate!==undefined?`${num(breadth.seal_rate,1)}%`:'—'],['成交额',breadth.amount?`${num(breadth.amount/1e8)} 亿`:'—']].map(([k,v])=>(<div key={k} className="bg-white px-4 py-3"><p className="text-[11px] text-neutral-400">{k}</p><p className="mt-0.5 text-[15px] font-semibold tabular-nums">{v}</p></div>))}
      </div>
    </section>
    <section>
      <div className="flex items-baseline justify-between"><h2 className="text-[15px] font-semibold">雷达漏斗</h2><Link className="text-[12px] text-neutral-500 hover:text-neutral-900" to="/strategy">进入短线雷达 →</Link></div>
      <div className="mt-3 space-y-1.5">{funnel.map(([k,v],i)=>(<div key={k} className="flex items-center gap-3 text-[13px]"><span className="w-20 shrink-0 text-neutral-500">{k}</span><div className="h-6 rounded bg-neutral-100" style={{width:`${s.scanned_cnt?Math.max(4,(Number(v||0)/s.scanned_cnt)*100):4}%`}}><span className={`flex h-full items-center px-2 text-[12px] font-medium tabular-nums ${i===3?'text-rose-600':'text-neutral-700'}`}>{num(v)}</span></div></div>))}</div>
    </section>
    <section>
      <div className="flex items-baseline justify-between"><h2 className="text-[15px] font-semibold">今日观察池</h2><span className="text-[12px] text-neutral-400">点击标的看个股分析</span></div>
      <Card className="mt-3 overflow-x-auto p-0">
        {watch.length?(<table className="w-full min-w-[720px] text-[13px]"><thead><tr className="border-b border-neutral-200 text-left text-[11px] text-neutral-400">{['#','标的','收盘 / 涨跌','评级 / 评分','模型','观察区间','失效位'].map(h=><th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
        <tbody>{watch.map(it=>(<tr key={it.ts_code} className="border-b border-neutral-100 last:border-0 hover:bg-neutral-50"><td className="px-4 py-2.5 tabular-nums text-neutral-400">{it.rank}</td><td className="px-4 py-2.5"><Link to={`/stock-analysis/${it.ts_code}`} className="font-medium hover:underline">{it.name}</Link><span className="ml-2 text-[11px] text-neutral-400">{it.ts_code}{it.industry?` · ${it.industry}`:''}</span></td><td className="px-4 py-2.5 tabular-nums">{num(it.close,2)} <span className={tone(it.pct_chg)}>{pct(it.pct_chg)}</span></td><td className="px-4 py-2.5 tabular-nums">{it.grade||'—'} · {num(it.score,1)}</td><td className="px-4 py-2.5 text-neutral-500">{it.model}{it.model_label?` ${String(it.model_label).replace(/型$/,'')}`:''}</td><td className="px-4 py-2.5 tabular-nums text-neutral-500">{num(it.obs_low,2)} ~ {num(it.obs_high,2)}</td><td className="px-4 py-2.5 tabular-nums text-emerald-600">{num(it.invalidation,2)}</td></tr>))}</tbody></table>)
        :<p className="px-4 py-10 text-center text-[13px] text-neutral-400">当日暂无满足条件的观察标的，宁缺毋滥。</p>}
      </Card>
    </section>
    <section>
      <div className="flex items-baseline justify-between"><h2 className="text-[15px] font-semibold">事后留痕（近 10 日）</h2><Link className="text-[12px] text-neutral-500 hover:text-neutral-900" to="/review">每日复盘 →</Link></div>
      <Card className="mt-3 overflow-x-auto p-0">
        {items.length?(<table className="w-full min-w-[640px] text-[13px]"><thead><tr className="border-b border-neutral-200 text-left text-[11px] text-neutral-400">{['日期','市场状态','观察池','次日均收益','胜率'].map(h=><th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
        <tbody>{items.map(it=>(<tr key={it.trade_date} className="border-b border-neutral-100 last:border-0"><td className="px-4 py-2.5 tabular-nums">{it.trade_date}</td><td className="px-4 py-2.5 text-neutral-500">{it.market_state||'—'}</td><td className="px-4 py-2.5 tabular-nums">{num(it.watch_n??it.watch_cnt)}</td><td className={`px-4 py-2.5 tabular-nums ${tone(it.avg_d1)}`}>{it.avg_d1==null?'待回填':pct(it.avg_d1*100)}</td><td className="px-4 py-2.5 tabular-nums">{it.win1==null?'—':`${num(it.win1*100)}%`}</td></tr>))}</tbody></table>)
        :<p className="px-4 py-10 text-center text-[13px] text-neutral-400">暂无历史记录。</p>}
      </Card>
      <p className="mt-3 text-[11px] text-neutral-400">观察区间 / 失效位为结构参考，不构成投资建议。</p>
    </section>
  </div>)
}
