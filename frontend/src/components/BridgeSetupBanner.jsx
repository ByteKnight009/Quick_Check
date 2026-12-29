import { useEffect, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Monitor,
  RefreshCw,
  ShieldCheck,
  X,
  Zap,
} from "lucide-react";

const EXT_VERSION = "0.1.5";
const DISMISS_KEY = "qc_bridge_banner_dismissed_v1";

const BROWSER_URLS = {
  chrome: { label: "Chrome", url: "chrome://extensions" },
  brave: { label: "Brave", url: "brave://extensions" },
  edge: { label: "Edge", url: "edge://extensions" },
};

export default function BridgeSetupBanner({ bridgeActive, bridgeInstalled }) {
  const [ready, setReady] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [browser, setBrowser] = useState("chrome");
  const [isMobile, setIsMobile] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    try {
      if (window.sessionStorage.getItem(DISMISS_KEY) === "1") {
        setDismissed(true);
      }
    } catch {
      // Ignore storage access restrictions
    }

    const ua = navigator.userAgent || "";
    setIsMobile(/Android|iPhone|iPad|iPod/i.test(ua));
    if (ua.includes("Edg/")) {
      setBrowser("edge");
    }

    let active = true;
    if (navigator.brave && typeof navigator.brave.isBrave === "function") {
      navigator.brave
        .isBrave()
        .then((yes) => {
          if (active && yes) setBrowser("brave");
        })
        .catch(() => {});
    }

    const timer = window.setTimeout(() => {
      if (active) setReady(true);
    }, 800);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []);

  if (!ready || dismissed || bridgeActive || bridgeInstalled) {
    return null;
  }

  const activeBrowser = BROWSER_URLS[browser];

  function handleDismiss() {
    setDismissed(true);
    try {
      window.sessionStorage.setItem(DISMISS_KEY, "1");
    } catch {
      // Ignore storage access restrictions
    }
  }

  async function handleCopyUrl() {
    try {
      await navigator.clipboard.writeText(activeBrowser.url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <section className="mb-4 rounded-2xl border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm text-slate-200">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          {isMobile ? (
            <Monitor className="h-4 w-4 shrink-0 text-emerald-400" />
          ) : (
            <Zap className="h-4 w-4 shrink-0 text-emerald-400" />
          )}
          <div className="min-w-0">
            <span className="font-medium text-white">
              Showing demo prices right now.
            </span>{" "}
            <span className="text-slate-300">
              {isMobile
                ? "Live store lookups require desktop Chrome, Brave, or Edge."
                : "Install the tiny free Browser Bridge to fetch live prices for your exact location."}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isMobile && (
            <>
              <a
                href="/quickcheck-bridge.zip"
                download={`quickcheck-bridge-v${EXT_VERSION}.zip`}
                onClick={() => setExpanded(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
              >
                <Download className="h-3.5 w-3.5" />
                Download Extension (.zip)
              </a>
              <button
                type="button"
                onClick={() => setExpanded((prev) => !prev)}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-950/70 px-2.5 py-1.5 text-xs text-slate-200 transition hover:border-slate-500 hover:text-white"
              >
                {expanded ? "Hide steps" : "3-step setup"}
                {expanded ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>
            </>
          )}
          <button
            type="button"
            onClick={handleDismiss}
            aria-label="Dismiss banner"
            className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {!isMobile && expanded && (
        <div className="mt-3 rounded-xl border border-slate-800 bg-slate-950/70 p-4 text-xs text-slate-300">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-white">
              60-second setup (no coding needed)
            </span>
            <div className="inline-flex rounded-lg border border-slate-700 bg-slate-900 p-0.5">
              {Object.entries(BROWSER_URLS).map(([id, info]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => {
                    setBrowser(id);
                    setCopied(false);
                  }}
                  className={`rounded-md px-2 py-0.5 transition ${
                    browser === id
                      ? "bg-slate-700 font-medium text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {info.label}
                </button>
              ))}
            </div>
          </div>

          <ol className="space-y-2.5 pl-4 text-slate-300 list-decimal">
            <li>
              <span className="font-medium text-white">Unzip the download:</span>{" "}
              Right-click{" "}
              <code className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-100">
                quickcheck-bridge-v{EXT_VERSION}.zip
              </code>{" "}
              and choose <span className="font-medium text-white">Extract All</span>{" "}
              into a folder you will keep (like{" "}
              <code className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-100">
                Documents
              </code>
              ). Do not delete that folder afterward.
            </li>
            <li>
              <span className="font-medium text-white">Open {activeBrowser.label} Extensions:</span>{" "}
              Copy this address, paste it into a new tab&apos;s address bar, and flip{" "}
              <span className="font-medium text-white">Developer mode</span> ON (top right):
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <code className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-emerald-300">
                  {activeBrowser.url}
                </code>
                <button
                  type="button"
                  onClick={handleCopyUrl}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200 transition hover:border-slate-500 hover:text-white"
                >
                  {copied ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-400" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      Copy link
                    </>
                  )}
                </button>
              </div>
            </li>
            <li>
              <span className="font-medium text-white">Load the folder & refresh:</span>{" "}
              Click <span className="font-medium text-white">Load unpacked</span>, pick the
              extracted folder (the one with{" "}
              <code className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-100">
                manifest.json
              </code>{" "}
              inside), then click refresh below:
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => window.location.reload()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-2.5 py-1.5 font-medium text-white transition hover:bg-slate-700"
                >
                  <RefreshCw className="h-3 w-3" />
                  I installed it — refresh page
                </button>
                <span className="text-slate-400">
                  Look for{" "}
                  <span className="font-medium text-emerald-300">
                    Bridge v{EXT_VERSION}: ON
                  </span>{" "}
                  in the top bar.
                </span>
              </div>
            </li>
          </ol>

          <div className="mt-3 flex items-center gap-1.5 border-t border-slate-800 pt-2.5 text-[11px] text-slate-400">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
            <span>
              Runs only on{" "}
              <code className="text-slate-300">quick-check-one.vercel.app</code>.
              Prices are fetched straight from your browser and cached privately on
              your device (10-min TTL).
            </span>
          </div>
        </div>
      )}
    </section>
  );
}