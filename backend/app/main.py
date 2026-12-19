from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.core.config import settings
from backend.app.core.database import init_db

from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.ai import router as ai_router
from backend.app.api.routes.conversations import router as conversations_router
from backend.app.api.routes.dashboard import router as dashboard_router
from backend.app.api.routes.events import router as events_router
from backend.app.api.routes.webhooks import router as webhooks_router
from backend.app.api.routes.whatsapp_accounts import router as whatsapp_accounts_router

from backend.app.discovery import init_discovery
from backend.app.discovery.api import router as discovery_router

# Import models so their tables are registered before init_db() runs.
from backend.app.models import messaging as _messaging_models  # noqa: F401


app = FastAPI(
    title=settings.APP_NAME,
    description="AI-powered B2B outbound sales platform",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():

    # Create database tables
    init_db()

    # Initialize discovery database store (DB-only; scraping runs externally)
    init_discovery()


@app.get("/")
def root():

    return {
        "product": "OUTZAAR",
        "description": "AI-powered B2B outbound sales platform",
        "status": "running",
    }


app.include_router(
    health_router,
    prefix="/api",
    tags=["System"],
)


app.include_router(
    ai_router,
    prefix="/api/ai",
    tags=["AI"],
)


app.include_router(
    discovery_router,
    prefix="/api",
    tags=["Discovery"],
)


app.include_router(
    conversations_router,
    prefix="/api",
    tags=["Conversations"],
)


app.include_router(
    webhooks_router,
    prefix="/api",
    tags=["Webhooks"],
)


app.include_router(
    events_router,
    prefix="/api",
    tags=["Events"],
)


app.include_router(
    whatsapp_accounts_router,
    prefix="/api",
    tags=["WhatsApp Accounts"],
)


app.include_router(
    dashboard_router,
    prefix="/api",
    tags=["Dashboard"],
)