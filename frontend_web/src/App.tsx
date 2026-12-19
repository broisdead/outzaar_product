import { Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './components/auth/AuthContext'
import AppShell from './components/layout/AppShell'
import AuthPage from './pages/AuthPage'
import ConversationsPage from './pages/ConversationsPage'
import DashboardPage from './pages/DashboardPage'
import OnboardingPage from './pages/OnboardingPage'
import ProspectingPage from './pages/ProspectingPage'

function AppRoutes() {
  const { configured, loading, user } = useAuth()

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-ink-950 text-sm text-fg-muted">
        Loading workspace…
      </div>
    )
  }

  if (configured && !user) {
    return <AuthPage />
  }

  return (
    <Routes>
      <Route path="/auth" element={<AuthPage />} />
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/prospecting" replace />} />
        <Route path="/prospecting" element={<ProspectingPage />} />
        <Route path="/conversations" element={<ConversationsPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/onboarding" element={<OnboardingPage />} />
        <Route path="*" element={<Navigate to="/prospecting" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  )
}
