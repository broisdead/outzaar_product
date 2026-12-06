# OUTZAAR — Backend Architecture

FastAPI backend for OUTZAAR. Currently operates in **single-client mode** with two SQLite databases and local **Ollama** for ICP interpretation.

> **Status note:** AI Prospecting (`/api/icp/*`, `/api/prospects/*`) is live and wired to the frontend. Conversations (`/api/conversations/*`, `/api/webhooks/*`) has working persistence and SMTP/WhatsApp delivery, while conversation AI analysis, meeting booking, and dashboard stats endpoints are pending.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
  FE["Frontend (Vite + React)"] -->|"/api/*"| API["FastAPI App (app/main.py)"]

  subgraph API_Routes["API Routers (/api)"]
    DIS_R["discovery/api.py (/icp/*, /prospects/*, /discovery/*)"]
    CONV_R["routes/conversations.py (/conversations/*)"]
    WH_R["routes/webhooks.py (/webhooks/whatsapp, /webhooks/email)"]
    HLT_R["routes/health.py (/health, /ollama)"]
    AI_R["routes/ai.py (/ai/chat)"]
  end

  API --> API_Routes

  DIS_R --> SE["search_engine.py (TF-IDF + Rules)"]
  DIS_R --> ENG["discovery/engine.py (Scrapers / Providers)"]
  SE --> LLM["services/llm_provider.py (OllamaProvider)"]
  LLM --> OLL["Local Ollama (http://localhost:11434)"]

  SE --> DDB[("outzaar_discovery.db (SQLite)")]
  ENG --> DDB

  CONV_R --> MSG["services/messaging_service.py"]
  WH_R --> MSG
  MSG --> OUT["services/outbound.py (SMTP / WhatsApp)"]
  MSG --> MDB[("data/outzaar.db (SQLite)")]
```

---

## 2. How Prospecting Works Right Now

```mermaid
sequenceDiagram
  participant U as Frontend (ProspectingPage)
  participant R as discovery/api.py
  participant SE as search_engine.py
  participant L as llm_provider.py (Ollama)
  participant DB as outzaar_discovery.db

  U->>R: POST /api/icp/analyze {text}
  R->>SE: analyze_icp_profile(text)
  SE->>L: generate_json (fallback to regex/rules if offline)
  L-->>SE: industry, location, size, keywords
  SE-->>U: IcpProfile

  U->>R: POST /api/prospects/search {icp, icp_text, location, min_fit_score}
  R->>SE: search_prospects_db(...)
  SE->>DB: ensure_seed_companies() + list_companies()
  SE->>SE: Filter (completeness, location, industry)
  SE->>SE: Rank (45% industry + 30% TF-IDF + 15% location + 10% size)
  SE-->>U: Prospect[] (fitScore >= min_fit_score)
```

---

## 3. Directory Map

```text
backend/
├── app/
│   ├── main.py                  # FastAPI entrypoint, startup DB init, router mounting
│   ├── core/
│   │   ├── config.py            # Pydantic Settings (.env)
│   │   └── database.py          # SQLAlchemy engine/session for data/outzaar.db
│   ├── api/routes/
│   │   ├── health.py            # GET /api/health, GET /api/ollama
│   │   ├── ai.py                # POST /api/ai/chat (raw Ollama chat)
│   │   ├── conversations.py     # Conversation CRUD + outbound message queueing
│   │   └── webhooks.py          # Inbound Meta WhatsApp & Email webhooks
│   ├── models/messaging.py      # SQLAlchemy models: Conversation, Message, PendingStatus
│   ├── schemas/ai.py            # AIMessageRequest schema
│   ├── services/
│   │   ├── llm_provider.py      # Swappable LLMProvider protocol + OllamaProvider
│   │   ├── ollama_service.py    # Legacy Ollama helper used by /api/ai/chat & health
│   │   ├── messaging_service.py # Threading, idempotency, status updates
│   │   ├── outbound.py          # Background retry delivery (SMTP / WhatsApp)
│   │   ├── email_service.py     # SMTP send + inbound webhook parser
│   │   └── whatsapp_service.py  # Meta Cloud API send + webhook processor
│   └── discovery/
│       ├── api.py               # /icp/*, /prospects/*, and /discovery/* routes
│       ├── search_engine.py     # ICP analysis/improvement + DB-first hybrid search
│       ├── seed.py              # Idempotent seed companies for outzaar_discovery.db
│       ├── store.py             # SQLite Store (outzaar_discovery.db)
│       ├── icp.py               # IcpSpec + deterministic fallback_interpret()
│       ├── geo.py               # Indian city/state canonicalization & aliases
│       ├── normalize.py         # Domain/name normalization & deduplication
│       ├── engine.py            # Multi-provider web discovery orchestrator (future)
│       └── providers/           # Apollo, SerpAPI, Brave, Google CSE, DDG, Directories
└── tests/
    ├── test_discovery.py
    ├── test_discovery_filter.py
    └── test_prospect_search.py  # Unit + FastAPI TestClient tests for DB search & ICP
```

---

## 4. Databases

| Database | Engine | Purpose | Key Tables |
|----------|--------|---------|------------|
| `outzaar_discovery.db` | stdlib `sqlite3` (WAL) | Company catalog & discovery runs | `companies`, `company_sources`, `discovery_runs`, `discovery_queries`, `raw_results` |
| `data/outzaar.db` | SQLAlchemy (`sqlite`) | Outreach threads & messages | `conversations`, `messages`, `pending_statuses` |

---

## 5. Running & Testing

From `outzaar_product/`:

```powershell
# Start API server
uvicorn backend.app.main:app --reload --port 8000

# Run all backend tests
pytest backend/tests -q
```

### Key Environment Variables (`.env`)
* `OLLAMA_BASE_URL` (default `http://localhost:11434`)
* `OLLAMA_MODEL` (auto-resolves to installed model, e.g. `llama3.2:1b`)
* `DISCOVERY_DB_PATH` (default `outzaar_discovery.db`)
* `DATABASE_URL` (default `sqlite:///./data/outzaar.db`)
