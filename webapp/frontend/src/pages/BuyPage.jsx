import { useState } from 'react'
import { Badge, Button, PageShell } from '../components/ui.jsx'
import MembershipModal from '../components/MembershipModal.jsx'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { toast } from '../lib/toast.jsx'

function AdminActivate({ onDone }) {
  const [email, setEmail] = useState('')
  const [plan, setPlan] = useState('month')
  const [key, setKey] = useState('')
  const [loading, setLoading] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      const user = await api.post('/auth/activate', { email, plan, admin_key: key })
      toast.success('会员已开通', `${user.email} · ${user.membership?.plan_label || plan}`)
      setEmail('')
      setKey('')
      await onDone?.()
    } catch (e2) {
      toast.error('开通失败', e2.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <details className="mt-4 rounded-xl border border-slate-200 bg-white/60 p-4 text-xs dark:border-slate-800 dark:bg-slate-900/60">
      <summary className="cursor-pointer select-none font-medium text-slate-600 dark:text-slate-300">管理员开通入口</summary>
      <form onSubmit={submit} className="mt-3 grid gap-2 sm:grid-cols-4">
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="用户邮箱"
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <select
          value={plan}
          onChange={(e) => setPlan(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="month">早鸟月卡 30 天（¥49）</option>
          <option value="quarter">季卡 90 天</option>
          <option value="year">年卡 365 天</option>
        </select>
        <input
          type="password"
          required
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder="管理员密钥"
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
        />
        <Button type="submit" size="sm" loading={loading}>确认开通</Button>
      </form>
    </details>
  )
}

export default function BuyPage() {
  const { membership, refresh } = useAuth()

  return (
    <PageShell
      title="会员订阅"
      subtitle="注册送 7 天免费试用；早鸟月卡意向价 ¥49（原价 ¥98），收款接入中，先登记付费意向"
      actions={<Badge tone={membership?.status === 'active' ? 'emerald' : membership?.status === 'trial' ? 'amber' : 'rose'}>
        {membership?.status === 'active' ? '会员生效中' : membership?.status === 'trial' ? '免费试用中' : '已到期'}
      </Badge>}
    >
      <div className="mx-auto max-w-[720px]">
        <MembershipModal embedded status={membership?.status || 'expired'} onRefresh={refresh} />
        <div className="mt-4 overflow-hidden rounded-xl border border-slate-200 text-xs dark:border-slate-800">
          <table className="w-full text-left">
            <thead>
              <tr className="bg-slate-100 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                <th className="px-3 py-2 font-medium">功能</th>
                <th className="px-3 py-2 font-medium">免费（公开页）</th>
                <th className="px-3 py-2 font-medium">会员（含 7 天试用）</th>
              </tr>
            </thead>
            <tbody className="text-slate-500 dark:text-slate-400">
              {[
                ['市场环境 / 情绪 / 涨跌家数聚合', '✓', '✓'],
                ['雷达漏斗与六维评分聚合展示', '✓', '✓'],
                ['观察池个股名单与评分拆解', '—', '✓'],
                ['实时大屏（10 秒刷新）', '—', '✓'],
                ['大资金异动监测（3 分钟买盘净额/大单）', '—', '✓'],
                ['31 账号博主共振雷达', '—', '✓'],
                ['AI 多模型会诊与证据链', '—', '✓'],
                ['事后回填裁判（d1/d2/d3 留痕验证）', '聚合', '完整明细'],
                ['自选 / 持仓 / 模拟账户', '—', '✓'],
              ].map(([f, free, member]) => (
                <tr key={f} className="border-t border-slate-100 dark:border-slate-800/60">
                  <td className="px-3 py-2">{f}</td>
                  <td className="px-3 py-2">{free}</td>
                  <td className="px-3 py-2 font-medium text-emerald-600 dark:text-emerald-400">{member}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-4 rounded-xl border border-slate-200 bg-white/60 p-4 text-xs leading-6 text-slate-500 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400">
          <p>· 首次注册自动获得 <b className="text-slate-700 dark:text-slate-200">7 天全功能试用</b>，无需付款。</p>
          <p>· 试用/会员到期后，策略、异动、AI 分析等页面会进入订阅墙。</p>
          <p>· <b className="text-slate-700 dark:text-slate-200">早鸟期</b>：首月月卡 ¥49（原价 ¥98 作锚），季卡 ¥268、年卡 ¥688 不变；早鸟价为意向价/首月口径，最终价格以收款开通时页面为准。</p>
          <p>· 当前阶段：<b className="text-slate-700 dark:text-slate-200">注册试用 + 付费意向登记</b>，暂不收款；收款通道开通后按登记邮箱通知，不承诺开通时间，登记不产生任何费用。</p>
          <p>· 会员有效期：早鸟月卡 30 天、季卡 90 天、年卡 365 天；续费从当前到期日顺延。</p>
          <p>· <b className="text-slate-700 dark:text-slate-200">合规明示</b>：会员购买的是数据工具与分析功能，不构成投资建议，不荐股、不喊单、不承诺收益；策略历史表现不代表未来，事后回填样本量与口径在页面内标注，投资盈亏自负。数据为沪深两市口径（不含北交所），资金流为算法估算，大资金异动为公开行情聚合分笔（非 Level-2、非营业部席位数据）。</p>
        </div>
        <AdminActivate onDone={refresh} />
      </div>
    </PageShell>
  )
}
