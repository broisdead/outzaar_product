import { SlidersHorizontal } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import IcpInput from '../components/prospecting/IcpInput'
import IcpUnderstanding from '../components/prospecting/IcpUnderstanding'
import ProspectCard from '../components/prospecting/ProspectCard'
import ProspectDrawer from '../components/prospecting/ProspectDrawer'
import ProspectSkeleton from '../components/prospecting/ProspectSkeleton'
import ResultsToolbar, { type SortKey } from '../components/prospecting/ResultsToolbar'
import Button from '../components/ui/Button'
import EmptyState from '../components/ui/EmptyState'
import PageHeader from '../components/ui/PageHeader'
import { defaultIcpText } from '../data/icp'
import { analyzeIcp, getProspectLocations, getProspects, improveIcp, startConversation } from '../services/api'
import type { IcpProfile, Prospect } from '../types'

export default function ProspectingPage() {
  const [text, setText] = useState(defaultIcpText)
  const [profile, setProfile] = useState<IcpProfile | null>(null)
  const [analyzing, setAnalyzing] = useState(true)
  const [improving, setImproving] = useState(false)
  const [flash, setFlash] = useState(false)

  const [prospects, setProspects] = useState<Prospect[] | null>(null)
  const [searching, setSearching] = useState(true)
  const [stale, setStale] = useState(false)

  const [minScore, setMinScore] = useState(70)
  const [locationFilter, setLocationFilter] = useState('auto')
  const [locations, setLocations] = useState<string[]>([])
  const [sort, setSort] = useState<SortKey>('fit')

  const navigate = useNavigate()
  const [openId, setOpenId] = useState<string | null>(null)
  const [queued, setQueued] = useState<Set<string>>(new Set())
  const [startingOutreach, setStartingOutreach] = useState(false)
  const [outreachError, setOutreachError] = useState<string | null>(null)

  const resultsRef = useRef<HTMLElement>(null)

  // First load: fetch available locations, understand the default ICP, then run the first search.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const [locs, p] = await Promise.all([
        getProspectLocations().catch(() => []),
        analyzeIcp(defaultIcpText),
      ])
      if (cancelled) return
      setLocations(locs)
      setProfile(p)
      setAnalyzing(false)
      const found = await getProspects(p, defaultIcpText, {
        location: 'auto',
        minFitScore: 70,
      })
      if (cancelled) return
      setProspects(found)
      setSearching(false)
    })()
    return () => {
      cancelled = true
    }
  }, [])

  const pulse = () => {
    setFlash(true)
    window.setTimeout(() => setFlash(false), 900)
  }

  const handleAnalyze = async () => {
    if (!text.trim()) return
    setAnalyzing(true)
    const p = await analyzeIcp(text)
    setProfile(p)
    setAnalyzing(false)
    setStale(prospects !== null)
  }

  const handleImprove = async () => {
    setImproving(true)
    const res = await improveIcp(text)
    setText(res.text)
    setProfile(res.profile)
    setImproving(false)
    setStale(prospects !== null)
    pulse()
  }

  const runSearch = async (p: IcpProfile, icpText: string, loc = locationFilter, score = minScore) => {
    setSearching(true)
    setStale(false)
    window.setTimeout(
      () => resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
      60,
    )
    const found = await getProspects(p, icpText, { location: loc, minFitScore: score })
    setProspects(found)
    setSearching(false)
  }

  const handleFind = async () => {
    if (!profile) return
    await runSearch(profile, text)
  }

  const visible = useMemo(() => {
    const list = [...(prospects ?? [])]
    return list.sort((a, b) =>
      sort === 'fit' ? b.fitScore - a.fitScore : a.company.name.localeCompare(b.company.name),
    )
  }, [prospects, sort])

  const open = prospects?.find((p) => p.id === openId) ?? null
  const closeDrawer = useCallback(() => {
    setOpenId(null)
    setOutreachError(null)
  }, [])
  const handleStartOutreach = useCallback(
    async (prospect: Prospect) => {
      const phone = (prospect.company.phone ?? '').trim()
      if (!phone) {
        setOutreachError('No phone number on record for WhatsApp outreach.')
        return
      }
      setOutreachError(null)
      setStartingOutreach(true)
      try {
        const lead = prospect.decisionMakers[0]
        const conv = await startConversation({
          channel: 'whatsapp',
          address: phone,
          name: lead?.name || prospect.company.name,
          title: lead?.title || '',
          company: prospect.company.name,
          industry: prospect.company.industry,
          context: prospect.outreachAngle,
        })
        setQueued((prev) => {
          const next = new Set(prev)
          next.add(prospect.id)
          return next
        })
        navigate(`/conversations?c=${encodeURIComponent(conv.id)}`)
      } catch (err) {
        setOutreachError(err instanceof Error ? err.message : 'Could not start outreach conversation.')
      } finally {
        setStartingOutreach(false)
      }
    },
    [navigate],
  )

  return (
    <div className="mx-auto w-full max-w-[1120px] shrink-0 px-5 pb-16 pt-8 sm:px-8 lg:px-10 lg:pt-12">
      <PageHeader title="AI Prospecting" description="Tell OUTZAAR who you want to sell to." />

      <div className="mt-9 space-y-4">
        <IcpInput
          value={text}
          onChange={setText}
          onSubmit={handleAnalyze}
          busy={analyzing || improving}
          highlight={flash}
        />
        <IcpUnderstanding
          profile={profile}
          loading={analyzing}
          improving={improving}
          searching={searching}
          location={locationFilter}
          locations={locations}
          onLocationChange={(loc) => {
            setLocationFilter(loc)
            if (prospects !== null) setStale(true)
          }}
          minScore={minScore}
          onMinScoreChange={(score) => {
            setMinScore(score)
            if (prospects !== null) setStale(true)
          }}
          onImprove={handleImprove}
          onFind={handleFind}
        />
      </div>

      <section ref={resultsRef} className="mt-14 scroll-mt-8" aria-label="Prospects found">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h2 className="text-[22px] font-semibold tracking-[-0.02em] text-fg">Prospects found</h2>
          {!searching && prospects && (
            <p className="text-sm text-fg-muted">
              {visible.length} {visible.length === 1 ? 'company' : 'companies'} found
            </p>
          )}
        </div>

        {stale && !searching && (
          <p className="mt-3 rounded-xl border border-brand-blue/25 bg-brand-blue/[0.07] px-4 py-2.5 text-[13px] text-[#B4C2FF]">
            Your search criteria changed. Select Find Prospects to refresh these results.
          </p>
        )}

        {!searching && prospects && prospects.length > 0 && (
          <div className="mt-5">
            <ResultsToolbar sort={sort} onSort={setSort} />
          </div>
        )}

        <div className="mt-6">
          {searching ? (
            <div className="grid gap-4 lg:grid-cols-2" aria-busy aria-label="Searching for prospects">
              {[0, 1, 2, 3].map((i) => (
                <ProspectSkeleton key={i} />
              ))}
            </div>
          ) : visible.length === 0 ? (
            <EmptyState
              icon={<SlidersHorizontal size={20} />}
              title="No matching companies found"
              description="Try lowering the minimum fit score, switching to All locations, or adjusting your ICP description."
              action={
                profile ? (
                  <Button
                    onClick={() => {
                      setMinScore(50)
                      setLocationFilter('all')
                      void runSearch(profile, text, 'all', 50)
                    }}
                  >
                    Broaden search (All locations, score 50)
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {visible.map((p) => (
                <ProspectCard
                  key={p.id}
                  prospect={p}
                  queued={queued.has(p.id)}
                  onOpen={() => setOpenId(p.id)}
                />
              ))}
            </div>
          )}
        </div>
      </section>

      <ProspectDrawer
        prospect={open}
        queued={open ? queued.has(open.id) : false}
        starting={startingOutreach}
        error={outreachError}
        onClose={closeDrawer}
        onStartOutreach={handleStartOutreach}
      />
    </div>
  )
}
