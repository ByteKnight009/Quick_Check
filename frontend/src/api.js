const API_BASE = "/api/v1";

async function parseJsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!resp.ok) {
    const detail =
      data?.detail && typeof data.detail === "string"
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((d) => d.msg).join(", ")
          : `Request failed (HTTP ${resp.status})`;
    throw new Error(detail);
  }
  return data;
}

export async function fetchHealth(signal) {
  const resp = await fetch(`${API_BASE}/health`, { signal });
  return parseJsonOrThrow(resp);
}

export async function compareProducts(
  { query, lat, lon, pincode, platforms, limit = 30, useCache = true },
  signal,
) {
  const params = new URLSearchParams();
  params.set("q", query);
  if (lat != null && lon != null) {
    params.set("lat", String(lat));
    params.set("lon", String(lon));
  }
  if (pincode && /^\d{6}$/.test(pincode)) {
    params.set("pincode", pincode);
  }
  if (Array.isArray(platforms) && platforms.length > 0) {
    for (const p of platforms) {
      params.append("platforms", p);
    }
  }
  params.set("limit", String(limit));
  params.set("use_cache", String(useCache));

  const resp = await fetch(`${API_BASE}/compare?${params.toString()}`, { signal });
  return parseJsonOrThrow(resp);
}

export async function compareBasket(
  { items, mode = "pack", lat, lon, pincode, useCache = true, includeFees = true, freeDeliveryPlatforms = [], prefetchedComparisons = null },
  signal,
) {
  const body = {
    items,
    mode,
    use_cache: useCache,
      include_fees: includeFees,
      free_delivery_platforms: freeDeliveryPlatforms,
  };
  if (lat != null && lon != null) {
    body.lat = lat;
    body.lon = lon;
  }
  if (pincode && /^\d{6}$/.test(pincode)) {
    body.pincode = pincode;
  }
  if (prefetchedComparisons && Object.keys(prefetchedComparisons).length > 0) {
    body.prefetched_comparisons = prefetchedComparisons;
  }

  const resp = await fetch(`${API_BASE}/basket`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  return parseJsonOrThrow(resp);
}

export async function searchLocations(query, signal) {
  const params = new URLSearchParams({ q: query.trim(), limit: "6" });
  const resp = await fetch(`${API_BASE}/locations/search?${params.toString()}`, { signal });
  return parseJsonOrThrow(resp);
}

export async function reverseLocation(lat, lon, signal) {
  const params = new URLSearchParams({ lat: String(lat), lon: String(lon) });
  const resp = await fetch(`${API_BASE}/locations/reverse?${params.toString()}`, { signal });
  return parseJsonOrThrow(resp);
}
