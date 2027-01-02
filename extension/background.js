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

function extractEtaText(obj) {
  if (!obj) return null;
  try {
    const raw = typeof obj === "string" ? obj : JSON.stringify(obj).slice(0, 70000);
    const numMatch = raw.match(/"(?:etaInMinutes|eta_in_minutes|deliveryTime|slaMin|minDeliveryTime)"\s*:\s*(\d{1,3})/i);
    if (numMatch) {
      const mins = Number(numMatch[1]);
      if (mins > 0 && mins <= 180) return `${mins} mins`;
    }
    const strMatch = raw.match(/"(?:slaString|etaMessage|eta_identifier|deliveryEta|eta_text|eta)"\s*:\s*"([^"]{2,28})"/i);
    if (strMatch && /min|hr|hour/i.test(strMatch[1])) {
      return strMatch[1].trim();
    }
    const genericMatch = raw.match(/\b(\d{1,2}\s*(?:-\s*\d{1,2}\s*)?mins?)\b/i);
    if (genericMatch) return genericMatch[1].toLowerCase();
  } catch (_) {
    // ignore
  }
  return null;
}

async function resolveZeptoStore(lat, lon, ids, { forceRefresh = false } = {}) {
  const bucket = `${Number(lat).toFixed(2)},${Number(lon).toFixed(2)}`;
  const cacheKey = `zeptoStore:${bucket}`;
  if (!forceRefresh) {
    const cachedWrap = await chrome.storage.local.get([cacheKey]);
    const cached = cachedWrap[cacheKey];
    if (cached && cached.expiresAt > Date.now() && cached.storeId) {
      return cached;
    }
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

  const eta =
    (typeof ssr.etaInMinutes === "number" && ssr.etaInMinutes > 0
      ? `${ssr.etaInMinutes} mins`
      : null) ||
    extractEtaText(ssr) ||
    extractEtaText(data);

  const store = {
    storeId: String(ssr.storeId).trim(),
    secondaryStoreIds,
    eta,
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

let lastSwiggyLocBucket = null;

async function syncSwiggyLocationCookie(lat, lon, label = "") {
  if (!chrome.cookies || lat == null || lon == null) return;
  const rlat = Number(Number(lat).toFixed(4));
  const rlon = Number(Number(lon).toFixed(4));
  if (!Number.isFinite(rlat) || !Number.isFinite(rlon)) return;
  const bucket = `${rlat.toFixed(3)},${rlon.toFixed(3)}`;
  if (lastSwiggyLocBucket === bucket) return;

  try {
    const existingList = await chrome.cookies.getAll({
      domain: "swiggy.com",
      name: "userLocation",
    });
    const existing = existingList?.[0] || null;
    let prev = {};
    if (existing?.value) {
      try {
        prev = JSON.parse(decodeURIComponent(existing.value));
      } catch (_) {
        try {
          prev = JSON.parse(existing.value);
        } catch (_) {
          prev = {};
        }
      }
    }
    const addr = label || prev.address || `${rlat}, ${rlon}`;
    const nextVal = {
      ...prev,
      lat: rlat,
      lng: rlon,
      address: addr,
      area: label || prev.area || "",
      deliveryLocation: addr,
      showUserDefaultAddressHint: false,
    };
    const domain = existing?.domain || ".swiggy.com";
    await chrome.cookies.set({
      url: "https://www.swiggy.com/",
      name: "userLocation",
      value: encodeURIComponent(JSON.stringify(nextVal)),
      domain,
      path: "/",
      secure: true,
      sameSite: "lax",
    });
    lastSwiggyLocBucket = bucket;
  } catch (err) {
    console.warn("[QuickCheck] Failed to sync Swiggy userLocation cookie:", err?.message || err);
  }
}

async function resolveInstamartStore(lat, lon, label = "", { forceRefresh = false } = {}) {
  if (lat == null || lon == null) return null;
  await syncSwiggyLocationCookie(lat, lon, label);

  const bucket = `${Number(lat).toFixed(2)},${Number(lon).toFixed(2)}`;
  const cacheKey = `instamartStore:${bucket}`;
  if (!forceRefresh) {
    const cachedWrap = await chrome.storage.local.get([cacheKey]);
    const cached = cachedWrap[cacheKey];
    if (cached && cached.expiresAt > Date.now()) {
      return cached;
    }
  }

  try {
    const url = `https://www.swiggy.com/api/instamart/home?clientId=INSTAMART-APP&lat=${encodeURIComponent(String(lat))}&lng=${encodeURIComponent(String(lon))}`;
    const resp = await fetchWithTimeout(
      url,
      {
        method: "GET",
        credentials: "include",
        headers: { "Accept": "*/*" },
      },
      FETCH_TIMEOUT_MS,
      "Instamart store lookup"
    );
    const data = await parseJsonOrWaf(resp, "Instamart store lookup", "swiggy.com/instamart");
    const statusCode = data?.statusCode ?? data?.data?.statusCode;
    if (statusCode === 429 || statusCode === 403) {
      const err = new Error(`Instamart gate (statusCode ${statusCode})`);
      err.statusCode = statusCode;
      err.isWafGate = true;
      throw err;
    }
    const raw = JSON.stringify(data || {}).slice(0, 70000);
    const unserviceable =
      /NON_SERVICEABLE|UNSERVICEABLE|not serviceable|not available at your location/i.test(raw);
    const storeMatch = raw.match(/"(?:primaryStoreId|storeId)"\s*:\s*"?(\d{4,12})"?/);
    const secMatch = raw.match(/"secondaryStoreId"\s*:\s*"?(\d{4,12})"?/);
    const storeId = storeMatch ? storeMatch[1] : "";
    const secondaryStoreId = secMatch ? secMatch[1] : "";
    const eta = extractEtaText(data);
    const info = {
      serviceable: !unserviceable && Boolean(storeId || data?.data?.widgets?.length || data?.data?.cards?.length),
      unserviceable,
      storeId,
      secondaryStoreId,
      eta,
      expiresAt: Date.now() + 10 * 60 * 1000,
    };
    if (info.storeId || info.unserviceable) {
      await chrome.storage.local.set({ [cacheKey]: info });
    }
    return info;
  } catch (err) {
    if (err?.isWafGate) throw err;
    return null;
  }
}

async function fetchInstamartOnce(query, lat = null, lon = null, label = "") {
  const t0 = performance.now();
  let storeId = "";
  let secondaryStoreId = "";
  if (lat != null && lon != null) {
    await syncSwiggyLocationCookie(lat, lon, label);
    try {
      const cachedStore = await resolveInstamartStore(lat, lon, label);
      if (cachedStore?.storeId) {
        storeId = cachedStore.storeId;
        secondaryStoreId = cachedStore.secondaryStoreId || "";
      }
    } catch (_) {
      // fall back to cookie-based store resolution
    }
  }
  const url =
    `https://www.swiggy.com/api/instamart/search/v2?offset=0&ageConsent=false&voiceSearchTrackingId=&storeId=${encodeURIComponent(storeId)}&primaryStoreId=${encodeURIComponent(storeId)}&secondaryStoreId=${encodeURIComponent(secondaryStoreId)}`;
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
    store_id: storeId || undefined,
    latency_ms: Math.round(performance.now() - t0),
  };
}

function fetchInstamart(query, lat = null, lon = null, label = "") {
  let didBackoff = false;
  return withWafRetry("instamart", "https://www.swiggy.com/instamart", async () => {
    try {
      return await fetchInstamartOnce(query, lat, lon, label);
    } catch (err) {
      if (!didBackoff && err?.statusCode === 429) {
        didBackoff = true;
        await new Promise((r) => setTimeout(r, 1200 + Math.floor(Math.random() * 400)));
        return await fetchInstamartOnce(query, lat, lon, label);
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
let lastBbLocBucket = null;

async function getBigBasketActivePincode() {
  if (!chrome.cookies) return null;
  try {
    const list = await chrome.cookies.getAll({ domain: "bigbasket.com", name: "_bb_pin_code" });
    return list?.[0]?.value || null;
  } catch (_) {
    return null;
  }
}

async function syncBigBasketLocation(lat, lon, pincode = null, label = "") {
  if (lat == null || lon == null) {
    return { activePincode: await getBigBasketActivePincode() };
  }
  const rlat = Number(Number(lat).toFixed(4));
  const rlon = Number(Number(lon).toFixed(4));
  if (!Number.isFinite(rlat) || !Number.isFinite(rlon)) {
    return { activePincode: await getBigBasketActivePincode() };
  }
  const pin = pincode && /^\d{6}$/.test(String(pincode)) ? String(pincode) : null;
  const bucket = `${rlat.toFixed(3)},${rlon.toFixed(3)}|${pin || ""}`;
  if (lastBbLocBucket === bucket) {
    return { activePincode: await getBigBasketActivePincode() };
  }

  if (chrome.cookies) {
    try {
      await chrome.cookies.set({
        url: "https://www.bigbasket.com/",
        name: "_bb_lat_long",
        value: btoa(`${rlat}|${rlon}`),
        domain: ".bigbasket.com",
        path: "/",
        secure: true,
        sameSite: "lax",
      });
      if (pin) {
        await chrome.cookies.set({
          url: "https://www.bigbasket.com/",
          name: "_bb_pin_code",
          value: pin,
          domain: ".bigbasket.com",
          path: "/",
          secure: true,
          sameSite: "lax",
        });
      }
    } catch (err) {
      console.warn("[QuickCheck] Failed to sync BigBasket cookies:", err?.message || err);
    }
  }

  try {
    const ready = await ensureOffscreenDocument();
    if (ready) {
      await withHardTimeout(
        chrome.runtime.sendMessage({
          target: "quickcheck-offscreen",
          type: "BB_SET_LOCATION",
          lat: rlat,
          lon: rlon,
          pincode: pin,
          label,
        }),
        5500,
        "BigBasket location sync"
      );
    }
  } catch (_) {
    // non-fatal; cookie sync already applied
  }

  lastBbLocBucket = bucket;
  return { activePincode: await getBigBasketActivePincode() };
}

async function fetchBigBasket(query, lat = null, lon = null, pincode = null, label = "") {
  const t0 = performance.now();
  await syncBigBasketLocation(lat, lon, pincode, label);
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
async function checkBlinkitLocation(lat, lon) {
  const res = await fetchBlinkit("milk", lat, lon);
  const raw = JSON.stringify(res.payload || {}).slice(0, 80000);
  const unserviceable =
    res.payload?.is_success === false ||
    /not serviceable|not available in your area|coming soon to your|currently unavailable at this location/i.test(raw);
  const hasProducts =
    /"product_id"|"merchant_id"|product_card/i.test(raw) ||
    (Array.isArray(res.payload?.response?.snippets) && res.payload.response.snippets.length > 0);
  const eta = extractEtaText(res.payload);
  if (unserviceable && !hasProducts) {
    return { status: "unserviceable", eta: null, detail: "Outside Blinkit delivery area" };
  }
  if (hasProducts) {
    return { status: "serviceable", eta, detail: eta ? `Delivering in ${eta}` : "Deliverable" };
  }
  return { status: "unserviceable", eta: null, detail: "No Blinkit store found nearby" };
}

async function checkZeptoLocation(lat, lon) {
  try {
    const store = await withWafRetry("zepto", "https://www.zepto.com/", async () => {
      const ids = await getZeptoIds();
      return await resolveZeptoStore(lat, lon, ids, { forceRefresh: true });
    });
    return {
      status: "serviceable",
      eta: store.eta || null,
      detail: store.eta ? `Delivering in ${store.eta}` : "Deliverable",
    };
  } catch (err) {
    const msg = err?.message || String(err);
    if (/unserviceable/i.test(msg)) {
      return { status: "unserviceable", eta: null, detail: "Outside Zepto delivery area" };
    }
    throw err;
  }
}

async function checkInstamartLocation(lat, lon, label) {
  const store = await withWafRetry("instamart", "https://www.swiggy.com/instamart", async () => {
    return await resolveInstamartStore(lat, lon, label, { forceRefresh: true });
  });
  if (store?.unserviceable) {
    return { status: "unserviceable", eta: null, detail: "Outside Instamart delivery area" };
  }
  if (store?.serviceable) {
    return {
      status: "serviceable",
      eta: store.eta || null,
      detail: store.eta ? `Delivering in ${store.eta}` : "Deliverable",
    };
  }
  const probe = await fetchInstamart("milk", lat, lon, label);
  const raw = JSON.stringify(probe.payload || {}).slice(0, 80000);
  if (/NON_SERVICEABLE|UNSERVICEABLE|not serviceable/i.test(raw)) {
    return { status: "unserviceable", eta: null, detail: "Outside Instamart delivery area" };
  }
  const hasItems = /"displayName"|"product_id"|"variations"/i.test(raw);
  const eta = extractEtaText(probe.payload);
  return hasItems
    ? { status: "serviceable", eta, detail: eta ? `Delivering in ${eta}` : "Deliverable" }
    : { status: "unserviceable", eta: null, detail: "No Instamart store found nearby" };
}

async function checkBigBasketLocation(lat, lon, pincode, label) {
  const syncInfo = await syncBigBasketLocation(lat, lon, pincode, label);
  const res = await fetchBigBasket("milk", lat, lon, pincode, label);
  const tabs = Array.isArray(res.payload?.tabs) ? res.payload.tabs : [];
  const firstProds = tabs?.[0]?.product_info?.products || res.payload?.products || [];
  const count = Array.isArray(firstProds) ? firstProds.length : 0;
  const eta = extractEtaText(res.payload);
  const activePin = syncInfo?.activePincode || (await getBigBasketActivePincode());
  if (count > 0) {
    const pinNote =
      activePin && pincode && activePin !== String(pincode)
        ? `Hub PIN ${activePin}`
        : eta
          ? `Delivering in ${eta}`
          : "Deliverable";
    return { status: "serviceable", eta, detail: pinNote };
  }
  return { status: "unserviceable", eta: null, detail: "Outside BigBasket delivery area" };
}

async function runLocationCheck({ lat, lon, pincode = null, label = "" }) {
  const checks = [
    { platform: "blinkit", fn: () => checkBlinkitLocation(lat, lon) },
    { platform: "zepto", fn: () => checkZeptoLocation(lat, lon) },
    { platform: "instamart", fn: () => checkInstamartLocation(lat, lon, label) },
    { platform: "bigbasket", fn: () => checkBigBasketLocation(lat, lon, pincode, label) },
  ];
  const settled = await Promise.allSettled(
    checks.map((c) => withHardTimeout(c.fn(), 14000, `${c.platform} location check`))
  );
  const results = {};
  settled.forEach((outcome, idx) => {
    const plat = checks[idx].platform;
    if (outcome.status === "fulfilled") {
      results[plat] = outcome.value;
    } else {
      results[plat] = {
        status: "error",
        eta: null,
        detail: outcome.reason?.message || String(outcome.reason),
      };
    }
  });
  return { results };
}

async function runBridgeCompare({ query, lat, lon, pincode, label = "", limit = 30, apiBase }) {
  const limitPerPlatform = Math.max(1, Math.min(Number(limit) || 30, 50));
  const base = (apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const tasks = [
    { platform: "blinkit", fn: () => fetchBlinkit(query, lat, lon) },
    { platform: "zepto", fn: () => fetchZepto(query, lat, lon) },
    { platform: "instamart", fn: () => fetchInstamart(query, lat, lon, label) },
    { platform: "bigbasket", fn: () => fetchBigBasket(query, lat, lon, pincode, label) },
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
  if (message?.type === "QUICKCHECK_CHECK_LOCATION") {
    runLocationCheck(message.payload || {})
      .then((res) => sendResponse({ ok: true, ...res }))
      .catch((err) => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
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
  if (message?.type === "QUICKCHECK_CHECK_LOCATION") {
    runLocationCheck(message.payload || {})
      .then((res) => sendResponse({ ok: true, ...res }))
      .catch((err) => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (message?.type !== "QUICKCHECK_COMPARE") {
    return false;
  }
  runBridgeCompare(message.payload)
    .then((res) => sendResponse({ ok: true, ...res }))
    .catch((err) => sendResponse({ ok: false, error: err?.message || String(err) }));
  return true;
});