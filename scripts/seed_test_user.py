"""Create (or refresh) a non-admin test user with realistic sample data.

    .\\.venv\\Scripts\\python scripts\\seed_test_user.py [--email tester@example.com]

Reads SUPABASE_URL and SUPABASE_SERVICE_KEY from .env and needs the gateway
running (GATEWAY_URL, default http://127.0.0.1:8080) for the live tool calls.

What it does, safely re-runnable:
  * creates the auth user (email already confirmed), or resets its password;
    the password is TEST_USER_PASSWORD if set, else a random one;
  * switches on most skills and mints an API key (when it has no active one);
  * the first time only, adds ~30 days of past tool calls (execution_logs and
    request_logs) so Usage and the admin charts have something to show;
  * makes real MCP calls through the gateway with the key (successes, a
    failure and a call to a skill that is switched off).

Login details and the API key are written to test-user.local.json, which git
ignores. Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "test-user.local.json"

ENABLED_SKILLS = [
    "wikipedia",
    "web_summarizer",
    "data_tools",
    "pdf_reader",
    "youtube_transcript",
    "gst_invoice_processor",
    "lead_research_outreach",
]
# (skill, tool, credits) used for the synthetic history.
HISTORY_TOOLS = [
    ("wikipedia", "wikipedia_search", 1),
    ("wikipedia", "wikipedia_article", 1),
    ("web_summarizer", "fetch_clean_markdown", 1),
    ("data_tools", "csv_to_json", 0),
    ("data_tools", "json_query", 0),
    ("pdf_reader", "read_pdf", 2),
    ("youtube_transcript", "get_youtube_transcript", 1),
    ("gst_invoice_processor", "process_gst_invoice", 3),
    ("lead_research_outreach", "research_and_draft_outreach", 4),
]
START_CREDITS = 500


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", default="tester@example.com")
    parser.add_argument("--name", default="Test User")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    gateway = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8080").rstrip("/")
    if not url or not key:
        sys.exit("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env")

    saved = json.loads(OUT_FILE.read_text()) if OUT_FILE.exists() else {}
    password = os.environ.get("TEST_USER_PASSWORD") or saved.get("password") or secrets.token_urlsafe(12)

    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    with httpx.Client(base_url=url, headers=headers, timeout=30) as sb:
        user_id = upsert_auth_user(sb, args.email, password, args.name)
        print(f"auth user ready: {args.email}")

        # The signup trigger makes the profile; make sure it exists and is not an admin.
        sb.post(
            "/rest/v1/profiles",
            headers={"Prefer": "resolution=ignore-duplicates"},
            json={"id": user_id, "email": args.email},
        ).raise_for_status()

        rows = [{"user_id": user_id, "skill_slug": s, "is_enabled": True} for s in ENABLED_SKILLS]
        rows.append({"user_id": user_id, "skill_slug": "meeting_action_executor", "is_enabled": False})
        sb.post(
            "/rest/v1/user_skills?on_conflict=user_id,skill_slug",
            headers={"Prefer": "resolution=merge-duplicates"},
            json=rows,
        ).raise_for_status()
        print(f"skills on: {', '.join(ENABLED_SKILLS)}")

        api_key = saved.get("api_key") if saved.get("email") == args.email else None
        if api_key and not key_is_active(sb, api_key):
            api_key = None
        if not api_key:
            res = sb.post("/rest/v1/rpc/create_api_key", json={"p_user_id": user_id})
            res.raise_for_status()
            api_key = res.json()
            print("minted a new API key")

        OUT_FILE.write_text(
            json.dumps({"email": args.email, "password": password, "api_key": api_key, "user_id": user_id}, indent=2)
        )

        if has_history(sb, user_id):
            print("history already there, skipping")
        else:
            spent = add_history(sb, user_id)
            sb.patch(
                f"/rest/v1/profiles?id=eq.{user_id}", json={"credits": START_CREDITS - spent, "is_admin": False}
            ).raise_for_status()
            print(f"added 30 days of history ({spent} credits spent)")

    live_calls(gateway, api_key)
    print(f"done. Login details and API key are in {OUT_FILE.name}")


def upsert_auth_user(sb: httpx.Client, email: str, password: str, name: str) -> str:
    meta = {"full_name": name}
    page = 1
    while True:
        res = sb.get("/auth/v1/admin/users", params={"page": page, "per_page": 200})
        res.raise_for_status()
        users = res.json().get("users", [])
        for u in users:
            if (u.get("email") or "").lower() == email.lower():
                sb.put(
                    f"/auth/v1/admin/users/{u['id']}",
                    json={"password": password, "email_confirm": True, "user_metadata": meta},
                ).raise_for_status()
                return u["id"]
        if len(users) < 200:
            break
        page += 1
    res = sb.post(
        "/auth/v1/admin/users",
        json={"email": email, "password": password, "email_confirm": True, "user_metadata": meta},
    )
    res.raise_for_status()
    return res.json()["id"]


def key_is_active(sb: httpx.Client, api_key: str) -> bool:
    import hashlib

    digest = hashlib.sha256(api_key.encode()).hexdigest()
    res = sb.get("/rest/v1/api_keys", params={"key_hash": f"eq.{digest}", "is_active": "eq.true", "select": "id"})
    return res.is_success and bool(res.json())


def has_history(sb: httpx.Client, user_id: str) -> bool:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    res = sb.get(
        "/rest/v1/execution_logs",
        params={"user_id": f"eq.{user_id}", "created_at": f"lt.{cutoff}", "select": "id", "limit": "1"},
    )
    res.raise_for_status()
    return bool(res.json())


def add_history(sb: httpx.Client, user_id: str) -> int:
    rng = random.Random(42)
    now = datetime.now(timezone.utc)
    executions, requests, spent = [], [], 0
    for day in range(30, 0, -1):
        for _ in range(rng.choice([0, 1, 2, 3, 4, 5, 6])):
            when = now - timedelta(days=day, hours=rng.randint(0, 12), minutes=rng.randint(0, 59))
            skill, tool, cost = rng.choice(HISTORY_TOOLS)
            roll = rng.random()
            outcome = "ok" if roll < 0.86 else ("error" if roll < 0.96 else "timeout")
            charged = cost if outcome == "ok" else 0
            spent += charged
            ts = when.isoformat()
            executions.append(
                {
                    "user_id": user_id,
                    "skill_slug": skill,
                    "credits_used": charged,
                    "status": "success" if outcome == "ok" else outcome,
                    "created_at": ts,
                }
            )
            requests.append(
                {
                    "user_id": user_id,
                    "created_at": (when - timedelta(seconds=2)).isoformat(),
                    "rpc_method": "tools/list",
                    "http_status": 200,
                    "outcome": "ok",
                    "duration_ms": rng.randint(15, 80),
                }
            )
            requests.append(
                {
                    "user_id": user_id,
                    "created_at": ts,
                    "rpc_method": "tools/call",
                    "tool_name": tool,
                    "skill_slug": skill,
                    "http_status": 200,
                    "outcome": outcome,
                    "duration_ms": rng.randint(300, 9000) if outcome != "timeout" else 30000,
                    "error": None if outcome == "ok" else "sample failure (seeded test data)",
                }
            )
    # PostgREST bulk inserts need the same keys in every row.
    for r in requests:
        r.setdefault("tool_name", None)
        r.setdefault("skill_slug", None)
        r.setdefault("error", None)
    sb.post("/rest/v1/execution_logs", json=executions).raise_for_status()
    sb.post("/rest/v1/request_logs", json=requests).raise_for_status()
    return spent


def live_calls(gateway: str, api_key: str) -> None:
    calls = [
        ("tools/list", None),
        ("tools/call", {"name": "wikipedia_search", "arguments": {"query": "Model Context Protocol", "limit": 3}}),
        ("tools/call", {"name": "wikipedia_article", "arguments": {"title": "Goods and Services Tax (India)"}}),
        ("tools/call", {"name": "csv_to_json", "arguments": {"csv_text": "item,qty\npens,10\npaper,5"}}),
        ("tools/call", {"name": "json_query", "arguments": {"json_text": '{"items":[{"price":4},{"price":7}]}', "path": "items[*].price"}}),
        ("tools/call", {"name": "fetch_clean_markdown", "arguments": {"url": "https://example.com"}}),
        # A failure: not a PDF.
        ("tools/call", {"name": "read_pdf", "arguments": {"url": "https://example.com/missing.pdf"}}),
        # Denied: this skill is switched off for the test user.
        ("tools/call", {"name": "execute_meeting_followups", "arguments": {"transcript_text": "hi"}}),
    ]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=60) as client:
        for i, (method, params) in enumerate(calls, 1):
            body = {"jsonrpc": "2.0", "id": i, "method": method, **({"params": params} if params else {})}
            try:
                res = client.post(f"{gateway}/mcp", headers=headers, json=body)
            except httpx.HTTPError as exc:
                print(f"  gateway unreachable ({exc.__class__.__name__}); skipping live calls")
                return
            label = params["name"] if params else method
            failed = '"isError":true' in res.text.replace(" ", "") or '"error"' in res.text
            print(f"  {label}: HTTP {res.status_code}{' (failed as expected?)' if failed else ''}")


if __name__ == "__main__":
    main()
