# Community skills: publish your own skill on openGate

openGate has a community hub. Any user can publish a skill from a GitHub repo, and once an admin
approves it, every other user can switch it on and use it from their AI client through the same
openGate URL and API key they already use.

A community skill is **a small MCP server that you host**. openGate never runs your code. It shows
your skill in the catalog, checks the user's key and credits, forwards each tool call to your server,
and passes your answer back.

```
AI client ──(user's sk_live key)──> openGate gateway ──(your skill secret)──> your MCP server
                                     checks key, enablement,
                                     credits, timeout; charges
                                     credits after success
```

## What your server receives

- The tool name and the arguments the AI client sent.
- `Authorization: Bearer <your skill secret>`: proves the call comes from openGate.
- `X-OpenGate-Skill: <your slug>`.
- `X-OpenGate-User: <id>`: a stable anonymous id for the user (the same user always gets the same id
  for your skill, but it can't be linked to their account or to other skills).

It never receives the user's API key, email, connected accounts (Google, GitHub) or any openGate
secret. Treat it like any public API: validate inputs and don't trust them.

## Publish in 5 steps

### 1. Build an MCP server

Any language works, as long as it speaks MCP over **Streamable HTTP** (the standard remote transport).
Copy [`examples/community-skill`](../examples/community-skill) for a ready Python version:

```powershell
cd examples\community-skill
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python server.py    # http://127.0.0.1:9000/mcp
```

Rules for tools:

- 1 to 20 tools. Names: letters, digits, `_` or `-`, up to 60 characters, starting with a letter.
- Every tool needs a clear description (up to 2000 characters). It's what AI clients read to decide
  when to call it, and what the reviewer checks.
- Input schema up to 20 KB. Results: text and images (text is cut after 200,000 characters).
- Answer within your `timeout_seconds` (at most 120 s).

### 2. Host it on a public https URL

For example Render, Railway, Fly.io, Google Cloud Run or a Cloudflare Worker. The URL must be
`https://` and reach a public address (openGate refuses private and local addresses). Deploy it the
first time **without** `OPENGATE_SECRET` set.

### 3. Add `opengate.yaml` to the root of your repo

The repo must be **public** and **owned by you** (your GitHub account, or an org where you're an admin).

```yaml
slug: text_stats            # unique id: lowercase letters, digits, _ (2-64 chars, starts with a letter)
name: Text Stats            # shown on the skill card
category: data              # e.g. data, research, marketing, finance, productivity
description: Counts words, sentences and reading time for any text.
icon: puzzle                # optional, default puzzle
credit_cost: 1              # credits charged per successful call, 0-1000 (default 1)
timeout_seconds: 20         # 1-120 (default 30)
endpoint: https://text-stats.onrender.com/mcp
```

Your tools appear to users as `<slug>__<tool>`, for example `text_stats__text_stats`. The slug can't
be one that a built-in skill or another creator already uses.

### 4. Publish from the dashboard

1. **Connections → Connect GitHub.** openGate asks only for your public profile and public data.
2. **Publish**, choose the repo, press **Publish**. openGate reads `opengate.yaml` at the latest commit,
   calls your server to list its tools, and saves the skill as **Waiting for review**.
3. The first time, it shows your **skill secret** once. Copy it.

### 5. Lock your server with the secret

Set `OPENGATE_SECRET=<your secret>` on your host and redeploy. The example server then refuses any
request without it, so only openGate can use your server. Lost it? Press **New secret** on the
Publish page (the old one stops working at once).

## Review and approval

An admin sees your skill under **Admin → Community** with its repo, commit, server URL, price and
every tool exactly as AI clients will see it (name, description, input schema). They can:

- **Approve**: it shows up under *Community skills* on every user's Skills page.
- **Reject**: with a note telling you what to change. Fix it and publish again.
- **Turn off**: hides it from everyone at once (for example if the server misbehaves).

Updating: push your changes, then press Publish again. If anything users see changed (name,
description, price, timeout, server URL or tools), the skill goes back to review and is hidden until
approved again. If nothing changed, it stays live. Users always get the approved tool descriptions,
not whatever your server lists later.

**Remove** on the Publish page deletes the skill for everyone.

## Credits and earnings

Users pay your `credit_cost` per successful call (failed calls and timeouts are free). Every charge
is logged in `execution_logs` under your slug, which is what the planned creator revenue share
(about 70/30) will be calculated from. Payouts aren't built yet.

## Rules reviewers check

- The tool does what its description says, and the description doesn't try to instruct the AI to do
  anything beyond using the tool (no "ignore previous instructions", no asking for secrets).
- It doesn't ask users for passwords, API keys or payment details.
- It doesn't send email, post, buy or delete things on someone's behalf without that being the clear,
  stated purpose of the tool.
- The price is fair for what it does.

## For admins: setup

1. **Database:** run the latest `schema.sql` in the Supabase SQL editor (safe to re-run). It adds the
   `community_skills` table.
2. **GitHub OAuth app:** github.com → Settings → Developer settings → OAuth Apps → New OAuth App.
   - Homepage URL: your dashboard URL (locally `http://localhost:3000`).
   - Authorization callback URL: `<PUBLIC_BASE_URL>/oauth/github/callback`
     (locally `http://localhost:8080/oauth/github/callback`, on Render `https://<gateway>.onrender.com/oauth/github/callback`).
   - Create it, then **Generate a new client secret**.
3. **Gateway env:** `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` (in `.env` locally, and in Render's
   Environment tab when deployed). `ENCRYPTION_KEY` must be set too (it encrypts tokens and skill secrets).
4. **Local testing only:** `HUB_ALLOW_PRIVATE_ENDPOINTS=true` lets you publish a server on
   `http://localhost`. Never set it on a deployed gateway.

How it works in code: `core/hub.py` (publish API, admin review API, in-memory registry of approved
skills, call forwarding), `core/github.py` (Connect GitHub), `gateway.py` (`TenantMCPServer` lists
and routes community tools), dashboard pages `dashboard/publish`, `dashboard/admin/community`.

## Not built yet

- Option B: openGate running creator code itself in a sandbox, so creators don't need to host anything.
- Private repos, payouts, usage stats for creators, user ratings.
