import { useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  RefreshCw,
  ShoppingBasket,
  Sparkles,
  XCircle,
} from "lucide-react";
import { compareBasket } from "../api";
import { getPlatformMeta } from "../constants";

const BASKET_PRESETS = [
  {
    label: "Daily Essentials",
    items: ["Amul milk", "Maggi", "Tata salt", "Amul butter", "Coca Cola"],
  },
  {
    label: "Snack Run",
    items: ["Maggi", "Coca Cola", "Lays chips", "Dairy Milk"],
  },
  {
    label: "Kitchen Restock",
    items: ["Aashirvaad atta", "Tata salt", "Fortune oil", "Amul butter"],
  },
];

function formatInr(amount) {
  if (amount == null) return "—";
  const num = Number(amount);
  return Number.isInteger(num) ? `₹${num}` : `₹${num.toFixed(2)}`;
}

function formatUnitPrice(opt) {
  if (!opt || opt.price_per_base_unit == null) return null;
  const label = opt.price_unit_label || "unit";
  return `₹${Number(opt.price_per_base_unit).toFixed(2)}/${label}`;
}

function parseItemLines(raw) {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function BasketComparator({ activeLocation }) {
  const [rawText, setRawText] = useState("Amul milk\nMaggi\nTata salt\nCoca Cola");
  const [mode, setMode] = useState("unit"); // "unit" | "pack"
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [basket, setBasket] = useState(null);

  const abortRef = useRef(null);

  async function runBasket(itemList, { useCache = true, nextMode = mode } = {}) {
    if (itemList.length === 0) return;

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);
    try {
      const data = await compareBasket(
        {
          items: itemList.slice(0, 20),
          mode: nextMode,
          lat: activeLocation.lat,
          lon: activeLocation.lon,
          pincode: activeLocation.pincode,
          useCache,
        },
        controller.signal,
      );
      setBasket(data);
    } catch (err) {
      if (err.name !== "AbortError") {
        setError(err.message || "Failed to compare basket.");
      }
    } finally {
      if (abortRef.current === controller) {
        setLoading(false);
      }
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    runBasket(parseItemLines(rawText), { useCache: true, nextMode: mode });
  }

  function handleModeSwitch(nextMode) {
    setMode(nextMode);
    if (basket) {
      runBasket(parseItemLines(rawText), { useCache: true, nextMode });
    }
  }

  const parsedItems = parseItemLines(rawText);
  const platformKeys = basket ? Object.keys(basket.single_platform_totals) : [];

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:p-5">
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white">Grocery List (up to 20 items)</h2>
              <p className="text-xs text-slate-400">
                Enter one item per line (or comma-separated). Comparing at{" "}
                <span className="text-slate-200">{activeLocation.label}</span>.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-slate-500">Presets:</span>
              {BASKET_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  onClick={() => {
                    setRawText(preset.items.join("\n"));
                    runBasket(preset.items, { useCache: true, nextMode: mode });
                  }}
                  className="rounded-full border border-slate-800 bg-slate-950/70 px-2.5 py-1 text-xs text-slate-300 transition hover:border-slate-600 hover:text-white"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <textarea
            rows={4}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            placeholder={"Amul milk\nMaggi\nTata salt\nCoca Cola"}
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 font-mono text-sm text-white placeholder-slate-500 outline-none transition focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/20"
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xs text-slate-400">
                {parsedItems.length} {parsedItems.length === 1 ? "item" : "items"} ready
                {parsedItems.length > 20 ? " (first 20 will be compared)" : ""}
              </span>
              <div className="inline-flex rounded-lg border border-slate-700 bg-slate-950 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => handleModeSwitch("unit")}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    mode === "unit"
                      ? "bg-emerald-500 text-slate-950"
                      : "text-slate-300 hover:text-white"
                  }`}
                >
                  Best unit value
                </button>
                <button
                  type="button"
                  onClick={() => handleModeSwitch("pack")}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    mode === "pack"
                      ? "bg-emerald-500 text-slate-950"
                      : "text-slate-300 hover:text-white"
                  }`}
                >
                  Cheapest pack
                </button>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {basket && (
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => runBasket(parsedItems, { useCache: false, nextMode: mode })}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Refresh live
                </button>
              )}

              <button
                type="submit"
                disabled={loading || parsedItems.length === 0}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-5 py-2 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading ? (
                  <>
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    Comparing Basket
                  </>
                ) : (
                  <>
                    <ShoppingBasket className="h-4 w-4" />
                    Compare Basket
                  </>
                )}
              </button>
            </div>
          </div>
        </form>
      </section>

      {error && (
        <div className="flex items-center gap-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      {loading && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <RefreshCw className="h-3.5 w-3.5 animate-spin text-emerald-400" />
            Querying all {parsedItems.length} items concurrently across platforms...
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="h-28 animate-pulse rounded-2xl border border-slate-800 bg-slate-900/50"
              />
            ))}
          </div>
        </div>
      )}

      {!loading && basket && (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-2xl border border-emerald-500/40 bg-emerald-500/[0.07] p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-emerald-300">
                  <Sparkles className="h-3.5 w-3.5" />
                  Split Order ({basket.mode === "unit" ? "Unit Value" : "Pack"})
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  {basket.total_latency_ms}ms
                </span>
              </div>
              <div className="mt-2 font-mono text-2xl font-bold text-white">
                {formatInr(basket.split_order_total)}
              </div>
              <p className="mt-1 text-xs text-slate-300">
                {basket.split_savings != null && basket.split_savings > 0
                  ? `Saves ${formatInr(basket.split_savings)} vs. best single-app checkout`
                  : basket.mode === "unit"
                    ? "Selected by lowest normalized unit price per item"
                    : "Best pack price picked per item across all apps"}
              </p>
            </div>

            {platformKeys.map((plat) => {
              const stats = basket.single_platform_totals[plat];
              const meta = getPlatformMeta(plat);
              const isBestSingle = basket.best_single_platform === plat;

              return (
                <div
                  key={plat}
                  className={`rounded-2xl border p-4 ${
                    isBestSingle
                      ? "border-slate-600 bg-slate-900/90"
                      : "border-slate-800 bg-slate-900/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${meta.badgeClass}`}
                    >
                      <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
                      {meta.name} Only
                    </span>
                    {stats.complete_basket ? (
                      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-400">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Complete
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-amber-300">
                        <XCircle className="h-3.5 w-3.5" />
                        Missing {stats.missing_items.length}
                      </span>
                    )}
                  </div>

                  <div className="mt-2 font-mono text-2xl font-bold text-white">
                    {formatInr(stats.subtotal)}
                  </div>

                  <p className="mt-1 text-xs text-slate-400">
                    {stats.complete_basket
                      ? isBestSingle
                        ? "Lowest single-app subtotal (1 delivery fee)"
                        : "All items available in one cart"
                      : `Unavailable: ${stats.missing_items.join(", ")}`}
                  </p>
                </div>
              );
            })}
          </div>

          <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/60">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                  <tr>
                    <th className="px-4 py-3">Requested Item</th>
                    <th className="px-4 py-3">Best Pick</th>
                    {platformKeys.map((plat) => (
                      <th key={plat} className="px-4 py-3 text-right">
                        {getPlatformMeta(plat).name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {basket.items.map((row) => (
                    <tr key={row.query} className="hover:bg-slate-900/80">
                      <td className="px-4 py-3 align-top">
                        <div className="font-medium text-slate-100">{row.query}</div>
                        {row.matched_title && (
                          <div className="mt-0.5 text-xs text-slate-400">
                            {row.matched_title}
                          </div>
                        )}
                      </td>

                      <td className="px-4 py-3 align-top">
                        {row.found && row.best_option ? (
                          <div className="space-y-0.5">
                            <div className="flex items-center gap-2">
                              <span
                                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                                  getPlatformMeta(row.best_option.platform).badgeClass
                                }`}
                              >
                                {getPlatformMeta(row.best_option.platform).name}
                              </span>
                              <span className="font-mono font-semibold text-emerald-300">
                                {formatInr(row.best_option.selling_price)}
                              </span>
                              {row.best_option.variant_text && (
                                <span className="text-xs text-slate-400">
                                  ({row.best_option.variant_text})
                                </span>
                              )}
                            </div>
                            {formatUnitPrice(row.best_option) && (
                              <div className="font-mono text-[11px] text-slate-400">
                                {formatUnitPrice(row.best_option)}
                              </div>
                            )}
                          </div>
                        ) : (
                          <span className="text-xs text-rose-300">Not found</span>
                        )}
                      </td>

                      {platformKeys.map((plat) => {
                        const opt = row.platform_options?.[plat];
                        const isBest =
                          row.best_option &&
                          opt &&
                          row.best_option.platform === plat &&
                          opt.selling_price === row.best_option.selling_price;

                        return (
                          <td key={plat} className="px-4 py-3 text-right align-top">
                            {opt ? (
                              <div className="inline-flex items-center justify-end gap-1.5">
                                <div>
                                  <div
                                    className={`font-mono font-semibold ${
                                      isBest ? "text-emerald-300" : "text-slate-200"
                                    }`}
                                  >
                                    {formatInr(opt.selling_price)}
                                  </div>
                                  <div className="text-[11px] text-slate-500">
                                    {[opt.variant_text, formatUnitPrice(opt)]
                                      .filter(Boolean)
                                      .join(" · ")}
                                  </div>
                                </div>
                                {opt.deep_link && (
                                  <a
                                    href={opt.deep_link}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    title={`Open on ${getPlatformMeta(plat).name}`}
                                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/80 text-slate-300 transition hover:border-slate-500 hover:text-white"
                                  >
                                    <ExternalLink className="h-3 w-3" />
                                  </a>
                                )}
                              </div>
                            ) : (
                              <span className="text-xs text-slate-600">—</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
