# openGate gateway

Multi-tenant remote MCP gateway: one MCP URL + one API key per user. The gateway
authenticates the key against Supabase, shows each user only the skills they
enabled, and charges credits per tool call.

| Endpoint | Purpose |
|---|---|
| `POST /mcp` | MCP Streamable HTTP (stateless). Needs `Authorization: Bearer sk_live_...` |
| `GET /health` | Cloud Run health check |
| `GET /skills` | Loaded `skill.yaml` manifests (for the dashboard) |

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
-- enable the sample skill and mint an API key (copy the returned sk_live_... now; only its hash is stored)
insert into public.user_skills (user_id, skill_slug)
select id, 'web_summarizer' from public.profiles where email = 'you@example.com'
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

## 4. Deploy to Cloud Run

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
