# QuickCheck Live Bridge (Manifest V3 Extension)

Fetches live search JSON from Blinkit, Zepto, and Swiggy Instamart directly inside your browser (using your real residential IP and cookies), then posts the raw payloads to your FastAPI backend at POST /api/v1/ingest/compare for unit-price normalization and SKU clustering.

## Load Unpacked in Chrome or Edge

1. Start your QuickCheck backend (run .\dev.ps1 from the repo root, or uvicorn on http://127.0.0.1:8000).
2. Open chrome://extensions (Chrome) or edge://extensions (Edge) and enable Developer Mode.
3. Click "Load unpacked" and select this extension/ folder.
4. Optional: visit blinkit.com, zepto.com, and swiggy.com/instamart once in a normal tab so their session/location cookies exist, then click the QuickCheck Bridge toolbar icon and search.