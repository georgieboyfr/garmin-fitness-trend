// Page Estimateur : import d'un GPX, ravitos, profil du parcours et allure selon la pente.
"use strict";

(() => {
  const input = document.getElementById("gpx-file"), status = document.getElementById("gpx-status");
  input?.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    status.textContent = "Envoi du parcours…";
    try {
      const r = await fetch("/estimateur/gpx", { method: "POST", body: file,
        headers: { "Content-Type": "application/gpx+xml", "X-Filename": encodeURIComponent(file.name) } });
      const j = await r.json();
      if (!r.ok) { status.textContent = j.detail || "Parcours refusé."; return; }
      const params = new URLSearchParams(location.search);
      params.set("gpx", j.id);
      location.href = `/estimateur?${params}#trail`;
    } catch (e) { status.textContent = "Envoi impossible."; }
  });

  // ravitos : une ligne par point (km, nom, arrêt en minutes), enregistrés avec le parcours
  const form = document.getElementById("aid-form");
  if (form) {
    const rows = document.getElementById("aid-rows"), aidStatus = document.getElementById("aid-status");
    const addRow = (a = {}) => {
      const row = document.createElement("div");
      row.className = "aid-row";
      row.innerHTML = `<label class="filter">Km <input name="km" inputmode="decimal" required></label>`
        + `<label class="filter">Nom <input name="name" maxlength="60" placeholder="Ravito"></label>`
        + `<label class="filter">Arrêt (min) <input name="stop_min" inputmode="decimal" placeholder="0"></label>`
        + `<button class="btn-ghost" type="button" aria-label="Retirer ce ravito">✕</button>`;
      row.querySelector("[name=km]").value = a.km != null ? String(a.km).replace(".", ",") : "";
      row.querySelector("[name=name]").value = a.name || "";
      row.querySelector("[name=stop_min]").value = a.stop_min ? String(a.stop_min).replace(".", ",") : "";
      row.querySelector("button").addEventListener("click", () => row.remove());
      rows.appendChild(row);
    };
    JSON.parse(document.getElementById("aid-data").textContent).forEach(addRow);
    document.getElementById("aid-add").addEventListener("click", () => addRow());
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const num = (v) => Number(v.trim().replace(",", ".") || 0);
      const list = [...rows.children].map((r) => ({ km: num(r.querySelector("[name=km]").value),
        name: r.querySelector("[name=name]").value, stop_min: num(r.querySelector("[name=stop_min]").value) }));
      aidStatus.textContent = "Enregistrement…";
      try {
        const r = await fetch(`/estimateur/gpx/${form.dataset.gpx}/ravitos`, { method: "POST",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify(list) });
        const j = await r.json();
        if (!r.ok) { aidStatus.textContent = j.detail || "Saisie refusée."; return; }
        location.hash = "ravitos";
        location.reload();
      } catch (e) { aidStatus.textContent = "Enregistrement impossible."; }
    });
  }

  const data = JSON.parse(document.getElementById("trail-data").textContent);
  if (!data) return;
  GFT.chart("chart-trail", (t) => ({
    grid: { left: 8, right: 16, top: 16, bottom: 28, containLabel: true },
    tooltip: { ...t.tooltip, trigger: "axis", formatter: (ps) => {
      const i = ps[0].dataIndex;
      return `<b>Km ${GFT.num(data.km[i], 1)}</b><br>Altitude ${GFT.num(data.altitude[i])} m`
        + `<br>Passage ${GFT.chrono(data.time[i])}`; } },
    xAxis: { type: "value", min: 0, max: data.km[data.km.length - 1], ...t.axis,
             axisLabel: { ...t.axis.axisLabel, formatter: "{value} km", showMaxLabel: false } },
    yAxis: { type: "value", scale: true, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: "{value} m" } },
    series: [{ type: "line", symbol: "none", data: data.km.map((k, i) => [k, data.altitude[i]]),
               lineStyle: { color: t.accent, width: 2 }, areaStyle: { color: t.accentSoft },
               markLine: data.aid.length ? { symbol: "none", silent: true,
                 lineStyle: { color: t.muted, type: "dashed", width: 1 },
                 label: { color: t.muted, formatter: (p) => p.name, position: "insideEndTop" },
                 data: data.aid.map((a) => ({ xAxis: a.km, name: a.name })) } : undefined }],
  }));
})();

(() => {
  const bins = JSON.parse(document.getElementById("model-data").textContent);
  if (!bins.length) return;
  const fmt = (v) => "×" + GFT.num(v, 2);
  GFT.chart("chart-grade", (t) => ({
    grid: { left: 8, right: 16, top: 28, bottom: 28, containLabel: true },
    legend: { top: 0, textStyle: { color: t.muted } },
    tooltip: { ...t.tooltip, trigger: "axis", formatter: (ps) => {
      const b = bins[ps[0].dataIndex];
      return `<b>Pente ${b.grade > 0 ? "+" : ""}${b.grade} %</b><br>Toi : ${fmt(b.factor)} (mesuré ${fmt(b.raw)})`
        + `<br>Strava : ${fmt(b.strava)}<br>${b.activities} sorties, ${GFT.num(b.seconds / 60)} min`; } },
    xAxis: { type: "category", data: bins.map((b) => b.grade), name: "Pente (%)", nameLocation: "middle",
             nameGap: 26, nameTextStyle: { color: t.muted }, ...t.axis },
    yAxis: { type: "value", min: 0, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: (v) => "×" + v } },
    series: [
      { name: "Toi", type: "line", smooth: true, symbol: "none", lineStyle: { width: 3, color: t.accent },
        itemStyle: { color: t.accent }, data: bins.map((b) => b.factor) },
      { name: "Mesuré", type: "scatter", symbolSize: (v, p) => 4 + Math.min(8, bins[p.dataIndex].activities / 8),
        itemStyle: { color: t.accent, opacity: 0.35 }, data: bins.map((b) => b.raw) },
      { name: "Strava", type: "line", smooth: true, symbol: "none",
        lineStyle: { width: 2, type: "dashed", color: t.series[2] }, itemStyle: { color: t.series[2] },
        data: bins.map((b) => b.strava) },
    ],
  }));
})();
