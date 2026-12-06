# OUTZAAR — Frontend Architecture

React 18 + TypeScript + Vite + Tailwind CSS single-page app.

> **Status note:** `VITE_USE_MOCK=false` is enabled in `.env`. **AI Prospecting** (`/prospecting`) is live against the FastAPI backend. **Conversations** (`/conversations`) and **Dashboard** (`/dashboard`) still depend on backend endpoints that are not yet wired (`POST /api/conversations/{id}/analyze`, `POST /api/conversations/{id}/meetings`, `GET /api/dashboard`).

---

## 1. High-Level Architecture

```mermaid
flowchart LR
  UI["React Pages & Components"] --> API_JS["src/services/api.ts"]
  API_JS -->|"VITE_USE_MOCK=false (/api/*)"| PROXY["Vite Dev Proxy (vite.config.ts)"]
  PROXY -->|"http://localhost:8000/api/*"| BE["FastAPI Backend"]
  API_JS -.->|"VITE_USE_MOCK=true (fallback)"| MOCK["src/data/* (Static Mocks)"]
```

### Connected vs. Pending Routes

```mermaid
flowchart TD
  APP["App.tsx (AppShell)"] --> P["/prospecting (ProspectingPage.tsx)"]
  APP --> C["/conversations (ConversationsPage.tsx)"]
  APP --> D["/dashboard (DashboardPage.tsx)"]

  P -->|"Live"| BE_P["/api/icp/analyze, /api/icp/improve, /api/prospects/locations, /api/prospects/search"]
  C -->|"Partial"| BE_C["/api/conversations (live) | /analyze & /meetings (pending)"]
  D -->|"Pending"| BE_D["/api/dashboard (not yet implemented)"]
```

---

## 2. How AI Prospecting Connects

1. **Mount**: `ProspectingPage.tsx` calls `getProspectLocations()` (`GET /api/prospects/locations`) and `analyzeIcp(defaultIcpText)` (`POST /api/icp/analyze`), then runs the initial `getProspects(...)` (`POST /api/prospects/search`).
2. **ICP Understanding & Pre-Search Controls**: `IcpUnderstanding.tsx` displays the parsed `IcpProfile` (`industry`, `location`, `companySize`, `potentialNeed`, `decisionMakers`, `buyingSignals`) along with pre-search **Location** and **Min fit score** controls.
3. **Improve ICP**: Clicking **Improve ICP** calls `POST /api/icp/improve` and updates both the text box and `IcpProfile`.
4. **Search & Inspect**: Clicking **Find Prospects** sends `{ icp, icp_text, location, min_fit_score }` to `POST /api/prospects/search`. Results render as `ProspectCard` items (sorted by `Best fit` or `Name` via `ResultsToolbar.tsx`), and clicking a card opens `ProspectDrawer.tsx`.

---

## 3. Directory Map

```text
frontend_web/
├── .env                       # VITE_USE_MOCK=false (points to live backend)
├── vite.config.ts             # Proxies /api/* -> http://localhost:8000/api/*
└── src/
    ├── App.tsx                # Router (/prospecting, /conversations, /dashboard)
    ├── types/index.ts         # Shared TypeScript domain interfaces
    ├── services/api.ts        # Single API boundary for all pages
    ├── data/                  # Default ICP examples + legacy mock datasets
    ├── pages/
    │   ├── ProspectingPage.tsx
    │   ├── ConversationsPage.tsx
    │   └── DashboardPage.tsx
    └── components/
        ├── layout/            # AppShell, Sidebar, MobileNav, AgentStatus
        ├── ui/                # Button, Badge, Drawer, Dialog, Segmented, ScoreRing
        ├── prospecting/       # IcpInput, IcpUnderstanding, ResultsToolbar, ProspectCard, ProspectDrawer
        ├── conversations/     # Conversation list, thread, AI panel, BookMeetingDialog
        └── dashboard/         # Metrics, pipeline funnel, activity feed
```

---

## 4. Running & Building

From `outzaar_product/frontend_web/`:

```powershell
npm install
npm run dev          # http://localhost:5173 (proxies /api -> localhost:8000)
npx vite build       # Production bundle -> dist/
```
