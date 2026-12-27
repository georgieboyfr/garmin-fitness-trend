"use strict";

// Page Performance : courbe allure-durée et VAM par année.
(() => {
  const D = JSON.parse(document.getElementById("page-data").textContent);
  const paceLabel = (s) => `${Math.floor(s / 60)}'${String(Math.round(s % 60)).padStart(2, "0")}"`;

  GFT.chart("chart-curve", (t) => {
    const years = Object.keys(D.curve).sort();
    return {
      grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, type: "scroll", textStyle: { color: t.muted } },
      tooltip: {
        trigger: "axis", ...t.tooltip,
        formatter: (ps) => `${ps[0].axisValue}<br>` + ps.filter((p) => p.value != null)
          .sort((a, b) => a.value - b.value)
          .map((p) => `${p.marker} ${p.seriesName} : <b>${paceLabel(p.value)} /km</b>`).join("<br>"),
      },
      xAxis: { type: "category", data: D.duration_labels, boundaryGap: false, ...t.axis },
      yAxis: {
        type: "value", inverse: true, scale: true, ...t.axis,
        axisLabel: { ...t.axis.axisLabel, formatter: (v) => paceLabel(v) },
      },
      series: years.map((y, i) => ({
        name: y, type: "line", data: D.curve[y], connectNulls: true, symbolSize: 6,
        lineStyle: { width: i === years.length - 1 ? 3 : 1.8, color: t.year(y) }, itemStyle: { color: t.year(y) },
        emphasis: { focus: "series" },
      })),
    };
  });

  GFT.chart("chart-vam", (t) => ({
    grid: { left: 8, right: 8, top: 16, bottom: 8, containLabel: true },
    tooltip: {
      trigger: "axis", ...t.tooltip,
      formatter: (ps) => {
        const v = D.vam[ps[0].dataIndex];
        return `${v.year} : <b>${GFT.num(v.vam)} m/h</b><br>sur ${GFT.num(v.gain)} m de D+<br>${v.name}`;
      },
    },
    xAxis: { type: "category", data: D.vam.map((v) => String(v.year)), ...t.axis },
    yAxis: { type: "value", ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: (v) => `${GFT.num(v)} m/h` } },
    series: [{
      type: "bar", barMaxWidth: 46,
      data: D.vam.map((v) => ({ value: v.vam, itemStyle: { color: t.year(v.year), borderRadius: [4, 4, 0, 0] } })),
      label: { show: true, position: "top", color: t.muted, fontSize: 11, formatter: (p) => GFT.num(p.value) },
    }],
  }));

  // ---------- montées récurrentes ----------
  const select = document.getElementById("climb-select");
  if (select) {
    const day = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });
    const signed = (v, dec = 0) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${GFT.num(Math.abs(v), dec)}`;
    const current = () => D.climbs[Number(select.value)];
    const summary = document.getElementById("climb-summary");
    const c = GFT.chart("chart-climb", (t) => {
      const m = current();
      return {
        grid: { left: 8, right: 16, top: 20, bottom: 8, containLabel: true },
        tooltip: { ...t.tooltip, formatter: (p) => {
          const x = m.passes[p.dataIndex], name = document.createElement("i");
          name.textContent = x.name || "Sortie";
          return `${day(x.date)} · ${x.rank}${x.rank === 1 ? "er" : "e"} sur ${m.passes.length}<br><b>${GFT.chrono(x.duration_s)}</b> · ${GFT.num(x.vam)} m/h`
            + `${x.avg_hr ? ` · FC ${x.avg_hr}` : ""}<br>${name.innerHTML}`; } },
        xAxis: { type: "time", ...t.axis },
        yAxis: { type: "value", scale: true, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: (v) => GFT.chrono(v) } },
        series: [{ type: "scatter", symbolSize: (v, p) => (m.passes[p.dataIndex].rank === 1 ? 14 : 8),
          data: m.passes.map((x) => ({ value: [x.date, x.duration_s],
            itemStyle: { color: t.year(x.date.slice(0, 4)), opacity: x.rank === 1 ? 1 : 0.75 } })),
          markLine: { silent: true, symbol: "none", data: [{ yAxis: m.median_s }],
            lineStyle: { color: t.muted, type: "dashed" },
            label: { formatter: "médiane", color: t.muted, position: "insideEndTop" } } }],
      };
    });
    c?.instance.on("click", (p) => {
      if (p.componentType === "series") location.href = `/sorties/${current().passes[p.dataIndex].activity_id}`;
    });
    const show = () => {
      const m = current(), tr = m.trend;
      summary.textContent = `${GFT.num(m.gain_m)} m de D+ sur ${GFT.num(m.distance_m / 1000, 1)} km (${m.slope_pct} %). `
        + `Record ${GFT.chrono(m.best.duration_s)} le ${day(m.best.date)}, dernier passage ${GFT.chrono(m.last.duration_s)} `
        + `(${m.last.rank}${m.last.rank === 1 ? "er" : "e"} sur ${m.passes.length}).`
        + (tr ? ` Tes ${tr.n} dernières sorties face aux ${tr.n} d'avant : ${signed(tr.pct, 1)} % de temps`
          + `${tr.hr_bpm === null ? "" : `, FC ${tr.hr_bpm === 0 ? "égale" : `${signed(tr.hr_bpm)} bpm`}`}.` : "");
      c?.render();
    };
    select.addEventListener("change", show);
    show();
    document.getElementById("climb-rename").addEventListener("click", async () => {
      const m = current(), name = prompt("Nom de cette montée (vide pour retirer le nom)", m.name || "");
      if (name === null) return;
      const status = document.getElementById("climb-status");
      try {
        const r = await fetch(`/admin/api/montees/${m.id}`, {
          method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "admin-ui" },
          body: JSON.stringify({ name }),
        });
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail);
        m.name = body.name;
        select.selectedOptions[0].textContent = `${m.name || `Montée de ${GFT.num(m.gain_m)} m`} · ${m.passes.length} passages`;
        status.textContent = "Enregistré.";
      } catch (e) { status.textContent = typeof e.message === "string" && e.message ? e.message : "Échec, réessaie."; }
    });
  }

  const t = GFT.palette();
  document.querySelectorAll(".year-dot").forEach((el) => { el.style.background = t.year(el.dataset.year); });
})();
