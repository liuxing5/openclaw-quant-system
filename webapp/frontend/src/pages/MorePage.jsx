import React from 'react'
import { Link } from 'react-router-dom'
import { Card, PageShell, SectionHeader } from '../components/ui.jsx'

// 已合并进主导航/父页面的入口不再重复列出：
// 外围指数→全球行情，板块资金明细→实时资金与异动，指数成分→指数总览，
// 环境历史→市场环境，持仓提醒→持仓账户，模拟委托→模拟账户。
const SECTIONS = [
  {
    title: '财务与数据',
    items: [
      ['财务报表', '/finance/statements', '单只股票最近 N 期关键科目横向对比'],
      ['财务指标', '/finance/indicators', '盈利 / 成长 / 偿债 / 估值趋势'],
      ['数据源设置', '/settings/data-sources', '实时数据源与本地数据底座配置'],
    ],
  },
  {
    title: '运营与管理',
    items: [
      ['客户信息', '/workbench/students', '注册客户、套餐、到期时间与最近登录'],
      ['订单与收款', '/workbench/payments', '微信 / 支付宝人工收款与会员开通'],
      ['管理工作台', '/workbench', '用户、内容与运营'],
      ['系统管理', '/system', '权限、审计与系统配置'],
    ],
  },
  {
    title: '账户与帮助',
    items: [
      ['升级套餐', '/buy', '会员权益与订阅'],
      ['意见反馈', '/feedbacks', '提交问题与查看处理进度'],
      ['股票学院', '/academy', '基础课程与书单'],
    ],
  },
]

export default function MorePage() {
  return (
    <PageShell title="全部功能" subtitle="常用功能已合并进左侧导航，这里只保留低频工具">
      <div className="grid gap-4 lg:grid-cols-3">
        {SECTIONS.map((section) => (
          <Card key={section.title}>
            <SectionHeader title={section.title} />
            <div className="mt-3 space-y-1.5">
              {section.items.map(([label, to, desc]) => (
                <Link
                  key={to}
                  to={to}
                  className="block rounded-lg border border-slate-200 px-3 py-2.5 transition hover:border-brand-300 hover:bg-brand-50/40 dark:border-slate-700 dark:hover:border-brand-500/50 dark:hover:bg-brand-500/10"
                >
                  <p className="text-xs font-medium text-slate-700 dark:text-slate-200">{label}</p>
                  <p className="mt-0.5 text-[10px] text-slate-400">{desc}</p>
                </Link>
              ))}
            </div>
          </Card>
        ))}
      </div>
    </PageShell>
  )
}
