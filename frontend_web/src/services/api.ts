/**
 * API layer.
 *
 * Every page talks to the backend through this file only. While USE_MOCK is
 * true each function resolves with data from src/data after a short delay.
 * To go live, implement the `request(...)` branch for each function and set
 * VITE_USE_MOCK=false. Component code does not need to change.
 *
 * Suggested FastAPI routes are noted above each function.
 */
import { conversations as mockConversations } from '../data/conversations'
import { dashboardData } from '../data/dashboard'
import { deriveIcp, refineIcpText } from '../data/icp'
import { prospects as mockProspects } from '../data/prospects'
import { getAccessToken } from '../lib/supabase'
import type {
  AIAnalysis,
  Channel,
  Conversation,
  DashboardData,
  IcpProfile,
  Message,
  Prospect,
} from '../types'

const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false'
const API_BASE: string = import.meta.env.VITE_API_URL ?? '/api'

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = await getAccessToken()
  const authHeaders: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {}
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders,
      ...(init?.headers as Record<string, string> | undefined),
    },
  })
  if (!res.ok) throw new Error(`Request to ${path} failed with status ${res.status}`)
  return (await res.json()) as T
}

// POST /icp/analyze  { text } -> IcpProfile
export async function analyzeIcp(text: string): Promise<IcpProfile> {
  if (USE_MOCK) {
    await wait(700)
    return deriveIcp(text)
  }
  return request<IcpProfile>('/icp/analyze', { method: 'POST', body: JSON.stringify({ text }) })
}

// POST /icp/improve  { text } -> { text, profile }
export async function improveIcp(text: string): Promise<{ text: string; profile: IcpProfile }> {
  if (USE_MOCK) {
    await wait(900)
    const improved = refineIcpText(text)
    return { text: improved, profile: deriveIcp(improved) }
  }
  return request('/icp/improve', { method: 'POST', body: JSON.stringify({ text }) })
}

// GET /prospects/locations -> string[]
export async function getProspectLocations(): Promise<string[]> {
  if (USE_MOCK) {
    return ['Ahmedabad', 'Bengaluru', 'Chennai', 'Hyderabad', 'Mumbai', 'Pune', 'Vadodara']
  }
  return request<string[]>('/prospects/locations')
}

// POST /prospects/search  { icp, icp_text, location, min_fit_score } -> Prospect[]
export async function getProspects(
  icp: IcpProfile,
  icpText?: string,
  options?: { location?: string; minFitScore?: number },
): Promise<Prospect[]> {
  if (USE_MOCK) {
    await wait(1300)
    const keys = new Set(icp.industryKeys)
    return clone(
      mockProspects.filter((p) => {
        if (!keys.has(p.company.industryKey)) return false
        if (options?.minFitScore !== undefined && p.fitScore < options.minFitScore) return false
        if (options?.location && !['auto', 'all'].includes(options.location)) {
          return p.company.city.toLowerCase() === options.location.toLowerCase()
        }
        return true
      }),
    )
  }
  return request<Prospect[]>('/prospects/search', {
    method: 'POST',
    body: JSON.stringify({
      icp,
      icp_text: icpText,
      location: options?.location,
      min_fit_score: options?.minFitScore ?? 55,
    }),
  })
}

// POST /conversations  { channel, address, name, title, company, industry, context, subject } -> { id, channel, address }
export async function startConversation(payload: {
  channel: Channel
  address: string
  name?: string
  title?: string
  company?: string
  industry?: string
  context?: string
  subject?: string
}): Promise<{ id: string; channel: Channel; address: string }> {
  if (USE_MOCK) {
    await wait(250)
    return { id: mockConversations[0]?.id ?? 'mock-conv', channel: payload.channel, address: payload.address }
  }
  return request<{ id: string; channel: Channel; address: string }>('/conversations', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

// GET /conversations -> Conversation[]
export async function getConversations(): Promise<Conversation[]> {
  if (USE_MOCK) {
    await wait(500)
    return clone(mockConversations)
  }
  return request<Conversation[]>('/conversations')
}

// POST /conversations/{id}/messages  { body, channel } -> Message
export async function sendMessage(
  conversationId: string,
  body: string,
  channel: Channel,
): Promise<Message> {
  if (USE_MOCK) {
    await wait(650)
    return {
      id: `local-${Date.now()}`,
      sender: 'outzaar',
      body,
      channel,
      sentAt: new Date().toISOString(),
      delivery: 'delivered',
    }
  }
  return request<Message>(`/conversations/${conversationId}/messages`, {
    method: 'POST',
    body: JSON.stringify({ body, channel }),
  })
}

// POST /conversations/{id}/analyze -> AIAnalysis
export async function analyzeConversation(conversationId: string): Promise<AIAnalysis> {
  if (USE_MOCK) {
    await wait(550)
    const found = mockConversations.find((c) => c.id === conversationId)
    if (!found) throw new Error(`Unknown conversation ${conversationId}`)
    return clone(found.analysis)
  }
  return request<AIAnalysis>(`/conversations/${conversationId}/analyze`, { method: 'POST' })
}

// POST /conversations/{id}/meetings  { slot, channel } -> Message (system note)
export async function bookMeeting(
  conversationId: string,
  slotLabel: string,
  channel: Channel,
): Promise<Message> {
  if (USE_MOCK) {
    await wait(700)
    return {
      id: `meeting-${Date.now()}`,
      sender: 'system',
      body: `Meeting invite sent for ${slotLabel}`,
      channel,
      sentAt: new Date().toISOString(),
    }
  }
  return request<Message>(`/conversations/${conversationId}/meetings`, {
    method: 'POST',
    body: JSON.stringify({ slot: slotLabel, channel }),
  })
}

// GET /dashboard -> DashboardData
export async function getDashboard(): Promise<DashboardData> {
  if (USE_MOCK) {
    await wait(600)
    return clone(dashboardData)
  }
  return request<DashboardData>('/dashboard')
}

export interface WhatsAppAccountOut {
  id: string
  tenantId: string
  phoneNumberId: string
  wabaId: string
  displayPhone: string
  businessName: string
  defaultTemplate: string
  templateLang: string
  templateUseBodyParam: boolean
  hasToken: boolean
  active: boolean
}

export async function getWhatsAppAccounts(): Promise<WhatsAppAccountOut[]> {
  if (USE_MOCK) return []
  return request<WhatsAppAccountOut[]>('/whatsapp/accounts')
}

export async function connectWhatsAppAccount(payload: {
  phone_number_id: string
  access_token: string
  waba_id?: string
  display_phone?: string
  business_name?: string
  default_template?: string
  template_lang?: string
  template_use_body_param?: boolean
}): Promise<WhatsAppAccountOut> {
  return request<WhatsAppAccountOut>('/whatsapp/accounts', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function disconnectWhatsAppAccount(accountId: string): Promise<void> {
  await request<{ ok: boolean }>(`/whatsapp/accounts/${accountId}`, { method: 'DELETE' })
}
