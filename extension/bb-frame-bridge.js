(() => {
  if (window.top === window.self || window.__qcBbBridgeLoaded) return;
  window.__qcBbBridgeLoaded = true;

  window.addEventListener("message", async (event) => {
    const data = event.data;
    if (!data || data.source !== "quickcheck-bb-frame-req" || !data.id) return;
    const reply = (body) => {
      event.source?.postMessage(
        { source: "quickcheck-bb-frame-res", id: data.id, ...body },
        "*"
      );
    };

    try {
      const url = `/listing-svc/v2/products?type=ps&slug=${encodeURIComponent(data.query)}&page=1&bucket_id=99`;
      const runOnce = async () => {
        const resp = await fetch(url, { method: "GET", credentials: "same-origin" });
        const text = await resp.text();
        return { status: resp.status, text };
      };

      let out = await runOnce();
      if (out.status === 403 || out.status === 202) {
        await new Promise((r) => setTimeout(r, 800));
        out = await runOnce();
      }
      if (out.status < 200 || out.status >= 300) {
        reply({ ok: false, error: `BigBasket iframe HTTP ${out.status}` });
        return;
      }
      const raw = (out.text || "").trim();
      if (!raw.startsWith("{")) {
        reply({ ok: false, error: "BigBasket iframe returned non-JSON" });
        return;
      }
      const payload = JSON.parse(raw);
      if (!Array.isArray(payload?.tabs) && !Array.isArray(payload?.products)) {
        reply({ ok: false, error: "BigBasket iframe unexpected JSON shape" });
        return;
      }
      reply({ ok: true, payload });
    } catch (err) {
      reply({ ok: false, error: err?.message || String(err) });
    }
  });
})();