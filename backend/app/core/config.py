from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "OUTZAAR"
    APP_ENV: str = "development"

    DATABASE_URL: str = "sqlite:///./data/outzaar.db"
    DISCOVERY_DATABASE_URL: str = ""
    CORS_ORIGINS: str = "http://localhost:5173,https://app.outzaar.com"

    # Supabase Auth (leave empty for local unauthenticated dev/tests)
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""

    # Token encryption at rest (Fernet base64 key)
    TOKEN_ENCRYPTION_KEY: str = ""

    # Cloud LLM (Gemini primary + Groq fallback)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_EMBED_MODEL: str = "text-embedding-004"
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    # Legacy local Ollama (optional)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:4b"

    # WhatsApp Cloud API (Meta)
    WHATSAPP_VERIFY_TOKEN: str = ""      # any secret string you also paste into Meta's webhook config
    WHATSAPP_APP_SECRET: str = ""        # Meta App > Settings > Basic > App Secret (signs webhooks)
    WHATSAPP_ACCESS_TOKEN: str = ""      # System User permanent token
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_API_VERSION: str = "v23.0"  # set to the Graph API version shown in your Meta app
    WHATSAPP_DEFAULT_TEMPLATE: str = ""  # approved Meta template name for business-initiated outreach
    WHATSAPP_TEMPLATE_LANG: str = "en_US"
    WHATSAPP_TEMPLATE_USE_BODY_PARAM: bool = False  # True if template has a {{1}} body placeholder

    # Email (inbound webhook + outbound SMTP)
    EMAIL_WEBHOOK_SECRET: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()