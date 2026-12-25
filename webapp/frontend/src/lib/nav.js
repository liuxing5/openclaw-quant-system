/** 侧边导航（极简版）：决策 → 研究 → 交易 → 更多。重复/低频入口已整合或删除，二级页面从父页面进入。 */
export const NAV = [
  { group: '决策', items: [
    { label: '投研大屏', to: '/screen' },
    { label: '今日首页', to: '/dashboard' },
    { label: '大盘驾驶舱', to: '/cockpit' },
    { label: '短线雷达', to: '/strategy' },
    { label: '自选股', to: '/watchlist' },
  ]},
  { group: '研究', items: [
    { label: '个股分析', to: '/stock-analysis' },
    { label: '策略池', to: '/strategy/pool' },
    { label: '六策略漏斗', to: '/funnel' },
    { label: '板块行情', to: '/concept-analysis' },
    { label: '资金异动', to: '/anomaly' },
    { label: '龙虎榜', to: '/dragon-tiger' },
  ]},
  { group: '交易', items: [
    { label: '持仓账户', to: '/holdings' },
    { label: '模拟账户', to: '/simulation/account' },
    { label: '每日复盘', to: '/review' },
  ]},
  { group: '更多', items: [
    { label: '市场环境', to: '/market-env' },
    { label: '数据', to: '/data/quotes' },
    { label: '个人中心', to: '/profile' },
    { label: '管理后台', to: '/workbench' },
  ]},
]
export const FOOTER_NOTE = '本平台仅提供数据辅助分析，不构成投资建议，投资决策需由您独立作出。'
export const isNavActive = (to, pathname) => {
  if (!pathname) return false
  const p = pathname.replace(/\/+$/, '') || '/'
  if (p === to) return true
  if (to === '/strategy/pool' && /^\/strategy\/[^/]+$/.test(p)) return true
  if (to === '/workbench' && p.startsWith('/workbench')) return true
  if (to === '/data/quotes' && p.startsWith('/data')) return true
  return false
}
