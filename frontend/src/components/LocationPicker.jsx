import { useEffect, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  LocateFixed,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { searchLocations } from "../api";
import { CITY_PRESETS } from "../constants";

export default function LocationPicker({
  activeLocation,
  savedLocations = [],
  onSelectLocation,
  onSaveLocation,
  onDeleteLocation,
  onUseGps,
  gpsBusy = false,
  compact = false,
  className = "",
}) {
  const [open, setOpen] = useState(false);
  const [searchText, setSearchText] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [searchErr, setSearchErr] = useState("");
  const [showManual, setShowManual] = useState(false);

  const [manualLabel, setManualLabel] = useState("");
  const [manualCoords, setManualCoords] = useState("");
  const [manualPincode, setManualPincode] = useState("");
  const [manualErr, setManualErr] = useState("");

  const rootRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const handleOutside = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  useEffect(() => {
    if (open && inputRef.current) {
      inputRef.current.focus();
    }
  }, [open]);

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
    }, 350);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, searchText]);

  function handlePickResult(item) {
    const loc = {
      id: item.id || `custom-${item.lat}-${item.lon}`,
      label: item.label,
      lat: Number(item.lat),
      lon: Number(item.lon),
      pincode: item.pincode || null,
      isCustom: true,
    };
    onSaveLocation?.(loc);
    onSelectLocation(loc);
    setSearchText("");
    setResults([]);
    setOpen(false);
  }

  function handleManualAdd(e) {
    e.preventDefault();
    setManualErr("");
    const parts = manualCoords
      .trim()
      .split(/[\s,]+/)
      .filter(Boolean);
    if (parts.length !== 2) {
      setManualErr("Enter latitude and longitude separated by a comma (e.g. 25.2797, 83.0007).");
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
      setManualErr("Coordinates out of range. Latitude: -90..90, Longitude: -180..180.");
      return;
    }
    const pin = manualPincode.trim();
    if (pin && !/^\d{6}$/.test(pin)) {
      setManualErr("Pincode must be 6 digits (or leave blank).");
      return;
    }
    const rlat = Number(lat.toFixed(4));
    const rlon = Number(lon.toFixed(4));
    const label = manualLabel.trim() || `Custom (${rlat}, ${rlon})`;
    const loc = {
      id: `custom-${rlat}-${rlon}`,
      label,
      lat: rlat,
      lon: rlon,
      pincode: pin || null,
      isCustom: true,
    };
    onSaveLocation?.(loc);
    onSelectLocation(loc);
    setManualLabel("");
    setManualCoords("");
    setManualPincode("");
    setShowManual(false);
    setOpen(false);
  }

  const qLower = searchText.trim().toLowerCase();
  const filteredSaved = qLower
    ? savedLocations.filter(
        (c) =>
          c.label.toLowerCase().includes(qLower) ||
          (c.pincode && c.pincode.includes(qLower)),
      )
    : savedLocations;
  const filteredPresets = qLower
    ? CITY_PRESETS.filter(
        (c) =>
          c.label.toLowerCase().includes(qLower) ||
          (c.pincode && c.pincode.includes(qLower)),
      )
    : CITY_PRESETS;

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        title={`Delivery location: ${activeLocation.label} (${activeLocation.lat}, ${activeLocation.lon})`}
        className={`flex w-full items-center justify-between gap-2 rounded-xl border border-slate-700 bg-slate-950 pl-3 pr-2.5 text-left text-sm text-slate-200 outline-none transition hover:border-slate-500 focus:border-emerald-500 ${
          compact ? "py-2" : "py-2.5"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <MapPin className="h-4 w-4 shrink-0 text-emerald-400" />
          <span className="truncate">{activeLocation.label}</span>
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <div className="absolute left-0 right-0 z-40 mt-2 w-full min-w-[300px] sm:w-[360px] rounded-2xl border border-slate-700/90 bg-slate-950 p-3 shadow-2xl shadow-black/70">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              ref={inputRef}
              type="text"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="Search area, city, landmark, or 6-digit pincode..."
              className="w-full rounded-xl border border-slate-700 bg-slate-900 py-2 pl-8 pr-8 text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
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
                  aria-label="Clear location search"
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )
            )}
          </div>

          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                onUseGps?.();
                setOpen(false);
              }}
              disabled={gpsBusy}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-emerald-300 transition hover:border-emerald-500/40 hover:bg-emerald-500/10 disabled:opacity-50"
            >
              <LocateFixed className="h-3.5 w-3.5" />
              {gpsBusy ? "Locating..." : "Use current GPS"}
            </button>
            <button
              type="button"
              onClick={() => setShowManual((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-slate-600 hover:text-white"
            >
              <Plus className="h-3.5 w-3.5" />
              Lat/Lon
            </button>
          </div>

          {showManual && (
            <form
              onSubmit={handleManualAdd}
              className="mt-2.5 space-y-2 rounded-xl border border-slate-800 bg-slate-900/80 p-2.5 text-xs"
            >
              <input
                type="text"
                value={manualLabel}
                onChange={(e) => setManualLabel(e.target.value)}
                placeholder="Label (e.g. Hostel, Home, Office)"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  value={manualCoords}
                  onChange={(e) => setManualCoords(e.target.value)}
                  placeholder="Lat, Lon (e.g. 25.2797, 83.0007)"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
                />
                <input
                  type="text"
                  value={manualPincode}
                  onChange={(e) => setManualPincode(e.target.value)}
                  placeholder="PIN"
                  maxLength={6}
                  className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white placeholder-slate-500 outline-none focus:border-emerald-500"
                />
              </div>
              {manualErr && <p className="text-[11px] text-rose-300">{manualErr}</p>}
              <button
                type="submit"
                className="w-full rounded-lg bg-emerald-500 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
              >
                Save &amp; Select Location
              </button>
            </form>
          )}

          <div className="mt-2.5 max-h-64 space-y-2 overflow-y-auto pr-0.5">
            {searchErr && <p className="px-1 text-[11px] text-rose-300">{searchErr}</p>}

            {searchText.trim().length >= 2 && (
              <div>
                <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Search Results (India)
                </div>
                {results.length > 0 ? (
                  <div className="space-y-1">
                    {results.map((item) => (
                      <button
                        key={item.id + item.full_address}
                        type="button"
                        onClick={() => handlePickResult(item)}
                        className="flex w-full items-start justify-between gap-2 rounded-lg px-2 py-1.5 text-left transition hover:bg-slate-900"
                      >
                        <div className="min-w-0">
                          <div className="truncate text-xs font-medium text-slate-100">
                            {item.label}
                          </div>
                          <div className="truncate text-[11px] text-slate-500">
                            {item.full_address}
                          </div>
                        </div>
                        <span className="shrink-0 font-mono text-[10px] text-slate-500">
                          {item.lat.toFixed(2)}, {item.lon.toFixed(2)}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  !searching &&
                  !searchErr && (
                    <p className="px-2 py-1 text-[11px] text-slate-500">
                      No matching places found. Try a nearby landmark, 6-digit pincode, or Lat/Lon.
                    </p>
                  )
                )}
              </div>
            )}

            {filteredSaved.length > 0 && (
              <div>
                <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Saved Locations
                </div>
                <div className="space-y-0.5">
                  {filteredSaved.map((loc) => {
                    const isSelected = activeLocation.id === loc.id;
                    return (
                      <div
                        key={loc.id}
                        className={`flex items-center justify-between gap-1 rounded-lg px-2 py-1.5 transition ${
                          isSelected ? "bg-emerald-500/10" : "hover:bg-slate-900"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelectLocation(loc);
                            setOpen(false);
                          }}
                          className="flex min-w-0 flex-1 items-center gap-2 text-left"
                        >
                          <Check
                            className={`h-3.5 w-3.5 shrink-0 ${
                              isSelected ? "text-emerald-400" : "opacity-0"
                            }`}
                          />
                          <div className="min-w-0">
                            <div className="truncate text-xs font-medium text-slate-100">
                              {loc.label}
                            </div>
                            <div className="font-mono text-[10px] text-slate-500">
                              {loc.lat}, {loc.lon}
                              {loc.pincode ? ` ? ${loc.pincode}` : ""}
                            </div>
                          </div>
                        </button>
                        <button
                          type="button"
                          onClick={() => onDeleteLocation?.(loc.id)}
                          title="Remove saved location"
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

            {filteredPresets.length > 0 && (
              <div>
                <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  City Presets
                </div>
                <div className="space-y-0.5">
                  {filteredPresets.map((city) => {
                    const isSelected = activeLocation.id === city.id;
                    return (
                      <button
                        key={city.id}
                        type="button"
                        onClick={() => {
                          onSelectLocation(city);
                          setOpen(false);
                        }}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left transition ${
                          isSelected ? "bg-emerald-500/10" : "hover:bg-slate-900"
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <Check
                            className={`h-3.5 w-3.5 shrink-0 ${
                              isSelected ? "text-emerald-400" : "opacity-0"
                            }`}
                          />
                          <span className="truncate text-xs text-slate-200">{city.label}</span>
                        </span>
                        <span className="shrink-0 font-mono text-[10px] text-slate-500">
                          {city.pincode}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          <p className="mt-2.5 border-t border-slate-800 pt-2 text-[10px] leading-relaxed text-slate-500">
            Custom coordinates switch Blinkit &amp; Zepto automatically. Instamart &amp; BigBasket
            use the delivery address set in their browser tabs.
          </p>
        </div>
      )}
    </div>
  );
}
