const STORAGE_PREFIX = "qc_cache_v1:";
const DEFAULT_TTL_MS = 10 * 60 * 1000;
const MAX_ENTRIES = 60;

function makeKey(scope, location, query) {
  const lat = Number(location?.lat ?? 0).toFixed(2);
  const lon = Number(location?.lon ?? 0).toFixed(2);
  const q = String(query || "").trim().toLowerCase();
  return `${STORAGE_PREFIX}${scope}:${lat},${lon}:${q}`;
}

export function getLocalCompare(scope, location, query, ttlMs = DEFAULT_TTL_MS) {
  try {
    const raw = window.localStorage.getItem(makeKey(scope, location, query));
    if (!raw) return null;
    const entry = JSON.parse(raw);
    if (!entry?.data || !entry.savedAt || Date.now() - entry.savedAt > ttlMs) {
      window.localStorage.removeItem(makeKey(scope, location, query));
      return null;
    }
    const data = entry.data;
    return {
      ...data,
      total_latency_ms: 0,
      platform_statuses: Array.isArray(data.platform_statuses)
        ? data.platform_statuses.map((s) => (s.ok ? { ...s, cached: true } : s))
        : [],
    };
  } catch {
    return null;
  }
}

export function setLocalCompare(scope, location, query, data) {
  if (!data || !Array.isArray(data.groups)) return;
  const key = makeKey(scope, location, query);
  const payload = JSON.stringify({ savedAt: Date.now(), data });
  try {
    const keys = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (k && k.startsWith(STORAGE_PREFIX)) {
        try {
          const parsed = JSON.parse(window.localStorage.getItem(k) || "{}");
          keys.push({ k, savedAt: parsed.savedAt || 0 });
        } catch {
          keys.push({ k, savedAt: 0 });
        }
      }
    }
    if (keys.length >= MAX_ENTRIES) {
      keys.sort((a, b) => a.savedAt - b.savedAt);
      for (const old of keys.slice(0, keys.length - MAX_ENTRIES + 1)) {
        window.localStorage.removeItem(old.k);
      }
    }
    window.localStorage.setItem(key, payload);
  } catch {
    // Ignore private-mode or quota errors
  }
}