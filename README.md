# QuickCheck — Live Grocery Price Aggregator & MCP Server

QuickCheck compares real-time quick-commerce grocery prices across **Blinkit** and **Zepto** (with Swiggy Instamart adapter scaffolding ready), normalizing different pack sizes to **`₹/100g`**, **`₹/100ml`**, or **`₹/pc`**, grouping matching SKUs across platforms, and comparing full grocery baskets for single-app vs. split-order savings.

It exposes both a **REST API + React UI** and a **FastMCP Streamable HTTP / stdio server** sharing one cache and session runtime.

## Features

- **Unit-price normalization:** Parses `500 ml`, `1.5 ltr`, `2 x 500 ml`, `Pack of 4, 280 g`, `500 g + 200 g free`, ranges, and dozens into comparable base units.
- **Cross-platform SKU matching:** Fuzzy clustering (`rapidfuzz`) with packaging/boilerplate stripping, sub-brand compatibility (`Coca-Cola` ↔ `Diet Coke` / `Coke Zero`), and strict flavor/diet conflict guards.
- **Basket Comparator:** Compares up to 20 items concurrently, showing **Cheapest Split Order** vs. **Single-App Checkout** totals and missing-item warnings.
- **Geobucket caching:** Shares cached platform results across nearby coordinates (in-memory by default, optional Redis via `REDIS_URL`).
- **Hybrid WAF session manager:** Uses `impit` for fast TLS-impersonated HTTP requests and mints/caches Zepto's `aws-waf-token` on demand via headless Edge/Chrome (isolated on `ProactorEventLoop` on Windows so `uvicorn --reload` works cleanly).
- **Mounted MCP server (`/mcp/`):** Exposes `list_supported_platforms`, `compare_prices`, and `get_cheapest_basket` over Streamable HTTP or local `stdio`.

## Platform Status

| Platform | Live Mode | Notes |
| --- | --- | --- |
| **Blinkit** | Active | Direct `impit` Firefox TLS profile against `/v1/layout/search` |
| **Zepto** | Active | One-time AWS WAF cookie mint via `WafSessionManager`, then fast `impit` calls (~200–500ms warm) |
| **Swiggy Instamart** | Mock / Pending | Application-layer `statusCode: 429` anti-bot gate on anonymous web search |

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
│   └── pyproject.toml
├── frontend/                # React + Vite + Tailwind CSS v4 web UI
└── scripts/
    └── test_mcp_live.py     # End-to-end Streamable HTTP MCP verification script
```

## Quick Start

### 1. Backend (FastAPI + FastMCP on `:8000`)

```powershell
cd backend
cp .env.example .env   # Set ADAPTER_MODE=live and ENABLED_PLATFORMS=["blinkit","zepto"] for live prices
uv sync
uv run uvicorn app.main:app --reload
```

### 2. Frontend (React + Vite on `:5173`)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (Vite proxies `/api/*` to `http://127.0.0.1:8000`).

### 3. Tests & Lint

```powershell
cd backend
uv run ruff check app tests
uv run python -m pytest -v
```

### 4. MCP Integration

Verify a running server:

```powershell
cd backend
uv run python ..\scripts\test_mcp_live.py
```

Connect an MCP client (VS Code, Cursor, Claude Desktop):

```json
{
  "mcpServers": {
    "quickcheck": {
      "url": "http://127.0.0.1:8000/mcp/"
    }
  }
}
```
