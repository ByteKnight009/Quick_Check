const iframe = document.getElementById("bb-frame");
let frameReady = false;
const pending = new Map();

iframe.addEventListener("load", () => {
  frameReady = true;
});

function waitForFrameLoad(timeoutMs = 6000) {
  if (frameReady && iframe.contentWindow) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error("Offscreen BigBasket iframe timed out"));
    }, timeoutMs);
    iframe.addEventListener(
      "load",
      () => {
        clearTimeout(timer);
        frameReady = true;
        resolve();
      },
      { once: true }
    );
  });
}

window.addEventListener("message", (event) => {
  const data = event.data;
  if (!data || data.source !== "quickcheck-bb-frame-res" || !data.id) return;
  const entry = pending.get(data.id);
  if (!entry) return;
  clearTimeout(entry.timer);
  pending.delete(data.id);
  if (data.ok && data.payload) {
    entry.resolve(data.payload);
  } else {
    entry.reject(new Error(data.error || "Offscreen BigBasket iframe error"));
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (
    msg?.target !== "quickcheck-offscreen" ||
    (msg?.type !== "BB_FETCH" && msg?.type !== "BB_SET_LOCATION")
  ) {
    return false;
  }

  (async () => {
    await waitForFrameLoad(6000);
    if (!iframe.contentWindow) {
      throw new Error("Offscreen BigBasket iframe has no contentWindow");
    }
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const reqMsg =
      msg.type === "BB_SET_LOCATION"
        ? {
            source: "quickcheck-bb-frame-req",
            id,
            action: "set_location",
            lat: msg.lat,
            lon: msg.lon,
            pincode: msg.pincode || null,
            label: msg.label || null,
          }
        : {
            source: "quickcheck-bb-frame-req",
            id,
            action: "fetch",
            query: msg.query,
          };
    const payload = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error("Offscreen BigBasket request timed out"));
      }, msg.type === "BB_SET_LOCATION" ? 5000 : 9000);
      pending.set(id, { resolve, reject, timer });
      iframe.contentWindow.postMessage(reqMsg, "https://www.bigbasket.com");
    });
    sendResponse({ ok: true, payload });
  })().catch((err) => {
    sendResponse({ ok: false, error: err?.message || String(err) });
  });

  return true;
});