# openGate

This repo holds the **gateway** (this folder, Python) and the **dashboard** (`dashboard/`, Next.js; see `dashboard/README.md`).

## Gateway

Multi-tenant remote MCP gateway: one MCP URL + one API key per user. The gateway
authenticates the key against Supabase, shows each user only the skills they
enabled, and charges credits per tool call.

| Endpoint | Purpose |
|---|---|
| `POST /mcp` | MCP Streamable HTTP (stateless). Needs `Authorization: Bearer sk_live_...` |
| `GET /health` | Cloud Run health check |
| `GET /skills` | Loaded `skill.yaml` manifests (for the dashboard) |

## Skills

| Skill (slug) | Tools | Credits per call |
|---|---|---|
| `web_summarizer` | `fetch_clean_markdown` | 1 |
| `pdf_reader` | `read_pdf` (text page by page, 50 pages per call) | 2 |
| `youtube_transcript` | `get_youtube_transcript` | 1 |
| `wikipedia` | `wikipedia_search`, `wikipedia_article` | 1 |
| `data_tools` | `csv_to_json`, `json_to_csv`, `json_query` | 0 (free, still logged) |
| `gst_invoice_processor` | `process_gst_invoice` (AI reads PDF/image; Python checks GSTIN checksum, tax type, totals) | 3 |
| `lead_research_outreach` | `research_and_draft_outreach` (website research + fit rating + cold email + WhatsApp drafts) | 4 |
| `meeting_action_executor` | `execute_meeting_followups` (transcript → action items, Calendar events, Gmail draft; needs Google connected) | 5 |
| `razorpay` | `razorpay_create_payment_link`, `razorpay_payment_link_status`, `razorpay_get_payment`, `razorpay_list_payments`, `razorpay_create_invoice` (user's own Razorpay keys, pasted on Connections) | 1 |

The last two need `GEMINI_API_KEY` in `.env` (use a paid-tier key in production; free-tier
prompts may be used by Google). Without it they fail cleanly and charge nothing.

Failed calls are never charged. `youtube_transcript` works from home/office IPs; YouTube
blocks many cloud IPs, so on Cloud Run it may need a proxy.

Responses: `401` missing/unknown key, `403` revoked key, `402` no credits, `503` database unreachable.

> Uses `mcp` SDK 2.x, where `FastMCP` is now called `MCPServer` (same API: `@mcp.tool()`,
> `streamable_http_app(stateless_http=True)`).

## 1. Database (Supabase)

Open **Supabase → SQL Editor → New query**, paste `schema.sql`, click **Run**. Or with psql
(connection string from **Project Settings → Database**):

```powershell
psql "postgresql://postgres.<project-ref>:<db-password>@aws-0-<region>.pooler.supabase.com:5432/postgres" -v ON_ERROR_STOP=1 -f schema.sql
```

Create a test user in **Authentication → Users → Add user** (a profile with 100 credits is
created automatically), then in the SQL editor:

```sql
-- enable all skills and mint an API key (copy the returned sk_live_... now; only its hash is stored)
insert into public.user_skills (user_id, skill_slug)
select p.id, s.slug from public.profiles p
cross join (values ('web_summarizer'), ('pdf_reader'), ('youtube_transcript'), ('wikipedia'), ('data_tools')) as s(slug)
where p.email = 'you@example.com'
on conflict do nothing;

select public.create_api_key(id) from public.profiles where email = 'you@example.com';
```

## 2. Run locally (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env   # then fill in SUPABASE_URL, SUPABASE_SERVICE_KEY, ENCRYPTION_KEY
.\.venv\Scripts\python -m uvicorn gateway:app --host 0.0.0.0 --port 8080 --reload
```

Or with Docker (gateway + Redis): `docker compose up --build`

## 3. Test /mcp with curl (PowerShell; use `curl.exe`, not the `curl` alias)

```powershell
$KEY = "sk_live_paste_your_key_here"
curl.exe -s http://localhost:8080/health
curl.exe -s http://localhost:8080/skills
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}' | Set-Content -Encoding ascii init.json
'{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | Set-Content -Encoding ascii list.json
'{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"fetch_clean_markdown","arguments":{"url":"https://example.com"}}}' | Set-Content -Encoding ascii call.json
curl.exe -s -N http://localhost:8080/mcp -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" --data-binary "@init.json"
curl.exe -s -N http://localhost:8080/mcp -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" --data-binary "@list.json"
curl.exe -s -N http://localhost:8080/mcp -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" --data-binary "@call.json"
```

The server is stateless, so `tools/list` and `tools/call` work without a session id.
Each successful `fetch_clean_markdown` call costs 1 credit and adds an `execution_logs` row.

To use it from an MCP client (Claude, Cursor, Inspector), add a remote server with URL
`http://localhost:8080/mcp` and header `Authorization: Bearer sk_live_...`.

## Connect Google (OAuth)

1. Google Cloud Console: enable **Gmail API** and **Google Calendar API**; OAuth consent screen
   (External, Testing, add yourself as a test user); Credentials → OAuth client ID → Web application
   with redirect URI `<PUBLIC_BASE_URL>/oauth/google/callback` (locally `http://localhost:8080/oauth/google/callback`).
2. Put `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` in `.env` (plus `PUBLIC_BASE_URL`, `DASHBOARD_URL` when deployed).
3. Dashboard → Connections → Connect Google. Tokens are stored Fernet-encrypted in
   `oauth_connections` and refreshed automatically; Disconnect revokes them at Google.

Scopes: `openid email`, `calendar.events`, `gmail.compose` (drafts). Before public launch Google
requires app verification (Gmail compose is a restricted scope); in Testing mode up to 100 listed
test users can connect.

## Razorpay

Two separate uses:

**1. The `razorpay` skill (users' own accounts).** Each user pastes their own Key Id and Key
Secret on Dashboard → Connections. The gateway checks them with one Razorpay API read, then stores
them Fernet-encrypted in `oauth_connections` (provider `razorpay`) via `core/credentials.py`
(`POST /credentials/razorpay`, `POST /credentials/razorpay/disconnect`). Test keys (`rzp_test_`)
work and touch no real money. Customers are notified only when `notify_customer` is true, and
invoices are drafts unless `issue_now` is true.

**2. Buying credits (openGate's own account).** Billing page → Buy opens Razorpay Checkout.
`core/billing.py`: `GET /billing/packs`, `POST /billing/order` (price set by the gateway),
`POST /billing/verify` (HMAC signature + payment fetched from Razorpay), and
`POST /billing/razorpay/webhook` (`payment.captured`, `order.paid`; signed with the webhook
secret). Both paths call the `complete_credit_purchase` RPC, which adds credits once per order.
Setup:

1. Run the latest `schema.sql` (adds `credit_purchases` and `complete_credit_purchase`).
2. Razorpay Dashboard (Test Mode) → Account & Settings → API Keys → Generate Test Key.
3. Account & Settings → Webhooks → Add: URL `<PUBLIC_BASE_URL>/billing/razorpay/webhook`, a secret
   you make up, events `payment.captured` and `order.paid`.
4. Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` on the gateway.
   The dashboard needs nothing extra (it gets the public key id with each order).
5. Test: pay with UPI id `success@razorpay` or a Razorpay test card. For real money, complete
   Razorpay KYC, switch to Live Mode and replace all three values with live ones.

## Admin panel

`/dashboard/admin` in the dashboard (visible only to admins):

- **Overview**: total / new / active users, MCP requests per day (failed in red), sign-ups per day,
  traffic by skill (calls, errors, latency, credits), requests by MCP method, latest failures.
- **Users**: every account with last request, 30-day requests, keys, skills on and credits; add or
  remove credits for testers.
- **Skills catalog**: rename, re-describe, re-price, change icon/category or switch a skill off for
  everyone (stored in `skill_settings`, applied by the gateway within 30 s, immediately after a save);
  add new skills as "Coming soon" until their code is pushed.

Make yourself an admin once (SQL editor), after running the latest `schema.sql`:

```sql
update public.profiles set is_admin = true where email = 'you@example.com';
```

Traffic comes from `request_logs`, one row per `/mcp` request written by the gateway. Admin data is
read with the user's own session through RLS policies and `admin_*` RPCs that check `is_admin()`;
the service key never reaches the browser.

## Community skill hub

Any user can publish their own skill from a public GitHub repo, and after an admin approves it every
user can switch it on. Community skills are MCP servers their creators host; the gateway forwards
calls to them and never runs their code. Full guide (creators and admin setup):
[docs/community-skills.md](docs/community-skills.md). Example server: `examples/community-skill/`.

Setup: run the latest `schema.sql`, create a GitHub OAuth app with callback
`<PUBLIC_BASE_URL>/oauth/github/callback`, and set `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` on the
gateway. Review happens in **Admin → Community**.

## 4. Deploy for testing: Render (gateway) + Vercel (dashboard)

`render.yaml` deploys the gateway's Dockerfile on Render's free plan (it sleeps after ~15 minutes
idle, so the first request then takes about a minute). The dashboard goes on Vercel with
**Root Directory** `dashboard`. Gateway env vars: `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
`ENCRYPTION_KEY`, `GEMINI_API_KEY`, `PUBLIC_BASE_URL` (the Render URL), `DASHBOARD_URL` and
`CORS_ALLOW_ORIGINS` (the Vercel URL). Dashboard env vars: `NEXT_PUBLIC_SUPABASE_URL`,
`NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `GATEWAY_URL` (Render URL) and `NEXT_PUBLIC_MCP_URL`
(Render URL + `/mcp`). In Supabase → Authentication → URL Configuration set the Site URL to the
Vercel URL and add `https://<vercel-app>/auth/callback` to the redirect URLs.

## 5. Deploy to Cloud Run

```powershell
gcloud run deploy opengate-gateway --source . --region asia-south1 --allow-unauthenticated --set-env-vars "SUPABASE_URL=...,SUPABASE_SERVICE_KEY=...,ENCRYPTION_KEY=..."
```

(Prefer Secret Manager for the keys: `--set-secrets SUPABASE_SERVICE_KEY=supabase-service-key:latest,...`.)

## Adding a skill

Create `skills/<slug>/skill.yaml` (`slug`, `name`, `category`, `description`, `credit_cost`,
`required_oauth`, `timeout_seconds`) and `skills/<slug>/handler.py` with
`register_tools(mcp, get_current_user, deduct_credits)`. The folder name must equal the slug.
The gateway enforces enablement, required OAuth connections, minimum balance and the timeout;
the handler charges credits with `await deduct_credits(user.user_id, cost, slug)` on success.

Helpers in `core/`: `core.skillkit.SkillInfo` reads the manifest, checks the skill is enabled
(`SKILL.require_user(get_current_user)`) and charges after success (`await SKILL.charge(deduct_credits, user)`).
Any skill that downloads a user-supplied URL must use `core.http.safe_fetch` (public IPs only,
every redirect re-checked, size-capped). See `skills/pdf_reader/handler.py` for a short example.
