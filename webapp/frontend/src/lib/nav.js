/** 侧边导航：按“看行情 → 做研究 → 管交易 → 查数据 → 找工具”组织，重复入口已合并。 */
export const NAV = [
  {
    group: '行情',
    items: [
      { label: '市场总览', to: '/dashboard' },
      { label: '实时资金与异动', to: '/anomaly' },
      { label: '板块行情', to: '/concept-analysis' },
      { label: '行业板块', to: '/industry-analysis' },
      { label: '全球行情', to: '/global-market' },
      { label: '指数总览', to: '/index' },
    ],
  },
  {
    group: '研究',
    items: [
      { label: '个股分析', to: '/stock-analysis' },
      { label: '短线雷达', to: '/strategy' },
      { label: '策略池', to: '/strategy/pool' },
      { label: 'AI策略技能', to: '/ai/skills' },
      { label: '游资龙虎榜', to: '/dragon-tiger' },
    ],
  },
  {
    group: '交易',
    items: [
      { label: '持仓账户', to: '/holdings' },
      { label: '模拟账户', to: '/simulation/account' },
      { label: '每日复盘', to: '/review' },
    ],
  },
  {
    group: '数据',
    items: [
      { label: '行情数据', to: '/data/quotes' },
      { label: '基本面数据', to: '/data/fundamentals' },
      { label: '市场环境', to: '/market-env' },
    ],
  },
  {
    group: '更多',
    items: [
      { label: '全部功能', to: '/more' },
      { label: '每日快讯', to: '/info/news-flash' },
      { label: '全网热搜', to: '/info/hot-search' },
      { label: '并购重组', to: '/merger-restructuring' },
      { label: '个人中心', to: '/profile' },
    ],
  },
]

export const FOOTER_NOTE =
  '本平台仅提供数据辅助分析，不提供保本理财及代客操盘服务，投资决策需由您独立作出。'

/**
 * 侧边导航高亮判定。
 * 必须精确匹配，否则会出现「两个入口同时点亮」：
 *   /strategy      → 短线雷达
 *   /strategy/pool → 策略池
 * 之前用 NavLink 默认的前缀匹配，/strategy/pool 会让 /strategy 一起高亮。
 * 策略详情页 /strategy/:id 归属「策略池」。
 */
export const isNavActive = (to, pathname) => {
  if (!pathname) return false
  const p = pathname.replace(/\/+$/, '') || '/'
  if (p === to) return true
  if (to === '/strategy/pool' && /^\/strategy\/[^/]+$/.test(p)) return true
  return false
}
