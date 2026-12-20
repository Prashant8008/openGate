# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

openGate gateway: a multi-tenant remote MCP server (Streamable HTTP, stateless) on FastAPI. Each user connects with one URL plus `Authorization: Bearer sk_live_...`; the gateway authenticates the key against Supabase, shows only the skills that user enabled, and meters credits per tool call. Deploy target is GCP Cloud Run (`Dockerfile`).

Uses the `mcp` SDK 2.x, where `FastMCP` is renamed `MCPServer` (`mcp.server.mcpserver`). Same API (`@mcp.tool()`, `streamable_http_app(stateless_http=True)`); don't "fix" imports back to `FastMCP`.

## Commands

Development happens on Windows (PowerShell); Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env   # fill SUPABASE_URL, SUPABASE_SERVICE_KEY, ENCRYPTION_KEY
.\.venv\Scripts\python -m uvicorn gateway:app --host 0.0.0.0 --port 8080 --reload
docker compose up --build     # gateway (hot reload) + Redis
```

Generate an `ENCRYPTION_KEY`: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

Database: run `schema.sql` in the Supabase SQL editor (idempotent, safe to re-run). Test users, enabling a skill and minting a key (`select public.create_api_key(<user id>)`) are in README.md section 1.

There is no test suite, linter config or CI yet. Manual testing is via `curl.exe` against `/health`, `/skills` and `/mcp` (README.md section 3; in PowerShell use `curl.exe`, not the `curl` alias, and send JSON-RPC bodies from files). Because the server is stateless, `tools/list` and `tools/call` work without `initialize` or a session id.

## Architecture

Request path for `/mcp` (all in `gateway.py`, backed by `core/`):

1. `TenantAuthMiddleware` (pure ASGI, so SSE streaming isn't buffered) extracts the bearer key, and `core/database.py` SHA-256 hashes it, looks up `api_keys` joined with `profiles`, `user_skills` and `oauth_connections` in one PostgREST query, decrypts OAuth tokens with Fernet, and builds an `AuthenticatedUser`. Failures are `GatewayAuthError` subclasses carrying the HTTP status (401 missing/invalid, 403 revoked, 402 zero credits, 503 DB not configured/unreachable) and are written as JSON directly from the middleware.
2. The user is stored in a `ContextVar` (`core/context.py`); tool code reads it via `get_current_user()`. This is what makes concurrent tenants on one instance safe.
3. `TenantMCPServer` (subclass of `MCPServer`) filters `list_tools` to the tenant's enabled skills and, on `call_tool`, enforces enablement, `required_oauth`, minimum balance (`credit_cost`) and `timeout_seconds` (anyio `fail_after`). Errors and timeouts are logged to `execution_logs` with 0 credits.
4. Credits are charged by the skill handler, not the gateway, by calling `deduct_credits(user_id, cost, slug)` only after success. That calls the `deduct_user_credits` RPC in `schema.sql`, which atomically decrements and inserts the `execution_logs` success row, then updates the in-request user snapshot and invalidates the Redis auth cache entry.

Other details that span files:

- The MCP app's route is appended directly to the FastAPI router (not mounted), so the endpoint is exactly `/mcp` with no redirect. The MCP session manager runs inside FastAPI's `lifespan`.
- Middleware order matters: CORS is added last so it runs first and answers preflights before auth.
- Redis is optional (`REDIS_URL`); it only caches the raw key lookup row for `AUTH_CACHE_TTL_SECONDS` (OAuth tokens stay encrypted in the cache). Redis failures degrade to no cache, never to errors.
- The gateway uses the Supabase service-role key, which bypasses RLS. The RLS policies in `schema.sql` exist for the future dashboard (users read their own data; only the service role can execute `deduct_user_credits`). New tables need matching RLS and grants there.
- API keys: plaintext is returned once by `create_api_key`; only the hash and a 12-char prefix are stored. Format is validated by `_API_KEY_PATTERN` in `core/database.py`.
- `MCP_ALLOWED_HOSTS` empty disables DNS-rebinding protection on purpose (Cloud Run hostnames aren't known ahead of time).

## Skills

`core/loader.py` auto-discovers every `skills/<slug>/` containing `skill.yaml` and `handler.py`:

- `skill.yaml` is validated by `SkillManifest` (`slug`, `name`, `category`, `description`, `credit_cost`, `required_oauth`, `timeout_seconds`). The folder name must equal `slug` (`^[a-z][a-z0-9_]{1,63}$`).
- `handler.py` must define `register_tools(mcp, get_current_user, deduct_credits)`. The `mcp` passed in is a `SkillRegistrar` proxy that records which tool names a skill registers; that mapping is how the gateway knows which skill owns a tool. Tool names must be globally unique across skills, and a skill must register at least one tool.
- Handlers are imported by file path as `opengate_skills.<slug>.handler`, so use absolute imports only. A skill that fails to load is logged and skipped (see `registry.errors`), never crashing the gateway.
- Handlers raise `mcp.server.mcpserver.exceptions.ToolError` for user-facing errors and must charge credits themselves on success. Use `core/skillkit.py` (`SkillInfo.from_handler(__file__)`, `require_user`, `charge`) instead of repeating that code; `skills/pdf_reader/handler.py` is a compact example.
- Any skill that downloads a user-supplied URL must use `core/http.py` `safe_fetch` (SSRF guard: public IPs only, re-checked on every redirect hop, size cap). Skills that only call one fixed host (Wikipedia, YouTube) validate their inputs so the host can't change. Skills that call a server whose address the user saved (ERPNext, Odoo) use `core/instance.py` `instance_request` (same public-IP check before every request, no redirects followed, 8 MB cap).
- Blocking libraries (pypdf, youtube-transcript-api) run via `anyio.to_thread.run_sync(..., abandon_on_cancel=True)` so the gateway's timeout still returns on time.
- AI-powered skills call Gemini only through `core/llm.py` `generate_structured(PydanticModel, contents)` (async, schema-validated, errors become `ToolError`). Let the model extract; do checks and arithmetic in plain Python (see `skills/gst_invoice_processor/gst.py`). Treat fetched web text as data in prompts.
- A skill's own helper modules must be loaded by file path like its handler (see `_load_gst_module` in `skills/gst_invoice_processor/handler.py`); `from .x import` does not work.
- Page-to-text conversion is `core/html.py` `html_to_markdown`. Don't try to bypass sites that block automated access (e.g. 403 from bot protection); fail with a clear message instead.
- Google OAuth lives in `core/oauth.py`: `/oauth/google/start|callback|disconnect` and `/oauth/connections` (dashboard calls them server-to-server with the user's Supabase access token; `state` is Fernet-encrypted with a 10-minute TTL; PKCE). Stored token = encrypted JSON `{access_token, refresh_token, expires_at, scope, email}`. Skills get a fresh token with `await google_access_token(user, [scopes])` and set `required_oauth: [google]`; never hand tokens to the AI client.
- Skills that act on a user's account must not invent recipients: only use addresses the user supplied or that appear in their input (see `meeting_action_executor`), and create drafts, not sends.
- Skills modelled on open-source MCP servers (MIT/Apache-2.0 only) are credited in `docs/third-party-skills.md`; add a row there when you add one.
- A new skill must also be enabled per user in `user_skills` (README.md section 1) before it shows in `tools/list`.

## Pasted API keys and payments

- `core/credentials.py`: services without OAuth where each user pastes their own key. `PROVIDERS` lists each provider's fields and format checks; `POST /credentials/{provider}` validates (Razorpay keys are checked with one API read) and stores the JSON Fernet-encrypted in `oauth_connections` under the provider name, so `required_oauth: [<provider>]` and the auth query work unchanged. `/oauth/connections` shows only a hint (`rzp_test_...a1b2`). Skills read keys with `user_credentials(user, provider)`. Providers with a `url` field (ERPNext, Odoo) have it normalised by `clean_instance_url` and are verified by signing in once before saving; Odoo's blank database is filled in at save time.
- `skills/razorpay`: acts on the user's own Razorpay account (amounts in rupees, sent in paise; ids regex-checked so the API path can't change). Customers are contacted only when `notify_customer` is true; invoices are drafts unless `issue_now`.
- `core/billing.py`: credit packs sold with openGate's own Razorpay keys (`RAZORPAY_KEY_ID/SECRET/WEBHOOK_SECRET`). Prices live in `PACKS` (gateway is the source of truth; the dashboard reads `/billing/packs`). Credits are added only by the `complete_credit_purchase` RPC (idempotent on `credit_purchases.status`), from either `/billing/verify` (signature + payment fetched from Razorpay, amount must match) or the signed webhook.

## Community skill hub

Users publish skills from public GitHub repos (`docs/community-skills.md`); each is a remote MCP server the creator hosts, never code run in the gateway.

- `core/github.py`: Connect GitHub (`/oauth/github/*`, no scopes, token stored encrypted in `oauth_connections` as `{access_token, login, id}`).
- `core/hub.py`: `opengate.yaml` manifest (`CommunityManifest`), publish/mine/secret/delete endpoints under `/hub`, admin review under `/admin/hub`, and `hub` (approved skills from `community_skills`, refreshed every 30 s). Publishing checks repo ownership, reads the manifest at the latest commit, lists the server's tools with the skill secret, and stores that snapshot; any change sends the skill back to `pending`. Users only ever see the approved tool snapshot.
- `gateway.py`: `TenantMCPServer.list_tools` adds `hub.tools_for(user)` (names `<slug>__<tool>`); `call_tool` routes them to `_call_community`, which checks enablement and credits, forwards with `anyio.fail_after`, and charges `deduct_credits` itself on success. The creator's server gets only arguments plus `Authorization: Bearer <skill secret>`, `X-OpenGate-Skill` and an HMAC'd anonymous `X-OpenGate-User`.
- Endpoints must be public https (`assert_public_host`) unless `HUB_ALLOW_PRIVATE_ENDPOINTS=true` (local testing only). Community slugs can't collide with built-in or planned skills.
- `community_skills` is written only by the gateway (service role); RLS lets users read approved/own rows without the `secret_encrypted` column. Writes use insert or update, not upsert (the secret is NOT NULL).
- Example creator server: `examples/community-skill/` (excluded from the Docker image).

## Conventions

- `.gitattributes` forces LF line endings (`* text=auto eol=lf`) for Linux container builds; keep shell/Docker files LF even when editing on Windows.
- `dashboard/` is the Next.js 16 user dashboard (see `dashboard/README.md`; read `dashboard/AGENTS.md` before editing: Next 16 APIs differ, e.g. `proxy.ts` instead of middleware, async `cookies()`/`params`). It talks to Supabase with the publishable key under RLS and reads skill cards from the gateway's `GET /skills` (manifest + `icon` + `tool_details`). It is excluded from the gateway Docker image.
- Admin panel: `dashboard/src/app/dashboard/admin/` (overview, users, skills catalog), shown only when `profiles.is_admin`. It reads through RLS admin policies and the `admin_stats` / `admin_users` / `admin_adjust_credits` RPCs (each checks `is_admin()`), never the service key. The gateway writes one `request_logs` row per `/mcp` request (middleware peeks the JSON-RPC body; `TenantMCPServer.call_tool` adds tool/skill/outcome via `note_request`). Admin catalog edits live in `skill_settings` and are applied by `core/catalog.py` over `skill.yaml` (`LoadedSkill.base_manifest` is the yaml, `manifest` the effective one; `SkillInfo.credit_cost` follows overrides). Gateway admin endpoints `/admin/catalog` and `/admin/catalog/refresh` take the dashboard user's Supabase token and check `is_admin`.
- Test hosting: `render.yaml` (gateway on Render, Docker, honours `$PORT`) + dashboard on Vercel with root directory `dashboard`. See README section 4.
- Not built yet: creator payouts, sandboxed community skills (Option B), async jobs.
- `.claude/launch.json` starts both servers (`gateway` on 8080, `dashboard` on 3000).
