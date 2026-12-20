# openGate dashboard

Next.js 16 (App Router) + Supabase Auth. Users sign up, switch skills on and off,
create and revoke API keys, and see credits and usage.

| Page | What it does |
|---|---|
| `/login` | Log in / create account (`?mode=signup`). New accounts get 100 credits (DB trigger). |
| `/dashboard` | A card per skill: icon, description, cost, tools (expandable), on/off switch |
| `/dashboard/keys` | Create a key (shown once), revoke keys, MCP connection details |
| `/dashboard/usage` | Balance, 30-day stats, calls by skill, recent calls |
| `/dashboard/connections` | Google / GitHub (coming soon) |
| `/dashboard/billing` | Credit packs (placeholders until payments) |
| `/dashboard/admin` | Admins only (`profiles.is_admin`): users, MCP traffic, skills catalog editor |

Skill cards come from the gateway's `GET /skills` (each `skill.yaml`, including its
`icon`), so a new skill folder appears here with no frontend change. Everything else is
read and written directly in Supabase with the publishable key; Row Level Security in
`../schema.sql` limits each user to their own rows.

## Run locally (PowerShell)

```powershell
Copy-Item .env.example .env.local   # fill in the Supabase URL + publishable key
npm install
npm run dev                         # http://localhost:3000
```

The gateway must be running on `GATEWAY_URL` (default `http://127.0.0.1:8080`) for the
skill cards to load.

Notes:
- Next.js 16: auth redirects live in `src/proxy.ts` (formerly `middleware.ts`).
- If the gateway uses Redis, switching skills or revoking keys takes effect after
  `AUTH_CACHE_TTL_SECONDS`.
