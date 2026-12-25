import React, { Suspense, lazy } from 'react'
import { Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom'
import Layout from './components/Layout.jsx'
import MembershipModal from './components/MembershipModal.jsx'
import { Spinner } from './components/ui.jsx'
import { useAuth } from './lib/auth.jsx'

const AuthPage = lazy(() => import('./pages/AuthPage.jsx'))
const PublicPage = lazy(() => import('./pages/PublicPage.jsx'))

const DashboardPage = lazy(() => import('./pages/DashboardPage.jsx'))
const ScreenPage = lazy(() => import('./pages/ScreenPage.jsx'))
const CockpitPage = lazy(() => import('./pages/CockpitPage.jsx'))
const WatchlistPage = lazy(() => import('./pages/WatchlistPage.jsx'))
const StrategyPage = lazy(() => import('./pages/StrategyPage.jsx'))
const FunnelPage = lazy(() => import('./pages/FunnelPage.jsx'))
const RadarPage = lazy(() => import('./pages/RadarPage.jsx'))
const StockAnalysisPage = lazy(() => import('./pages/StockAnalysisPage.jsx'))
const LimitLadderPage = lazy(() => import('./pages/LimitLadderPage.jsx'))
const DragonTigerPage = lazy(() => import('./pages/DragonTigerPage.jsx'))
const ConceptAnalysisPage = lazy(() => import('./pages/ConceptAnalysisPage.jsx'))
const IndustryAnalysisPage = lazy(() => import('./pages/IndustryAnalysisPage.jsx'))
const AnomalyPage = lazy(() => import('./pages/AnomalyPage.jsx'))
const ReviewPage = lazy(() => import('./pages/ReviewPage.jsx'))
const FundFlowPage = lazy(() => import('./pages/FundFlowPage.jsx'))
const GlobalMarketPage = lazy(() => import('./pages/GlobalMarketPage.jsx'))
const ProfilePage = lazy(() => import('./pages/ProfilePage.jsx'))
const HoldingsPage = lazy(() => import('./pages/HoldingsPage.jsx'))
const HoldingsAlertsPage = lazy(() => import('./pages/HoldingsAlertsPage.jsx'))
const SimulationAccountPage = lazy(() => import('./pages/SimulationAccountPage.jsx'))
const SimulationOrdersPage = lazy(() => import('./pages/SimulationOrdersPage.jsx'))
const IndexOverviewPage = lazy(() => import('./pages/IndexOverviewPage.jsx'))
const IndexComponentsPage = lazy(() => import('./pages/IndexComponentsPage.jsx'))
const DataQuotesPage = lazy(() => import('./pages/DataQuotesPage.jsx'))
const DataFundamentalsPage = lazy(() => import('./pages/DataFundamentalsPage.jsx'))
const FinanceStatementsPage = lazy(() => import('./pages/FinanceStatementsPage.jsx'))
const FinanceIndicatorsPage = lazy(() => import('./pages/FinanceIndicatorsPage.jsx'))
const MarketEnvPage = lazy(() => import('./pages/MarketEnvPage.jsx'))
const MarketEnvHistoryPage = lazy(() => import('./pages/MarketEnvHistoryPage.jsx'))
const BuyPage = lazy(() => import('./pages/BuyPage.jsx'))
const ForbiddenPage = lazy(() => import('./pages/ForbiddenPage.jsx'))
const WorkbenchPage = lazy(() => import('./pages/WorkbenchPage.jsx'))
const WorkbenchMonitorPage = lazy(() => import('./pages/WorkbenchMonitorPage.jsx'))
const WorkbenchStudentsPage = lazy(() => import('./pages/WorkbenchStudentsPage.jsx'))
const WorkbenchPaymentsPage = lazy(() => import('./pages/WorkbenchPaymentsPage.jsx'))
const WorkbenchFeedbacksPage = lazy(() => import('./pages/WorkbenchFeedbacksPage.jsx'))
const WorkbenchSettingsGeneralPage = lazy(() => import('./pages/WorkbenchSettingsGeneralPage.jsx'))
const WorkbenchSettingsAiPage = lazy(() => import('./pages/WorkbenchSettingsAiPage.jsx'))
const SystemPage = lazy(() => import('./pages/SystemPage.jsx'))
const SystemUsersPage = lazy(() => import('./pages/SystemUsersPage.jsx'))
const SystemPermissionsPage = lazy(() => import('./pages/SystemPermissionsPage.jsx'))
const SystemAuditLogsPage = lazy(() => import('./pages/SystemAuditLogsPage.jsx'))

export default function App() {
  const { user, loading, membership, refresh } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()

  if (loading) {
    return (
      <div className="grid min-h-screen place-items-center bg-[#080d17]">
        <Spinner label="正在恢复登录状态…" />
      </div>
    )
  }

  if (location.pathname === '/login' || location.pathname === '/register') {
    return (
      <Suspense fallback={<div className="grid min-h-screen place-items-center bg-[#080d17]"><Spinner label="加载中…" /></div>}>
        <AuthPage mode={location.pathname === '/register' ? 'register' : 'login'} />
      </Suspense>
    )
  }

  // 免登录公开落地页：未登录访问 /、/dashboard、/public 先看公开数据，
  // 其余页面仍跳登录（登录后回跳原目标）。
  if (location.pathname === '/public' || (!user && ['/', '/dashboard'].includes(location.pathname))) {
    return (
      <Suspense fallback={<div className="grid min-h-screen place-items-center bg-[#080d17]"><Spinner label="加载中…" /></div>}>
        <PublicPage />
      </Suspense>
    )
  }

  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }

  const paywall = membership?.status === 'expired' && !['/buy', '/profile'].includes(location.pathname)
  if (paywall) {
    return (
      <div className="min-h-screen bg-[#080d17]">
        <MembershipModal
          status="expired"
          onRefresh={refresh}
          onClose={() => navigate('/profile')}
        />
      </div>
    )
  }

  return (
    <Layout>
      <Suspense
        fallback={
          <div className="flex min-h-60 items-center justify-center">
            <Spinner label="页面加载中…" />
          </div>
        }
      >
        <Routes>
          <Route path="/" element={<Navigate to="/screen" replace />} />
          <Route path="/screen" element={<ScreenPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/cockpit" element={<CockpitPage />} />
          <Route path="/watchlist" element={<WatchlistPage />} />
          <Route path="/strategy" element={<RadarPage />} />
          <Route path="/strategy/pool" element={<StrategyPage />} />
          <Route path="/funnel" element={<FunnelPage />} />
          <Route path="/strategy/:id" element={<StrategyPage />} />
          <Route path="/stock-analysis" element={<StockAnalysisPage />} />
          <Route path="/stock-analysis/:symbol" element={<StockAnalysisPage />} />
          
          
          
          <Route path="/limit-ladder" element={<LimitLadderPage />} />
          <Route path="/dragon-tiger" element={<DragonTigerPage />} />
          <Route path="/concept-analysis" element={<ConceptAnalysisPage />} />
          <Route path="/concept-analysis/:code" element={<ConceptAnalysisPage />} />
          <Route path="/industry-analysis" element={<IndustryAnalysisPage />} />
          <Route path="/industry-analysis/:code" element={<IndustryAnalysisPage />} />
          <Route path="/anomaly" element={<AnomalyPage />} />
          <Route path="/anomaly/rules" element={<Navigate to="/anomaly" replace />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/academy" element={<Navigate to="/dashboard" replace />} />
          
          
          <Route path="/info/news-flash" element={<Navigate to="/dashboard" replace />} />
          
          <Route path="/info/fund-flow" element={<FundFlowPage />} />
          <Route path="/global-index" element={<Navigate to="/global-market" replace />} />
          <Route path="/global-market" element={<GlobalMarketPage />} />
          <Route path="/merger-restructuring" element={<Navigate to="/dashboard" replace />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/holdings" element={<HoldingsPage />} />
          <Route path="/holdings/alerts" element={<HoldingsAlertsPage />} />
          <Route path="/simulation/account" element={<SimulationAccountPage />} />
          <Route path="/simulation/orders" element={<SimulationOrdersPage />} />
          <Route path="/index" element={<IndexOverviewPage />} />
          <Route path="/index/components" element={<IndexComponentsPage />} />
          <Route path="/data/quotes" element={<DataQuotesPage />} />
          <Route path="/data/fundamentals" element={<DataFundamentalsPage />} />
          <Route path="/finance/statements" element={<FinanceStatementsPage />} />
          <Route path="/finance/indicators" element={<FinanceIndicatorsPage />} />
          <Route path="/market-env" element={<MarketEnvPage />} />
          <Route path="/market-env/history" element={<MarketEnvHistoryPage />} />
          <Route path="/buy" element={<BuyPage />} />
          <Route path="/feedbacks" element={<Navigate to="/profile" replace />} />
          
          <Route path="/403" element={<ForbiddenPage />} />
          <Route path="/workbench" element={<WorkbenchPage />} />
          <Route path="/workbench/monitor" element={<WorkbenchMonitorPage />} />
          <Route path="/workbench/students" element={<WorkbenchStudentsPage />} />
          <Route path="/workbench/payments" element={<WorkbenchPaymentsPage />} />
          <Route path="/workbench/feedbacks" element={<WorkbenchFeedbacksPage />} />
          <Route path="/workbench/settings/general" element={<WorkbenchSettingsGeneralPage />} />
          <Route path="/workbench/settings/ai" element={<WorkbenchSettingsAiPage />} />
          <Route path="/settings/data-sources" element={<Navigate to="/workbench" replace />} />
          <Route path="/settings/general" element={<Navigate to="/workbench/settings/general" replace />} />
          <Route path="/settings/ai" element={<Navigate to="/workbench/settings/ai" replace />} />
          <Route path="/system" element={<SystemPage />} />
          <Route path="/system/users" element={<SystemUsersPage />} />
          <Route path="/system/permissions" element={<SystemPermissionsPage />} />
          <Route path="/system/audit-logs" element={<SystemAuditLogsPage />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </Suspense>
    </Layout>
  )
}
