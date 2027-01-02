const BRIDGE_SOURCE = "quickcheck-bridge";
const WEBAPP_SOURCE = "quickcheck-webapp";
const DEFAULT_API_BASE =
  typeof window !== "undefined" &&
  window.location.hostname !== "localhost" &&
  window.location.hostname !== "127.0.0.1"
    ? window.location.origin
    : "http://127.0.0.1:8000";

let seq = 0;
function nextRequestId() {
  seq += 1;
  return `qc-${Date.now()}-${seq}`;
}

export const MIN_BRIDGE_VERSION = "0.2.3";

export function isBridgeOutdated(version, minVersion = MIN_BRIDGE_VERSION) {
  if (!version) return false;
  const parse = (v) =>
    String(v)
      .split(".")
      .map((part) => Number.parseInt(part, 10) || 0);
  const cur = parse(version);
  const min = parse(minVersion);
  const len = Math.max(cur.length, min.length);
  for (let i = 0; i < len; i += 1) {
    const a = cur[i] ?? 0;
    const b = min[i] ?? 0;
    if (a < b) return true;
    if (a > b) return false;
  }
  return false;
}

export function getInjectedBridgeVersion() {
  return document.documentElement.dataset.quickcheckBridge || null;
}

export function subscribeBridgeReady(onReady) {
  function handleMessage(event) {
    if (event.source !== window) return;
    const msg = event.data;
    if (msg?.source === BRIDGE_SOURCE && msg.type === "QUICKCHECK_BRIDGE_READY") {
      onReady(msg.version || "installed");
    }
  }
  window.addEventListener("message", handleMessage);
  return () => window.removeEventListener("message", handleMessage);
}

export function detectBridge({ timeoutMs = 600 } = {}) {
  const existing = getInjectedBridgeVersion();
  if (existing) {
    return Promise.resolve({ available: true, version: existing });
  }

  return new Promise((resolve) => {
    const requestId = nextRequestId();
    const timer = setTimeout(() => {
      window.removeEventListener("message", onMessage);
      resolve({ available: false, version: null });
    }, timeoutMs);

    function onMessage(event) {
      if (event.source !== window) return;
      const msg = event.data;
      if (msg?.source !== BRIDGE_SOURCE) return;
      if (
        msg.type === "QUICKCHECK_BRIDGE_READY" ||
        (msg.type === "QUICKCHECK_PONG" && msg.requestId === requestId)
      ) {
        clearTimeout(timer);
        window.removeEventListener("message", onMessage);
        resolve({ available: true, version: msg.version || "installed" });
      }
    }

    window.addEventListener("message", onMessage);
    window.postMessage(
      { source: WEBAPP_SOURCE, type: "QUICKCHECK_PING", requestId },
      window.location.origin,
    );
  });
}

function mergeFetchErrors(data, fetchErrors) {
  const statuses = Array.isArray(data?.platform_statuses) ? [...data.platform_statuses] : [];
  const seen = new Set(statuses.map((s) => s.platform));
  for (const [platform, errMsg] of Object.entries(fetchErrors || {})) {
    if (!seen.has(platform)) {
      statuses.push({
        platform,
        ok: false,
        items: [],
        latency_ms: 0,
        cached: false,
        error: String(errMsg),
      });
    }
  }
  return { ...data, platform_statuses: statuses };
}

export function compareViaBridge(
  { query, lat, lon, pincode, label = null, limit = 30, apiBase = DEFAULT_API_BASE },
  signal,
  { timeoutMs = 30000 } = {},
) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }

    const requestId = nextRequestId();
    let settled = false;

    const cleanup = () => {
      clearTimeout(timer);
      window.removeEventListener("message", onMessage);
      if (signal) {
        signal.removeEventListener("abort", onAbort);
      }
    };

    const onAbort = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new DOMException("Aborted", "AbortError"));
    };

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error("Browser bridge timed out. Check the extension or toggle Bridge OFF."));
    }, timeoutMs);

    const onMessage = (event) => {
      if (event.source !== window) return;
      const msg = event.data;
      if (
        msg?.source !== BRIDGE_SOURCE ||
        msg.type !== "QUICKCHECK_COMPARE_RESULT" ||
        msg.requestId !== requestId
      ) {
        return;
      }
      if (settled) return;
      settled = true;
      cleanup();

      if (!msg.ok) {
        const rawErr = msg.error || "Browser bridge request failed.";
        if (rawErr.includes("Extension context invalidated")) {
          reject(new Error("QuickCheck extension was reloaded - refresh this tab to reconnect."));
          return;
        }
        reject(new Error(rawErr));
        return;
      }

      resolve(mergeFetchErrors(msg.data, msg.fetchErrors));
    };

    if (signal) {
      signal.addEventListener("abort", onAbort, { once: true });
    }
    window.addEventListener("message", onMessage);
    window.postMessage(
      {
        source: WEBAPP_SOURCE,
        type: "QUICKCHECK_COMPARE",
        requestId,
        payload: {
          query,
          lat,
          lon,
          pincode: pincode || null,
          label: label || null,
          limit,
          apiBase,
        },
      },
      window.location.origin,
    );
  });
}

export function checkLocationViaBridge(
  { lat, lon, pincode = null, label = "" },
  signal,
  { timeoutMs = 22000 } = {},
) {
  const installedVer = getInjectedBridgeVersion();
  if (!installedVer) {
    return Promise.reject(new Error("Browser Bridge extension is not active."));
  }
  if (isBridgeOutdated(installedVer, "0.2.3")) {
    return Promise.reject(
      new Error(`Update Browser Bridge ZIP to v0.2.3 (installed: v${installedVer}) for live 4-app availability checks.`),
    );
  }

  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }

    const requestId = nextRequestId();
    let settled = false;

    const cleanup = () => {
      clearTimeout(timer);
      window.removeEventListener("message", onMessage);
      if (signal) signal.removeEventListener("abort", onAbort);
    };

    const onAbort = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new DOMException("Aborted", "AbortError"));
    };

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error("Location availability check timed out."));
    }, timeoutMs);

    const onMessage = (event) => {
      if (event.source !== window) return;
      const msg = event.data;
      if (
        msg?.source !== BRIDGE_SOURCE ||
        msg.type !== "QUICKCHECK_CHECK_LOCATION_RESULT" ||
        msg.requestId !== requestId
      ) {
        return;
      }
      if (settled) return;
      settled = true;
      cleanup();

      if (!msg.ok) {
        const rawErr = msg.error || "Location availability check failed.";
        if (rawErr.includes("Extension context invalidated")) {
          reject(new Error("QuickCheck extension was reloaded - refresh this tab to reconnect."));
          return;
        }
        reject(new Error(rawErr));
        return;
      }
      resolve(msg.results || {});
    };

    if (signal) signal.addEventListener("abort", onAbort, { once: true });
    window.addEventListener("message", onMessage);
    window.postMessage(
      {
        source: WEBAPP_SOURCE,
        type: "QUICKCHECK_CHECK_LOCATION",
        requestId,
        payload: { lat, lon, pincode: pincode || null, label: label || "" },
      },
      window.location.origin,
    );
  });
}
