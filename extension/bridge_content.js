(() => {
  const BRIDGE_SOURCE = "quickcheck-bridge";
  const WEBAPP_SOURCE = "quickcheck-webapp";
  const version = chrome.runtime.getManifest().version;

  document.documentElement.dataset.quickcheckBridge = version;
  window.postMessage(
    { source: BRIDGE_SOURCE, type: "QUICKCHECK_BRIDGE_READY", version },
    window.location.origin
  );

  window.addEventListener("message", (event) => {
    if (event.source !== window) return;
    const msg = event.data;
    if (!msg || msg.source !== WEBAPP_SOURCE) return;

    if (msg.type === "QUICKCHECK_PING") {
      window.postMessage(
        {
          source: BRIDGE_SOURCE,
          type: "QUICKCHECK_PONG",
          requestId: msg.requestId,
          version,
        },
        window.location.origin
      );
      return;
    }

    if (msg.type === "QUICKCHECK_COMPARE") {
      chrome.runtime.sendMessage(
        { type: "QUICKCHECK_COMPARE", payload: msg.payload },
        (resp) => {
          const runtimeErr = chrome.runtime.lastError?.message;
          window.postMessage(
            {
              source: BRIDGE_SOURCE,
              type: "QUICKCHECK_COMPARE_RESULT",
              requestId: msg.requestId,
              ok: !runtimeErr && Boolean(resp?.ok),
              data: resp?.data ?? null,
              fetchErrors: resp?.fetchErrors ?? {},
              error: runtimeErr || resp?.error || null,
            },
            window.location.origin
          );
        }
      );
      return;
    }

    if (msg.type === "QUICKCHECK_CHECK_LOCATION") {
      chrome.runtime.sendMessage(
        { type: "QUICKCHECK_CHECK_LOCATION", payload: msg.payload },
        (resp) => {
          const runtimeErr = chrome.runtime.lastError?.message;
          window.postMessage(
            {
              source: BRIDGE_SOURCE,
              type: "QUICKCHECK_CHECK_LOCATION_RESULT",
              requestId: msg.requestId,
              ok: !runtimeErr && Boolean(resp?.ok),
              results: resp?.results ?? null,
              error: runtimeErr || resp?.error || null,
            },
            window.location.origin
          );
        }
      );
    }
  });
})();