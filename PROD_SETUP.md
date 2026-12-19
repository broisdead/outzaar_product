# OUTZAAR — Production Setup Checklist

Everything required to deploy and run OUTZAAR in production across Neon PostgreSQL, Supabase Auth, Gemini/Groq AI, and Meta WhatsApp Cloud API.

---

## 1. Neon PostgreSQL (Databases)

You need **two** Neon PostgreSQL connection strings (or one shared database, though separating them keeps scraped leads isolated from client/auth/messaging data):

1. **App & Messaging DB (`DATABASE_URL`)**
   - Stores `whatsapp_accounts`, `conversations`, `messages`, and `pending_statuses`.
   - Format:
     ```env
     DATABASE_URL=postgresql://USER:PASSWORD@HOST.neon.tech/outzaar?sslmode=require
     ```
2. **Discovery / Prospects DB (`DISCOVERY_DATABASE_URL`)**
   - Points to your externally scraped Neon database containing the `companies` table.
   - Format:
     ```env
     DISCOVERY_DATABASE_URL=postgresql://USER:PASSWORD@HOST.neon.tech/outzaar_discovery?sslmode=require
     ```
   - On backend startup, `Store` automatically enables `pg_trgm` (if permissions allow) and creates GIN full-text search, trigram, and `(city_norm, state_norm)` indexes on `companies`.

---

## 2. Supabase (Authentication & Multi-Tenancy)

Each signed-in user maps to an isolated `tenant_id` (their Supabase `sub` UUID, or `app_metadata.tenant_id` / `user_metadata.tenant_id` if you group multiple users under one organization).

1. Create a project at [supabase.com](https://supabase.com).
2. Go to **Project Settings → API** and copy:
   - **Project URL** (`https://<project-ref>.supabase.co`)
   - **Anon / Public Key**
   - **JWT Secret** (under *JWT Settings*)
3. Go to **Authentication → Providers → Email**:
   - Enable Email/Password sign-in.
   - Configure **Site URL** and **Redirect URLs** to your production frontend domain (e.g. `https://app.outzaar.com`).
4. Set in **root `.env` (Backend)**:
   ```env
   SUPABASE_URL=https://<project-ref>.supabase.co
   SUPABASE_ANON_KEY=<your-anon-key>
   SUPABASE_JWT_SECRET=<your-jwt-secret>
   ```
5. Set in **`frontend_web/.env` (Frontend)**:
   ```env
   VITE_USE_MOCK=false
   VITE_SUPABASE_URL=https://<project-ref>.supabase.co
   VITE_SUPABASE_ANON_KEY=<your-anon-key>
   ```
   *(If `frontend_web` and the backend are hosted on separate domains, also set `VITE_API_URL=https://api.outzaar.com/api`.)*

---

## 3. Token Encryption Key (Required for Client WhatsApp Tokens)

Client WhatsApp permanent tokens are encrypted at rest in `whatsapp_accounts.access_token` using Fernet symmetric encryption.

Generate a key:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Add it to **root `.env`**:
```env
TOKEN_ENCRYPTION_KEY=<generated-fernet-key>
```

---

## 4. AI Keys (Gemini Primary + Groq Fallback)

1. **Google Gemini API** ([aistudio.google.com](https://aistudio.google.com/apikey)):
   ```env
   GEMINI_API_KEY=<your-gemini-api-key>
   GEMINI_MODEL=gemini-2.5-flash
   GEMINI_EMBED_MODEL=text-embedding-004
   ```
2. **Groq API** ([console.groq.com](https://console.groq.com/keys)) — automatic fallback if Gemini errors or hits rate limits:
   ```env
   GROQ_API_KEY=<your-groq-api-key>
   GROQ_MODEL=llama-3.3-70b-versatile
   ```

---

## 5. Meta WhatsApp Cloud API Setup

OUTZAAR uses **one Meta App + one webhook URL** for the platform, while each client connects **their own** WhatsApp Business phone number on the **Client Setup** (`/onboarding`) page.

### A. Meta Developer App & Webhook (One-Time Platform Setup)
1. Go to [developers.facebook.com/apps](https://developers.facebook.com/apps) → **Create App** → **Business** → add the **WhatsApp** product.
2. In **App Settings → Basic**, copy the **App Secret** → set `WHATSAPP_APP_SECRET` in `.env`.
3. Create any random secret string for `WHATSAPP_VERIFY_TOKEN` in `.env`.
4. Deploy your backend behind **public HTTPS**, then in **WhatsApp → Configuration → Webhook**:
   - **Callback URL**: `https://<your-backend-domain>/api/webhooks/whatsapp`
   - **Verify Token**: exact value of `WHATSAPP_VERIFY_TOKEN`
   - Click **Verify and Save**, then **Subscribe** to the **`messages`** webhook field.
5. Set in **root `.env`**:
   ```env
   WHATSAPP_VERIFY_TOKEN=<your-verify-token>
   WHATSAPP_APP_SECRET=<your-meta-app-secret>
   WHATSAPP_API_VERSION=v23.0
   ```
   *(Optional fallback defaults if a single-tenant `.env` number is also used: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_DEFAULT_TEMPLATE`, `WHATSAPP_TEMPLATE_LANG=en_US`, `WHATSAPP_TEMPLATE_USE_BODY_PARAM=false`.)*
6. **For external clients (Live Mode)**:
   - Complete **Business Verification** in Meta Business Manager.
   - Submit Meta **App Review** for `whatsapp_business_messaging` and `whatsapp_business_management` (and switch the Meta App from Development to **Live** mode).

### B. Per-Client Onboarding (Inside OUTZAAR `/onboarding`)
For each client workspace:
1. In the client's Meta Business Manager, create a **System User** (Admin) and generate a **Permanent Token** with `whatsapp_business_messaging` and `whatsapp_business_management`.
2. Create and get approval for at least one **Message Template** (e.g. `outreach_intro_v1`) in Meta WhatsApp Manager — required for cold outbound messages before a prospect replies.
3. Have the client sign in to OUTZAAR, open **Client Setup** (`/onboarding`), and enter:
   - **Business / Brand Name** & **Display Phone Number**
   - **Phone Number ID** (from Meta *WhatsApp → API Setup*)
   - **WhatsApp Business Account ID (WABA)** *(optional)*
   - **Meta Permanent Access Token**
   - **Default Approved Template** + **Template Language** (e.g. `en_US`)
   - Check *"Pass outbound message text as the template's `{{1}}` body parameter"* if their template has a `{{1}}` variable.

---

## 6. Optional: Email Outbound & Inbound Webhook

If using email outreach alongside WhatsApp:
```env
EMAIL_WEBHOOK_SECRET=<random-secret>
SMTP_HOST=smtp.yourprovider.com
SMTP_PORT=587
SMTP_USER=<smtp-user>
SMTP_PASSWORD=<smtp-password>
SMTP_FROM=outreach@yourdomain.com
```

---

## 7. CORS, Build & Run in Production

1. **CORS (`CORS_ORIGINS` in root `.env`)**:
   ```env
   APP_ENV=production
   CORS_ORIGINS=https://app.outzaar.com
   ```
2. **Install & Build**:
   ```bash
   # Backend
   pip install -r requirements.txt
   uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

   # Frontend
   cd frontend_web
   npm ci
   npm run build
   # Serve frontend_web/dist via Vercel, Netlify, Cloudflare Pages, or Nginx (proxying /api -> backend:8000)
   ```

---

## 8. Post-Deploy Smoke Test Checklist

- [ ] `GET https://<backend>/api/health` returns `status: "ok"` and shows `gemini` / `groq` available.
- [ ] Sign up / sign in on the frontend via Supabase Auth.
- [ ] Open **AI Prospecting**, verify cities load from Neon `companies`, and run a search.
- [ ] Open **Client Setup** (`/onboarding`) and connect a WhatsApp `phone_number_id` + token + approved template.
- [ ] On **AI Prospecting**, click **Add to outreach** on a prospect with a phone number → opens **Conversations** (`/conversations?c=...`).
- [ ] Send a first template message and verify delivery status (`sent` → `delivered` → `read`) updates live via Meta webhook + SSE.
- [ ] Reply from the prospect's phone and confirm the inbound reply appears in **Conversations** and opens the 24-hour free-form reply window.
