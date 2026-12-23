// Page Coach : courbes du temps prévu, du plan et du maintien.
"use strict";

// temps prévu le jour J de chaque échéance, semaine après semaine, face à l'objectif
document.querySelectorAll(".coach-pred-chart").forEach((box) => {
  const preds = JSON.parse(document.getElementById(box.id + "-data").textContent);
  const target = Number(box.dataset.target) || null;
  const ms = (iso) => new Date(iso + "T12:00:00").getTime();
  GFT.chart(box.id, (t) => {
    const values = preds.flatMap((p) => [p.optimistic_s, p.prudent_s, p.current_s]).concat(target ? [target] : []);
    const pad = (Math.max(...values) - Math.min(...values)) * 0.1 || 60;
    const real = { name: "Prévu le jour J", type: "line", symbolSize: 7, lineStyle: { color: t.accent, width: 2 },
      itemStyle: { color: t.accent },
      data: preds.map((p) => ({ value: [ms(p.week), p.realistic_s],
                                itemStyle: p.replayed ? { color: t.surface, borderColor: t.accent } : {} })) };
    if (target) real.markLine = { symbol: "none", silent: true, data: [{ yAxis: target, name: "Objectif" }],
      lineStyle: { color: t.series[2], type: "dashed" },
      label: { color: t.muted, formatter: (p) => `${p.name} ${GFT.chrono(p.value)}`, position: "insideEndTop" } };
    return {
      grid: { left: 8, right: 16, top: 16, bottom: 28, containLabel: true },
      tooltip: { ...t.tooltip, trigger: "axis", formatter: (ps) => {
        const p = preds[ps[0].dataIndex];
        return `<b>Semaine du ${new Date(p.week + "T12:00:00").toLocaleDateString("fr-FR")}</b>`
          + `<br>Prévu le jour J ${GFT.chrono(p.realistic_s)}<br>Fourchette ${GFT.chrono(p.optimistic_s)} – `
          + `${GFT.chrono(p.prudent_s)}<br>Avec la forme du moment ${GFT.chrono(p.current_s)}`
          + `${p.replayed ? "<br><i>rejouée</i>" : ""}`; } },
      xAxis: { type: "time", ...t.axis },
      yAxis: { type: "value", min: Math.max(0, Math.min(...values) - pad), max: Math.max(...values) + pad, ...t.axis,
               axisLabel: { ...t.axis.axisLabel, formatter: (v) => GFT.chrono(v) } },
      series: [
        { name: "bas", type: "line", stack: "range", symbol: "none", lineStyle: { opacity: 0 },
          data: preds.map((p) => [ms(p.week), p.optimistic_s]), tooltip: { show: false } },
        { name: "Fourchette", type: "line", stack: "range", symbol: "none", lineStyle: { opacity: 0 },
          areaStyle: { color: t.accentSoft }, data: preds.map((p) => [ms(p.week), p.prudent_s - p.optimistic_s]) },
        real,
        { name: "Forme du moment", type: "line", symbol: "none", lineStyle: { color: t.muted, width: 1, type: "dotted" },
          data: preds.map((p) => [ms(p.week), p.current_s]) },
      ],
    };
  });
});

// maintien de forme : fitness prévue face à la plage à tenir
(() => {
  const el = document.getElementById("maintenance-series");
  if (!el) return;
  const pts = JSON.parse(el.textContent);
  const box = document.getElementById("chart-maintenance");
  const low = Number(box.dataset.low) || null, high = Number(box.dataset.high) || null;
  if (!pts.length) return;
  GFT.chart("chart-maintenance", (t) => ({
    grid: { left: 8, right: 16, top: 32, bottom: 24, containLabel: true },
    legend: { top: 0, textStyle: { color: t.muted } },
    tooltip: { ...t.tooltip, trigger: "axis", valueFormatter: (v) => GFT.num(v, 1) },
    xAxis: { type: "category", data: pts.map((p) => p.date.slice(8, 10) + "/" + p.date.slice(5, 7)), ...t.axis },
    yAxis: { type: "value", ...t.axis },
    series: [
      { name: "Fitness prévue", type: "line", symbol: "none", lineStyle: { width: 3, color: t.accent },
        itemStyle: { color: t.accent }, data: pts.map((p) => p.fitness),
        markArea: low && high ? { silent: true, itemStyle: { color: t.accentSoft },
          label: { color: t.muted, position: "insideTopLeft" },
          data: [[{ yAxis: low, name: "Ta plage" }, { yAxis: high }]] } : undefined },
      { name: "Fraîcheur", type: "line", symbol: "none", lineStyle: { width: 2, color: t.series[2] },
        itemStyle: { color: t.series[2] }, data: pts.map((p) => p.form) },
    ],
  }));
})();

(() => {
  const el = document.getElementById("plan-series");
  if (!el) return;
  const pts = JSON.parse(el.textContent);
  if (!pts.length) return;
  const fmt = (v) => GFT.num(v, 1);
  GFT.chart("chart-plan", (t) => ({
    grid: { left: 8, right: 16, top: 32, bottom: 24, containLabel: true },
    legend: { top: 0, textStyle: { color: t.muted } },
    tooltip: { ...t.tooltip, trigger: "axis", valueFormatter: fmt },
    xAxis: { type: "category", data: pts.map((p) => p.date.slice(8, 10) + "/" + p.date.slice(5, 7)), ...t.axis },
    yAxis: { type: "value", ...t.axis },
    series: [
      { name: "Fitness, plan", type: "line", symbol: "none", lineStyle: { width: 3, color: t.accent },
        itemStyle: { color: t.accent }, data: pts.map((p) => p.fitness) },
      { name: "Fitness, sans plan (ta semaine typique)", type: "line", symbol: "none",
        lineStyle: { width: 2, type: "dashed", color: t.accent }, itemStyle: { color: t.accent },
        data: pts.map((p) => p.continue_fitness) },
      { name: "Fraîcheur, plan", type: "line", symbol: "none", lineStyle: { width: 3, color: t.series[2] },
        itemStyle: { color: t.series[2] }, areaStyle: { opacity: 0.08 }, data: pts.map((p) => p.form) },
      { name: "Fraîcheur, sans plan", type: "line", symbol: "none",
        lineStyle: { width: 2, type: "dashed", color: t.series[2] }, itemStyle: { color: t.series[2] },
        data: pts.map((p) => p.continue_form) },
    ],
  }));
})();
