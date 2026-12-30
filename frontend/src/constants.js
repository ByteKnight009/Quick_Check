export const CITY_PRESETS = [
  { id: "bengaluru", label: "Bengaluru (MG Road)", lat: 12.9716, lon: 77.5946, pincode: "560001" },
  { id: "bengaluru-kora", label: "Bengaluru (Koramangala)", lat: 12.9352, lon: 77.6245, pincode: "560034" },
  { id: "delhi", label: "New Delhi (Connaught Place)", lat: 28.6315, lon: 77.2167, pincode: "110001" },
  { id: "mumbai", label: "Mumbai (Bandra West)", lat: 19.0596, lon: 72.8295, pincode: "400050" },
  { id: "hyderabad", label: "Hyderabad (HITEC City)", lat: 17.4435, lon: 78.3772, pincode: "500081" },
  { id: "patna", label: "Patna (Boring Road)", lat: 25.6127, lon: 85.1186, pincode: "800001" },
  { id: "varanasi", label: "Varanasi (Lanka / BHU)", lat: 25.2797, lon: 83.0007, pincode: "221005" },
];

export const SAMPLE_QUERIES = [
  "Amul milk",
  "Maggi",
  "Tata salt",
  "Amul butter",
  "Aashirvaad atta",
  "Coca Cola",
];

export const PLATFORM_META = {
  blinkit: {
    name: "Blinkit",
    badgeClass: "bg-amber-400/15 text-amber-300 border-amber-400/30",
    dotClass: "bg-amber-400",
    accentBorder: "border-amber-400/40",
  },
  zepto: {
    name: "Zepto",
    badgeClass: "bg-fuchsia-500/15 text-fuchsia-300 border-fuchsia-500/30",
    dotClass: "bg-fuchsia-400",
    accentBorder: "border-fuchsia-400/40",
  },
  instamart: {
    name: "Instamart",
    badgeClass: "bg-orange-500/15 text-orange-300 border-orange-500/30",
    dotClass: "bg-orange-400",
    accentBorder: "border-orange-400/40",
  },
  bigbasket: {
    name: "BigBasket",
    badgeClass: "bg-lime-500/15 text-lime-300 border-lime-500/30",
    dotClass: "bg-lime-400",
    accentBorder: "border-lime-400/40",
  },
  flipkart_minutes: {
    name: "FK Minutes",
    badgeClass: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    dotClass: "bg-sky-400",
    accentBorder: "border-sky-400/40",
  },
};

export function getPlatformMeta(platform) {
  return (
    PLATFORM_META[platform] || {
      name: platform,
      badgeClass: "bg-slate-700/50 text-slate-200 border-slate-600",
      dotClass: "bg-slate-400",
      accentBorder: "border-slate-600",
    }
  );
}