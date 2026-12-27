"use strict";

// Page Forme : Fitness / Fatigue / Form, pics, zones, Efficiency Factor, découplage.
(() => {
  const D = JSON.parse(document.getElementById("page-data").textContent);
  const s = D.series;
  const dateFmt = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR",
    { day: "numeric", month: "short", year: "numeric" });

  // ---------- fitness, fatigue, forme ----------
  GFT.chart("chart-fff", (t) => {
    const startIdx = Math.max(0, s.dates.length - 365);   // la dernière année par défaut
    return {
      grid: [{ left: 8, right: 16, top: 40, height: "58%", containLabel: true },
             { left: 8, right: 16, top: "74%", bottom: 64, containLabel: true }],
      legend: { top: 0, left: 0, textStyle: { color: t.muted } },
      tooltip: {
        trigger: "axis", ...t.tooltip,
        formatter: (ps) => `${dateFmt(s.dates[ps[0].dataIndex])}<br>` + ps
          .map((p) => `${p.marker} ${p.seriesName} : <b>${GFT.num(p.value, p.seriesName === "Charge" ? 0 : 1)}</b>`)
          .join("<br>"),
      },
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      xAxis: [
        { type: "category", data: s.dates, gridIndex: 0, ...t.axis, axisLabel: { show: false } },
        { type: "category", data: s.dates, gridIndex: 1, ...t.axis,
          axisLabel: { ...t.axis.axisLabel, formatter: (v) => dateFmt(v) } },
      ],
      yAxis: [
        { type: "value", gridIndex: 0, ...t.axis },
        { type: "value", gridIndex: 1, ...t.axis, splitNumber: 2 },
      ],
      dataZoom: [
        { type: "inside", xAxisIndex: [0, 1], startValue: startIdx },
        { type: "slider", xAxisIndex: [0, 1], startValue: startIdx, bottom: 8, height: 22,
          borderColor: t.border, textStyle: { color: t.muted }, labelFormatter: (i) => dateFmt(s.dates[i]),
          fillerColor: t.accentSoft, dataBackground: { lineStyle: { color: t.muted }, areaStyle: { color: t.grid } } },
      ],
      series: [
        { name: "Fitness", type: "line", data: s.fitness, showSymbol: false,
          lineStyle: { width: 2.5, color: t.series[1] }, itemStyle: { color: t.series[1] },
          areaStyle: { color: t.series[1], opacity: 0.08 } },
        { name: "Fatigue", type: "line", data: s.fatigue, showSymbol: false,
          lineStyle: { width: 1.5, color: t.series[3] }, itemStyle: { color: t.series[3] } },
        { name: "Forme", type: "line", data: s.form, showSymbol: false,
          lineStyle: { width: 2, color: t.accent }, itemStyle: { color: t.accent },
          markArea: { silent: true, data: [
            [{ yAxis: 5, itemStyle: { color: t.series[2], opacity: 0.07 } }, { yAxis: 25 }],
            [{ yAxis: -30, itemStyle: { color: t.series[1], opacity: 0.05 } }, { yAxis: -10 }],
          ] } },
        { name: "Charge", type: "bar", xAxisIndex: 1, yAxisIndex: 1, data: s.stress,
          itemStyle: { color: t.muted, opacity: 0.6 }, barMaxWidth: 6 },
      ],
    };
  });

  // ---------- pics par année ----------
  GFT.chart("chart-peaks", (t) => ({
    grid: { left: 8, right: 8, top: 24, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", ...t.tooltip,
      formatter: (ps) => { const p = D.peaks[ps[0].dataIndex];
        return `${p.year} : <b>${GFT.num(p.fitness, 1)}</b><br>le ${dateFmt(p.date)}`; } },
    xAxis: { type: "category", data: D.peaks.map((p) => String(p.year)), ...t.axis },
    yAxis: { type: "value", ...t.axis },
    series: [{ type: "bar", barMaxWidth: 40,
      data: D.peaks.map((p) => ({ value: p.fitness, itemStyle: { color: t.year(p.year), borderRadius: [4, 4, 0, 0] } })),
      label: { show: true, position: "top", color: t.muted, fontSize: 11, formatter: (p) => GFT.num(p.value) } }],
  }));

  // ---------- zones de FC par année ----------
  // zones avec leurs FC et leur % de FC max (légende courte, détail dans l'info-bulle)
  const ZONE_NAMES = (D.zone_labels || []).length ? D.zone_labels.map((z) => z.label) : ["Z1", "Z2", "Z3", "Z4", "Z5"];
  GFT.chart("chart-zones", (t) => {
    const colors = [t.series[2], t.series[1], t.series[4], t.series[0], t.series[5]];
    return {
      grid: { left: 8, right: 8, top: 32, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, itemWidth: 12, textStyle: { color: t.muted }, formatter: (n) => n.split(" (")[0] },
      tooltip: { trigger: "axis", ...t.tooltip, valueFormatter: (v) => `${GFT.num(v, 0)} %` },
      xAxis: { type: "category", data: D.zones.map((z) => String(z.year)), ...t.axis },
      yAxis: { type: "value", max: 100, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: "{value} %" } },
      series: ZONE_NAMES.map((name, i) => ({
        name, type: "bar", stack: "z", barMaxWidth: 40, data: D.zones.map((z) => z.pct[i]),
        itemStyle: { color: colors[i] },
        ...(i === 1 ? { markLine: { silent: true, symbol: "none", data: [{ yAxis: 80 }],
          lineStyle: { color: t.text, type: "dashed" },
          label: { formatter: "80 %", color: t.muted, position: "insideEndTop" } } } : {}),
      })),
    };
  });

  // un clic sur un point ouvre la sortie
  const openOnClick = (chart, rows) => chart?.instance.on("click", (p) => {
    const row = rows[p.dataIndex];
    if (p.seriesIndex === 0 && row && row.id != null) location.href = `/sorties/${row.id}`;
  });

  // ---------- Efficiency Factor ----------
  const efChart = GFT.chart("chart-ef", (t) => ({
    grid: { left: 8, right: 16, top: 36, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, textStyle: { color: t.muted } },
    tooltip: { ...t.tooltip, formatter: (p) => p.seriesIndex === 0
      ? `${dateFmt(p.value[0])}<br><b>EF ${GFT.num(p.value[1], 2)}</b><br>${D.ef_points[p.dataIndex].name}`
      : p.seriesIndex === 1 ? `${p.value[0].slice(0, 7)} : médiane <b>${GFT.num(p.value[1], 2)}</b>`
      : `${p.seriesName}<br>${dateFmt(p.value[0])} : <b>${GFT.num(p.value[1], 2)}</b>` },
    xAxis: { type: "time", ...t.axis },
    yAxis: { type: "value", scale: true, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: (v) => GFT.num(v, 2) } },
    series: [
      { name: "Sortie facile et plate", type: "scatter", symbolSize: 6,
        data: D.ef_points.map((p) => [p.date, p.ef]), itemStyle: { color: t.series[1], opacity: 0.55 } },
      { name: "Médiane du mois", type: "line", smooth: 0.3, showSymbol: false, connectNulls: false,
        data: D.ef_monthly.map((m) => [m.month + "-15", m.ef]), lineStyle: { width: 2.5, color: t.accent },
        itemStyle: { color: t.accent } },
      ...[["all", "Tendance depuis le début", t.text], ["12m", "Tendance 12 derniers mois", t.series[2]]]
        .filter(([k]) => D.ef_trend[k])
        .map(([k, name, color]) => ({ name, type: "line", symbol: "circle", symbolSize: 7,
          data: [D.ef_trend[k].start, D.ef_trend[k].end],
          lineStyle: { width: 2, type: "dashed", color }, itemStyle: { color }, z: 5 })),
    ],
  }));

  openOnClick(efChart, D.ef_points);

  // ---------- charge des descentes ----------
  GFT.chart("chart-descents", (t) => ({
    grid: { left: 8, right: 16, top: 32, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, textStyle: { color: t.muted } },
    tooltip: { trigger: "axis", ...t.tooltip, formatter: (ps) => { const d = D.descents[ps[0].dataIndex];
      return `semaine du ${dateFmt(d.monday)}<br>D− <b>${GFT.num(d.loss_m)} m</b>, dont ${GFT.num(d.steep_m)} m raides`; } },
    xAxis: { type: "category", data: D.descents.map((d) => d.monday), ...t.axis,
      axisLabel: { ...t.axis.axisLabel, formatter: (v) => dateFmt(v).replace(/ \d{4}$/, "") } },
    yAxis: { type: "value", ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: (v) => `${GFT.num(v)} m` } },
    series: [
      { name: "Raide (10 % et plus)", type: "bar", stack: "d", barMaxWidth: 18, data: D.descents.map((d) => d.steep_m),
        itemStyle: { color: t.accent } },
      { name: "Reste du D−", type: "bar", stack: "d", barMaxWidth: 18, data: D.descents.map((d) => d.loss_m - d.steep_m),
        itemStyle: { color: t.muted, opacity: 0.45 } },
    ],
  }));

  // ---------- découplage : route plate, et parcours vallonnés sur la VAP ----------
  const DEC = [D.decoupling, D.decoupling_hills];
  const decChart = GFT.chart("chart-decoupling", (t) => ({
    grid: { left: 8, right: 16, top: 36, bottom: 8, containLabel: true },
    legend: { type: "scroll", top: 0, left: 0, textStyle: { color: t.muted } },
    tooltip: { ...t.tooltip, formatter: (p) => { const d = DEC[p.seriesIndex][p.dataIndex];
      const name = document.createElement("i"); name.textContent = d.name || "Sortie";
      return `${dateFmt(d.date)}<br><b>${GFT.num(d.pct, 1)} %</b> sur ${GFT.num(d.hours, 1)} h<br>${name.innerHTML}`; } },
    xAxis: { type: "time", ...t.axis },
    yAxis: { type: "value", ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: "{value} %" } },
    series: DEC.map((rows, k) => ({
      name: k ? "Vallonné (allure ajustée à la pente)" : "Route plate", type: "scatter",
      symbol: k ? "diamond" : "circle", symbolSize: (v) => 5 + Math.min(10, (v[2] || 1) * 3),
      data: rows.map((d) => [d.date, d.pct, d.hours]), itemStyle: { color: k ? t.series[1] : t.accent, opacity: 0.75 },
      ...(k ? {} : { markLine: { silent: true, symbol: "none", data: [{ yAxis: 5 }],
        lineStyle: { color: t.text, type: "dashed" },
        label: { formatter: "5 %", color: t.muted, position: "insideEndTop" } } }),
    })),
  }));
  decChart?.instance.on("click", (p) => {
    const row = p.componentType === "series" && DEC[p.seriesIndex][p.dataIndex];
    if (row && row.id != null) location.href = `/sorties/${row.id}`;
  });

  // ---------- FC à la même vitesse, une courbe par année ----------
  if (D.hr_curves.length) {
    const speeds = [...new Set(D.hr_curves.flatMap((c) => c.points.map((p) => p.speed)))].sort((a, b) => a - b);
    const last = D.hr_curves.length - 1;
    const paceOf = (v) => GFT.pace(1000 / v).replace(" /km", "");
    GFT.chart("chart-hr-speed", (t) => ({
      grid: { left: 8, right: 16, top: 40, bottom: 28, containLabel: true },
      legend: { type: "scroll", top: 0, left: 0, textStyle: { color: t.muted },
        selected: Object.fromEntries(D.hr_curves.map((c, i) => [String(c.year), i > last - 4])) },
      tooltip: { trigger: "axis", ...t.tooltip, formatter: (ps) => `<b>${paceOf(speeds[ps[0].dataIndex])} /km</b><br>`
        + ps.filter((p) => p.value != null).map((p) => `${p.marker} ${p.seriesName} : <b>${GFT.num(p.value)} bpm</b>`).join("<br>") },
      xAxis: { type: "category", data: speeds.map(paceOf), name: "allure ajustée à la pente, de plus en plus vite →",
        nameLocation: "middle", nameGap: 26, nameTextStyle: { color: t.muted }, ...t.axis },
      yAxis: { type: "value", scale: true, ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: "{value} bpm" } },
      series: D.hr_curves.map((c, i) => {
        const at = Object.fromEntries(c.points.map((p) => [p.speed, p.hr]));
        return { name: String(c.year), type: "line", symbolSize: 6, z: i === last ? 5 : 2,
          data: speeds.map((v) => at[v] ?? null),
          lineStyle: { width: i === last ? 3 : 1.8, color: t.year(c.year) }, itemStyle: { color: t.year(c.year) } };
      }),
    }));
  }

  // ---------- tenue après 2 h ----------
  const endChart = GFT.chart("chart-endurance", (t) => ({
    grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
    tooltip: { ...t.tooltip, formatter: (p) => { const d = D.endurance[p.dataIndex];
      const name = document.createElement("i"); name.textContent = d.name || "Sortie";
      return `${dateFmt(d.date)}<br><b>${GFT.num(d.speed_pct, 1)} %</b> de vitesse perdue après 2 h`
        + `<br>${GFT.num(d.hours, 1)} h · ${name.innerHTML}`; } },
    xAxis: { type: "time", ...t.axis },
    yAxis: { type: "value", ...t.axis, axisLabel: { ...t.axis.axisLabel, formatter: "{value} %" } },
    series: [{ type: "scatter", symbolSize: 8, data: D.endurance.map((d) => [d.date, d.speed_pct]),
      itemStyle: { color: t.accent, opacity: 0.7 },
      markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }], label: { show: false },
        lineStyle: { color: t.muted, type: "dashed" } } }],
  }));
  if (endChart) openOnClick(endChart, D.endurance);

  // ---------- foulée ----------
  GFT.chart("chart-stride", (t) => ({
    grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", ...t.tooltip, formatter: (ps) =>
      `${GFT.pace(D.stride[ps[0].dataIndex].pace_s_km)}<br><b>${GFT.num(ps[0].value)} pas/min</b>` },
    xAxis: { type: "category", data: D.stride.map((d) => GFT.pace(d.pace_s_km).replace(" /km", "")), ...t.axis },
    yAxis: { type: "value", scale: true, ...t.axis },
    series: [{ type: "line", data: D.stride.map((d) => Math.round(d.spm)), symbolSize: 7,
      lineStyle: { width: 2, color: t.accent }, itemStyle: { color: t.accent } }],
  }));

  // ---------- chaleur : écart de FC selon la température ----------
  if (document.getElementById("chart-heat")) {
    const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${GFT.num(Math.abs(v), 1)}`;
    const heatChart = GFT.chart("chart-heat", (t) => ({
      grid: { left: 8, right: 16, top: 28, bottom: 24, containLabel: true },
      tooltip: { ...t.tooltip, formatter: (p) => { const d = D.heat[p.dataIndex];
        const name = document.createElement("i"); name.textContent = d.name || "Sortie";
        return `${dateFmt(d.date)}<br><b>${GFT.num(d.temp, 0)} °C</b> · FC ${signed(d.hr_diff)} bpm<br>${name.innerHTML}`; } },
      xAxis: { type: "value", scale: true, name: "°C", nameLocation: "middle", nameGap: 24,
        nameTextStyle: { color: t.muted }, ...t.axis },
      yAxis: { type: "value", name: "bpm", nameTextStyle: { color: t.muted }, ...t.axis,
        axisLabel: { ...t.axis.axisLabel, formatter: (v) => (v > 0 ? `+${v}` : String(v).replace("-", "−")) } },
      series: [{ type: "scatter", symbolSize: 7, data: D.heat.map((d) => [d.temp, d.hr_diff]),
        itemStyle: { color: t.accent, opacity: 0.6 },
        markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }], label: { show: false },
          lineStyle: { color: t.muted, type: "dashed" } } }],
    }));
    openOnClick(heatChart, D.heat);
  }
})();
