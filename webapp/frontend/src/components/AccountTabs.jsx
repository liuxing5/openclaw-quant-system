import React from 'react'
import { Link } from 'react-router-dom'
/** 我的账户三合一入口：自选观察（未买）/真实持仓（已买）/模拟账户（练手账本），数据各管各、入口合并。 */
const TABS=[['自选观察','/watchlist'],['真实持仓','/holdings'],['模拟账户','/simulation/account'],['价格提醒','/holdings/alerts']]
export default function AccountTabs({active}){
 return <div className="mb-4 flex flex-wrap gap-2">{TABS.map(([l,to])=>(
  <Link key={to} to={to} className={`rounded-full px-4 py-1.5 text-sm font-semibold transition ${active===to?'bg-sky-500/80 text-white':'glass text-slate-300 hover:text-white'}`}>{l}</Link>))}</div>
}
