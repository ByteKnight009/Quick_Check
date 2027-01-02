import { useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  ReceiptIndianRupee,
  RefreshCw,
  ShoppingBasket,
  Sparkles,
  XCircle,
} from "lucide-react";
import { compareBasket } from "../api";
import { compareViaBridge } from "../bridge";
import { getLocalCompare, setLocalCompare } from "../localCache";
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

const MEMBERSHIP_PASSES = [
  { platform: "zepto", label: "Zepto Pass" },
  { platform: "instamart", label: "Swiggy One" },
  { platform: "bigbasket", label: "bbstar" },
  { platform: "flipkart_minutes", label: "Flipkart VIP" },
];

function formatInr(amount) {
  if (amount == null) return "\u2014";
  const num = Number(amount);
  return Number.isInteger(num) ? `\u20B9${num}` : `\u20B9${num.toFixed(2)}`;
}

function formatUnitPrice(opt) {
  if (!opt || opt.price_per_base_unit == null) return null;
  const val = Number(opt.price_per_base_unit).toFixed(2);
  const label = opt.price_unit_label;
  if (!label) return `\u20B9${val}/unit`;
  return label.includes("\u20B9") ? `${val} ${label}` : `\u20B9${val}/${label}`;
}

function parseItemLines(raw) {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function getOptionImpliedSize(opt) {
  return opt && opt.price_per_base_unit > 0
    ? opt.selling_price / opt.price_per_base_unit
    : null;
}

function isOptionDiffSize(bestOpt, opt) {
  if (!bestOpt || !opt) return false;
  const bestSize = getOptionImpliedSize(bestOpt);
  if (bestSize == null) return false;
  if (
    bestOpt.price_unit_label &&
    opt.price_unit_label &&
    bestOpt.price_unit_label !== opt.price_unit_label
  ) {
    return true;
  }
  const optSize = getOptionImpliedSize(opt);
  if (optSize == null) return false;
  return Math.abs(optSize - bestSize) / bestSize > 0.15;
}

function FeeLines({ fees }) {
  if (!fees) return null;
  return (
    <div className="mt-2 space-y-0.5 border-t border-slate-800/80 pt-2 text-[11px] text-slate-400">
      <div className="flex justify-between">
        <span>Handling</span>
        <span className="font-mono text-slate-300">{formatInr(fees.handling_fee)}</span>
      </div>
      <div className="flex justify-between">
        <span>Delivery</span>
        <span
          className={`font-mono ${
            fees.delivery_fee === 0 ? "text-emerald-400" : "text-slate-300"
          }`}
        >
          {fees.delivery_fee === 0 ? "FREE" : formatInr(fees.delivery_fee)}
        </span>
      </div>
      {fees.small_cart_fee > 0 && (
        <div className="flex justify-between text-amber-300/90">
          <span>Small-cart fee</span>
          <span className="font-mono">{formatInr(fees.small_cart_fee)}</span>
        </div>
      )}
      {fees.amount_for_free_delivery > 0 && (
        <div className="pt-0.5 text-[10px] text-slate-500">
          Add {formatInr(fees.amount_for_free_delivery)} more for free delivery (
          {`\u20B9${fees.free_delivery_threshold}+`})
        </div>
      )}
    </div>
  );
}

export default function BasketComparator({ activeLocation, bridgeActive = false }) {
  const [rawText, setRawText] = useState("Amul milk\nMaggi\nTata salt\nCoca Cola");
  const [mode, setMode] = useState("unit"); // "unit" | "pack"
  const [includeFees, setIncludeFees] = useState(true);
  const [freeDeliveryPlatforms, setFreeDeliveryPlatforms] = useState([]);
  const [loading, setLoading] = useState(false);
  const [bridgeProgress, setBridgeProgress] = useState("");
  const [error, setError] = useState(null);
  const [basket, setBasket] = useState(null);

  const abortRef = useRef(null);
  const warmedAtRef = useRef(new Map());

  async function runBasket(
    itemList,
    {
      useCache = true,
      skipBridgeWarm = false,
      nextMode = mode,
      nextIncludeFees = includeFees,
      nextFreeDelivery = freeDeliveryPlatforms,
    } = {},
  ) {
    const uniqueItems = [];
    const seen = new Set();
    for (const raw of itemList) {
      const cleaned = raw.trim();
      const key = cleaned.toLowerCase();
      if (cleaned && !seen.has(key)) {
        seen.add(key);
        uniqueItems.push(cleaned);
      }
      if (uniqueItems.length >= 20) break;
    }
    if (uniqueItems.length === 0) return;

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setBridgeProgress("");
    setError(null);
    try {
      const prefetchedComparisons = {};
      if (bridgeActive) {
        const toFetch = [];
        for (const item of uniqueItems) {
          const cached =
            useCache || skipBridgeWarm
              ? getLocalCompare("bridge", activeLocation, item)
              : null;
          if (cached) {
            prefetchedComparisons[item.toLowerCase()] = cached;
          } else if (!skipBridgeWarm) {
            toFetch.push(item);
          }
        }

        for (let i = 0; i < toFetch.length; i += 1) {
          if (i > 0) {
            await new Promise((r) => setTimeout(r, 350));
          }
          const item = toFetch[i];
          setBridgeProgress(`Fetching ${i + 1}/${toFetch.length} via Browser Bridge: ${item}...`);
          try {
            const fetched = await compareViaBridge(
              {
                query: item,
                lat: activeLocation.lat,
                lon: activeLocation.lon,
                pincode: activeLocation.pincode,
                label: activeLocation.label,
                limit: 30,
              },
              controller.signal,
            );
            const hasEmptyOrFailedPlatform = (fetched.platform_statuses || []).some(
              (st) => Boolean(st.error) || (Array.isArray(st.items) && st.items.length === 0),
            );
            if (!hasEmptyOrFailedPlatform) {
              setLocalCompare("bridge", activeLocation, item, fetched);
            }
            prefetchedComparisons[item.toLowerCase()] = fetched;
          } catch (err) {
            if (err.name === "AbortError" || err.message?.includes("reloaded")) {
              throw err;
            }
          }
        }
        if (toFetch.length > 0) {
          setBridgeProgress("Assembling optimal basket from your local cache...");
        }
      }

      const hasPrefetched = Object.keys(prefetchedComparisons).length > 0;
      const data = await compareBasket(
        {
          items: uniqueItems,
          mode: nextMode,
          lat: activeLocation.lat,
          lon: activeLocation.lon,
          pincode: activeLocation.pincode,
          useCache: hasPrefetched ? true : useCache,
          includeFees: nextIncludeFees,
          freeDeliveryPlatforms: nextFreeDelivery,
          prefetchedComparisons: hasPrefetched ? prefetchedComparisons : null,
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
        setBridgeProgress("");
      }
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    runBasket(parseItemLines(rawText), { useCache: true });
  }

  function handleModeSwitch(nextMode) {
    setMode(nextMode);
    if (basket) {
      runBasket(parseItemLines(rawText), { useCache: true, skipBridgeWarm: true, nextMode });
    }
  }

  function handleToggleFees() {
    const next = !includeFees;
    setIncludeFees(next);
    if (basket) {
      runBasket(parseItemLines(rawText), { useCache: true, skipBridgeWarm: true, nextIncludeFees: next });
    }
  }

  function handleTogglePass(platform) {
    const next = freeDeliveryPlatforms.includes(platform)
      ? freeDeliveryPlatforms.filter((p) => p !== platform)
      : [...freeDeliveryPlatforms, platform];
    setFreeDeliveryPlatforms(next);
    if (basket && includeFees) {
      runBasket(parseItemLines(rawText), { useCache: true, skipBridgeWarm: true, nextFreeDelivery: next });
    }
  }

  const parsedItems = parseItemLines(rawText);
  const platformKeys = basket ? Object.keys(basket.single_platform_totals) : [];
  const splitCartEntries = basket ? Object.entries(basket.split_platform_carts || {}) : [];
  const splitAppsCount = splitCartEntries.length;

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
                    runBasket(preset.items, { useCache: true });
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
                  title="Picks lowest price per 100g / 100ml (often larger value packs)"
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
                  title="Picks lowest pack sticker price regardless of pack size"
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
              <span className="text-[11px] text-slate-500">
                {mode === "unit"
                  ? "Lowest ?/100g or ?/100ml"
                  : "Lowest pack sticker price"}
              </span>

              <button
                type="button"
                onClick={handleToggleFees}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                  includeFees
                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                    : "border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200"
                }`}
              >
                <ReceiptIndianRupee className="h-3.5 w-3.5" />
                {includeFees ? "Est. fees included" : "Item prices only"}
              </button>

              {includeFees && (
                <div className="flex flex-wrap items-center gap-1.5">
                  {MEMBERSHIP_PASSES.map((pass) => {
                    const active = freeDeliveryPlatforms.includes(pass.platform);
                    return (
                      <button
                        key={pass.platform}
                        type="button"
                        onClick={() => handleTogglePass(pass.platform)}
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                          active
                            ? "border-sky-400/50 bg-sky-500/15 text-sky-300"
                            : "border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-600 hover:text-slate-200"
                        }`}
                      >
                        {active ? "\u2713 " : "+ "}
                        {pass.label}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              {basket && (
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => runBasket(parsedItems, { useCache: false })}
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
            {bridgeProgress || `Querying all ${parsedItems.length} items concurrently across platforms...`}
          </div>
          <div className="grid gap-4 sm:grid-cols-4">
            {[1, 2, 3, 4].map((n) => (
              <div
                key={n}
                className="h-32 animate-pulse rounded-2xl border border-slate-800 bg-slate-900/50"
              />
            ))}
          </div>
        </div>
      )}

      {!loading && basket && (
        <div className="space-y-5">
          {basket.recommended_strategy && basket.best_single_platform && (
            <div
              className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-3 text-xs ${
                basket.recommended_strategy === "split"
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-sky-500/40 bg-sky-500/10 text-sky-200"
              }`}
            >
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 shrink-0" />
                {basket.recommended_strategy === "split" ? (
                  <span>
                    <strong>Recommended: Split across {splitAppsCount} apps</strong> {"\u2014"} saves{" "}
                    <strong className="font-mono">{formatInr(basket.net_split_savings)}</strong>{" "}
                    {basket.include_fees ? "even after extra delivery & handling fees." : "on items."}
                  </span>
                ) : (
                  <span>
                    <strong>
                      Recommended: Order everything on{" "}
                      {getPlatformMeta(basket.best_single_platform).name}
                    </strong>{" "}
                    {"\u2014"}{" "}
                    {basket.include_fees &&
                    basket.net_split_savings != null &&
                    basket.net_split_savings < 0
                      ? `extra fees across ${splitAppsCount} apps cost ${formatInr(
                          Math.abs(basket.net_split_savings),
                        )} more than one cart.`
                      : "matches or beats splitting into multiple orders."}
                  </span>
                )}
              </div>
              <span className="font-mono text-[11px] opacity-80">
                {basket.total_latency_ms}ms
              </span>
            </div>
          )}

          <div className={`grid gap-4 sm:grid-cols-2 ${platformKeys.length >= 4 ? "lg:grid-cols-3 xl:grid-cols-5" : "lg:grid-cols-4"}`}>
            <div
              className={`rounded-2xl border p-4 ${
                basket.recommended_strategy === "split"
                  ? "border-emerald-500/50 bg-emerald-500/[0.08]"
                  : "border-slate-800 bg-slate-900/60"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-emerald-300">
                  <Sparkles className="h-3.5 w-3.5" />
                  {splitAppsCount > 1 ? `Optimal Split (${splitAppsCount} apps)` : "Optimal Cart (1 app)"}
                </span>
                {basket.recommended_strategy === "split" && (
                  <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-emerald-300">
                    Best
                  </span>
                )}
              </div>

              <div className="mt-2 font-mono text-2xl font-bold text-white">
                {formatInr(
                  basket.include_fees
                    ? basket.split_order_grand_total
                    : basket.split_order_total,
                )}
              </div>

              <div className="mt-1 text-xs text-slate-300">
                Items {formatInr(basket.split_order_total)}
                {basket.include_fees && (
                  <span className="text-slate-400">
                    {" "}
                    + {formatInr(basket.split_order_fees)} est. fees
                  </span>
                )}
              </div>

              {splitCartEntries.length > 0 && (
                <div className="mt-2 space-y-1 border-t border-slate-800/80 pt-2 text-[11px] text-slate-400">
                  {splitCartEntries.map(([plat, cart]) => (
                    <div key={plat} className="flex justify-between gap-2">
                      <span>
                        {getPlatformMeta(plat).name} ({cart.item_count})
                      </span>
                      <span className="font-mono text-slate-300">
                        {formatInr(cart.subtotal)}
                        {basket.include_fees && cart.fees.total_fees > 0
                          ? ` + ${formatInr(cart.fees.total_fees)}`
                          : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {platformKeys.map((plat) => {
              const stats = basket.single_platform_totals[plat];
              const meta = getPlatformMeta(plat);
              const isBestSingle = basket.best_single_platform === plat;
              const isWinner = isBestSingle && basket.recommended_strategy === "single";
              const diffSizeItems = basket.items
                .filter(
                  (row) =>
                    row.found &&
                    isOptionDiffSize(row.best_option, row.platform_options?.[plat]),
                )
                .map((row) => row.query);

              return (
                <div
                  key={plat}
                  className={`rounded-2xl border p-4 ${
                    isWinner
                      ? "border-emerald-500/50 bg-emerald-500/[0.08]"
                      : isBestSingle
                        ? "border-slate-600 bg-slate-900/90"
                        : "border-slate-800 bg-slate-900/50"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span
                      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${meta.badgeClass}`}
                    >
                      <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
                      {meta.name} Only
                    </span>
                    {stats.complete_basket ? (
                      <span className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] font-medium text-emerald-400">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        {isWinner ? "Best" : "Complete"}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] font-medium text-amber-300">
                        <XCircle className="h-3.5 w-3.5" />
                        Missing {stats.missing_items.length}
                      </span>
                    )}
                  </div>

                  <div className="mt-2 font-mono text-2xl font-bold text-white">
                    {formatInr(
                      basket.include_fees ? stats.estimated_total : stats.subtotal,
                    )}
                  </div>

                  <p className="mt-1 text-xs text-slate-400">
                    {stats.complete_basket ? (
                      <>
                        Items {formatInr(stats.subtotal)}
                        {basket.include_fees && (
                          <span> + {formatInr(stats.fees?.total_fees ?? 0)} est. fees</span>
                        )}
                      </>
                    ) : (
                      `Unavailable: ${stats.missing_items.join(", ")}`
                    )}
                  </p>

                  {diffSizeItems.length > 0 && (
                    <p
                      title="This cart uses a different pack size than the reference Best Pick, so unit-value ranking scales for pack size."
                      className="mt-1 text-[11px] text-amber-300/90"
                    >
                      Diff. pack size: {diffSizeItems.join(", ")}
                    </p>
                  )}

                  {basket.include_fees && stats.subtotal > 0 && (
                    <FeeLines fees={stats.fees} />
                  )}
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

                      {(() => {
                        const isOptionBest = (opt) => {
                          if (!row.best_option || !opt) return false;
                          if (
                            basket.mode === "unit" &&
                            row.best_option.price_per_base_unit != null &&
                            opt.price_per_base_unit != null
                          ) {
                            return (
                              Math.abs(opt.price_per_base_unit - row.best_option.price_per_base_unit) < 0.01 &&
                              Math.abs(opt.selling_price - row.best_option.selling_price) < 0.01
                            );
                          }
                          return Math.abs(opt.selling_price - row.best_option.selling_price) < 0.01;
                        };
                        const tiedCount = platformKeys.filter((p) =>
                          isOptionBest(row.platform_options?.[p]),
                        ).length;
                        const impliedSize = (opt) =>
                          opt && opt.price_per_base_unit > 0
                            ? opt.selling_price / opt.price_per_base_unit
                            : null;
                        const bestSize = impliedSize(row.best_option);
                        const isDiffSize = (opt) => {
                          if (!row.best_option || !opt || bestSize == null) return false;
                          if (
                            row.best_option.price_unit_label &&
                            opt.price_unit_label &&
                            row.best_option.price_unit_label !== opt.price_unit_label
                          ) {
                            return true;
                          }
                          const optSize = impliedSize(opt);
                          if (optSize == null) return false;
                          return Math.abs(optSize - bestSize) / bestSize > 0.15;
                        };

                        return (
                          <>
                            <td className="min-w-[205px] px-4 py-3 align-top">
                              {row.found && row.best_option ? (
                                <div className="space-y-0.5">
                                  <div className="flex flex-wrap items-center gap-1.5">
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
                                      <span className="whitespace-nowrap text-xs text-slate-400">
                                        ({row.best_option.variant_text})
                                      </span>
                                    )}
                                  </div>
                                  <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
                                    {formatUnitPrice(row.best_option) && (
                                      <span>{formatUnitPrice(row.best_option)}</span>
                                    )}
                                    {tiedCount > 1 && (
                                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-sans text-[10px] text-slate-300">
                                        Tied on {tiedCount} apps
                                      </span>
                                    )}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-xs text-rose-300">Not found</span>
                              )}
                            </td>

                            {platformKeys.map((plat) => {
                              const opt = row.platform_options?.[plat];
                              const isBest = isOptionBest(opt);
                              const diffSize = isDiffSize(opt);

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
                                      .join(" \u00B7 ")}
                                    {diffSize && (
                                      <span
                                        title="Different pack size from Best Pick"
                                        className="ml-1 inline-block rounded bg-amber-500/15 px-1 py-0.5 text-[10px] font-medium text-amber-300"
                                      >
                                        diff. size
                                      </span>
                                    )}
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
                              <span className="text-xs text-slate-600">{"\u2014"}</span>
                            )}
                          </td>
                        );
                      })}
                          </>
                        );
                      })()}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {basket.include_fees && (
            <p className="text-[11px] text-slate-500">
              Fee estimates use Dec 2026 standard handling &amp; delivery averages (excludes dynamic rain/surge fees and bank promos).
            </p>
          )}
        </div>
      )}
    </div>
  );
}