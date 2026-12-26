# QuickCheck Live Bridge (Manifest V3 Extension)

Zero-proxy browser bridge for **QuickCheck**. Fetches live search JSON from **Blinkit**, **Zepto**, and **Swiggy Instamart** directly inside your browser (using your residential IP, session cookies, and `Sec-Fetch-*` DNR rules), then posts raw payloads to FastAPI at `POST /api/v1/ingest/compare` for unit-price normalization, SKU clustering, and shared backend cache warming.

## Capabilities

- **Web App Relay (`bridge_content.js`):** Auto-connects to `http://localhost:5173` (and `127.0.0.1:5173`) via `window.postMessage` so the React UI's **Single Item** and **Basket** tabs work with `Bridge: ON` and no manual Extension ID configuration.
- **Resilient Upstream Fetches (`background.js`):** Automatically refreshes AWS WAF cookies via a brief background tab on HTTP `202`, enforces an `8s` per-platform fetch timeout so one stalled store cannot hang the request, and reports Instamart application-layer `429` gates cleanly.
- **Toolbar Popup (`popup.html` / `popup.js`):** Run quick comparisons directly from the extension icon on any tab.

## Load Unpacked in Chrome, Brave, or Edge

1. Start QuickCheck (`.\dev.ps1 -Mode live` from the repo root, or run FastAPI on `http://127.0.0.1:8000` and Vite on `http://localhost:5173`).
2. Open `chrome://extensions`, `brave://extensions`, or `edge://extensions` and enable **Developer mode**.
3. Click **Load unpacked** and select this `extension/` folder.
4. Open `http://localhost:5173` in that browser and verify the **`Bridge v0.1.3: ON`** badge appears in the header (or click the toolbar icon to use the popup).
5. *(Optional)* Visit `blinkit.com`, `zepto.com`, and `swiggy.com/instamart` once in a normal tab if a store prompts for initial location/session cookies.