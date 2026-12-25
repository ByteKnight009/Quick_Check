const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const ZEPTO_APP_VERSION = "18.3.11";
const ZEPTO_STORE_TTL_MS = 30 * 60 * 1000;

async function parseJsonOrWaf(resp, label, siteHint) {
  if (resp.status === 202 || resp.headers.get("x-amzn-waf-action")) {
    throw new Error(`${label} WAF challenge (HTTP 202) ? open ${siteHint} briefly to refresh cookie`);
  }
  if (!resp.ok) {
    throw new Error(`${label} HTTP ${resp.status}`);
  }
  const raw = await resp.text();
  if (!raw.trim()) {
    throw new Error(`${label} returned empty body (WAF cookie expired) ? open ${siteHint} briefly`);
  }
  return JSON.parse(raw);
}

async function fetchBlinkit(query, lat, lon) {
  const t0 = performance.now();
  const url = `https://blinkit.com/v1/layout/search?q=${encodeURIComponent(query)}&search_type=type_to_search`;
  const resp = await fetch(url, {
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
  });
  if (!resp.ok) {
    throw new Error(`Blinkit HTTP ${resp.status}`);
  }
  const payload = await resp.json();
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

  const resp = await fetch(`https://bff-gateway.zepto.com/lms/api/v2/get_page?${params}`, {
    method: "GET",
    credentials: "include",
    headers: buildZeptoHeaders(ids),
  });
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

async function fetchZepto(query, lat, lon) {
  const t0 = performance.now();
  const ids = await getZeptoIds();
  const store = await resolveZeptoStore(lat, lon, ids);

  const params = new URLSearchParams({
    query,
    mode: "SHOW_ALL_RESULTS",
    pageNumber: "0",
  });

  const resp = await fetch(
    `https://bff-gateway.zepto.com/search-federator-service/api/v1/search?${params}`,
    {
      method: "GET",
      credentials: "include",
      headers: buildZeptoHeaders(ids, store),
    }
  );
  const payload = await parseJsonOrWaf(resp, "Zepto search", "zepto.com");
  return {
    platform: "zepto",
    payload,
    store_id: store.storeId,
    latency_ms: Math.round(performance.now() - t0),
  };
}

async function fetchInstamart(query) {
  const t0 = performance.now();
  const url =
    "https://www.swiggy.com/api/instamart/search/v2?offset=0&ageConsent=false&voiceSearchTrackingId=&storeId=&primaryStoreId=&secondaryStoreId=";
  const resp = await fetch(url, {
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
  });
  if (resp.status === 202 || resp.headers.get("x-amzn-waf-action")) {
    throw new Error("Instamart WAF challenge (HTTP 202) — open swiggy.com/instamart briefly to refresh cookie");
  }
  if (!resp.ok) {
    throw new Error(`Instamart HTTP ${resp.status}`);
  }
  const rawText = await resp.text();
  if (!rawText.trim()) {
    throw new Error("Instamart returned empty body (WAF cookie expired) — open swiggy.com/instamart briefly");
  }
  const payload = JSON.parse(rawText);
  return {
    platform: "instamart",
    payload,
    latency_ms: Math.round(performance.now() - t0),
  };
}

async function runBridgeCompare({ query, lat, lon, pincode, apiBase }) {
  const base = (apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const tasks = [
    { platform: "blinkit", fn: () => fetchBlinkit(query, lat, lon) },
    { platform: "zepto", fn: () => fetchZepto(query, lat, lon) },
    { platform: "instamart", fn: () => fetchInstamart(query) },
  ];

  const settled = await Promise.allSettled(tasks.map((t) => t.fn()));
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
        .join("; ")}). Open blinkit.com / zepto.com / swiggy.com/instamart once in a normal tab if cookies are missing.`
    );
  }

  const ingestResp = await fetch(`${base}/api/v1/ingest/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query,
      lat,
      lon,
      pincode: pincode || null,
      limit_per_platform: 15,
      payloads,
    }),
  });

  if (!ingestResp.ok) {
    const detail = await ingestResp.text();
    throw new Error(`Backend ingest failed (${ingestResp.status}): ${detail.slice(0, 200)}`);
  }

  const data = await ingestResp.json();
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