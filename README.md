# QuickCheck — Live Grocery Price Aggregator & MCP Server

QuickCheck compares real-time quick-commerce grocery prices across **Blinkit**, **Zepto**, and **Swiggy Instamart**. It normalizes different pack sizes to **₹/100g**, **₹/100ml**, or **₹/pc**, clusters matching SKUs across platforms, and compares full grocery baskets for single-app vs. split-order savings.

It exposes both a **FastAPI REST API + React UI** and a **FastMCP Streamable HTTP / stdio server**, sharing a single cache and session runtime.

---

## Features

- **Unit-price normalization:** Parses `500 ml`, `1.5 ltr`, `2 x 500 ml`, `Pack of 4`, `280 g`, `500 g + 200 g free`, ranges, and dozens into comparable base units.
- **Cross-platform SKU matching:** Fuzzy clustering (`rapidfuzz`) with packaging/boilerplate stripping, sub-brand compatibility (`Coca-Cola` ↔ `Diet Coke` / `Coke Zero`), and strict flavor/diet conflict guards.
- **Real-Cost Basket Comparator:** Compares up to 20 items concurrently, modeling handling, delivery (free at ₹199+), and small-cart fees—plus Zepto Pass / Swiggy One waivers—to recommend **Cheapest Split Order** vs. **Single-App Checkout**.
- **Geobucket caching:** Shares cached platform results across nearby coordinates (in-memory by default, optional Redis via `REDIS_URL`).
- **Hybrid WAF session manager:** Uses `impit` for fast TLS-impersonated HTTP requests and mints/caches Zepto's `aws-waf-token` on demand via headless Edge/Chrome/Chromium (isolated on `ProactorEventLoop` on Windows so `uvicorn --reload` works cleanly).
- **Mounted MCP server (`/mcp/`):** Exposes `list_supported_platforms`, `compare_prices`, and `get_cheapest_basket` over Streamable HTTP or local stdio.

---

## Platform Status

| Platform | Live Mode | Notes |
| :--- | :--- | :--- |
| **Blinkit** | Active | Direct `impit` Firefox TLS profile against `/v1/layout/search` |
| **Zepto** | Active | One-time AWS WAF cookie mint via `WafSessionManager`, then fast `impit` calls (~200–500ms warm) |
| **Swiggy Instamart** | Active | Geo-scoped AWS WAF + location cookie bootstrap via `WafSessionManager`, then fast `impit` calls to `/api/instamart/search/v2` |

> **Network Note for Live Mode:** Blinkit (Cloudflare) and Zepto (AWS WAF / CloudFront) aggressively block cloud datacenter IPs (AWS, Azure, GCP) and shared VPN/WARP exits with `403`/`429`. Running QuickCheck **locally on a standard Indian residential or mobile connection** works out of the box. If running from outside India or on a cloud server, set `PROXY_URL` to an Indian residential proxy.

---

## Project Structure

```text
Quick_check/
├── backend/
│   ├── app/
│   │   ├── adapters/        # Blinkit, Zepto, Instamart adapters + mock fixtures
│   │   ├── api/             # FastAPI REST routes (/api/v1/health, /compare, /basket)
│   │   ├── core/            # Config, cache, impit HTTP client, WAF session manager
│   │   ├── mcp/             # FastMCP server mounted at /mcp/ (+ stdio entrypoint)
│   │   ├── schemas/         # Pydantic v2 models for products & baskets
│   │   └── services/        # Normalizer, SKU matcher, aggregator, basket comparator
│   ├── tests/               # Offline unit & API tests (34 tests)
│   ├── .env.example
│   └── pyproject.toml
├── frontend/                # React + Vite + Tailwind CSS v4 web UI
├── scripts/
│   └── test_mcp_live.py     # End-to-end Streamable HTTP MCP verification script
├── Dockerfile
└── docker-compose.yml       # Single-container app + Redis stack
```

---

## Prerequisites

Install these before starting:

1. **Git**
2. **Python 3.12+** and **[`uv`](https://docs.astral.sh/uv/getting-started/installation/)**
   - **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   - **macOS / Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh`
3. **Node.js 18+ (LTS) & npm** (for the React + Vite frontend)
4. **Chromium-based browser** (for Zepto's on-demand WAF cookie bootstrap):
   - **Windows:** Pre-installed **Microsoft Edge** or **Google Chrome** is auto-detected—no extra install required.
   - **macOS / Linux:** Uses installed Chrome if present; otherwise install Playwright's Chromium binary in Step 2 below.
5. *(Optional)* **Docker Desktop / Docker Engine** if you prefer running the full stack with Redis in one command.

---

## Local Setup (From Scratch)

### One-Command Dev Launcher (Windows PowerShell)

From the repository root, start both FastAPI (`:8000`) and Vite (`:5173`) in one terminal:

```powershell
.\dev.ps1 -Install          # First run: sync uv + npm dependencies and launch
.\dev.ps1 -Mode live        # Force live scraping across Blinkit, Zepto & Instamart
.\dev.ps1 -Mode mock        # Force offline mock fixtures
```

---

### 1. Clone the Repository

```bash
git clone https://github.com/ByteKnight009/Quick_Check.git
cd Quick_check
```

### 2. Configure & Start the Backend (FastAPI + FastMCP on `:8000`)

Create `backend/.env` from the example template:

**Windows (PowerShell):**
```powershell
cd backend
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cd backend
cp .env.example .env
```

Open `backend/.env` and pick your mode:

- **Mock mode (offline development / testing):** Keep the defaults (`ADAPTER_MODE=mock`).
- **Live mode (real Blinkit, Zepto & Instamart prices):** Update these lines in `backend/.env`:
  ```env
  ADAPTER_MODE=live
  ENABLED_PLATFORMS=["blinkit","zepto","instamart"]
  IMPIT_BROWSER_PROFILE=firefox
  ```

Install Python dependencies and start the server:

```bash
uv sync

# macOS / Linux only (or if neither Edge nor Chrome is installed):
uv run playwright install chromium

uv run uvicorn app.main:app --reload
```

Verify the backend is healthy by opening **`http://127.0.0.1:8000/api/v1/health`** (interactive Swagger docs are at **`http://127.0.0.1:8000/docs`**).

### 3. Start the Frontend (React + Vite on `:5173`)

Open a **second terminal** in the repository root:

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser. Vite automatically proxies `/api/*` requests to `http://127.0.0.1:8000`.

---

## Optional: Run with Docker Compose (App + Redis)

If you want Redis caching and the production-built frontend served directly from FastAPI on port `8000`:

1. Create `backend/.env` (see Step 2 above).
2. From the repository root, run:
   ```bash
   docker compose up --build
   ```
3. Open **`http://localhost:8000`**.

---

## Configuration Reference (`backend/.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `ADAPTER_MODE` | `mock` | `mock` for offline fixture data, `live` for real platform requests |
| `ENABLED_PLATFORMS` | `["blinkit","zepto","instamart"]` | JSON array of active adapters |
| `IMPIT_BROWSER_PROFILE` | `firefox` | TLS/HTTP2 impersonation profile (`firefox` is required for Blinkit) |
| `DEFAULT_LAT` / `DEFAULT_LON` | `12.9716` / `77.5946` | Fallback coordinates when client omits location (Bengaluru) |
| `DEFAULT_PINCODE` | `560001` | Fallback pincode |
| `REDIS_URL` | *(empty)* | Optional Redis URI (e.g., `redis://localhost:6379/0`); falls back to in-memory cache if unset |
| `CACHE_TTL_SECONDS` | `600` | Geobucket cache TTL in seconds (`30`–`86400`) |
| `GEO_BUCKET_DECIMALS` | `2` | Coordinate rounding precision for shared cache buckets |
| `PROXY_URL` | *(empty)* | Optional HTTP/SOCKS5 Indian residential proxy URL |
| `REQUEST_TIMEOUT_SECONDS` | `10.0` | Upstream HTTP timeout per request |
| `MAX_RETRIES` | `2` | Retry count for transient network / `429` / `5xx` errors |
| `ADAPTER_CONCURRENCY_LIMIT` | `3` | Max concurrent upstream requests per HTTP client |
| `CORS_ORIGINS` | `["http://localhost:5173", ...]` | Allowed frontend origins (JSON array) |

---

## Tests & Linting

All unit and API tests run fully offline using mock fixtures:

```bash
cd backend
uv run ruff check app tests
uv run python -m pytest -v
```

---

## MCP Integration

QuickCheck mounts a FastMCP Streamable HTTP server at `http://127.0.0.1:8000/mcp/` exposing:
- `list_supported_platforms`
- `compare_prices`
- `get_cheapest_basket`

### Verify a Running Server

With the backend running on `:8000`:

**Windows (PowerShell):**
```powershell
cd backend
uv run python ..\scripts\test_mcp_live.py
```

**macOS / Linux:**
```bash
cd backend
uv run python ../scripts/test_mcp_live.py
```

### Connect an MCP Client (VS Code, Cursor, Claude Desktop)

Add this to your client's MCP configuration:

```json
{
  "mcpServers": {
    "quickcheck": {
      "url": "[http://127.0.0.1:8000/mcp/](http://127.0.0.1:8000/mcp/)"
    }
  }
}
```

---

## Troubleshooting

- **`HTTP 403` / `HTTP 429` (`BotBlockedError`) in live mode:** Disconnect any VPN or Cloudflare WARP and run from a standard Indian residential/mobile IP, or configure an Indian residential `PROXY_URL` in `backend/.env`.
- **`Instamart: NotImplementedError`:** Set `ENABLED_PLATFORMS=["blinkit","zepto"]` in `backend/.env` and restart Uvicorn.
- **First Zepto search takes ~6–15 seconds:** Expected cold start while `WafSessionManager` launches headless Edge/Chrome to mint and cache `aws-waf-token`. Follow-up searches reuse the cached session (~200–500ms).
- **Playwright fails to launch a browser on Linux/macOS:** Run `uv run playwright install chromium` (and `uv run playwright install-deps chromium` on Linux).