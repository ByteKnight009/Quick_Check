import { Clock, ExternalLink, Package, Sparkles } from "lucide-react";
import { getPlatformMeta } from "../constants";

function formatInr(amount) {
  if (amount == null) return "—";
  const num = Number(amount);
  return Number.isInteger(num) ? `₹${num}` : `₹${num.toFixed(2)}`;
}

function sortListings(listings, sortBy) {
  return [...listings].sort((a, b) => {
    if (a.in_stock !== b.in_stock) return a.in_stock ? -1 : 1;
    if (sortBy === "pack") {
      if (a.selling_price !== b.selling_price) return a.selling_price - b.selling_price;
      return (a.price_per_base_unit ?? Infinity) - (b.price_per_base_unit ?? Infinity);
    }
    const aUnit = a.price_per_base_unit ?? Infinity;
    const bUnit = b.price_per_base_unit ?? Infinity;
    if (aUnit !== bUnit) return aUnit - bUnit;
    return a.selling_price - b.selling_price;
  });
}

export default function ProductGroupCard({ group, sortBy, inStockOnly }) {
  const visibleListings = inStockOnly
    ? group.listings.filter((l) => l.in_stock)
    : group.listings;

  if (visibleListings.length === 0) return null;

  const sorted = sortListings(visibleListings, sortBy);
  const winner = sorted.find((l) => l.in_stock) || null;
  const uniquePlatforms = [...new Set(sorted.map((l) => l.platform))];
  const isCrossPlatform = uniquePlatforms.length >= 2;
  const thumb = sorted.find((l) => l.image_url)?.image_url || null;

  // Compute unit-price spread when 2+ in-stock platforms carry the SKU
  const inStockWithUnit = sorted.filter((l) => l.in_stock && l.price_per_base_unit != null);
  let savingsPct = null;
  if (isCrossPlatform && inStockWithUnit.length >= 2) {
    const low = inStockWithUnit[0].price_per_base_unit;
    const high = inStockWithUnit[inStockWithUnit.length - 1].price_per_base_unit;
    if (high > low && high > 0) {
      const pct = Math.round(((high - low) / high) * 100);
      if (pct >= 2) savingsPct = pct;
    }
  }

  return (
    <article className="flex flex-col rounded-2xl border border-slate-800 bg-slate-900/80 p-4 shadow-sm transition hover:border-slate-700">
      {/* Header */}
      <div className="flex gap-3.5">
        <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-800 bg-white p-1.5">
          {thumb ? (
            <img
              src={thumb}
              alt={group.canonical_title}
              loading="lazy"
              className="h-full w-full object-contain"
            />
          ) : (
            <Package className="h-7 w-7 text-slate-400" />
          )}
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {group.brand && (
              <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-300">
                {group.brand}
              </span>
            )}
            {isCrossPlatform && (
              <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                <Sparkles className="h-3 w-3" />
                {uniquePlatforms.length} apps matched
                {savingsPct ? ` · save up to ${savingsPct}%` : ""}
              </span>
            )}
          </div>

          <h3 className="mt-1.5 line-clamp-2 text-sm font-semibold leading-snug text-slate-100">
            {group.canonical_title}
          </h3>

          {winner && (
            <div className="mt-1.5 flex flex-wrap items-baseline gap-2 text-xs text-slate-400">
              <span>
                Best on{" "}
                <strong className="text-slate-200">
                  {getPlatformMeta(winner.platform).name}
                </strong>
              </span>
              {winner.price_per_base_unit != null && winner.price_unit_label && (
                <span className="font-mono text-emerald-400">
                  {winner.price_per_base_unit} {winner.price_unit_label}
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Platform Offer Rows */}
      <div className="mt-3.5 space-y-2 border-t border-slate-800/80 pt-3">
        {sorted.map((item, idx) => {
          const meta = getPlatformMeta(item.platform);
          const isWinner = winner && item.product_id === winner.product_id && idx === 0;

          return (
            <div
              key={`${item.platform}-${item.product_id}`}
              className={`flex items-center justify-between gap-3 rounded-xl border px-3 py-2 text-sm transition ${
                !item.in_stock
                  ? "border-slate-800/60 bg-slate-950/40 opacity-55"
                  : isWinner
                    ? "border-emerald-500/40 bg-emerald-500/[0.06]"
                    : "border-slate-800 bg-slate-950/60"
              }`}
            >
              {/* Left: Platform + Pack Info */}
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${meta.badgeClass}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
                    {meta.name}
                  </span>

                  <span className="text-xs font-medium text-slate-200">
                    {item.variant_text || "Standard pack"}
                  </span>

                  {isWinner && isCrossPlatform && (
                    <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-300">
                      Best
                    </span>
                  )}

                  {!item.in_stock && (
                    <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-300">
                      Out of stock
                    </span>
                  )}
                </div>

                <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] text-slate-400">
                  {item.price_per_base_unit != null && item.price_unit_label && (
                    <span className="font-mono text-slate-300">
                      {item.price_per_base_unit} {item.price_unit_label}
                    </span>
                  )}
                  {item.delivery_eta_mins != null && (
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      {item.delivery_eta_mins}m
                    </span>
                  )}
                  {item.title !== group.canonical_title && (
                    <span className="truncate text-slate-500" title={item.title}>
                      {item.title}
                    </span>
                  )}
                </div>
              </div>

              {/* Right: Price + Deep Link */}
              <div className="flex shrink-0 items-center gap-2.5">
                <div className="text-right">
                  <div className="font-mono text-sm font-bold text-white">
                    {formatInr(item.selling_price)}
                  </div>
                  {item.mrp != null && item.mrp > item.selling_price && (
                    <div className="flex items-center justify-end gap-1 text-[11px]">
                      <span className="text-slate-500 line-through">
                        {formatInr(item.mrp)}
                      </span>
                      {item.discount_pct != null && (
                        <span className="font-medium text-emerald-400">
                          -{Math.round(item.discount_pct)}%
                        </span>
                      )}
                    </div>
                  )}
                </div>

                {item.deep_link && (
                  <a
                    href={item.deep_link}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={`Open on ${meta.name}`}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/80 text-slate-300 transition hover:border-slate-500 hover:bg-slate-700 hover:text-white"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </article>
  );
}