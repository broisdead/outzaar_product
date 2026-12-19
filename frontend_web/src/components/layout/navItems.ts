import { LayoutGrid, MessageSquare, Radar, Settings } from 'lucide-react'

export const navItems = [
  { to: '/prospecting', label: 'AI Prospecting', icon: Radar },
  { to: '/conversations', label: 'Conversations', icon: MessageSquare },
  { to: '/dashboard', label: 'Dashboard', icon: LayoutGrid },
  { to: '/onboarding', label: 'Client Setup', icon: Settings },
]
