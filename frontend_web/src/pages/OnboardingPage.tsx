import { Check, Copy, ExternalLink, MessageSquare, ShieldCheck, Trash2 } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import Badge from '../components/ui/Badge'
import Button from '../components/ui/Button'
import PageHeader from '../components/ui/PageHeader'
import {
  connectWhatsAppAccount,
  disconnectWhatsAppAccount,
  getWhatsAppAccounts,
  type WhatsAppAccountOut,
} from '../services/api'

export default function OnboardingPage() {
  const [accounts, setAccounts] = useState<WhatsAppAccountOut[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const [businessName, setBusinessName] = useState('')
  const [displayPhone, setDisplayPhone] = useState('')
  const [phoneNumberId, setPhoneNumberId] = useState('')
  const [wabaId, setWabaId] = useState('')
  const [accessToken, setAccessToken] = useState('')
  const [defaultTemplate, setDefaultTemplate] = useState('')
  const [templateLang, setTemplateLang] = useState('en_US')
  const [templateUseBodyParam, setTemplateUseBodyParam] = useState(false)

  const webhookUrl =
    typeof window !== 'undefined' ? `${window.location.origin}/api/webhooks/whatsapp` : '/api/webhooks/whatsapp'

  const load = async () => {
    setLoading(true)
    try {
      const list = await getWhatsAppAccounts()
      setAccounts(list)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load WhatsApp accounts')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const handleCopyWebhook = async () => {
    try {
      await navigator.clipboard.writeText(webhookUrl)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard unavailable in insecure contexts
    }
  }

  const handleConnect = async (e: FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    setSavedMsg(null)
    try {
      await connectWhatsAppAccount({
        phone_number_id: phoneNumberId.trim(),
        access_token: accessToken.trim(),
        waba_id: wabaId.trim(),
        display_phone: displayPhone.trim(),
        business_name: businessName.trim(),
        default_template: defaultTemplate.trim(),
        template_lang: templateLang.trim() || 'en_US',
        template_use_body_param: templateUseBodyParam,
      })
      setAccessToken('')
      setSavedMsg('WhatsApp Business number connected and encrypted.')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not connect WhatsApp account')
    } finally {
      setSaving(false)
    }
  }

  const handleDisconnect = async (id: string) => {
    try {
      await disconnectWhatsAppAccount(id)
      setAccounts((prev) => prev.filter((a) => a.id !== id))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not disconnect account')
    }
  }

  return (
    <div className="mx-auto w-full max-w-[1040px] shrink-0 px-5 pb-16 pt-8 sm:px-8 lg:px-10 lg:pt-12">
      <PageHeader
        title="Client Onboarding & WhatsApp Setup"
        description="Connect your WhatsApp Business number and Meta Cloud API credentials for isolated outbound outreach."
      />

      <div className="mt-9 grid gap-6 lg:grid-cols-12">
        {/* Left: Meta Webhook & App Setup Guide */}
        <section className="glass rounded-[22px] p-6 lg:col-span-5">
          <div className="flex items-center gap-2.5">
            <ShieldCheck size={18} className="text-[#9DB0FF]" />
            <h2 className="text-[17px] font-semibold tracking-[-0.01em] text-fg">1. Meta App & Webhook Setup</h2>
          </div>
          <p className="mt-2.5 text-sm leading-relaxed text-fg-muted">
            Register this single webhook callback in your Meta Developer App under{' '}
            <span className="text-fg">WhatsApp → Configuration</span>. Incoming replies and delivery receipts are
            automatically routed to the matching client by <code className="text-xs text-fg">phone_number_id</code>.
          </p>

          <div className="mt-4 rounded-xl border border-white/[0.08] bg-white/[0.03] p-3.5">
            <p className="text-[11px] font-medium uppercase tracking-wider text-fg-subtle">Callback URL</p>
            <div className="mt-1.5 flex items-center justify-between gap-2">
              <code className="truncate text-xs text-fg">{webhookUrl}</code>
              <button
                type="button"
                onClick={handleCopyWebhook}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-white/[0.08] px-2.5 py-1 text-xs text-fg-muted hover:text-fg"
              >
                {copied ? <Check size={12} className="text-ok" /> : <Copy size={12} />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>

          <ol className="mt-5 space-y-3 text-[13px] leading-relaxed text-fg-muted">
            <li>
              <span className="font-medium text-fg">1. Subscribe webhook fields:</span> Enable{' '}
              <code className="text-xs text-fg">messages</code> in Meta Webhooks and set{' '}
              <code className="text-xs text-fg">WHATSAPP_VERIFY_TOKEN</code> &{' '}
              <code className="text-xs text-fg">WHATSAPP_APP_SECRET</code> on the backend.
            </li>
            <li>
              <span className="font-medium text-fg">2. Create an approved template:</span> Cold outbound messages
              (before a prospect replies) require an approved Meta template name (e.g.{' '}
              <code className="text-xs text-fg">outreach_intro_v1</code>).
            </li>
            <li>
              <span className="font-medium text-fg">3. Generate a permanent token:</span> In Meta Business Settings,
              create a System User token with <code className="text-xs text-fg">whatsapp_business_messaging</code> and{' '}
              <code className="text-xs text-fg">whatsapp_business_management</code>.
            </li>
          </ol>

          <a
            href="https://developers.facebook.com/apps"
            target="_blank"
            rel="noreferrer"
            className="mt-5 inline-flex items-center gap-1.5 text-xs font-medium text-[#9DB0FF] hover:underline"
          >
            Open Meta for Developers <ExternalLink size={12} />
          </a>
        </section>

        {/* Right: Connect WhatsApp Account Form */}
        <section className="glass rounded-[22px] p-6 lg:col-span-7">
          <div className="flex items-center gap-2.5">
            <MessageSquare size={18} className="text-ok" />
            <h2 className="text-[17px] font-semibold tracking-[-0.01em] text-fg">2. Connect WhatsApp Number</h2>
          </div>
          <p className="mt-2 text-sm text-fg-muted">
            Tokens are encrypted at rest before being stored in your workspace database.
          </p>

          <form onSubmit={handleConnect} className="mt-5 grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-fg-muted">Business / Brand Name</label>
              <input
                type="text"
                value={businessName}
                onChange={(e) => setBusinessName(e.target.value)}
                placeholder="Acme Solutions"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-fg-muted">Display Phone Number</label>
              <input
                type="text"
                value={displayPhone}
                onChange={(e) => setDisplayPhone(e.target.value)}
                placeholder="+91 98765 43210"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-fg-muted">Phone Number ID *</label>
              <input
                type="text"
                required
                value={phoneNumberId}
                onChange={(e) => setPhoneNumberId(e.target.value)}
                placeholder="e.g. 492019384712345"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-fg-muted">WhatsApp Business Account ID (WABA)</label>
              <input
                type="text"
                value={wabaId}
                onChange={(e) => setWabaId(e.target.value)}
                placeholder="Optional"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-fg-muted">Meta Permanent Access Token *</label>
              <input
                type="password"
                required
                value={accessToken}
                onChange={(e) => setAccessToken(e.target.value)}
                placeholder="EAAG..."
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-fg-muted">Default Approved Template</label>
              <input
                type="text"
                value={defaultTemplate}
                onChange={(e) => setDefaultTemplate(e.target.value)}
                placeholder="hello_world"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-fg-muted">Template Language</label>
              <input
                type="text"
                value={templateLang}
                onChange={(e) => setTemplateLang(e.target.value)}
                placeholder="en_US"
                className="field mt-1.5 h-10 w-full rounded-xl px-3.5 text-sm"
              />
            </div>
            <label className="flex items-center gap-2.5 text-xs text-fg-muted sm:col-span-2">
              <input
                type="checkbox"
                checked={templateUseBodyParam}
                onChange={(e) => setTemplateUseBodyParam(e.target.checked)}
                className="h-4 w-4 rounded border-white/20 bg-white/5"
              />
              Pass outbound message text as the template&apos;s <code className="text-fg">{'{{1}}'}</code> body parameter
            </label>

            {error && <p className="text-xs text-danger sm:col-span-2">{error}</p>}
            {savedMsg && <p className="text-xs text-ok sm:col-span-2">{savedMsg}</p>}

            <div className="sm:col-span-2">
              <Button type="submit" disabled={saving}>
                {saving ? 'Connecting…' : 'Save & Connect WhatsApp'}
              </Button>
            </div>
          </form>
        </section>
      </div>

      {/* Connected Numbers List */}
      <section className="glass mt-6 rounded-[22px] p-6">
        <h2 className="text-[17px] font-semibold tracking-[-0.01em] text-fg">Connected WhatsApp Numbers</h2>
        {loading ? (
          <p className="mt-3 text-sm text-fg-muted">Loading connected numbers…</p>
        ) : accounts.length === 0 ? (
          <p className="mt-3 text-sm text-fg-muted">
            No WhatsApp Business numbers connected yet. Add one above to start sending client-branded outreach.
          </p>
        ) : (
          <ul className="mt-4 divide-y divide-white/[0.06]">
            {accounts.map((acc) => (
              <li key={acc.id} className="flex flex-wrap items-center justify-between gap-4 py-3.5">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="text-sm font-medium text-fg">
                      {acc.businessName || acc.displayPhone || acc.phoneNumberId}
                    </span>
                    <Badge tone={acc.active ? 'green' : 'amber'} dot>
                      {acc.active ? 'Active' : 'Inactive'}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-fg-muted">
                    Phone ID: <code className="text-fg">{acc.phoneNumberId}</code>
                    {acc.displayPhone ? ` · ${acc.displayPhone}` : ''}
                    {acc.defaultTemplate ? ` · Template: ${acc.defaultTemplate} (${acc.templateLang})` : ''}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  icon={<Trash2 size={14} />}
                  onClick={() => handleDisconnect(acc.id)}
                >
                  Disconnect
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
