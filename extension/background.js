const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const ZEPTO_APP_VERSION = "18.3.11";
const ZEPTO_STORE_TTL_MS = 30 * 60 * 1000;
const WAF_REFRESH_COOLDOWN_MS = 30 * 1000;
const FETCH_TIMEOUT_MS = 8000;
const INGEST_TIMEOUT_MS = 10000;
const PLATFORM_TASK_TIMEOUT_MS = 18000;

function withHardTimeout(promise, timeoutMs, label) {
  let timer;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(
      () => reject(new Error(label + " timed out after " + Math.round(timeoutMs / 1000) + "s")),
      timeoutMs
    );
  });
  return Promise.race([promise, timeoutPromise]).finally(() => clearTimeout(timer));
}

async function fetchWithTimeout(url, options = {}, timeoutMs = FETCH_TIMEOUT_MS, label = "Request") {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error(`${label} timed out after ${Math.round(timeoutMs / 1000)}s`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

const wafInFlight = new Map();
const wafLastRefresh = new Map();

class WafChallengeError extends Error {
  constructor(message) {
    super(message);
    this.name = "WafChallengeError";
  }
}

async function parseJsonOrWaf(resp, label, siteHint) {
  if (resp.status === 202 || resp.headers.get("x-amzn-waf-action")) {
    throw new WafChallengeError(
      `${label} WAF challenge (HTTP 202) - open ${siteHint} briefly to refresh cookie`
    );
  }
  if (!resp.ok) {
    throw new Error(`${label} HTTP ${resp.status}`);
  }
  const raw = await withHardTimeout(resp.text(), FETCH_TIMEOUT_MS, label + " body");
  if (!raw.trim()) {
    throw new WafChallengeError(
      `${label} returned empty body (WAF cookie expired) - open ${siteHint} briefly`
    );
  }
  return JSON.parse(raw);
}

async function refreshWafCookie(platform, url) {
  const existing = wafInFlight.get(platform);
  if (existing) return existing;

  const last = wafLastRefresh.get(platform) || 0;
  if (Date.now() - last < WAF_REFRESH_COOLDOWN_MS) {
    return false;
  }

  const job = (async () => {
    wafLastRefresh.set(platform, Date.now());
    let tabId = null;
    try {
      const tab = await chrome.tabs.create({ url, active: false });
      tabId = tab?.id ?? null;
      if (tabId === null) return false;

      await new Promise((resolve) => {
        const timeout = setTimeout(() => {
          chrome.tabs.onUpdated.removeListener(onUpdated);
          resolve();
        }, 7000);

        function onUpdated(id, info) {
          if (id === tabId && info.status === "complete") {
            clearTimeout(timeout);
            chrome.tabs.onUpdated.removeListener(onUpdated);
            resolve();
          }
        }
        chrome.tabs.onUpdated.addListener(onUpdated);
      });

      // Give AWS WAF challenge.js time to complete and set aws-waf-token
      await new Promise((r) => setTimeout(r, 2500));
      return true;
    } catch {
      return false;
    } finally {
      if (tabId !== null) {
        chrome.tabs.remove(tabId).catch(() => {});
      }
      wafInFlight.delete(platform);
    }
  })();

  wafInFlight.set(platform, job);
  return job;
}

async function withWafRetry(platform, bootstrapUrl, fn) {
  try {
    return await fn();
  } catch (err) {
    if (err instanceof WafChallengeError || err?.isWafGate) {
      const refreshed = await refreshWafCookie(platform, bootstrapUrl);
      if (refreshed) {
        return await fn();
      }
    }
    throw err;
  }
}

async function fetchBlinkit(query, lat, lon) {
  const t0 = performance.now();
  const url = `https://blinkit.com/v1/layout/search?q=${encodeURIComponent(query)}&search_type=type_to_search`;
  const resp = await fetchWithTimeout(
    url,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "app_client": "consumer_web",
        "lat": String(lat),
        "lon": String(lon),
      },
      body: JSON.stringify({}),
    },
    FETCH_TIMEOUT_MS,
    "Blinkit"
  );
  if (!resp.ok) {
    throw new Error(`Blinkit HTTP ${resp.status}`);
  }
  const payload = await withHardTimeout(resp.json(), FETCH_TIMEOUT_MS, "Blinkit body");
  return {
    platform: "blinkit",
    payload,
    latency_ms: Math.round(performance.now() - t0),
  };
}

async function getZeptoIds() {
  const saved = await chrome.storage.local.get(["zeptoDeviceId", "zeptoSessionId"]);
  const deviceId = saved.zeptoDeviceId || crypto.randomUUID();
  const sessionId = saved.zeptoSessionId || crypto.randomUUID();
  if (!saved.zeptoDeviceId || !saved.zeptoSessionId) {
    await chrome.storage.local.set({ zeptoDeviceId: deviceId, zeptoSessionId: sessionId });
  }
  return { deviceId, sessionId };
}

function buildZeptoHeaders({ deviceId, sessionId }, store = null) {
  const reqId = crypto.randomUUID();
  const headers = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-IN,en;q=0.9",
    "app_sub_platform": "WEB",
    "app_version": ZEPTO_APP_VERSION,
    "appversion": ZEPTO_APP_VERSION,
    "auth_from_cookie": "true",
    "auth_revamp_flow": "v2",
    "device_id": deviceId,
    "deviceid": deviceId,
    "marketplace_type": "SUPER_SAVER",
    "platform": "WEB",
    "request_id": reqId,
    "requestid": reqId,
    "session_id": sessionId,
    "sessionid": sessionId,
    "source": "DIRECT",
    "tenant": "ZEPTO",
    "x-without-bearer": "true",
  };

  if (store?.storeId) {
    const allIds = [store.storeId, ...(store.secondaryStoreIds || [])];
    const etas = Object.fromEntries(allIds.map((id) => [id, -1]));
    headers["store_id"] = store.storeId;
    headers["storeid"] = store.storeId;
    headers["store_ids"] = allIds.join(",");
    headers["store_etas"] = JSON.stringify(etas);
  }
  return headers;
}

async function resolveZeptoStore(lat, lon, ids) {
  const bucket = `${Number(lat).toFixed(2)},${Number(lon).toFixed(2)}`;
  const cacheKey = `zeptoStore:${bucket}`;
  const cachedWrap = await chrome.storage.local.get([cacheKey]);
  const cached = cachedWrap[cacheKey];
  if (cached && cached.expiresAt > Date.now() && cached.storeId) {
    return cached;
  }

  const params = new URLSearchParams({
    latitude: String(lat),
    longitude: String(lon),
    page_type: "HOME",
    version: "v2",
    show_new_eta_banner: "true",
    page_size: "3",
    enforce_platform_type: "DESKTOP",
  });

  const resp = await fetchWithTimeout(
    `https://bff-gateway.zepto.com/lms/api/v2/get_page?${params}`,
    {
      method: "GET",
      credentials: "include",
      headers: buildZeptoHeaders(ids),
    },
    FETCH_TIMEOUT_MS,
    "Zepto store lookup"
  );
  const data = await parseJsonOrWaf(resp, "Zepto store lookup", "zepto.com");

  const ssr = data?.storeServiceableResponse;
  if (!ssr || !ssr.serviceable || !ssr.storeId) {
    throw new Error("Zepto unserviceable at this location");
  }

  const secondaryStoreIds = Array.isArray(ssr.secondaryStoreIds)
    ? ssr.secondaryStoreIds.map((s) => String(s).trim()).filter(Boolean)
    : [];

  const store = {
    storeId: String(ssr.storeId).trim(),
    secondaryStoreIds,
    expiresAt: Date.now() + ZEPTO_STORE_TTL_MS,
  };
  await chrome.storage.local.set({ [cacheKey]: store });
  return store;
}

async function fetchZeptoOnce(query, lat, lon) {
  const t0 = performance.now();
  const ids = await getZeptoIds();
  const store = await resolveZeptoStore(lat, lon, ids);

  const params = new URLSearchParams({
    query,
    mode: "SHOW_ALL_RESULTS",
    pageNumber: "0",
  });

  const resp = await fetchWithTimeout(
    `https://bff-gateway.zepto.com/search-federator-service/api/v1/search?${params}`,
    {
      method: "GET",
      credentials: "include",
      headers: buildZeptoHeaders(ids, store),
    },
    FETCH_TIMEOUT_MS,
    "Zepto search"
  );
  const payload = await parseJsonOrWaf(resp, "Zepto search", "zepto.com");
  return {
    platform: "zepto",
    payload,
    store_id: store.storeId,
    latency_ms: Math.round(performance.now() - t0),
  };
}

function hasZeptoProducts(payload) {
  if (!payload || typeof payload !== "object") return false;
  if (Number(payload.pageProductCount || 0) > 0) return true;
  const layout = payload.layout;
  if (!Array.isArray(layout) || layout.length === 0) return false;
  return JSON.stringify(layout).includes('"productResponse"');
}

function fetchZepto(query, lat, lon) {
  return withWafRetry("zepto", "https://www.zepto.com/", async () => {
    const first = await fetchZeptoOnce(query, lat, lon);
    if (!first.payload?.algoliaTimeOut && hasZeptoProducts(first.payload)) {
      return first;
    }
    // Fast empty/timed-out Zepto response: wait briefly, refresh store cache, and retry once
    await new Promise((r) => setTimeout(r, 450));
    try {
      const second = await fetchZeptoOnce(query, lat, lon);
      if (hasZeptoProducts(second.payload)) return second;
      return first;
    } catch {
      return first;
    }
  });
}

async function fetchInstamartOnce(query) {
  const t0 = performance.now();
  const url =
    "https://www.swiggy.com/api/instamart/search/v2?offset=0&ageConsent=false&voiceSearchTrackingId=&storeId=&primaryStoreId=&secondaryStoreId=";
  const resp = await fetchWithTimeout(
    url,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Accept": "*/*",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        facets: [],
        sortAttribute: "",
        query,
        search_results_offset: "0",
        page_type: "INSTAMART_SEARCH_PAGE",
        is_pre_search_tag: false,
      }),
    },
    FETCH_TIMEOUT_MS,
    "Instamart"
  );
  const payload = await parseJsonOrWaf(resp, "Instamart", "swiggy.com/instamart");
  const status = payload?.statusCode ?? payload?.data?.statusCode;
  if (status === 429 || status === 403) {
    const err = new Error(`Instamart gate (statusCode ${status}) - rate-limited or blocked`);
    err.statusCode = status;
    err.isWafGate = true;
    throw err;
  }
  if (!payload?.data || typeof payload.data !== "object") {
    throw new Error("Instamart returned no data object (check Swiggy location cookie)");
  }
  return {
    platform: "instamart",
    payload,
    latency_ms: Math.round(performance.now() - t0),
  };
}

function fetchInstamart(query) {
  let didBackoff = false;
  return withWafRetry("instamart", "https://www.swiggy.com/instamart", async () => {
    try {
      return await fetchInstamartOnce(query);
    } catch (err) {
      if (!didBackoff && err?.statusCode === 429) {
        didBackoff = true;
        await new Promise((r) => setTimeout(r, 1200 + Math.floor(Math.random() * 400)));
        return await fetchInstamartOnce(query);
      }
      throw err;
    }
  });
}

function waitForTabComplete(tabId, timeoutMs = 4500) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(onUpdated);
      resolve();
    }, timeoutMs);

    function onUpdated(id, info) {
      if (id === tabId && info.status === "complete") {
        clearTimeout(timer);
        chrome.tabs.onUpdated.removeListener(onUpdated);
        resolve();
      }
    }
    chrome.tabs.onUpdated.addListener(onUpdated);

    chrome.tabs.get(tabId).then((t) => {
      if (t?.status === "complete") {
        clearTimeout(timer);
        chrome.tabs.onUpdated.removeListener(onUpdated);
        resolve();
      }
    }).catch(() => {});
  });
}

async function runBbFetchInTab(tabId, query, retryOn403 = false) {
  const injected = await withHardTimeout(
    chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      args: [query, retryOn403],
      func: async (q, shouldRetry) => {
        if (!location.hostname.endsWith("bigbasket.com")) {
          return { ok: false, error: `Unexpected BigBasket tab host: ${location.hostname}` };
        }
        const url = `/listing-svc/v2/products?type=ps&slug=${encodeURIComponent(q)}&page=1&bucket_id=99`;
        const runOnce = async () => {
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort(), 5000);
          try {
            const resp = await fetch(url, {
              method: "GET",
              credentials: "same-origin",
              signal: controller.signal,
            });
            const text = await resp.text();
            return { status: resp.status, text };
          } finally {
            clearTimeout(timer);
          }
        };

        try {
          let out = await runOnce();
          if (shouldRetry && (out.status === 403 || out.status === 202)) {
            await new Promise((r) => setTimeout(r, 800));
            out = await runOnce();
          }
          if (out.status < 200 || out.status >= 300) {
            return { ok: false, error: `BigBasket HTTP ${out.status}` };
          }
          const raw = (out.text || "").trim();
          if (!raw.startsWith("{")) {
            return { ok: false, error: "BigBasket returned non-JSON response" };
          }
          const payload = JSON.parse(raw);
          if (!Array.isArray(payload?.tabs) && !Array.isArray(payload?.products)) {
            return { ok: false, error: "BigBasket returned unexpected JSON shape" };
          }
          return { ok: true, payload };
        } catch (err) {
          const msg =
            err?.name === "AbortError"
              ? "BigBasket tab fetch timed out after 5s"
              : err?.message || String(err);
          return { ok: false, error: msg };
        }
      },
    }),
    retryOn403 ? 11500 : 6000,
    "BigBasket tab script"
  );

  const res = injected?.[0]?.result;
  if (res?.ok && res?.payload) {
    return res.payload;
  }
  const apiErr = new Error(res?.error || "BigBasket tab fetch returned empty result");
  apiErr.fromBbTab = true;
  throw apiErr;
}

let offscreenPromise = null;
async function ensureOffscreenDocument() {
  if (!chrome.offscreen) return false;
  try {
    const existing = await chrome.runtime.getContexts({
      contextTypes: ["OFFSCREEN_DOCUMENT"],
    });
    if (existing.length > 0) return true;
  } catch (_) {}
  if (!offscreenPromise) {
    offscreenPromise = chrome.offscreen
      .createDocument({
        url: "offscreen.html",
        reasons: ["DOM_SCRAPING"],
        justification: "Load a hidden BigBasket frame so same-origin Akamai checks succeed without opening a user tab.",
      })
      .finally(() => {
        offscreenPromise = null;
      });
  }
  await offscreenPromise;
  return true;
}

async function fetchBigBasketViaOffscreen(query) {
  const ready = await ensureOffscreenDocument();
  if (!ready) throw new Error("Offscreen API unavailable");
  const res = await withHardTimeout(
    chrome.runtime.sendMessage({
      target: "quickcheck-offscreen",
      type: "BB_FETCH",
      query,
    }),
    10500,
    "Offscreen BigBasket"
  );
  if (res?.ok && res?.payload) {
    return res.payload;
  }
  throw new Error(res?.error || "Offscreen BigBasket fetch failed");
}
async function fetchBigBasket(query) {
  const t0 = performance.now();
  // Try 0-tab hidden offscreen iframe first
  try {
    const payload = await fetchBigBasketViaOffscreen(query);
    return {
      platform: "bigbasket",
      payload,
      latency_ms: Math.round(performance.now() - t0),
    };
  } catch (err) {
    console.warn("[QuickCheck] Offscreen BigBasket failed, falling back to tab:", err?.message || err);
  }

  try {
    const openTabs = await chrome.tabs.query({ url: "https://www.bigbasket.com/*" });
    for (const tab of openTabs) {
      if (typeof tab?.id !== "number") continue;
      try {
        const payload = await runBbFetchInTab(tab.id, query, false);
        return {
          platform: "bigbasket",
          payload,
          latency_ms: Math.round(performance.now() - t0),
        };
      } catch (err) {
        if (err?.fromBbTab) {
          throw err;
        }
      }
    }
  } catch (err) {
    if (err?.fromBbTab) {
      throw err;
    }
  }

  let tempTabId = null;
  try {
    const tab = await chrome.tabs.create({ url: "https://www.bigbasket.com/", active: false });
    tempTabId = tab?.id ?? null;
    if (tempTabId === null) {
      throw new Error("Could not open temporary BigBasket tab");
    }
    await waitForTabComplete(tempTabId, 4500);
    const payload = await runBbFetchInTab(tempTabId, query, true);
    return {
      platform: "bigbasket",
      payload,
      latency_ms: Math.round(performance.now() - t0),
    };
  } finally {
    if (tempTabId !== null) {
      chrome.tabs.remove(tempTabId).catch(() => {});
    }
  }
}
async function runBridgeCompare({ query, lat, lon, pincode, limit = 30, apiBase }) {
  const limitPerPlatform = Math.max(1, Math.min(Number(limit) || 30, 50));
  const base = (apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const tasks = [
    { platform: "blinkit", fn: () => fetchBlinkit(query, lat, lon) },
    { platform: "zepto", fn: () => fetchZepto(query, lat, lon) },
    { platform: "instamart", fn: () => fetchInstamart(query) },
    { platform: "bigbasket", fn: () => fetchBigBasket(query) },
  ];

  const settled = await Promise.allSettled(tasks.map((t) => withHardTimeout(t.fn(), PLATFORM_TASK_TIMEOUT_MS, t.platform)));
  const payloads = [];
  const fetchErrors = {};

  settled.forEach((result, idx) => {
    const plat = tasks[idx].platform;
    if (result.status === "fulfilled") {
      payloads.push(result.value);
    } else {
      fetchErrors[plat] = result.reason?.message || String(result.reason);
    }
  });

  if (payloads.length === 0) {
    throw new Error(
      `All browser fetches failed (${Object.entries(fetchErrors)
        .map(([k, v]) => `${k}: ${v}`)
        .join("; ")}).`
    );
  }

  const ingestResp = await fetchWithTimeout(
    `${base}/api/v1/ingest/compare`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query,
        lat,
        lon,
        pincode: pincode || null,
        limit_per_platform: limitPerPlatform,
        payloads,
      }),
    },
    INGEST_TIMEOUT_MS,
    "Backend ingest"
  );

  if (!ingestResp.ok) {
    const detail = await ingestResp.text();
    throw new Error(`Backend ingest failed (${ingestResp.status}): ${detail.slice(0, 200)}`);
  }

  const data = await withHardTimeout(ingestResp.json(), INGEST_TIMEOUT_MS, "Backend ingest body");
  return { data, fetchErrors };
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type !== "QUICKCHECK_COMPARE") {
    return false;
  }
  runBridgeCompare(message.payload)
    .then((res) => sendResponse({ ok: true, ...res }))
    .catch((err) => sendResponse({ ok: false, error: err?.message || String(err) }));
  return true;
});

chrome.runtime.onMessageExternal.addListener((message, _sender, sendResponse) => {
  if (message?.type === "QUICKCHECK_PING") {
    sendResponse({ ok: true, version: chrome.runtime.getManifest().version });
    return false;
  }
  if (message?.type !== "QUICKCHECK_COMPARE") {
    return false;
  }
  runBridgeCompare(message.payload)
    .then((res) => sendResponse({ ok: true, ...res }))
    .catch((err) => sendResponse({ ok: false, error: err?.message || String(err) }));
  return true;
});