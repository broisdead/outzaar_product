import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { isSupabaseConfigured, supabase } from '../lib/supabase'
import Button from '../components/ui/Button'
import Logo from '../components/ui/Logo'

export default function AuthPage() {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!supabase) {
      setNotice('Preview mode: set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY to enable live sign-in.')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      if (mode === 'signin') {
        const { error: err } = await supabase.auth.signInWithPassword({ email, password })
        if (err) throw err
      } else {
        const { error: err } = await supabase.auth.signUp({ email, password })
        if (err) throw err
        setNotice('Account created. Check your email if confirmation is enabled, or sign in.')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-ink-950 px-4">
      <div className="glass w-full max-w-[420px] rounded-[24px] p-8">
        <Logo />
        <h1 className="mt-6 text-[22px] font-semibold tracking-[-0.02em] text-fg">
          {mode === 'signin' ? 'Sign in to OUTZAAR' : 'Create your workspace'}
        </h1>
        <p className="mt-1.5 text-sm text-fg-muted">
          {mode === 'signin'
            ? 'Access your prospects, WhatsApp outreach, and pipeline.'
            : 'Each account gets an isolated workspace and WhatsApp connection.'}
        </p>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label htmlFor="auth-email" className="block text-xs font-medium text-fg-muted">
              Work email
            </label>
            <input
              id="auth-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
            />
          </div>
          <div>
            <label htmlFor="auth-password" className="block text-xs font-medium text-fg-muted">
              Password
            </label>
            <input
              id="auth-password"
              type="password"
              required
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
            />
          </div>

          {error && <p className="text-xs text-danger">{error}</p>}
          {notice && <p className="text-xs text-ok">{notice}</p>}

          <Button type="submit" disabled={busy} className="w-full justify-center">
            {busy ? 'Please wait…' : mode === 'signin' ? 'Sign in' : 'Create account'}
          </Button>
        </form>

        <div className="mt-6 border-t border-white/[0.06] pt-4 text-center text-xs text-fg-muted">
          {!isSupabaseConfigured && (
            <p className="mb-3">
              <Link to="/prospecting" className="font-medium text-[#9DB0FF] hover:underline">
                ← Back to local preview
              </Link>
            </p>
          )}
          {mode === 'signin' ? (
            <>
              New to OUTZAAR?{' '}
              <button
                type="button"
                onClick={() => {
                  setMode('signup')
                  setError(null)
                }}
                className="font-medium text-[#9DB0FF] hover:underline"
              >
                Create an account
              </button>
            </>
          ) : (
            <>
              Already have an account?{' '}
              <button
                type="button"
                onClick={() => {
                  setMode('signin')
                  setError(null)
                }}
                className="font-medium text-[#9DB0FF] hover:underline"
              >
                Sign in
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
