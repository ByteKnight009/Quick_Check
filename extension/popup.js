const form = document.getElementById("search-form");
const queryInput = document.getElementById("query");
const citySelect = document.getElementById("city");
const apiInput = document.getElementById("api-base");
const goBtn = document.getElementById("go-btn");
const statusEl = document.getElementById("status");
const resultsEl = document.getElementById("results");

chrome.storage.local.get(["apiBase", "city"], (saved) => {
  if (saved.apiBase) apiInput.value = saved.apiBase;
  if (saved.city) citySelect.value = saved.city;
});

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const query = queryInput.value.trim();
  if (!query) return;

  const [latStr, lonStr, pincode] = citySelect.value.split(",");
  const apiBase = apiInput.value.trim() || "http://127.0.0.1:8000";
  chrome.storage.local.set({ apiBase, city: citySelect.value });

  goBtn.disabled = true;
  goBtn.textContent = "Fetching...";
  statusEl.innerHTML = `<span class="badge">Fetching directly from browser session...</span>`;
  resultsEl.innerHTML = "";

  chrome.runtime.sendMessage(
    {
      type: "QUICKCHECK_COMPARE",
      payload: {
        query,
        lat: Number(latStr),
        lon: Number(lonStr),
        pincode,
        apiBase,
      },
    },
    (resp) => {
      goBtn.disabled = false;
      goBtn.textContent = "Compare";

      if (chrome.runtime.lastError) {
        statusEl.innerHTML = "";
        resultsEl.innerHTML = `<div class="error-box">${escapeHtml(chrome.runtime.lastError.message)}</div>`;
        return;
      }
      if (!resp || !resp.ok) {
        statusEl.innerHTML = "";
        resultsEl.innerHTML = `<div class="error-box">${escapeHtml(resp?.error || "Unknown bridge error")}</div>`;
        return;
      }

      const { data, fetchErrors } = resp;
      const pills = [];
      for (const st of data.platform_statuses || []) {
        const cls = st.ok ? "ok" : "err";
        const label = st.ok
          ? `${st.platform}: ${st.items.length} (${st.latency_ms}ms)`
          : `${st.platform}: parse err`;
        pills.push(`<span class="badge ${cls}">${escapeHtml(label)}</span>`);
      }
      for (const [plat, msg] of Object.entries(fetchErrors || {})) {
        pills.push(`<span class="badge err" title="${escapeHtml(msg)}">${escapeHtml(plat)}: fetch err</span>`);
      }
      statusEl.innerHTML = pills.join("");

      const groups = (data.groups || []).slice(0, 8);
      if (groups.length === 0) {
        resultsEl.innerHTML = `<div class="error-box">No matched products returned.</div>`;
        return;
      }

      resultsEl.innerHTML = groups
        .map((g) => {
          const rows = (g.listings || [])
            .slice(0, 4)
            .map((item) => {
              const unit = item.price_per_base_unit != null && item.price_unit_label
                ? ` \u00B7 ${item.price_per_base_unit} ${item.price_unit_label}`
                : "";
              const link = item.deep_link
                ? `<a href="${escapeHtml(item.deep_link)}" target="_blank" rel="noopener">Rs.${item.selling_price}</a>`
                : `<strong>Rs.${item.selling_price}</strong>`;
              return `
                <div class="offer">
                  <div>
                    <strong>${escapeHtml(item.platform)}</strong>
                    <span class="meta"> ${escapeHtml(item.variant_text || "")}${escapeHtml(unit)}</span>
                  </div>
                  ${link}
                </div>`;
            })
            .join("");

          return `
            <div class="card">
              <div class="card-title">${escapeHtml(g.canonical_title)}</div>
              ${rows}
            </div>`;
        })
        .join("");
    }
  );
});