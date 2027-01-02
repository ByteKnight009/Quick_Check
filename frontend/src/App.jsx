import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  Download,
  Layers,
  LocateFixed,
  MapPin,
  RefreshCw,
  Search,
  ShoppingBasket,
  SlidersHorizontal,
  X,
  Zap,
} from "lucide-react";
import { compareProducts, fetchHealth, reverseLocation } from "./api";
import {
  MIN_BRIDGE_VERSION,
  compareViaBridge,
  detectBridge,
  isBridgeOutdated,
  subscribeBridgeReady,
} from "./bridge";
import { getLocalCompare, setLocalCompare } from "./localCache";
import BasketComparator from "./components/BasketComparator";
import BridgeSetupBanner from "./components/BridgeSetupBanner";
import LocationPicker from "./components/LocationPicker";
import ProductGroupCard from "./components/ProductGroupCard";
import { CITY_PRESETS, SAMPLE_QUERIES, getPlatformMeta } from "./constants";

export default function App() {
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [bridgeVersion, setBridgeVersion] = useState(null);
  const [useBridge, setUseBridge] = useState(true);

  const [activeTab, setActiveTab] = useState("search"); // "search" | "basket"

  const [query, setQuery] = useState("Amul milk");
  const [savedLocations, setSavedLocations] = useState(() => {
    try {
      const raw = localStorage.getItem("quickcheck_saved_locations_v1");
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  });
  const [selectedCityId, setSelectedCityId] = useState(() => {
    try {
      return localStorage.getItem("quickcheck_active_location_id_v1") || CITY_PRESETS[0].id;
    } catch {
      return CITY_PRESETS[0].id;
    }
  });
  const [gpsStatus, setGpsStatus] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  // Client-side filters
  const [sortBy, setSortBy] = useState("unit"); // "unit" | "pack"
  const [matchedOnly, setMatchedOnly] = useState(false);
  const [inStockOnly, setInStockOnly] = useState(false);

  const abortRef = useRef(null);

  const activeLocation = useMemo(() => {
    return (
      savedLocations.find((c) => c.id === selectedCityId) ||
      CITY_PRESETS.find((c) => c.id === selectedCityId) ||
      CITY_PRESETS[0]
    );
  }, [selectedCityId, savedLocations]);

  function handleSelectLocation(loc) {
    setSelectedCityId(loc.id);
    try {
      localStorage.setItem("quickcheck_active_location_id_v1", loc.id);
    } catch {
      // ignore storage errors
    }
  }

  function handleSaveLocation(loc) {
    setSavedLocations((prev) => {
      const next = [loc, ...prev.filter((item) => item.id !== loc.id)].slice(0, 12);
      try {
        localStorage.setItem("quickcheck_saved_locations_v1", JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }

  function handleDeleteLocation(locId) {
    setSavedLocations((prev) => {
      const next = prev.filter((item) => item.id !== locId);
      try {
        localStorage.setItem("quickcheck_saved_locations_v1", JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
    if (selectedCityId === locId) {
      handleSelectLocation(CITY_PRESETS[0]);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((data) => {
        setHealth(data);
        setHealthError(null);
      })
      .catch((err) => {
        if (err.name !== "AbortError") {
          setHealthError(err.message);
        }
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    let active = true;
    detectBridge().then((info) => {
      if (active && info.available) {
        setBridgeVersion(info.version);
      }
    });
    const unsubscribe = subscribeBridgeReady((version) => {
      if (active) {
        setBridgeVersion(version);
      }
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const [dismissedUpdateVer, setDismissedUpdateVer] = useState(() => {
    try {
      return localStorage.getItem("quickcheck_bridge_update_dismissed");
    } catch {
      return null;
    }
  });

  const bridgeActive = Boolean(bridgeVersion && useBridge);
  const bridgeOutdated = Boolean(bridgeVersion && isBridgeOutdated(bridgeVersion));
  const showUpdateBanner = bridgeOutdated && dismissedUpdateVer !== MIN_BRIDGE_VERSION;

  function dismissUpdateBanner() {
    setDismissedUpdateVer(MIN_BRIDGE_VERSION);
    try {
      localStorage.setItem("quickcheck_bridge_update_dismissed", MIN_BRIDGE_VERSION);
    } catch {
      // ignore storage errors
    }
  }

  async function runSearch(searchTerm, { useCache = true } = {}) {
    const cleaned = searchTerm.trim();
    if (!cleaned) return;

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);
    try {
      const requestPayload = {
        query: cleaned,
        lat: activeLocation.lat,
        lon: activeLocation.lon,
        pincode: activeLocation.pincode,
        label: activeLocation.label,
        limit: 30,
        useCache,
      };
      const cacheScope = bridgeActive ? "bridge" : "api";
      let data = useCache
        ? getLocalCompare(cacheScope, activeLocation, cleaned)
        : null;
      if (!data) {
        data = bridgeActive
          ? await compareViaBridge(requestPayload, controller.signal)
          : await compareProducts(requestPayload, controller.signal);
        setLocalCompare(cacheScope, activeLocation, cleaned, data);
      }
      setResult(data);
    } catch (err) {
      if (err.name !== "AbortError") {
        setError(err.message || "Failed to fetch prices.");
      }
    } finally {
      if (abortRef.current === controller) {
        setLoading(false);
      }
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    runSearch(query, { useCache: true });
  }

  function handleUseGps() {
    if (!navigator.geolocation) {
      setGpsStatus("Geolocation unavailable in this browser.");
      return;
    }
    setGpsStatus("Locating...");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(4));
        const lon = Number(pos.coords.longitude.toFixed(4));
        let gpsLoc = {
          id: "gps",
          label: `My GPS (${lat}, ${lon})`,
          lat,
          lon,
          pincode: null,
          isCustom: true,
        };
        try {
          const rev = await reverseLocation(lat, lon);
          if (rev?.label) {
            gpsLoc = {
              id: "gps",
              label: rev.label,
              lat,
              lon,
              pincode: rev.pincode || null,
              isCustom: true,
            };
          }
        } catch {
          // keep coordinate fallback label
        }
        handleSaveLocation(gpsLoc);
        handleSelectLocation(gpsLoc);
        setGpsStatus("");
      },
      (err) => {
        setGpsStatus(err.message || "Location permission denied.");
      },
      { enableHighAccuracy: false, timeout: 8000 },
    );
  }

  const filteredGroups = useMemo(() => {
    if (!result?.groups) return [];
    return result.groups.filter((g) => {
      const listings = inStockOnly ? g.listings.filter((l) => l.in_stock) : g.listings;
      if (listings.length === 0) return false;
      if (matchedOnly) {
        const uniquePlatforms = new Set(listings.map((l) => l.platform));
        if (uniquePlatforms.size < 2) return false;
      }
      return true;
    });
  }, [result, matchedOnly, inStockOnly]);

  const multiPlatformCount = useMemo(() => {
    if (!result?.groups) return 0;
    return result.groups.filter((g) => new Set(g.listings.map((l) => l.platform)).size >= 2).length;
  }, [result]);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Navbar */}
      <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
              <Zap className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">QuickCheck</h1>
              <p className="text-xs text-slate-400">
                Unit-normalized quick-commerce price aggregator
              </p>
            </div>
          </div>

          {/* Mode Tabs + Status */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900 p-0.5">
              <button
                type="button"
                onClick={() => setActiveTab("search")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                  activeTab === "search"
                    ? "bg-emerald-500 text-slate-950"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                <Search className="h-3.5 w-3.5" />
                Single Item
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("basket")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                  activeTab === "basket"
                    ? "bg-emerald-500 text-slate-950"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                <ShoppingBasket className="h-3.5 w-3.5" />
                Basket
              </button>
            </div>

            {bridgeVersion ? (
              <button
                type="button"
                onClick={() => setUseBridge((prev) => !prev)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium transition ${
                  useBridge
                    ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-300 hover:bg-cyan-500/20"
                    : "border-slate-700 bg-slate-900 text-slate-400 hover:border-slate-500 hover:text-slate-200"
                }`}
                title="Toggle zero-proxy fetching via the QuickCheck Chrome/Edge extension"
              >
                <Zap className="h-3.5 w-3.5" />
                Bridge v{bridgeVersion}: {useBridge ? "ON" : "OFF"}
                {bridgeOutdated && (
                  <span className="ml-1 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                    Update
                  </span>
                )}
              </button>
            ) : (
              <span
                className="hidden items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/60 px-2.5 py-1 text-slate-500 sm:inline-flex"
                title="Load extension/ unpacked in Chrome or Edge to enable zero-proxy browser fetching"
              >
                <Zap className="h-3.5 w-3.5" />
                Bridge: OFF
              </span>
            )}
            {health ? (
              <>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 font-medium text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {bridgeActive ? "Source: LIVE (Bridge)" : "Backend: " + health.adapter_mode.toUpperCase()}
                </span>
                <span className="hidden items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 text-slate-300 sm:inline-flex">
                  <Database className="h-3.5 w-3.5 text-slate-400" />
                  {bridgeActive ? "Cache: Local browser" : "Cache: " + health.cache_backend}
                </span>
              </>
            ) : healthError ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-rose-300">
                <AlertCircle className="h-3.5 w-3.5" />
                Backend offline
              </span>
            ) : (
              <span className="text-slate-500">Checking backend...</span>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">
        {/* Shared Location Bar when in Basket Mode */}
        {activeTab === "basket" && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <LocationPicker
                activeLocation={activeLocation}
                savedLocations={savedLocations}
                onSelectLocation={handleSelectLocation}
                onSaveLocation={handleSaveLocation}
                onDeleteLocation={handleDeleteLocation}
                onUseGps={handleUseGps}
                gpsBusy={gpsStatus === "Locating..."}
                bridgeActive={bridgeActive}
                bridgeVersion={bridgeVersion}
                compact
                className="w-72"
              />
              <button
                type="button"
                onClick={handleUseGps}
                title="Use browser GPS coordinates"
                className="inline-flex h-9 items-center justify-center rounded-xl border border-slate-700 bg-slate-950 px-3 text-slate-300 transition hover:border-slate-500 hover:text-white"
              >
                <LocateFixed className="h-4 w-4" />
              </button>
            </div>
            {gpsStatus && <span className="text-xs text-amber-300">{gpsStatus}</span>}
          </div>
        )}

        <BridgeSetupBanner
          bridgeActive={bridgeActive}
          bridgeInstalled={Boolean(bridgeVersion)}
        />

        {showUpdateBanner && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-100">
            <div className="space-y-0.5">
              <div className="font-semibold text-amber-200">
                Bridge update available: v{MIN_BRIDGE_VERSION} (installed: v{bridgeVersion})
              </div>
              <p className="text-amber-100/80">
                Download the latest ZIP, extract over your existing extension folder, then click{" "}
                <strong className="text-amber-200">Reload</strong> on{" "}
                <code className="rounded bg-slate-900/70 px-1 py-0.5 font-mono text-[11px]">
                  chrome://extensions
                </code>{" "}
                or{" "}
                <code className="rounded bg-slate-900/70 px-1 py-0.5 font-mono text-[11px]">
                  brave://extensions
                </code>{" "}
                for 4-app location sync (Blinkit, Zepto, Instamart, BigBasket) and live delivery checks.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <a
                href="/quickcheck-bridge.zip"
                download="quickcheck-bridge.zip"
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3 py-1.5 font-semibold text-slate-950 transition hover:bg-amber-300"
              >
                <Download className="h-3.5 w-3.5" />
                Download v{MIN_BRIDGE_VERSION} ZIP
              </a>
              <button
                type="button"
                onClick={dismissUpdateBanner}
                aria-label="Dismiss bridge update notice"
                className="rounded-lg border border-amber-400/30 p-1.5 text-amber-200 transition hover:bg-amber-500/20"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {activeTab === "basket" ? (
          <BasketComparator activeLocation={activeLocation} bridgeActive={bridgeActive} />
        ) : (
          <>
            {/* Search & Location Panel */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:p-5">
              <form onSubmit={handleSubmit} className="flex flex-col gap-3 md:flex-row">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Search groceries (e.g., Amul milk, Maggi, Tata salt)..."
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2.5 pl-10 pr-4 text-sm text-white placeholder-slate-500 outline-none transition focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/20"
                  />
                </div>

                <div className="flex gap-2">
                  <LocationPicker
                    activeLocation={activeLocation}
                    savedLocations={savedLocations}
                    onSelectLocation={handleSelectLocation}
                    onSaveLocation={handleSaveLocation}
                    onDeleteLocation={handleDeleteLocation}
                    onUseGps={handleUseGps}
                    gpsBusy={gpsStatus === "Locating..."}
                    bridgeActive={bridgeActive}
                    bridgeVersion={bridgeVersion}
                    className="flex-1 md:w-64"
                  />

                  <button
                    type="button"
                    onClick={handleUseGps}
                    title="Use browser GPS coordinates"
                    className="inline-flex items-center justify-center rounded-xl border border-slate-700 bg-slate-950 px-3 text-slate-300 transition hover:border-slate-500 hover:text-white"
                  >
                    <LocateFixed className="h-4 w-4" />
                  </button>

                  <button
                    type="submit"
                    disabled={loading || !query.trim()}
                    className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {loading ? (
                      <>
                        <RefreshCw className="h-4 w-4 animate-spin" />
                        Comparing
                      </>
                    ) : (
                      "Compare"
                    )}
                  </button>
                </div>
              </form>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-slate-500">Try:</span>
                  {SAMPLE_QUERIES.map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      onClick={() => {
                        setQuery(sample);
                        runSearch(sample, { useCache: true });
                      }}
                      className="rounded-full border border-slate-800 bg-slate-950/70 px-2.5 py-1 text-xs text-slate-300 transition hover:border-slate-600 hover:text-white"
                    >
                      {sample}
                    </button>
                  ))}
                </div>
                {gpsStatus && <span className="text-xs text-amber-300">{gpsStatus}</span>}
              </div>
            </section>

            {error && (
              <div className="mt-4 flex items-center gap-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}

            {loading && (
              <div className="mt-6 space-y-4">
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <RefreshCw className="h-3.5 w-3.5 animate-spin text-emerald-400" />
                  {bridgeActive ? "Fetching live prices straight from your browser across Blinkit, Zepto, Instamart, and BigBasket..." : health?.adapter_mode === "mock" ? "Loading demo prices..." : "Fetching live prices across platforms (first Zepto request may take ~6-10s)..."}
                </div>
                <div className="grid gap-4 md:grid-cols-2">
                  {[1, 2, 3, 4].map((n) => (
                    <div
                      key={n}
                      className="h-48 animate-pulse rounded-2xl border border-slate-800 bg-slate-900/50"
                    />
                  ))}
                </div>
              </div>
            )}

            {!loading && result && (
              <section className="mt-6 space-y-4">
                <div className="flex flex-col justify-between gap-3 rounded-2xl border border-slate-800/80 bg-slate-900/40 p-3.5 lg:flex-row lg:items-center">
                  <div className="flex flex-wrap items-center gap-2">
                    {result.platform_statuses.map((st) => {
                      const meta = getPlatformMeta(st.platform);
                      return (
                        <div
                          key={st.platform}
                          title={st.error || `${meta.name}: ${st.items.length} items`}
                          className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs ${
                            st.ok
                              ? "border-slate-700/80 bg-slate-950/70 text-slate-200"
                              : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                          }`}
                        >
                          <span
                            className={`h-2 w-2 rounded-full ${st.ok ? meta.dotClass : "bg-rose-400"}`}
                          />
                          <span className="font-semibold">{meta.name}</span>
                          {st.ok ? (
                            <>
                              <span className="text-slate-400">{st.items.length} items</span>
                              <span className="font-mono text-slate-400">{st.latency_ms}ms</span>
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                  st.cached
                                    ? "bg-sky-500/15 text-sky-300"
                                    : "bg-emerald-500/15 text-emerald-300"
                                }`}
                              >
                                {st.cached ? "CACHED" : "LIVE"}
                              </span>
                            </>
                          ) : (
                            <span className="text-rose-300">Failed</span>
                          )}
                        </div>
                      );
                    })}

                    <button
                      type="button"
                      onClick={() => runSearch(result.query, { useCache: false })}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
                      title="Bypass cache and fetch fresh prices"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Refresh live
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="inline-flex items-center gap-1 text-slate-400">
                      <SlidersHorizontal className="h-3.5 w-3.5" />
                      Sort:
                    </span>
                    <div className="inline-flex rounded-lg border border-slate-700 bg-slate-950 p-0.5">
                      <button
                        type="button"
                        onClick={() => setSortBy("unit")}
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          sortBy === "unit"
                            ? "bg-emerald-500 text-slate-950"
                            : "text-slate-300 hover:text-white"
                        }`}
                      >
                        ₹ / 100g or ml
                      </button>
                      <button
                        type="button"
                        onClick={() => setSortBy("pack")}
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          sortBy === "pack"
                            ? "bg-emerald-500 text-slate-950"
                            : "text-slate-300 hover:text-white"
                        }`}
                      >
                        Pack price
                      </button>
                    </div>

                    <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-slate-300">
                      <input
                        type="checkbox"
                        checked={matchedOnly}
                        onChange={(e) => setMatchedOnly(e.target.checked)}
                        className="accent-emerald-500"
                      />
                      Matched only ({multiPlatformCount})
                    </label>

                    <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-slate-300">
                      <input
                        type="checkbox"
                        checked={inStockOnly}
                        onChange={(e) => setInStockOnly(e.target.checked)}
                        className="accent-emerald-500"
                      />
                      In stock
                    </label>
                  </div>
                </div>

                {result.platform_statuses.some((st) => !st.ok && st.error) && (
                  <div className="space-y-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                    {result.platform_statuses
                      .filter((st) => !st.ok && st.error)
                      .map((st) => (
                        <div key={st.platform} className="break-all">
                          <strong className="text-rose-100">
                            {getPlatformMeta(st.platform).name}:
                          </strong>{" "}
                          {st.error}
                        </div>
                      ))}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                  <span>
                    Showing <strong className="text-slate-200">{filteredGroups.length}</strong>{" "}
                    product groups from{" "}
                    <strong className="text-slate-200">{result.total_listings}</strong> listings for{" "}
                    <strong className="text-slate-200">&ldquo;{result.query}&rdquo;</strong>
                  </span>
                  <span className="font-mono">
                    Total: {result.total_latency_ms}ms · Grid:{" "}
                    {result.location.lat.toFixed(2)},{result.location.lon.toFixed(2)}
                  </span>
                </div>

                {filteredGroups.length > 0 ? (
                  <div className="grid gap-4 md:grid-cols-2">
                    {filteredGroups.map((group) => (
                      <ProductGroupCard
                        key={group.group_id}
                        group={group}
                        sortBy={sortBy}
                        inStockOnly={inStockOnly}
                      />
                    ))}
                  </div>
                ) : (
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/40 p-10 text-center text-sm text-slate-400">
                    No product groups match your current filters. Try unchecking{" "}
                    <strong className="text-slate-200">Matched only</strong> or searching another
                    item.
                  </div>
                )}
              </section>
            )}

            {!loading && !result && !error && (
              <section className="mt-12 rounded-2xl border border-dashed border-slate-800 bg-slate-900/20 p-10 text-center">
                <Layers className="mx-auto h-10 w-10 text-emerald-400/80" />
                <h2 className="mt-3 text-base font-semibold text-slate-100">
                  Compare real-time grocery prices by unit value
                </h2>
                <p className="mx-auto mt-1.5 max-w-md text-sm text-slate-400">
                  Search any everyday staple above to compare pack sizes across Blinkit and Zepto,
                  normalized automatically to ₹/100g, ₹/100ml, or ₹/pc.
                </p>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}