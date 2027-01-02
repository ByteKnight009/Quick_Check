import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Map as MapLibreMap, NavigationControl, setWorkerUrl } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";

if (typeof window !== "undefined") {
  setWorkerUrl(maplibreWorkerUrl);
}
import {
  Building2,
  Check,
  ChevronDown,
  Home,
  Layers,
  LocateFixed,
  MapPin,
  Navigation,
  Plus,
  RefreshCw,
  Search,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { reverseLocation, searchLocations } from "../api";
import { checkLocationViaBridge } from "../bridge";
import { CITY_PRESETS, getPlatformMeta } from "../constants";

const OLA_MAPS_API_KEY = (import.meta.env.VITE_OLA_MAPS_API_KEY || "").trim();
const CHECK_PLATFORMS = ["blinkit", "zepto", "instamart", "bigbasket"];

const ADDRESS_TAGS = [
  { id: "Home", label: "Home", Icon: Home },
  { id: "Hostel", label: "Hostel", Icon: Building2 },
  { id: "Work", label: "Work", Icon: Building2 },
  { id: "Other", label: "Other", Icon: Tag },
];

const OLA_STYLE_IDS = {
  light: "default-light-standard",
  dark: "default-dark-standard",
  satellite: "default-dark-standard-satellite",
};

function buildOlaStyleUrl(styleKey, apiKey) {
  const styleId = OLA_STYLE_IDS[styleKey] || OLA_STYLE_IDS.light;
  return `https://api.olamaps.io/tiles/vector/v1/styles/${styleId}/style.json?api_key=${encodeURIComponent(apiKey)}`;
}

function injectSharpEsriSatellite(map) {
  if (!map || map.getSource("qc-esri-sat")) return;
  const layers = map.getStyle()?.layers || [];
  let lastRasterIdx = -1;
  const olaRasterIds = [];
  for (let i = 0; i < layers.length; i += 1) {
    if (layers[i].type === "raster") {
      lastRasterIdx = i;
      olaRasterIds.push(layers[i].id);
    }
  }
  const beforeId =
    lastRasterIdx >= 0 && lastRasterIdx + 1 < layers.length
      ? layers[lastRasterIdx + 1].id
      : layers.find((l) => l.type === "line" || l.type === "symbol")?.id;

  map.addSource("qc-esri-sat", {
    type: "raster",
    tiles: [
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    ],
    tileSize: 256,
    maxzoom: 19,
  });

  map.addLayer(
    {
      id: "qc-esri-sat-layer",
      type: "raster",
      source: "qc-esri-sat",
      paint: {
        "raster-fade-duration": 150,
      },
    },
    beforeId,
  );

  for (const id of olaRasterIds) {
    try {
      map.setLayoutProperty(id, "visibility", "none");
    } catch {
      // ignore if layer cannot be toggled
    }
  }
}

function buildLeafletLayerGroup(style) {
  if (style === "satellite") {
    return L.layerGroup([
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        {
          attribution: "Imagery &copy; Esri",
          maxZoom: 20,
          maxNativeZoom: 19,
        },
      ),
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 20,
          maxNativeZoom: 19,
          opacity: 0.9,
        },
      ),
      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 20,
          maxNativeZoom: 19,
        },
      ),
    ]);
  }
  return L.layerGroup([
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 20,
      maxNativeZoom: 19,
    }),
  ]);
}

export default function LocationPicker({
  activeLocation,
  savedLocations = [],
  onSelectLocation,
  onSaveLocation,
  onDeleteLocation,
  gpsBusy = false,
  bridgeActive = false,
  bridgeVersion = null,
  compact = false,
  className = "",
}) {
  const [open, setOpen] = useState(false);

  // Search autocomplete
  const [searchText, setSearchText] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [searchErr, setSearchErr] = useState("");

  // Map & center pin state
  const [pinCoords, setPinCoords] = useState({
    lat: activeLocation.lat,
    lon: activeLocation.lon,
  });
  const [resolved, setResolved] = useState({
    label: activeLocation.label,
    fullAddress: activeLocation.fullAddress || activeLocation.label,
    pincode: activeLocation.pincode || null,
  });
  const [isDragging, setIsDragging] = useState(false);
  const [olaFailed, setOlaFailed] = useState(false);
  const useOlaMap = Boolean(OLA_MAPS_API_KEY) && !olaFailed;

  const [mapStyle, setMapStyle] = useState(() => {
    try {
      const saved = localStorage.getItem("quickcheck_map_style_v2");
      if (saved) return saved;
    } catch {
      // ignore storage errors
    }
    return OLA_MAPS_API_KEY ? "light" : "satellite";
  });

  const [resolvingPin, setResolvingPin] = useState(false);
  const [modalGpsBusy, setModalGpsBusy] = useState(false);
  const [modalGpsErr, setModalGpsErr] = useState("");
  const [modalGpsNotice, setModalGpsNotice] = useState("");
  const [checkingAvail, setCheckingAvail] = useState(false);
  const [availResults, setAvailResults] = useState(null);
  const [availErr, setAvailErr] = useState("");
  const availAbortRef = useRef(null);

  // Tag & optional custom nickname before confirming
  const [addressTag, setAddressTag] = useState("");
  const [customNickname, setCustomNickname] = useState("");

  // Manual coordinates fallback
  const [showManual, setShowManual] = useState(false);
  const [manualCoords, setManualCoords] = useState("");
  const [manualPincode, setManualPincode] = useState("");
  const [manualErr, setManualErr] = useState("");

  const mapContainerRef = useRef(null);
  const mapControllerRef = useRef(null);
  const leafletLayerRef = useRef(null);
  const searchInputRef = useRef(null);
  const skipNextReverseRef = useRef(false);
  const reverseAbortRef = useRef(null);
  const reverseTimerRef = useRef(null);
  const initialStyleRef = useRef(mapStyle);
  const currentStyleRef = useRef(mapStyle);

  // Reset modal draft state each time it opens
  useEffect(() => {
    if (!open) return undefined;
    initialStyleRef.current = mapStyle;
    setPinCoords({ lat: activeLocation.lat, lon: activeLocation.lon });
    setResolved({
      label: activeLocation.label,
      fullAddress: activeLocation.fullAddress || activeLocation.label,
      pincode: activeLocation.pincode || null,
    });
    setAddressTag(activeLocation.tag || "");
    setCustomNickname("");
    setSearchText("");
    setResults([]);
    setModalGpsNotice("");
    setSearchErr("");
    setModalGpsErr("");
    setModalGpsNotice("");
    setAvailResults(null);
    setAvailErr("");
    setCheckingAvail(false);
    setModalGpsNotice("");
    setShowManual(false);
    setManualErr("");

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const handleKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", handleKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", handleKey);
    };
  }, [open, activeLocation]);

  // Mount MapLibre GL JS (Ola Maps) or Leaflet fallback inside modal
  useEffect(() => {
    if (!open || !mapContainerRef.current) return undefined;

    const triggerReverse = (lat, lon) => {
      if (reverseTimerRef.current) clearTimeout(reverseTimerRef.current);
      if (reverseAbortRef.current) reverseAbortRef.current.abort();

      setResolvingPin(true);
      reverseTimerRef.current = setTimeout(async () => {
        const controller = new AbortController();
        reverseAbortRef.current = controller;
        try {
          const rev = await reverseLocation(lat, lon, controller.signal);
          if (rev && !controller.signal.aborted) {
            setResolved({
              label: rev.label || `Pinned (${lat}, ${lon})`,
              fullAddress: rev.full_address || rev.label || `${lat}, ${lon}`,
              pincode: rev.pincode || null,
            });
          }
        } catch (err) {
          if (err.name !== "AbortError") {
            setResolved({
              label: `Pinned (${lat}, ${lon})`,
              fullAddress: `${lat}, ${lon}`,
              pincode: null,
            });
          }
        } finally {
          if (!controller.signal.aborted) {
            setResolvingPin(false);
          }
        }
      }, 420);
    };

    const handleMoveEnd = (lat, lon) => {
      setIsDragging(false);
      setPinCoords({ lat, lon });
      setAvailResults(null);
      setAvailErr("");
      if (skipNextReverseRef.current) {
        skipNextReverseRef.current = false;
        return;
      }
      triggerReverse(lat, lon);
    };

    if (useOlaMap) {
      let styleLoaded = false;
      const startStyle = OLA_STYLE_IDS[initialStyleRef.current]
        ? initialStyleRef.current
        : "light";

      let map;
      try {
        map = new MapLibreMap({
          container: mapContainerRef.current,
          style: buildOlaStyleUrl(startStyle, OLA_MAPS_API_KEY),
          center: [activeLocation.lon, activeLocation.lat],
          zoom: 16.5,
          maxZoom: 20,
          attributionControl: false,
          transformRequest: (url) => {
            if (url.includes("api.olamaps.io") && !url.includes("api_key=")) {
              const sep = url.includes("?") ? "&" : "?";
              return { url: `${url}${sep}api_key=${encodeURIComponent(OLA_MAPS_API_KEY)}` };
            }
            return { url };
          },
        });
      } catch {
        setOlaFailed(true);
        return undefined;
      }

      map.addControl(new NavigationControl({ showCompass: false }), "top-left");

      map.on("load", () => {
        styleLoaded = true;
      });

      map.on("style.load", () => {
        if (currentStyleRef.current === "satellite") {
          injectSharpEsriSatellite(map);
        }
      });

      map.on("error", (ev) => {
        const status = ev?.error?.status;
        if (!styleLoaded && (status === 401 || status === 403 || status === 404)) {
          setOlaFailed(true);
        }
      });

      map.on("movestart", () => {
        setIsDragging(true);
      });

      map.on("moveend", () => {
        const center = map.getCenter();
        handleMoveEnd(Number(center.lat.toFixed(4)), Number(center.lng.toFixed(4)));
      });

      const resizeTimer = setTimeout(() => map.resize(), 80);
      mapControllerRef.current = {
        engine: "ola",
        map,
        setView: (lat, lon, zoom) => {
          map.flyTo({ center: [lon, lat], zoom, duration: 550 });
        },
      };

      return () => {
        clearTimeout(resizeTimer);
        if (reverseTimerRef.current) clearTimeout(reverseTimerRef.current);
        if (reverseAbortRef.current) reverseAbortRef.current.abort();
        map.remove();
        mapControllerRef.current = null;
      };
    }

    // Fallback: Leaflet + Esri Hybrid Satellite / OpenStreetMap
    const map = L.map(mapContainerRef.current, {
      center: [activeLocation.lat, activeLocation.lon],
      zoom: 17,
      maxZoom: 20,
      zoomControl: true,
    });

    const startLeafletStyle = initialStyleRef.current === "street" ? "street" : "satellite";
    const group = buildLeafletLayerGroup(startLeafletStyle);
    group.addTo(map);
    leafletLayerRef.current = group;

    const invalidateTimer = setTimeout(() => map.invalidateSize(), 80);

    map.on("movestart", () => {
      setIsDragging(true);
    });

    map.on("moveend", () => {
      const center = map.getCenter();
      handleMoveEnd(Number(center.lat.toFixed(4)), Number(center.lng.toFixed(4)));
    });

    mapControllerRef.current = {
      engine: "leaflet",
      map,
      setView: (lat, lon, zoom) => {
        map.setView([lat, lon], zoom, { animate: true });
      },
    };

    return () => {
      clearTimeout(invalidateTimer);
      if (reverseTimerRef.current) clearTimeout(reverseTimerRef.current);
      if (reverseAbortRef.current) reverseAbortRef.current.abort();
      if (leafletLayerRef.current) {
        leafletLayerRef.current.remove();
        leafletLayerRef.current = null;
      }
      map.remove();
      mapControllerRef.current = null;
    };
  }, [open, activeLocation.lat, activeLocation.lon, useOlaMap]);

  // Switch map layer/style without resetting pan or zoom
  useEffect(() => {
    const ctrl = mapControllerRef.current;
    if (!open || !ctrl) return;
    if (ctrl.engine === "ola") {
      const key = OLA_STYLE_IDS[mapStyle] ? mapStyle : "light";
      ctrl.map.setStyle(buildOlaStyleUrl(key, OLA_MAPS_API_KEY));
    } else {
      if (leafletLayerRef.current) {
        leafletLayerRef.current.remove();
      }
      const key = mapStyle === "street" ? "street" : "satellite";
      const nextGroup = buildLeafletLayerGroup(key);
      nextGroup.addTo(ctrl.map);
      leafletLayerRef.current = nextGroup;
    }
  }, [open, mapStyle]);

  // Debounced India locality/pincode autocomplete
  useEffect(() => {
    if (!open) return undefined;
    const q = searchText.trim();
    if (q.length < 2) {
      setResults([]);
      setSearching(false);
      setSearchErr("");
      return undefined;
    }

    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setSearching(true);
      setSearchErr("");
      try {
        const data = await searchLocations(q, controller.signal);
        setResults(Array.isArray(data?.results) ? data.results : []);
      } catch (err) {
        if (err.name !== "AbortError") {
          setSearchErr(err.message || "Location lookup failed.");
          setResults([]);
        }
      } finally {
        if (!controller.signal.aborted) {
          setSearching(false);
        }
      }
    }, 320);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, searchText]);

  function handleChangeMapStyle(nextStyle) {
    currentStyleRef.current = nextStyle;
    setMapStyle(nextStyle);
    try {
      localStorage.setItem("quickcheck_map_style_v2", nextStyle);
    } catch {
      // ignore storage errors
    }
  }

  function flyMapTo(lat, lon, zoom = 17, preResolved = null) {
    const rlat = Number(Number(lat).toFixed(4));
    const rlon = Number(Number(lon).toFixed(4));
    setPinCoords({ lat: rlat, lon: rlon });
    setAvailResults(null);
    setAvailErr("");

    if (preResolved) {
      skipNextReverseRef.current = true;
      setResolved(preResolved);
      setResolvingPin(false);
    } else {
      skipNextReverseRef.current = false;
    }

    if (mapControllerRef.current) {
      mapControllerRef.current.setView(rlat, rlon, zoom);
    }
  }

  function handlePickSuggestion(item) {
    flyMapTo(item.lat, item.lon, 17, {
      label: item.label,
      fullAddress: item.full_address || item.label,
      pincode: item.pincode || null,
    });
    setSearchText("");
    setResults([]);
  }

  function handleDetectGpsInModal() {
    if (!navigator.geolocation) {
      setModalGpsErr("Geolocation is unavailable in this browser.");
      return;
    }
    setModalGpsBusy(true);
    setModalGpsErr("");
    setModalGpsNotice("");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setModalGpsBusy(false);
        const lat = Number(pos.coords.latitude.toFixed(4));
        const lon = Number(pos.coords.longitude.toFixed(4));
        const acc = Math.round(pos.coords.accuracy || 0);
        if (acc > 3000) {
          const km = (acc / 1000).toFixed(1);
          setModalGpsNotice(
            `Desktop browser only gave a rough IP estimate (~${km} km radius), so the pin was not moved. Search your area/pincode above or enable Windows Location Services.`,
          );
          return;
        }
        const zoom = acc > 500 ? 14 : acc > 150 ? 16 : 18;
        if (acc > 200) {
          const distLabel = acc >= 1000 ? `${(acc / 1000).toFixed(1)} km` : `${acc} m`;
          setModalGpsNotice(
            `Browser location is approximate (~${distLabel} radius). Drag the map pin to your exact building or search your area above.`,
          );
        }
        flyMapTo(lat, lon, zoom, null);
      },
      (err) => {
        setModalGpsBusy(false);
        setModalGpsErr(err.message || "Location permission denied.");
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 },
    );
  }

  function handleManualJump(e) {
    e.preventDefault();
    setManualErr("");
    const parts = manualCoords
      .trim()
      .split(/[\s,]+/)
      .filter(Boolean);
    if (parts.length !== 2) {
      setManualErr("Paste lat, lon separated by comma (e.g. 25.2797, 83.0007).");
      return;
    }
    const lat = Number(parts[0]);
    const lon = Number(parts[1]);
    if (
      !Number.isFinite(lat) ||
      !Number.isFinite(lon) ||
      lat < -90 ||
      lat > 90 ||
      lon < -180 ||
      lon > 180
    ) {
      setManualErr("Coordinates out of range (-90..90, -180..180).");
      return;
    }
    const pin = manualPincode.trim();
    if (pin && !/^\d{6}$/.test(pin)) {
      setManualErr("Pincode must be 6 digits (or leave blank).");
      return;
    }
    if (pin) {
      flyMapTo(lat, lon, 17, {
        label: `Custom (${lat.toFixed(4)}, ${lon.toFixed(4)})`,
        fullAddress: `${lat.toFixed(4)}, ${lon.toFixed(4)} (${pin})`,
        pincode: pin,
      });
    } else {
      flyMapTo(lat, lon, 17, null);
    }
    setShowManual(false);
  }

  async function handleCheckAvailability() {
    if (availAbortRef.current) availAbortRef.current.abort();
    const controller = new AbortController();
    availAbortRef.current = controller;
    setCheckingAvail(true);
    setAvailErr("");
    setAvailResults(null);
    try {
      const res = await checkLocationViaBridge(
        {
          lat: pinCoords.lat,
          lon: pinCoords.lon,
          pincode: resolved.pincode || null,
          label: resolved.label || "",
        },
        controller.signal,
      );
      if (!controller.signal.aborted) {
        setAvailResults(res);
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        setAvailErr(err.message || "Availability check failed.");
      }
    } finally {
      if (availAbortRef.current === controller) {
        setCheckingAvail(false);
      }
    }
  }

  function handleConfirmPinnedLocation() {
    const baseLabel = resolved.label || `Pinned (${pinCoords.lat}, ${pinCoords.lon})`;
    const nick = customNickname.trim();
    const finalLabel = nick ? `${nick} \u2014 ${baseLabel}` : baseLabel;

    const loc = {
      id: `custom-${pinCoords.lat.toFixed(4)}-${pinCoords.lon.toFixed(4)}`,
      label: finalLabel,
      fullAddress: resolved.fullAddress || finalLabel,
      lat: pinCoords.lat,
      lon: pinCoords.lon,
      pincode: resolved.pincode || null,
      tag: addressTag || null,
      isCustom: true,
    };
    onSaveLocation?.(loc);
    onSelectLocation(loc);
    setOpen(false);
  }

  const styleOptions = useOlaMap
    ? [
        { id: "light", label: "Map" },
        { id: "dark", label: "Dark" },
        { id: "satellite", label: "Satellite" },
      ]
    : [
        { id: "satellite", label: "Satellite" },
        { id: "street", label: "Street" },
      ];

  const activeStyleId = styleOptions.some((o) => o.id === mapStyle)
    ? mapStyle
    : styleOptions[0].id;

  const modal = open
    ? createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-3 backdrop-blur-sm sm:p-5"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setOpen(false);
          }}
        >
          <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700/90 bg-slate-950 shadow-2xl shadow-black/80">
            {/* Modal Header */}
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3.5 sm:px-5">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-semibold text-white">Select Delivery Location</h2>
                  {useOlaMap && (
                    <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                      Ola Maps
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-400">
                  Search any locality or pincode, or move the map pin to set your exact delivery spot
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close location picker"
                className="rounded-lg border border-slate-800 p-1.5 text-slate-400 transition hover:border-slate-600 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="grid flex-1 overflow-y-auto [color-scheme:dark] lg:grid-cols-12">
              {/* Left Column: Search + Interactive Map + Address Confirmation */}
              <div className="flex flex-col border-b border-slate-800 p-4 lg:col-span-7 lg:border-b-0 lg:border-r">
                {/* Search Bar + GPS */}
                <div className="relative flex gap-2">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <input
                      ref={searchInputRef}
                      type="text"
                      value={searchText}
                      onChange={(e) => setSearchText(e.target.value)}
                      placeholder="Search area, society, landmark, or 6-digit pincode..."
                      className="w-full rounded-xl border border-slate-700 bg-slate-900 py-2.5 pl-9 pr-8 text-xs text-white placeholder-slate-500 outline-none transition focus:border-emerald-500"
                    />
                    {searching ? (
                      <RefreshCw className="absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 animate-spin text-emerald-400" />
                    ) : (
                      searchText && (
                        <button
                          type="button"
                          onClick={() => {
                            setSearchText("");
                            setResults([]);
                          }}
                          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-white"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      )
                    )}

                    {/* Floating Search Results Dropdown */}
                    {searchText.trim().length >= 2 &&
                      (results.length > 0 || searchErr || !searching) && (
                        <div className="absolute left-0 right-0 top-full z-[1000] mt-1.5 max-h-56 overflow-y-auto [color-scheme:dark] rounded-xl border border-slate-700 bg-slate-950 p-1.5 shadow-2xl">
                          {searchErr ? (
                            <p className="px-2.5 py-2 text-xs text-rose-300">{searchErr}</p>
                          ) : results.length > 0 ? (
                            results.map((item) => (
                              <button
                                key={item.id + item.full_address}
                                type="button"
                                onClick={() => handlePickSuggestion(item)}
                                className="flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition hover:bg-slate-900"
                              >
                                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                                <div className="min-w-0 flex-1">
                                  <div className="truncate text-xs font-medium text-slate-100">
                                    {item.label}
                                  </div>
                                  <div className="truncate text-[11px] text-slate-500">
                                    {item.full_address}
                                  </div>
                                </div>
                              </button>
                            ))
                          ) : (
                            !searching && (
                              <p className="px-2.5 py-2 text-xs text-slate-500">
                                No matches found. Try a nearby landmark, pincode, or Lat/Lon.
                              </p>
                            )
                          )}
                        </div>
                      )}
                  </div>

                  <button
                    type="button"
                    onClick={handleDetectGpsInModal}
                    disabled={modalGpsBusy || gpsBusy}
                    title="Detect my current location"
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs font-medium text-emerald-300 transition hover:bg-emerald-500/20 disabled:opacity-50"
                  >
                    <LocateFixed
                      className={`h-3.5 w-3.5 ${modalGpsBusy ? "animate-pulse" : ""}`}
                    />
                    <span className="hidden sm:inline">
                      {modalGpsBusy ? "Locating..." : "Detect"}
                    </span>
                  </button>
                </div>

                {modalGpsErr && (
                  <p className="mt-1.5 text-[11px] text-rose-300">{modalGpsErr}</p>
                )}
                {modalGpsNotice && (
                  <p className="mt-1.5 text-[11px] text-amber-300">{modalGpsNotice}</p>
                )}

                {/* Interactive Map Viewport with Fixed Center Pin */}
                <div className="relative mt-3 h-72 w-full overflow-hidden rounded-xl border border-slate-700/80 bg-slate-900 sm:h-80">
                  <div ref={mapContainerRef} className="h-full w-full" />

                  {/* Layer Switcher */}
                  <div className="absolute right-2.5 top-2.5 z-[500] inline-flex items-center gap-0.5 rounded-lg border border-slate-700/90 bg-slate-950/90 p-0.5 text-[11px] shadow-lg backdrop-blur-sm">
                    <Layers className="ml-1.5 mr-1 h-3 w-3 text-slate-400" />
                    {styleOptions.map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => handleChangeMapStyle(opt.id)}
                        className={`rounded-md px-2 py-1 font-medium transition ${
                          activeStyleId === opt.id
                            ? "bg-emerald-500 text-slate-950"
                            : "text-slate-300 hover:text-white"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>

                  {/* Fixed Center Pin */}
                  <div className="pointer-events-none absolute inset-0 z-[500] flex items-center justify-center">
                    <div className="relative -translate-y-4">
                      <div
                        className={`flex flex-col items-center transition-transform duration-150 ${
                          isDragging ? "-translate-y-2 scale-105" : "translate-y-0"
                        }`}
                      >
                        <div className="mb-1 whitespace-nowrap rounded-full bg-slate-950/90 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-300 shadow-lg ring-1 ring-emerald-500/40">
                          {isDragging ? "Move map to adjust" : "Deliver here"}
                        </div>
                        <div className="flex h-9 w-9 items-center justify-center rounded-full bg-emerald-500 text-slate-950 shadow-lg shadow-emerald-950/80 ring-4 ring-emerald-500/25">
                          <MapPin className="h-5 w-5 fill-slate-950/15" />
                        </div>
                      </div>
                      <div
                        className={`mx-auto mt-0.5 h-1.5 rounded-full bg-slate-950/60 blur-[1px] transition-all duration-150 ${
                          isDragging ? "w-2.5 opacity-40" : "w-4 opacity-75"
                        }`}
                      />
                    </div>
                  </div>
                </div>

                {/* Resolved Pinned Address Card + Live 4-App Check + Save Controls */}
                <div className="mt-3 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <Navigation className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        <span className="truncate text-sm font-semibold text-white">
                          {resolvingPin ? "Resolving address..." : resolved.label}
                        </span>
                        {resolved.pincode && (
                          <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                            {resolved.pincode}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-slate-400">
                        {resolved.fullAddress}
                      </p>
                    </div>
                    <span className="shrink-0 font-mono text-[10px] text-slate-500">
                      {pinCoords.lat.toFixed(4)}, {pinCoords.lon.toFixed(4)}
                    </span>
                  </div>

                  {/* Optional Tag + Custom Label */}
                  <div className="mt-3 flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-slate-400">Save as:</span>
                    {ADDRESS_TAGS.map(({ id, label, Icon }) => {
                      const active = addressTag === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => setAddressTag(active ? "" : id)}
                          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                            active
                              ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-200"
                              : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500"
                          }`}
                        >
                          <Icon className="h-3 w-3" />
                          {label}
                        </button>
                      );
                    })}
                    <input
                      type="text"
                      value={customNickname}
                      onChange={(e) => setCustomNickname(e.target.value)}
                      placeholder="Optional label (e.g. Hostel Gate)"
                      className="min-w-[150px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
                    />
                  </div>

                  {/* Live 4-App Serviceability & ETA Check */}
                  <div className="mt-3 rounded-lg border border-slate-800/90 bg-slate-950/70 p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-medium text-slate-300">
                        Live delivery check (Blinkit, Zepto, Instamart, BigBasket)
                      </span>
                      <button
                        type="button"
                        onClick={handleCheckAvailability}
                        disabled={!bridgeActive || checkingAvail || resolvingPin}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-200 transition hover:bg-cyan-500/20 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <RefreshCw className={`h-3 w-3 ${checkingAvail ? "animate-spin" : ""}`} />
                        {checkingAvail ? "Checking 4 apps..." : "Check availability"}
                      </button>
                    </div>

                    {!bridgeActive && (
                      <p className="mt-1.5 text-[11px] text-slate-500">
                        Turn on Browser Bridge ({bridgeVersion ? `v${bridgeVersion}` : "v0.2.3"}) to
                        verify live store availability &amp; ETA before confirming.
                      </p>
                    )}

                    {availErr && (
                      <p className="mt-1.5 text-[11px] text-amber-300">{availErr}</p>
                    )}

                    {availResults && (
                      <div className="mt-2 grid grid-cols-2 gap-1.5">
                        {CHECK_PLATFORMS.map((plat) => {
                          const meta = getPlatformMeta(plat);
                          const info = availResults[plat] || { status: "error", detail: "No response" };
                          const tone =
                            info.status === "serviceable"
                              ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
                              : info.status === "unserviceable"
                                ? "border-rose-500/35 bg-rose-500/10 text-rose-200"
                                : "border-amber-500/35 bg-amber-500/10 text-amber-200";
                          return (
                            <div
                              key={plat}
                              title={info.detail || ""}
                              className={`flex items-center justify-between gap-1.5 rounded-lg border px-2 py-1.5 text-[11px] ${tone}`}
                            >
                              <span className="inline-flex items-center gap-1.5 font-medium">
                                <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
                                {meta.name}
                              </span>
                              <span className="truncate font-mono text-[10px]">
                                {info.status === "serviceable"
                                  ? info.eta || info.detail || "OK"
                                  : info.status === "unserviceable"
                                    ? "Unavailable"
                                    : "Error"}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={handleConfirmPinnedLocation}
                    disabled={resolvingPin}
                    className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-500 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
                  >
                    <Check className="h-4 w-4" />
                    Confirm Delivery Location
                  </button>
                </div>
              </div>

              {/* Right Column: Saved Addresses + Presets + Manual Lat/Lon */}
              <div className="flex flex-col justify-between p-4 lg:col-span-5">
                <div className="space-y-4">
                  {savedLocations.length > 0 && (
                    <div>
                      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Saved Addresses
                      </div>
                      <div className="max-h-48 space-y-1.5 overflow-y-auto [color-scheme:dark] pr-1">
                        {savedLocations.map((loc) => {
                          const isSelected = activeLocation.id === loc.id;
                          return (
                            <div
                              key={loc.id}
                              className={`flex items-start justify-between gap-2 rounded-xl border p-2.5 transition ${
                                isSelected
                                  ? "border-emerald-500/50 bg-emerald-500/10"
                                  : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                              }`}
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  onSelectLocation(loc);
                                  setOpen(false);
                                }}
                                className="min-w-0 flex-1 text-left"
                              >
                                <div className="flex items-center gap-1.5">
                                  {loc.tag && (
                                    <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                                      {loc.tag}
                                    </span>
                                  )}
                                  <span className="truncate text-xs font-semibold text-slate-100">
                                    {loc.label}
                                  </span>
                                </div>
                                {loc.fullAddress && loc.fullAddress !== loc.label && (
                                  <p className="mt-0.5 truncate text-[11px] text-slate-400">
                                    {loc.fullAddress}
                                  </p>
                                )}
                                <p className="mt-0.5 font-mono text-[10px] text-slate-500">
                                  {loc.lat}, {loc.lon}
                                  {loc.pincode ? ` \u00B7 ${loc.pincode}` : ""}
                                </p>
                              </button>
                              <button
                                type="button"
                                onClick={() => onDeleteLocation?.(loc.id)}
                                title="Delete saved address"
                                className="rounded p-1 text-slate-500 transition hover:bg-slate-800 hover:text-rose-300"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Quick City Presets
                    </div>
                    <div className="grid grid-cols-1 gap-1 sm:grid-cols-2 lg:grid-cols-1">
                      {CITY_PRESETS.map((city) => {
                        const isSelected = activeLocation.id === city.id;
                        return (
                          <button
                            key={city.id}
                            type="button"
                            onClick={() => {
                              onSelectLocation(city);
                              setOpen(false);
                            }}
                            className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
                              isSelected
                                ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-200"
                                : "border-slate-800/80 bg-slate-900/40 text-slate-200 hover:border-slate-700 hover:bg-slate-900"
                            }`}
                          >
                            <span className="truncate">{city.label}</span>
                            <span className="shrink-0 font-mono text-[10px] text-slate-500">
                              {city.pincode}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Collapsible Manual Lat/Lon Jump */}
                  <div>
                    <button
                      type="button"
                      onClick={() => setShowManual((prev) => !prev)}
                      className="inline-flex items-center gap-1.5 text-xs text-slate-400 transition hover:text-slate-200"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      {showManual ? "Hide manual coordinates" : "Paste Google Maps coordinates"}
                    </button>
                    {showManual && (
                      <form
                        onSubmit={handleManualJump}
                        className="mt-2 space-y-2 rounded-xl border border-slate-800 bg-slate-900/70 p-2.5 text-xs"
                      >
                        <div className="flex gap-2">
                          <input
                            type="text"
                            value={manualCoords}
                            onChange={(e) => setManualCoords(e.target.value)}
                            placeholder="25.2797, 83.0007"
                            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
                          />
                          <input
                            type="text"
                            value={manualPincode}
                            onChange={(e) => setManualPincode(e.target.value)}
                            placeholder="PIN"
                            maxLength={6}
                            className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
                          />
                        </div>
                        {manualErr && <p className="text-[11px] text-rose-300">{manualErr}</p>}
                        <button
                          type="submit"
                          className="w-full rounded-lg border border-emerald-500/40 bg-emerald-500/15 py-1.5 font-medium text-emerald-200 transition hover:bg-emerald-500/25"
                        >
                          Move Pin to Coordinates
                        </button>
                      </form>
                    )}
                  </div>
                </div>

                <p className="mt-4 border-t border-slate-800 pt-2.5 text-[11px] leading-relaxed text-slate-500">
                  Bridge v0.2.3 syncs your pinned location across Blinkit, Zepto, Instamart, and
                  BigBasket automatically.
                </p>
              </div>
            </div>
          </div>
        </div>,
        document.body,
      )
    : null;

  return (
    <div className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={`Delivery location: ${activeLocation.label} (${activeLocation.lat}, ${activeLocation.lon})`}
        className={`flex w-full items-center justify-between gap-2 rounded-xl border border-slate-700 bg-slate-950 pl-3 pr-2.5 text-left text-sm text-slate-200 outline-none transition hover:border-slate-500 focus:border-emerald-500 ${
          compact ? "py-2" : "py-2.5"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <MapPin className="h-4 w-4 shrink-0 text-emerald-400" />
          {activeLocation.tag && (
            <span className="shrink-0 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
              {activeLocation.tag}
            </span>
          )}
          <span className="truncate">{activeLocation.label}</span>
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
      </button>
      {modal}
    </div>
  );
}
