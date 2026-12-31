# ProcurePrice AI — a GenAI procurement assistant

ProcurePrice AI is a GenAI project: an OpenAI tool-calling chat agent and AI negotiation briefs, grounded in a Memento MCP + Neo4j knowledge graph of supplier prices. It monitors supplier prices, keeps a history of price observations and negotiated benchmarks, and turns that history into procurement insights.

## Architecture

```mermaid
flowchart LR
    Browser[Browser dashboard] -->|HTTP API and static UI| API[FastAPI server]
    API -->|Discover and scan public product pages| FC[Firecrawl]
    API -->|Briefs and chat tool calls| LLM[OpenAI API]
    API -->|MCP tools| Memory[Memento MCP server]
    Memory --> Graph[(Neo4j graph database)]
    API -->|Serves| UI[static/index.html]
```

- **Web app:** `server.py` serves the dashboard and REST API, handles optional HTTP Basic authentication, runs scheduled scans, and coordinates chat/tool calls.
- **Procurement logic:** `procureprice.py` discovers and extracts product pricing with Firecrawl, stores observations and benchmarks through Memento, and prepares summaries with OpenAI.
- **Data:** Memento uses Neo4j to retain item, supplier, price-observation, and benchmark history. Docker Compose keeps the database private to the application network.
- **Frontend:** `static/index.html` is the dashboard. The API also serves it, or it can be hosted separately with CORS configured.
- **Local demo:** `PP_MEMORY=fake` uses a local JSON-backed stand-in and does not require Neo4j. Real scans still require Firecrawl; AI briefs and chat require OpenAI.

## Quick start (Docker)

Requirements: Docker Desktop and API keys for [Firecrawl](https://firecrawl.dev/) and [OpenAI](https://platform.openai.com/).

1. Copy `.env.example` to `.env` and add `FIRECRAWL_API_KEY` and `OPENAI_API_KEY`.
   - Windows Command Prompt: `copy .env.example .env`
   - macOS/Linux: `cp .env.example .env`
2. Start the app from this directory:

   ```sh
   docker compose up --build
   ```

3. Open [http://localhost:8000](http://localhost:8000).

Stop with `docker compose down`. The `neo4j-data` volume preserves history; `docker compose down -v` also deletes it.

For Windows, `START-WINDOWS.bat` guides you through setup and launches the stack. Use `STOP-WINDOWS.bat` to stop it.

## Demo without Docker

Python 3.10 or later is required. Install the dependencies, then run the server with the fake memory adapter:

```sh
python -m pip install -r requirements.txt
```

Windows Command Prompt:

```bat
set PP_MEMORY=fake
python -m uvicorn server:app --port 8000
```

macOS/Linux:

```sh
PP_MEMORY=fake python -m uvicorn server:app --port 8000
```

Open [http://localhost:8000](http://localhost:8000) and choose **Load demo data**. The app does not require API keys for this demo.

## Configuration

Use `.env.example` as the starting point. Keep `.env` out of source control.

| Variable | Purpose |
|---|---|
| `FIRECRAWL_API_KEY` | Required for catalog discovery and live price scans. |
| `OPENAI_API_KEY` | Enables AI-generated briefs and chat. |
| `PP_MODEL` | OpenAI model name; defaults to `gpt-4.1-mini`. |
| `APP_USERNAME`, `APP_PASSWORD` | Enables HTTP Basic authentication for the UI and API. Set a strong password before exposing the app publicly. |
| `SCAN_INTERVAL_HOURS` | Automatic scan interval; defaults to 24. Set to `0` to disable scheduled scans. |
| `CORS_ORIGINS` | Comma-separated origins for a separately hosted frontend. |
| `ALERT_WEBHOOK_URL` | Optional Slack-, Teams-, or Discord-compatible incoming webhook for price alerts. |
| `FIRECRAWL_API_URL` | Optional URL for a self-hosted Firecrawl service. |
| `NEO4J_PASSWORD`, `DOMAIN` | Required by the production Compose configuration; see deployment below. |

Without `APP_PASSWORD`, the app has no login protection. `/healthz` remains public for hosting health checks.

## Deploy with HTTPS

For a public deployment, use a server with Docker and a domain whose DNS points to that server. Set `FIRECRAWL_API_KEY`, `OPENAI_API_KEY`, a unique strong `APP_PASSWORD`, a unique `NEO4J_PASSWORD`, and `DOMAIN` in the server's `.env`. Then run:

```sh
docker compose -f docker-compose.prod.yml up -d --build
```

Caddy obtains and renews the HTTPS certificate. Only ports 80 and 443 are published; the app and Neo4j are not directly exposed. Back up the `neo4j-data` volume regularly.

To host only the frontend separately, serve the `static/` folder from any static host and configure `CORS_ORIGINS` on the backend with that origin. The backend must still be reachable over HTTPS.

## Security

- **Secrets stay server-side:** `OPENAI_API_KEY` and `FIRECRAWL_API_KEY` are read from the server environment (`.env`, gitignored; `.env.example` has empty placeholders only). No API key is sent to or stored in the frontend.
- **Login / access control:** set `APP_USERNAME` + a strong `APP_PASSWORD` before exposing the app publicly — then every page and API route (items, scans, chat, settings, export) requires HTTP Basic login; only `/healthz` stays open. Without `APP_PASSWORD` there is no login, and the local Docker Compose binds to `127.0.0.1` only. This is a single-user app (no per-user records), so there are no per-object permissions to bypass; unknown item names return 404.
- **Passwords:** there is no user database and no stored password to hash — the login password lives only in the server environment and is compared with `secrets.compare_digest`. Wrong-password attempts are slowed and locked out per address.
- **Server-side validation:** every endpoint validates types, lengths and ranges with Pydantic. Scan/discover URLs must be public http(s) addresses — private, loopback, link-local (including cloud metadata) and credential-bearing URLs are rejected, so the scraper cannot be pointed at internal services.
- **Rate limiting:** in-memory limits per client address, tighter (30/min) on the paid-API endpoints (chat, scan, discover, briefs) than on the rest of the API (300/min).
- **Injection:** the app builds no SQL and no Cypher strings. Neo4j is reached only through Memento MCP tools with structured arguments, so user input is never concatenated into a query.

## Tests

The application test script uses a fake memory store and local HTTP stubs; it does not need live API keys or Docker. Install `httpx` in addition to the application requirements, then run:

```sh
python -m pip install -r requirements.txt httpx
python tests/test_app.py
```

`smoke_test.py` checks connectivity to live services and should be run from the app container after starting Docker Compose:

```sh
docker compose exec app python smoke_test.py
```

## Repository layout

```text
server.py                 FastAPI app, API routes, authentication, and scan scheduling
procureprice.py           Scraping, price analysis, storage, and AI brief logic
static/                   Browser dashboard and frontend configuration
tests/                    Local application tests
Dockerfile                Container image for the app and Memento MCP
docker-compose.yml        Local app and Neo4j services
docker-compose.prod.yml   HTTPS production stack using Caddy
```
