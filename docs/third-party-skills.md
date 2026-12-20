# Open-source skills and data sources

These built-in skills were added from the open-source MCP ecosystem. Only
projects under MIT or Apache-2.0 were used. Each one was **rewritten** to
openGate's skill pattern (`skill.yaml` + `handler.py`, `core.skillkit`
charging, `ToolError` messages, SSRF guard for user URLs) rather than copied,
so no upstream source files are included. The projects below are credited
because their tool design was followed.

| Skill | Modelled on | License | Data source |
|---|---|---|---|
| `time_zones` | [modelcontextprotocol/servers `time`](https://github.com/modelcontextprotocol/servers/tree/main/src/time) | MIT | Python `zoneinfo` + `tzdata` (offline) |
| `calculator` | [githejie/mcp-server-calculator](https://github.com/githejie/mcp-server-calculator) | MIT | none (offline) |
| `arxiv` | [blazickjp/arxiv-mcp-server](https://github.com/blazickjp/arxiv-mcp-server) | Apache-2.0 | [arXiv API](https://info.arxiv.org/help/api/tou.html) (max 1 request / 3 s, enforced) |
| `hacker_news` | [erithwik/mcp-hn](https://github.com/erithwik/mcp-hn) | MIT | [HN Firebase API](https://github.com/HackerNews/API), [Algolia HN API](https://hn.algolia.com/api) |
| `rss_reader` | (written for openGate) | n/a | any public feed, fetched with `safe_fetch` |
| `public_holidays` | uses the [`holidays`](https://github.com/vacanza/holidays) library | MIT | bundled with the library (offline) |
| `dictionary` | (written for openGate) | n/a | [Wiktionary REST API](https://en.wiktionary.org/api/rest_v1/), content CC BY-SA (source link in every answer) |
| `weather` | (written for openGate) | n/a | [MET Norway Locationforecast](https://api.met.no/doc/TermsOfService) (CC BY 4.0, attribution in output); local time zone via [`tzfpy`](https://github.com/ringsaturn/tzfpy) (MIT) |
| `maps` | (written for openGate) | n/a | [OpenStreetMap Nominatim](https://operations.osmfoundation.org/policies/nominatim/) (ODbL; 1 request/s, cache and attribution enforced in `core/geo.py`) |
| `currency` | (written for openGate) | n/a | ECB reference rates via [Frankfurter](https://github.com/lineofflight/frankfurter) (MIT) |
| `web_search` | (written for openGate) | n/a | [Tavily](https://tavily.com) with each user's own API key (pasted on the Connections page) |
| `erpnext` | [yazelin/erpnext-mcp](https://github.com/yazelin/erpnext-mcp) (MIT, © 2025 Ching-Tech) and [rakeshgangwar/erpnext-mcp-server](https://github.com/rakeshgangwar/erpnext-mcp-server) (MIT, © 2025 Rakesh Gangwar) | MIT | the user's own ERPNext / Frappe site (REST API, user's API key + secret) |
| `odoo` | [erpipe-org/mcp-odoo](https://github.com/erpipe-org/mcp-odoo) (MIT, © 2025 Lê Anh Tuấn) and [rachmataditiya/odoo-rust-mcp](https://github.com/rachmataditiya/odoo-rust-mcp) (MIT, © 2026 Rachmat Aditiya) | MIT | the user's own Odoo database (external JSON-RPC API, user's login + API key) |

None of these need an operator API key or cost anything per call. Web search uses the user's own Tavily key (free tier: 1,000 searches a month). The ERPNext and Odoo organiser skills connect to each user's own server; see [organiser-skills.md](organiser-skills.md).

## Considered but not added

- Browser automation (Playwright / Puppeteer MCP servers): need a headless
  browser per call, too heavy for the gateway instance.
- Video/audio tools (ffmpeg-based): heavy CPU and large files.
- Brave Search, Exa, Perplexity, Firecrawl: need the operator's paid API key,
  or each user's own key (can be added like Tavily via `core/credentials.py`).
- GitHub, Slack, Notion servers: need per-user OAuth apps.
- AGPL/GPL or unlicensed servers: excluded by policy.
