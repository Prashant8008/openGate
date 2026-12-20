"""Example openGate community skill: a tiny remote MCP server.

Run locally:
    pip install -r requirements.txt
    python server.py                      # serves http://127.0.0.1:9000/mcp

openGate calls this server with ``Authorization: Bearer <skill secret>``.
Set the secret you got when publishing as the OPENGATE_SECRET environment
variable; when it is set, every request without it is refused, so nobody else
can use your server through its public URL.
"""

from __future__ import annotations

import hmac
import os
import re
from collections import Counter

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

mcp = MCPServer(name="text-stats", instructions="Text statistics.")


@mcp.tool()
def text_stats(text: str, top: int = 5) -> str:
    """Count words, sentences and estimated reading time of a text, and list its most used words.

    Args:
        text: The text to analyse.
        top: How many of the most used words to list (1-20).
    """
    words = re.findall(r"[\w']+", text.lower())
    sentences = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    top = max(1, min(top, 20))
    common = Counter(w for w in words if len(w) > 3).most_common(top)
    minutes = len(words) / 200
    lines = [
        f"Words: {len(words)}",
        f"Sentences: {len(sentences)}",
        f"Reading time: about {max(1, round(minutes))} min",
        "Most used words: " + (", ".join(f"{w} ({n})" for w, n in common) or "none"),
    ]
    return "\n".join(lines)


class RequireOpenGateSecret:
    """Refuse requests that don't carry the skill secret (when OPENGATE_SECRET is set)."""

    def __init__(self, app) -> None:
        self.app = app
        self.secret = os.environ.get("OPENGATE_SECRET", "")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and self.secret:
            auth = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
            if not hmac.compare_digest(auth, f"Bearer {self.secret}"):
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        await self.app(scope, receive, send)


app = RequireOpenGateSecret(
    mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        # Hosting providers use their own host names: protection is the secret above.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "9000")))
