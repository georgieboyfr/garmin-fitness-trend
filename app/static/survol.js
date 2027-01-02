"use strict";

// Survol 3D de la sortie : relief (MapLibre GL), trace colorée selon l'allure, la FC, la pente ou
// l'altitude, caméra qui suit le coureur. La mise en scène (plan de vol calculé d'avance selon le
// relief), le préchargement des tuiles et le tracé WebGL sont dans survol_scene.js ; ici, le lecteur.
(() => {
  const card = document.querySelector(".map-card");
  if (!card) return;
  const D = JSON.parse(document.getElementById("page-data").textContent);
  const btn2d = card.querySelector('[data-map-mode="2d"]');
  const btn3d = card.querySelector('[data-map-mode="3d"]');
  const btnFly = card.querySelector("#fly-start");
  const map2d = document.getElementById("map");
  const host = document.getElementById("fly");

  const TERRAIN = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png";
  const ign = (layer, format, style = "normal", grid = "PM") => "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER="
    + layer + "&STYLE=" + style + "&TILEMATRIXSET=" + grid + "&FORMAT=" + format + "&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";
  // relief fin de l'IGN, altitudes brutes : LiDAR HD, puis RGE ALTI là où il n'est pas encore publié
  const FINE_RELIEF = ["IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93", "ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES"]
    .map((layer) => "https://data.geopf.fr/wms-r/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=" + layer
      + "&STYLES=&FORMAT=" + encodeURIComponent("image/x-bil;bits=32") + "&CRS=EPSG:3857&BBOX={bbox}&WIDTH=256&HEIGHT=256");
  const FINE_MESH = 192;                // mailles par tuile de relief (128 dans MapLibre)
  const EXAGGERATION = 1.3;
  // fonds préchargés le long du vol ; les serveurs bénévoles (topo, osm) ne le permettent pas
  const PRELOADED = ["photo", "hd", "plan"];
  const SHADED = ["hd", "topo"];        // ombres déjà dessinées sur la carte : pas d'ombrage en plus
  const BASE_ZOOM = 12;                 // couche de fond, chargée d'avance sous les photos nettes
  const CARD_MS = 2200;                 // fiche d'un sommet, après la reprise du survol
  const ORBIT_S = 45;                   // durée de la rotation lente de la vue d'ensemble
  const VIEWS = {                       // caméra de suivi : inclinaison préférée, éloignement
    follow: { label: "Suivi", pitch: 66, far: 1 },
    drone: { label: "Drone", pitch: 52, far: 1.9 },
    free: { label: "Libre" },
  };
  const SPEEDS = [0.5, 1, 2, 4, 8];
  const DEFAULT_SPEED = 2;              // rang dans SPEEDS : 2×
  const RAMPS = {
    pace: { label: "Allure", colors: ["#3b5bdb", "#1c9ad6", "#20c997", "#fcc419", "#fd7e14", "#e03131"], invert: true },
    hr: { label: "FC", colors: ["#3b5bdb", "#1c9ad6", "#20c997", "#fcc419", "#fd7e14", "#e03131"] },
    grade: { label: "Pente", colors: ["#1971c2", "#74c0fc", "#f1f3f5", "#ffa94d", "#c92a2a"], symmetric: true },
    alt: { label: "Altitude", colors: ["#2b8a3e", "#94d82d", "#ffe066", "#e8590c", "#f8f9fa"] },
  };

  let viewer = null;
  let loading = null;

  // ---------- bascule carte 2D / survol 3D ----------
  function setMode(mode) {
    const is3d = mode === "3d";
    btn2d.setAttribute("aria-pressed", String(!is3d));
    btn3d.setAttribute("aria-pressed", String(is3d));
    map2d.hidden = is3d;
    host.hidden = !is3d;
    if (!is3d) {
      viewer?.pause();
      window.__map?.invalidateSize();
      return Promise.resolve(null);
    }
    if (viewer) { viewer.resize(); return Promise.resolve(viewer); }
    loading ||= open3d().catch((e) => {
      loading = null;
      host.innerHTML = `<p class="fly-error">Survol 3D indisponible : ${e.message}</p>`;
      return null;
    });
    return loading;
  }
  btn2d?.addEventListener("click", () => setMode("2d"));
  btn3d?.addEventListener("click", () => setMode("3d"));
  btnFly?.addEventListener("click", async () => {
    const v = await setMode("3d");
    v?.play();
  });

  const loadCss = (href) => new Promise((ok) => {
    const l = Object.assign(document.createElement("link"), { rel: "stylesheet", href });
    l.onload = ok; l.onerror = ok;
    document.head.appendChild(l);
  });
  async function open3d() {
    host.innerHTML = '<div class="fly-loading"><span class="fly-spinner"></span><span data-k="loading">Préparation du survol…</span></div>';
    const v = "6.23.1", own = new URL(document.querySelector('script[src*="survol.js"]').src).search;
    const [r, maplibregl, scene] = await Promise.all([
      fetch(`/sorties/${D.id}/survol`),
      import(`/static/vendor/maplibre/maplibre-gl.mjs?v=${v}`),
      import(`/static/survol_scene.js${own}`),
      loadCss(`/static/vendor/maplibre/maplibre-gl.css?v=${v}`),
    ]);
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || data.detail || "trace introuvable");
    viewer = await createViewer(data, maplibregl, scene, (p) => {
      const el = host.querySelector('[data-k="loading"]');
      if (el) el.textContent = `Préparation du survol… ${Math.round(p * 100)} %`;
    });
    return viewer;
  }

  // ---------- outils ----------
  const lerp = (a, b, u) => a + (b - a) * u;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
  const mix = (colors, u) => {
    const x = clamp(u, 0, 1) * (colors.length - 1);
    const i = Math.min(colors.length - 2, Math.floor(x));
    const a = hex(colors[i]), b = hex(colors[i + 1]);
    return "#" + a.map((v, k) => Math.round(lerp(v, b[k], x - i)).toString(16).padStart(2, "0")).join("");
  };
  const quantile = (sorted, q) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.floor(q * sorted.length)))];
  const paceLabel = (s) => `${Math.floor(s / 60)}'${String(Math.round(s % 60)).padStart(2, "0")}"`;
  const chrono = (s) => {
    s = Math.round(s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(sec).padStart(2, "0")}`;
  };
  const fr = (v, d = 0) => v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });

  // résolution du rendu : sans carte graphique (rendu logiciel), réduite, et images espacées pour
  // ne pas saturer la machine ; sur téléphone, 1,5 au plus (l'écran 3× ne
  // se voit pas en mouvement et coûte quatre fois plus) ; sinon celle de l'écran, 2 au plus.
  // Elle baisse ensuite d'elle-même si l'appareil ne suit pas (voir watchFps).
  function renderRatio() {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) throw new Error("ce navigateur ne gère pas WebGL 2");
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const name = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : "";
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    if (/swiftshader|llvmpipe|software|basic render/i.test(name)) return { ratio: 0.7, lite: true };
    return { ratio: Math.min(window.devicePixelRatio || 1, matchMedia("(pointer: coarse)").matches ? 1.5 : 2), lite: false };
  }

  async function createViewer(T, maplibregl, scene, progress) {
    const n = T.lat.length;
    const km = T.km;
    const totalKm = km[n - 1] || 0.001;
    const hasAlt = T.alt.some((v) => v != null);
    const hasHr = T.hr.some((v) => v != null);
    const inFrance = T.lat[0] > 41 && T.lat[0] < 51.2 && T.lon[0] > -5.3 && T.lon[0] < 9.7;
    const { ratio, lite } = renderRatio();
    // durée du survol à vitesse 1 : 60 s pour 10 km, entre 35 s et 2 min 30
    const baseDuration = clamp(20 + totalKm * 4, 35, 150);
    const summits = T.summits || [];

    // ---------- scène : repère local, relief, trace posée sur le relief ----------
    // relief fin : en France, sauf économiseur de données ou rendu sans carte graphique
    const fine = inFrance && !lite && !navigator.connection?.saveData && typeof CompressionStream === "function";
    const cache = new scene.TileCache({
      photo: ign("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg"),
      plan: ign("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"),
      // Plan IGN HD : arbres, bâtiments et ombres tirés du LiDAR, blanc là où il n'est pas encore publié
      hd: ign("IGNF_PLAN-IGN-HD", "image/jpeg", "PLAN-IGN-HD", "PM_6_18"),
      dem: TERRAIN,
    }, { fallback: { hd: "plan" }, makers: fine ? { dem: scene.reliefMaker({ fine: FINE_RELIEF, coarse: TERRAIN }) } : {} });
    maplibregl.addProtocol("fly", cache.protocol);
    const frame = scene.localFrame(T.lon[n >> 1], T.lat[n >> 1]);
    const track = { x: new Float64Array(n), y: new Float64Array(n), z: new Float64Array(n) };
    for (let i = 0; i < n; i++) [track.x[i], track.y[i]] = frame.fromLngLat(T.lon[i], T.lat[i]);
    // relief connu jusque sous la caméra de suivi
    const followMargin = Math.min(3500, scene.followDistance({ metres: (n - 1) * T.step_m, seconds: baseDuration }));
    const relief = await scene.loadRelief({ cache, frame, x: track.x, y: track.y, margin: Math.max(1500, followMargin), maxzoom: fine ? 14 : 13,
                                            exaggeration: EXAGGERATION, onProgress: (p) => progress(p * 0.4) });
    const ground = relief.ground;
    for (let i = 0; i < n; i++) track.z[i] = ground(track.x[i], track.y[i]);

    host.innerHTML = `
      <div class="fly-map"></div>
      <div class="fly-loading"><span class="fly-spinner"></span><span data-k="loading">Préparation du survol…</span></div>
      <div class="fly-vignette"></div>
      <div class="fly-hud fly-stats" aria-live="off">
        <div class="fly-km"><b data-k="km">0,00</b><span>km</span></div>
        <dl>
          <div><dt>Temps</dt><dd data-k="time">0:00</dd></div>
          <div><dt>Allure</dt><dd data-k="pace">—</dd></div>
          ${hasHr ? '<div><dt>FC</dt><dd data-k="hr">—</dd></div>' : ""}
          ${hasAlt ? '<div><dt>Alt<span class="fly-wide">itude</span></dt><dd data-k="alt">—</dd></div><div><dt>Pente</dt><dd data-k="grade">—</dd></div>' : ""}
          ${T.gain ? '<div title="Dénivelé positif cumulé"><dt>D+</dt><dd data-k="gain">0</dd></div>' : ""}
        </dl>
      </div>
      <div class="fly-hud fly-summit" aria-live="polite"><small data-k="s-kind"></small><b data-k="s-name"></b><span data-k="s-alt"></span><small data-k="s-more"></small></div>
      <div class="fly-hud fly-shot"><img alt=""></div>
      <div class="fly-hud fly-legend"><span data-k="legend-label"></span><i></i><span class="fly-legend-ends"><span data-k="lo"></span><span data-k="hi"></span></span></div>
      <div class="fly-hud fly-bottom">
        <canvas class="fly-profile" aria-label="Profil de la sortie : cliquer pour se placer"></canvas>
        <div class="fly-controls">
          <button type="button" class="fly-btn fly-play" data-act="play" aria-label="Lancer le survol">
            <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path class="i-play" fill="currentColor" d="M7 4.5v15l13-7.5z"/><path class="i-pause" fill="currentColor" d="M6 4h4.5v16H6zm7.5 0H18v16h-4.5z"/></svg>
          </button>
          <button type="button" class="fly-btn" data-act="speed" title="Vitesse du survol">${SPEEDS[DEFAULT_SPEED]}×</button>
          <span class="fly-sep"></span>
          <div class="fly-group" data-group="view">${Object.entries(VIEWS).map(([k, x]) =>
            `<button type="button" class="fly-chip" data-view="${k}">${x.label}</button>`).join("")}</div>
          <span class="fly-sep"></span>
          <div class="fly-group" data-group="metric">${Object.entries(RAMPS).filter(([k]) =>
            (k !== "hr" || hasHr) && ((k !== "grade" && k !== "alt") || hasAlt)).map(([k, x]) =>
            `<button type="button" class="fly-chip" data-metric="${k}">${x.label}</button>`).join("")}</div>
          ${summits.length ? '<button type="button" class="fly-chip" data-act="summits" aria-pressed="true" title="Étiquettes et arrêts aux sommets">Sommets</button>' : ""}
          ${window.GFTPhotos ? '<button type="button" class="fly-chip fly-photos" data-act="photos" aria-pressed="false" aria-label="Photos de la sortie" title="Photos de la sortie, à leur place sur la trace"><svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4" fill="none" stroke="currentColor" stroke-width="2"/></svg><span></span></button>' : ""}
          <span class="fly-sep"></span>
          <div class="fly-group" data-group="base">
            <button type="button" class="fly-chip" data-base="photo">Photo</button>
            ${inFrance ? '<button type="button" class="fly-chip" data-base="hd" title="Plan IGN HD : arbres, bâtiments et relief au LiDAR">Plan HD</button><button type="button" class="fly-chip" data-base="plan">Plan</button>' : ""}
            <button type="button" class="fly-chip" data-base="topo" title="OpenTopoMap : courbes de niveau, sentiers et noms">Topo</button>
            ${inFrance ? "" : '<button type="button" class="fly-chip" data-base="osm">OSM</button>'}
          </div>
          <span class="fly-grow"></span>
          <button type="button" class="fly-btn" data-act="zoom-in" aria-label="Rapprocher la caméra">+</button>
          <button type="button" class="fly-btn" data-act="zoom-out" aria-label="Éloigner la caméra">−</button>
          <button type="button" class="fly-btn" data-act="full" aria-label="Plein écran">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/></svg>
          </button>
        </div>
      </div>`;
    const $ = (sel) => host.querySelector(sel);
    const field = (k) => host.querySelector(`[data-k="${k}"]`);
    const mapEl = $(".fly-map");
    const size = () => ({ width: mapEl.clientWidth || 800, height: mapEl.clientHeight || 500 });

    // ---------- état du survol ----------
    let tau = 0;                 // temps de survol écoulé, à la vitesse choisie (s)
    let f = 0;                   // position : indice (fractionnaire) dans la trace
    let playing = false;
    let rate = 0;                // 0 à 1 : départ et arrivée progressifs, ralenti si une tuile manque
    let speedIdx = DEFAULT_SPEED;
    let view = "follow";
    let guided = "follow";       // dernière vue de suivi : la vue libre garde son plan de vol
    let zoomOffset = 0;
    let mode = "overview";       // overview (vue d'ensemble), follow (suivi), free (à la main)
    let base = savedBase() || (inFrance ? "hd" : "topo");
    let metric = T.metric === "grade" && hasAlt ? "grade" : "pace";       // pente en trail, allure sur route
    let revealAll = true;        // toute la trace, ou seulement la partie parcourue
    let lastT = null, raf = null;
    const stops = summits.filter((s) => s.stop).map((s) => s.i);
    let showSummits = summits.length > 0;
    let held = null;             // dernier sommet où le survol s'est arrêté
    let hold = null;             // arrêt en cours : { left, total, top } ; top nul si reculer cacherait le coureur
    // fond choisi la dernière fois, s'il existe ici
    function savedBase() {
      let b = null;
      try { b = localStorage.getItem("fly-base"); } catch (e) { /* stockage refusé */ }
      return host.querySelector(`[data-base="${CSS.escape(b || "")}"]`) ? b : null;
    }
    const calm = lite || matchMedia("(prefers-reduced-motion: reduce)").matches;

    const at = (arr, x) => {
      const i = Math.min(n - 2, Math.floor(x)), u = x - i;
      const a = arr[i], b = arr[i + 1];
      if (a == null || b == null) return a ?? b;
      return lerp(a, b, u);
    };

    // ---------- caméra ----------
    // Le plan de vol est calculé d'avance (survol_scene.js). Tout changement (vue, vitesse, saut
    // sur le profil, fin) part de la caméra affichée : l'écart au nouveau plan se résorbe en douceur.
    // part de la hauteur prise par le panneau du bas : la scène est cadrée au-dessus
    // (sur mobile, la légende est posée juste au-dessus du panneau et compte avec lui)
    const tops = [$(".fly-bottom").offsetTop, $(".fly-legend").offsetTop].filter((y) => y > size().height * 0.3);
    const panel = clamp(1 - (Math.min(...tops) - 8) / size().height, 0.15, 0.5);
    const panelPx = panel * size().height;
    // vue d'ensemble, cadrée pour l'écran du moment (le plein écran change ses proportions)
    const frameAll = () => scene.planOverview({ track, ground, aspect: size().width / size().height,
                                                shift: clamp(panelPx / size().height, 0.1, 0.5) });
    let overview = frameAll();
    let plan = null, planKey = "", needs = {}, loadedUpTo = -1;
    function flight() {
      const duration = baseDuration / SPEEDS[speedIdx];
      const key = `${guided}/${speedIdx}/${zoomOffset}/${showSummits}`;
      if (plan && key === planKey) return plan;
      const v = VIEWS[guided];
      const distance = scene.followDistance({ metres: (n - 1) * T.step_m, seconds: baseDuration, speed: SPEEDS[speedIdx],
                                              far: v.far, zoom: zoomOffset, whole: overview.d });
      const frac = plan ? tau / plan.duration : 0;
      const pauses = showSummits ? stops.map((i) => ({ t: i / (n - 1) * duration, hold: scene.holdFor(SPEEDS[speedIdx]) })) : [];
      plan = scene.planFlight({ track, ground, duration, distance, pitch: v.pitch, shift: panel * 0.6, stops: pauses });
      planKey = key;
      tau = frac * duration;
      needs = {};
      loadedUpTo = -1;
      return plan;
    }
    // part écoulée de l'arrêt où l'on se trouve : 0 avant, 1 une fois reparti
    const holdPart = () => hold ? 1 - hold.left / hold.total : held != null && Math.abs(f - held) < 1e-6 ? 1 : 0;
    const filmNow = () => flight().clock.film(tau, holdPart());
    let orbit = 0, orbitLeft = 0;                  // rotation lente de la vue d'ensemble
    let cam = { ...overview };
    let shift = null;                              // écart à résorber : { from, start, duration }
    const wanted = () => {
      if (mode === "overview") return { ...overview, b: overview.b + orbit };
      const c = scene.filmAt(flight(), filmNow());
      return hold?.top ? scene.holdPose(c, holdPart(), hold.top) : c;
    };
    function glide(seconds) {
      shift = { from: { ...cam }, left: seconds, total: seconds };
      if (seconds < 1.5) return;
      // tuiles des vues intermédiaires, demandées dès le départ du mouvement
      for (const e of [1, 0.75, 0.5, 0.25]) for (const key of keysFor(between(shift.from, wanted(), e))) cache.load(key);
    }
    const between = (a, to, e) => ({ x: lerp(a.x, to.x, e), y: lerp(a.y, to.y, e), z: lerp(a.z, to.z, e), p: lerp(a.p, to.p, e),
      s: lerp(a.s, to.s, e), b: a.b + scene.wrap180(to.b - a.b) * e, d: Math.exp(lerp(Math.log(a.d), Math.log(to.d), e)) });
    function stepCamera(dt) {
      const to = wanted();
      if (!shift) { cam = hold ? above(to) : to; return; }
      shift.left -= dt;
      const u = clamp(1 - shift.left / shift.total, 0, 1), e = u * u * u * (u * (6 * u - 15) + 10);
      cam = between(shift.from, to, e);
      // pendant un vol d'approche, ne jamais passer sous le relief
      above(cam);
      if (u >= 1) shift = null;
    }
    function above(c) {
      for (let k = 0; k < 12; k++) {
        const eye = scene.eyeOf(c);
        if (eye[2] > ground(eye[0], eye[1]) + 50 || c.p <= 10) break;
        c.p -= 4;
      }
      return c;
    }
    const cameraOptions = (c) => {
      const [lng, lat] = frame.toLngLat(c.x, c.y);
      return { center: [lng, lat], elevation: c.z, bearing: ((c.b % 360) + 360) % 360, pitch: c.p,
               zoom: scene.zoomFor(c.d, size().height, lat),
               padding: { top: 0, bottom: c.s * size().height, left: 0, right: 0 } };
    };
    // caméra déplacée à la main : relue sur la carte
    function readCamera() {
      const c = map.getCenter(), [x, y] = frame.fromLngLat(c.lng, c.lat);
      const z0 = scene.zoomFor(1, size().height, c.lat);
      cam = { x, y, z: map.getCenterElevation(), b: map.getBearing(), p: map.getPitch(), d: 2 ** (z0 - map.getZoom()),
              s: (map.getPadding().bottom || 0) / size().height };
    }

    // ---------- préchargement ----------
    const view3d = (c, opts) => scene.tilesFor(c, { frame, ground, ...size(), ...opts });
    function keysFor(c, spread = true) {
      const keys = [];
      if (PRELOADED.includes(base)) {
        for (const [z, x, y] of view3d(c, { tileSize: 256, maxzoom: 18 })) keys.push(cache.key(base, z, x, y));
        for (const [z, x, y] of view3d(c, { tileSize: 256, maxzoom: BASE_ZOOM })) keys.push(cache.key(base, z, x, y));
      }
      if (spread) for (const [z, x, y] of view3d(c, { tileSize: 512, maxzoom: relief.z, floor: true })) keys.push(cache.key("dem", z, x, y));
      return keys;
    }
    // tuiles de chaque demi-seconde de film (arrêts compris), calculées au fur et à mesure
    function needsAt(k) {
      const key = `${base}/${k}`;
      return needs[key] ||= keysFor(scene.filmAt(flight(), Math.min(k / 2, flight().clock.total)));
    }
    function preload(seconds) {
      const from = Math.floor(filmNow() * 2), to = Math.min(Math.ceil(flight().clock.total * 2), from + seconds * 2);
      if (loadedUpTo < from || loadedUpTo > to) loadedUpTo = from - 1;
      // deux demi-secondes au plus par image : le calcul reste invisible
      for (let k = 0; k < 2 && loadedUpTo < to; k++) for (const key of needsAt(++loadedUpTo)) cache.load(key);
    }
    const readyAt = (w) => needsAt(Math.floor(w * 2)).every((key) => cache.settled(key));

    // ouverture : tuiles de la vue d'ensemble et des premières secondes, avant même de créer la
    // carte (sinon elle se redessine à chaque tuile reçue)
    const first = new Set([...keysFor(overview), ...Array.from({ length: 9 }, (_, k) => needsAt(k)).flat()]);
    let got = 0;
    await Promise.race([
      Promise.all([...first].map((key) => cache.load(key).catch(() => {}).then(() => progress(0.4 + 0.6 * ++got / first.size)))),
      new Promise((ok) => setTimeout(ok, 9000)),
    ]);

    // ---------- carte ----------
    const raster = (kind, maxzoom, attribution) =>
      ({ type: "raster", tiles: [`fly://${kind}/{z}/{x}/{y}`], tileSize: 256, maxzoom, attribution });
    const dem = { type: "raster-dem", tiles: ["fly://dem/{z}/{x}/{y}"], tileSize: 256, maxzoom: relief.z, encoding: "terrarium" };
    const visibility = (id) => ({ visibility: id === base ? "visible" : "none" });
    const map = new maplibregl.Map({
      container: mapEl,
      pixelRatio: ratio,
      maxPitch: 82,
      renderWorldCopies: false,
      centerClampedToGround: false,          // l'altitude visée vient du plan de vol, lissée
      canvasContextAttributes: { antialias: !lite && ratio < 1.5 },
      attributionControl: false,
      cooperativeGestures: true,
      locale: {
        "CooperativeGesturesHandler.WindowsHelpText": "Ctrl + molette pour zoomer",
        "CooperativeGesturesHandler.MacHelpText": "⌘ + molette pour zoomer",
        "CooperativeGesturesHandler.MobileHelpText": "Deux doigts pour déplacer la carte",
      },
      style: {
        version: 8,
        sources: {
          // couche de fond en basse résolution, vite chargée : jamais de trou pendant le survol
          "photo-low": raster("photo", BASE_ZOOM, "© IGN"), photo: raster("photo", 18, "© IGN"),
          "plan-low": raster("plan", BASE_ZOOM, "© IGN"), plan: raster("plan", 18, "© IGN"),
          "hd-low": raster("hd", BASE_ZOOM, "© IGN"), hd: raster("hd", 18, "© IGN"),
          topo: { type: "raster", tiles: ["https://tile.opentopomap.org/{z}/{x}/{y}.png"], tileSize: 256, maxzoom: 17,
                  attribution: "© contributeurs OpenStreetMap, SRTM | © OpenTopoMap (CC-BY-SA)" },
          // OSM interdit le préchargement en masse : tuiles demandées par la carte seulement
          osm: { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256,
                 maxzoom: 19, attribution: "© contributeurs OpenStreetMap" },
          dem: { ...dem, attribution: fine ? "Relief : IGN LiDAR HD, RGE ALTI, AWS Terrain Tiles" : "Relief : Mapzen, AWS Terrain Tiles" }, shade: dem,
        },
        layers: [
          { id: "bg", type: "background", paint: { "background-color": "#39423a" } },
          ...["photo", "plan", "hd"].flatMap((id) => (lite ? [""] : ["-low", ""]).map((s) => (
            { id: id + s, type: "raster", source: id + s, layout: visibility(id),
              paint: id === "photo" ? { "raster-saturation": 0.15, "raster-contrast": 0.04, "raster-brightness-min": 0.07 } : {} }))),
          { id: "topo", type: "raster", source: "topo", layout: visibility("topo") },
          { id: "osm", type: "raster", source: "osm", layout: visibility("osm") },
          ...(lite ? [] : [{ id: "shade", type: "hillshade", source: "shade",
            layout: { visibility: SHADED.includes(base) ? "none" : "visible" },
            paint: { "hillshade-exaggeration": 0.28, "hillshade-shadow-color": "#1a2030", "hillshade-highlight-color": "#fff4dc",
                     "hillshade-accent-color": "#1a2030" } }]),
        ],
        terrain: { source: "dem", exaggeration: EXAGGERATION },
        sky: {
          "sky-color": "#4f8fd0", "horizon-color": "#dfeaf4", "fog-color": "#d5e2ee",
          "sky-horizon-blend": 0.7, "horizon-fog-blend": 0.6, "fog-ground-blend": 0.45, "atmosphere-blend": 0,
        },
      },
      ...cameraOptions(cam),
    });
    map.setVerticalFieldOfView(scene.FOV);
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true, showZoom: false }), "top-right");
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "top-right");
    host.__fly = { map, cache, seek, n, track, get cam() { return cam; }, get plan() { return plan; },
                   get hold() { return hold ? 1 - hold.left / hold.total : 0; } };     // diagnostic

    // serveur topo injoignable : retour à un fond sûr plutôt qu'un sol vide
    let topoSeen = false, topoErrors = 0;
    map.on("sourcedata", (e) => { if (e.sourceId === "topo" && e.tile?.state === "loaded") topoSeen = true; });
    map.on("error", (e) => {
      if (e.sourceId === "topo" && base === "topo" && !topoSeen && ++topoErrors === 4) setBase(inFrance ? "plan" : "osm");
    });

    // ---------- couleurs de la trace ----------
    const ramps = {};
    function rampFor(m) {
      if (!(m in ramps)) ramps[m] = buildRamp(m);
      return ramps[m];
    }
    function buildRamp(m) {
      const conf = RAMPS[m];
      const values = T[m];
      const sorted = values.filter((v) => v != null).sort((a, b) => a - b);
      if (!sorted.length) return null;
      let lo = quantile(sorted, 0.05), hi = quantile(sorted, 0.95);
      if (conf.symmetric) { const s = Math.max(Math.abs(lo), Math.abs(hi), 5); lo = -s; hi = s; }
      if (hi - lo < 1e-6) hi = lo + 1;
      const color = (v) => mix(conf.colors, conf.invert ? (hi - v) / (hi - lo) : (v - lo) / (hi - lo));
      return { conf, lo, hi, color, metric: m };
    }
    // une couleur par point, moyennée sur une centaine de mètres : pas de clignotement
    function trackColors(ramp) {
      const v = T[ramp.metric];
      let last = v.find((x) => x != null);
      const filled = scene.smooth(v.map((x) => (last = x ?? last)), 40 / T.step_m);
      return Array.from(filled, (x) => hex(ramp.color(x)).map((c) => c / 255));
    }

    // ---------- trace et coureur (même calque, même position) ----------
    const dots = [{ i: 0, color: [0.17, 0.62, 0.27], r: 13, core: 0.62 },
                  { i: n - 1, color: [0.85, 0.16, 0.16], r: 13, core: 0.62 }];
    for (let k = 1, i = 0; k < totalKm - 0.1 && totalKm <= 80; k++) {
      while (i < n - 1 && km[i] < k) i++;
      dots.unshift({ i, color: [0.1, 0.12, 0.15], r: 7, core: 0.6 });
    }
    for (const s of summits) dots.push({ i: s.i, color: [0.98, 0.69, 0.02], r: 11, core: 0.62 });

    // ---------- sommets : étiquettes sur le relief, fiche pendant l'arrêt ----------
    const KINDS = { peak: "Sommet", pass: "Col", place: "Point haut", high: "Point haut" };
    const labels = summits.map((s) => {
      const el = document.createElement("div"), box = document.createElement("span");
      el.className = "fly-peak";
      box.textContent = s.name ? `${s.name} · ${fr(s.alt)} m` : `${fr(s.alt)} m`;
      el.appendChild(box);
      const [lng, lat] = frame.toLngLat(track.x[s.i], track.y[s.i]);
      const marker = new maplibregl.Marker({ element: el, anchor: "bottom", opacityWhenCovered: "0.25" })
        .setLngLat([lng, lat]).addTo(map);
      return { s, el, marker };
    });
    function updateLabels() {
      for (const { s, el } of labels) {
        el.classList.toggle("is-on", showSummits && (revealAll || f >= s.i - 0.5));
        el.classList.toggle("is-here", !!hold && held === s.i);
      }
    }

    // ---------- photos : vignettes plantées sur la trace, photo en grand au passage du coureur ----------
    const PHOTO_MS = 3200, NEXT_MS = 2000, AT_ONCE = 3;      // plusieurs photos au même endroit : à la suite
    let pins = [], photosOn = false, photoTimer = null, photoFrom = 0;
    function drawPhotos() {
      for (const p of pins) p.marker.remove();
      pins = !photosOn ? [] : window.GFTPhotos.groups(Math.max(0.04, totalKm / 60)).map((g) => {
        const i = kmToIndex(g.km), el = document.createElement("div");
        el.className = "fly-photo";
        el.appendChild(window.GFTPhotos.pin(g));
        el.addEventListener("click", () => pause());
        const marker = new maplibregl.Marker({ element: el, anchor: "bottom", opacityWhenCovered: "0.25" })
          .setLngLat(frame.toLngLat(at(track.x, i), at(track.y, i))).addTo(map);
        for (const p of g.photos.slice(0, AT_ONCE)) new Image().src = window.GFTPhotos.src(p);      // prêtes au passage
        return { g, i, el, marker };
      });
      photoFrom = f;
      updatePhotos();
    }
    function updatePhotos() {
      for (const p of pins) p.el.classList.toggle("is-on", revealAll || f >= p.i - 0.5);
      const passed = playing && f > photoFrom && f - photoFrom < 400 / T.step_m
        ? pins.findLast((p) => p.i > photoFrom && p.i <= f) : null;
      photoFrom = f;
      if (!passed) return;
      // du côté opposé au coureur, qui reste visible
      const x = map.project(frame.toLngLat(at(track.x, f), at(track.y, f))).x;
      $(".fly-shot").classList.toggle("is-left", x > mapEl.clientWidth * (narrow.matches ? 0.5 : 0.62));
      const queue = passed.g.photos.slice(0, AT_ONCE);
      const next = () => {
        $(".fly-shot img").src = window.GFTPhotos.src(queue.shift());
        photoTimer = queue.length ? setTimeout(next, NEXT_MS)
          : setTimeout(() => host.classList.remove("is-photo"), PHOTO_MS);
      };
      clearTimeout(photoTimer);
      next();
      host.classList.add("is-photo");
    }
    async function togglePhotos(b) {
      b.disabled = true;
      try {
        await window.GFTPhotos.load();
        photosOn = !photosOn && window.GFTPhotos.placed().length > 0;
        b.querySelector("span").textContent = window.GFTPhotos.placed().length ? "" : "à placer";
        b.title = window.GFTPhotos.placed().length ? "Photos de la sortie, à leur place sur la trace"
          : "Aucune photo n'a de position connue : place-les depuis la galerie de la page";
      } catch (err) { b.title = err.message; }
      b.disabled = false;
      b.setAttribute("aria-pressed", String(photosOn));
      if (!photosOn) host.classList.remove("is-photo");
      drawPhotos();
    }
    window.GFTPhotos?.onChange(() => { if (photosOn) drawPhotos(); });
    function startHold(i) {
      const s = summits.find((x) => x.i === i), seconds = scene.holdFor(SPEEDS[speedIdx]);
      held = i;
      const top = [track.x[i], track.y[i], track.z[i]];
      hold = { left: seconds, total: seconds, top: scene.holdClear({ plan: flight(), t: tau, top, ground }) ? top : null };
      field("s-kind").textContent = KINDS[s.kind];
      field("s-name").textContent = s.name || "";
      field("s-alt").textContent = `${fr(s.alt)} m`;
      field("s-more").textContent = [`km ${fr(km[i], 1)}`, chrono(T.time_s[i]), s.gain_m >= 20 ? `+${fr(s.gain_m)} m depuis le bas` : ""]
        .filter(Boolean).join(" · ");
      clearTimeout(cardTimer);
      host.classList.add("is-summit");
      updateLabels();
    }
    let cardTimer = null;
    function endHold(linger = false) {
      if (!hold) { if (!linger) { clearTimeout(cardTimer); host.classList.remove("is-summit"); } return; }
      hold = null;
      // la fiche reste lisible un moment après la reprise ; elle s'efface tout de suite sur un saut
      clearTimeout(cardTimer);
      const hide = () => host.classList.remove("is-summit");
      if (linger) cardTimer = setTimeout(hide, CARD_MS); else hide();
      updateLabels();
    }
    const drape = scene.draper({ frame, track });
    const layer = scene.trackLayer({ frame, track, dots, state: {
      get f() { return f; },
      head: () => revealAll ? n - 1 : f,
      tail: () => revealAll ? 0 : 0.6 * (n - 1) / flight().duration,
      ref: () => mode === "follow" ? cam.d : cam.d * 0.9,
      eye: () => scene.eyeOf(cam),
      drape: () => map.terrain ? drape(map.terrain) : null,
    } });
    map.on("move", () => { if (mode === "free") readCamera(); });       // largeur et marge de la trace suivent la vue

    const fmtMetric = { pace: paceLabel, hr: (v) => `${Math.round(v)}`, grade: (v) => `${v > 0 ? "+" : ""}${Math.round(v)} %`,
                        alt: (v) => `${fr(v)} m` };
    function setMetric(m) {
      const ramp = rampFor(m);
      if (!ramp) return;
      metric = m;
      layer.setColors(trackColors(ramp));
      map.triggerRepaint();
      field("legend-label").textContent = ramp.conf.label;
      $(".fly-legend i").style.background = `linear-gradient(90deg, ${ramp.conf.colors.join(",")})`;
      const [lo, hi] = ramp.conf.invert ? [ramp.hi, ramp.lo] : [ramp.lo, ramp.hi];
      field("lo").textContent = fmtMetric[m](lo);
      field("hi").textContent = fmtMetric[m](hi);
      host.querySelectorAll("[data-metric]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.metric === m)));
      drawProfile();
    }

    async function setBase(b) {
      base = b;
      loadedUpTo = -1;
      host.querySelectorAll("[data-base]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.base === b)));
      // l'ancien fond reste affiché le temps de télécharger le nouveau
      if (host.classList.contains("is-ready")) {
        await Promise.race([Promise.all(keysFor(cam, false).map((key) => cache.load(key).catch(() => {}))),
                            new Promise((ok) => setTimeout(ok, 3000))]);
        if (base !== b) return;
      }
      if (map.getLayer("shade")) map.setLayoutProperty("shade", "visibility", SHADED.includes(b) ? "none" : "visible");
      ["photo", "plan", "hd", "topo", "osm"].forEach((id) => [id, `${id}-low`].forEach((l) => {
        if (map.getLayer(l)) map.setLayoutProperty(l, "visibility", id === b ? "visible" : "none");
      }));
    }

    // ---------- affichage ----------
    let lastHud = 0;
    const narrow = matchMedia("(max-width: 640px)");        // bandeau de chiffres : sans les unités évidentes
    function updateHud(force) {
      const now = performance.now();
      if (!force && now - lastHud < 100) return;
      lastHud = now;
      updateLabels();
      updatePhotos();
      field("km").textContent = fr(at(km, f), 2);
      const secs = at(T.time_s, f), clock = chrono(secs);
      field("time").textContent = narrow.matches && secs >= 36000 ? clock.slice(0, -3).replace(":", "h") : clock;      // place comptée
      const pc = at(T.pace, f);
      field("pace").textContent = pc ? `${paceLabel(pc)}${narrow.matches ? "" : " /km"}` : "—";
      if (hasHr) { const h = at(T.hr, f); field("hr").textContent = h ? `${Math.round(h)}${narrow.matches ? "" : " bpm"}` : "—"; }
      if (hasAlt) {
        const a = at(T.alt, f), g = at(T.grade, f);
        field("alt").textContent = a != null ? `${fr(a)}${narrow.matches ? "" : " m"}` : "—";
        field("grade").textContent = g != null ? `${g > 0.5 ? "+" : ""}${fr(g, 0)} %` : "—";
        field("grade").dataset.sign = g > 3 ? "up" : g < -3 ? "down" : "";
      }
      if (T.gain) field("gain").textContent = `${fr(at(T.gain, f))}${narrow.matches ? "" : " m"}`;
      drawProfile();
    }

    // appareil trop lent : la résolution baisse par paliers, la fluidité d'abord
    let pixelRatio = ratio, slow = 0, seen = 0, mesh = 128;
    // maillage du relief fin ; deltaZoom 0 : altitudes de la tuile affichée, pas de celle deux fois plus grossière
    function setMesh(size) {
      if (!map.terrain) return;
      mesh = size;
      map.terrain.meshSize = size;
      map.terrain.tileManager.deltaZoom = 0;
      for (const m of Object.values(map.terrain._meshCache)) m.destroy?.();
      map.terrain._meshCache = {};
      map.triggerRepaint();
    }
    function watchFps(dt) {
      seen++;
      if (dt > 0.03) slow++;
      if (seen < 60) return;
      if (slow > 30 && mesh > 128) setMesh(128);
      else if (slow > 30 && pixelRatio > 0.8) { pixelRatio = Math.max(0.75, pixelRatio * 0.75); map.setPixelRatio(pixelRatio); }
      seen = slow = 0;
    }

    let shownAt = 0;                       // dernière image où la carte avait toutes ses tuiles
    function advance(dt) {
      const p = flight();
      if (mode === "follow") preload(14);
      if (hold) {
        hold.left -= dt;
        if (hold.left > 0) return;
        endHold(true);
        rate = 0.3;                        // repart en douceur, sans traîner
      }
      const stop = showSummits ? scene.nextStop(stops, f, held) : null;
      const stopAt = stop == null ? Infinity : stop / (n - 1) * p.duration;
      // une tuile du passage suivant manque : ralentir en douceur plutôt que montrer un trou
      if (lite || !PRELOADED.includes(base) || map.areTilesLoaded()) shownAt = performance.now();
      const film = filmNow();
      const ready = readyAt(Math.min(film + 0.8, p.clock.total)) && readyAt(film) && performance.now() - shownAt < 700;
      const goal = mode === "free" || ready ? 1 : 0.1;
      const slowing = Math.min(scene.brake(Math.min(stopAt, p.duration) - tau), scene.paceAt(p, tau));
      const approach = shift && shift.total > 2 ? clamp(0.15 + 0.85 * (1 - shift.left / shift.total), 0, 1) : 1;
      rate += (goal * approach - rate) * (1 - Math.exp(-dt / 0.45));
      tau = Math.min(p.duration, stopAt, tau + dt * rate * slowing);
      f = tau / p.duration * (n - 1);
      if (stop != null && tau >= stopAt - 1e-9) { f = stop; startHold(stop); return; }
      if (tau >= p.duration - 0.01) finish();
    }

    function frameLoop(t) {
      raf = null;
      const dt = lastT == null ? 0.016 : clamp((t - lastT) / 1000, 0.001, lite ? 1 : 0.25);
      if (lastT != null && !lite) watchFps(dt);
      lastT = t;
      if (playing) advance(dt);
      if (mode === "overview" && orbitLeft > 0 && !shift) {
        // démarrage et arrêt progressifs de la rotation
        orbit += 5 * dt * Math.min(1, orbitLeft / 3, (ORBIT_S - orbitLeft) / 3 + 0.05);
        orbitLeft -= dt;
      }
      if (mode !== "free") { stepCamera(dt); map.jumpTo(cameraOptions(cam)); }
      // dessin immédiat : carte, trace et coureur dans le même état
      map.redraw();
      updateHud(false);
      if (playing || shift || (mode === "overview" && orbitLeft > 0)) kick();
    }
    function kick() {
      if (raf) return;
      raf = lite ? setTimeout(() => requestAnimationFrame(frameLoop), 400) : requestAnimationFrame(frameLoop);
    }
    function wake() { if (!raf) { lastT = null; kick(); } }

    function setMode(m) {
      mode = m;
      map.setCenterClampedToGround(m === "free");
    }
    function follow(seconds) {
      if (view === "free") return;
      if (mode === "free") { map.stop(); readCamera(); }
      setMode("follow");
      glide(seconds);
      wake();
    }
    function toFree() {
      if (mode === "free") return;
      shift = null; orbitLeft = 0;
      setMode("free");
      host.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === "free")));
      view = "free";
    }

    function play() {
      if (f >= n - 1.01) { f = 0; tau = 0; held = null; }
      revealAll = false;
      playing = true;
      rate = 0;
      host.classList.add("is-playing");
      $(".fly-play").setAttribute("aria-label", "Mettre en pause");
      if (view !== "free" && mode !== "follow") follow(2.5);
      immerse();
      wake();
    }
    function pause() {
      playing = false;
      host.classList.remove("is-playing", "is-immersed");
      $(".fly-play").setAttribute("aria-label", "Lancer le survol");
    }
    function finish() {
      pause();
      endHold();
      held = null;
      f = n - 1; tau = flight().duration;
      revealAll = true;
      // vue libre comprise : le survol se termine toujours sur le parcours entier
      if (mode === "free") { map.stop(); readCamera(); }
      if (view === "free") {
        view = guided;
        host.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
      }
      overview = frameAll();
      // recul jusqu'à la vue d'ensemble, face au côté déjà visible, puis rotation lente
      setMode("overview");
      orbit = 0;
      orbitLeft = calm ? 0 : ORBIT_S;
      glide(4);
      updateHud(true);
    }
    function seek(x) {
      f = clamp(x, 0, n - 1);
      endHold();
      held = null;
      tau = f / (n - 1) * flight().duration;
      if (mode === "follow") { glide(0.7); wake(); }
      updateHud(true);
      map.triggerRepaint();
    }

    function setView(v) {
      if (v === "free") { toFree(); return; }
      view = guided = v;
      host.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
      if (playing || mode !== "overview") follow(1.8);
    }

    // en lecture, sans geste pendant 3 s, les réglages s'effacent
    let idle = null;
    function immerse() {
      clearTimeout(idle);
      host.classList.remove("is-immersed");
      if (playing) idle = setTimeout(() => { if (playing) host.classList.add("is-immersed"); }, 3000);
    }
    ["pointermove", "pointerdown", "keydown", "focusin"].forEach((e) => host.addEventListener(e, immerse));

    // une interaction à la souris : passage en vue libre
    for (const e of ["dragstart", "rotatestart", "pitchstart", "zoomstart"]) map.on(e, (ev) => { if (ev.originalEvent) toFree(); });
    // en suivi, la molette (avec Ctrl, ou seule en plein écran) rapproche ou éloigne la caméra
    let wheelSum = 0;
    function changeZoom(d) { zoomOffset = clamp(zoomOffset + d, -2, 3); follow(0.9); }
    map.getContainer().addEventListener("wheel", (e) => {
      if (mode !== "follow") return;
      const full = document.fullscreenElement === host || host.classList.contains("fly-max");
      if (!full && !e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      e.stopPropagation();
      wheelSum += e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
      if (Math.abs(wheelSum) < 40) return;
      changeZoom(wheelSum < 0 ? 0.25 : -0.25);
      wheelSum = 0;
    }, { passive: false, capture: true });

    // ---------- profil (bas de l'écran) ----------
    const canvas = $(".fly-profile");
    const ctx = canvas.getContext("2d");
    const altVals = hasAlt ? T.alt : null;
    let altMin = 0, altMax = 1;
    if (altVals) {
      const a = altVals.filter((v) => v != null);
      altMin = Math.min(...a); altMax = Math.max(...a);
      if (altMax - altMin < 20) { altMax += 10; altMin -= 10; }
    }
    // deux images du profil (estompée et vive) calculées une fois par taille et par mesure ;
    // à chaque mise à jour, seuls la partie parcourue et le curseur sont recopiés
    let layers = null;
    function profileLayers(w, h, dpr) {
      const key = `${w}x${h}x${dpr}x${metric}`;
      if (layers?.key === key) return layers;
      const X = (i) => (km[i] / totalKm) * w;
      const Y = (v) => altVals ? h - 4 - ((v - altMin) / (altMax - altMin)) * (h - 10) : h * 0.6;
      const ramp = rampFor(metric);
      const step = Math.max(1, Math.floor(n / (w * 1.5)));
      const make = (alpha) => {
        const c = document.createElement("canvas");
        c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
        const g = c.getContext("2d");
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        const grad = g.createLinearGradient(0, 0, w, 0);
        if (ramp) {
          for (let k = 0; k <= 60; k++) {
            const i = Math.round(k / 60 * (n - 1));
            const v = T[metric][i];
            if (v != null) grad.addColorStop(km[i] / totalKm, ramp.color(v));
          }
        }
        g.beginPath(); g.moveTo(0, h);
        let last = altVals ? altVals.find((v) => v != null) : 0;
        for (let i = 0; i < n; i += step) { const v = altVals ? (altVals[i] ?? last) : 0; last = v; g.lineTo(X(i), Y(v)); }
        g.lineTo(w, h); g.closePath();
        g.globalAlpha = alpha; g.fillStyle = ramp ? grad : "#fff"; g.fill();
        g.globalAlpha = 1;
        for (const s of summits) {          // repère de chaque sommet sur le profil
          g.fillStyle = "#fab005";
          g.fillRect(X(s.i) - 0.75, 0, 1.5, h);
        }
        if (altVals) {
          g.beginPath();
          last = altVals.find((v) => v != null);
          for (let i = 0; i < n; i += step) { const v = altVals[i] ?? last; last = v; i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v)); }
          g.strokeStyle = "rgba(255,255,255,0.8)"; g.lineWidth = 1.2; g.stroke();
        }
        return c;
      };
      layers = { key, dim: make(0.28), bright: make(0.85), Y };
      return layers;
    }
    function drawProfile() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (!w || !h) return;
      if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
      const L = profileLayers(w, h, dpr);
      const Y = L.Y;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(L.dim, 0, 0);
      const xf = (at(km, f) / totalKm) * w;
      const xs = Math.max(1, Math.round(xf * dpr));
      ctx.drawImage(L.bright, 0, 0, xs, canvas.height, 0, 0, xs, canvas.height);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // curseur
      ctx.fillStyle = "#fff";
      ctx.fillRect(xf - 1, 0, 2, h);
      const yv = altVals ? Y(at(altVals, f) ?? altMin) : h * 0.6;
      ctx.beginPath(); ctx.arc(xf, yv, 4.5, 0, Math.PI * 2); ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = "rgba(0,0,0,0.35)"; ctx.stroke();
    }
    const kmToIndex = (k) => {
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) { const m = (lo + hi) >> 1; if (km[m] < k) lo = m; else hi = m; }
      const span = km[hi] - km[lo];
      return lo + (span > 0 ? clamp((k - km[lo]) / span, 0, 1) : 0);
    };
    let scrubbing = false;
    const scrubTo = (e) => {
      const r = canvas.getBoundingClientRect();
      seek(kmToIndex(clamp((e.clientX - r.left) / r.width, 0, 1) * totalKm));
    };
    canvas.addEventListener("pointerdown", (e) => { scrubbing = true; canvas.setPointerCapture(e.pointerId); scrubTo(e); });
    canvas.addEventListener("pointermove", (e) => { if (scrubbing) scrubTo(e); });
    canvas.addEventListener("pointerup", () => { scrubbing = false; });

    // survol du profil de la page : position du coureur (hors lecture)
    document.addEventListener("profile-hover", (e) => { if (!playing && e.detail?.km != null) seek(kmToIndex(e.detail.km)); });

    // ---------- commandes ----------
    host.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b || !host.contains(b)) return;
      if (b.dataset.view) setView(b.dataset.view);
      else if (b.dataset.metric) setMetric(b.dataset.metric);
      else if (b.dataset.base) {
        setBase(b.dataset.base);
        try { localStorage.setItem("fly-base", b.dataset.base); } catch (err) { /* stockage refusé */ }
      }
      else if (b.dataset.act === "play") (playing ? pause : play)();
      else if (b.dataset.act === "photos") togglePhotos(b);
      else if (b.dataset.act === "summits") {
        showSummits = !showSummits;
        b.setAttribute("aria-pressed", String(showSummits));
        endHold();
        updateLabels();
        if (mode === "follow") follow(0.9);         // autre plan de vol, sans à-coup
        map.triggerRepaint();
      }
      else if (b.dataset.act === "speed") {
        speedIdx = (speedIdx + 1) % SPEEDS.length;
        b.textContent = `${fr(SPEEDS[speedIdx], SPEEDS[speedIdx] < 1 ? 1 : 0)}×`;
        endHold();
        flight();
        if (mode === "follow") follow(1.8);
      } else if (b.dataset.act === "zoom-in" || b.dataset.act === "zoom-out") {
        const d = b.dataset.act === "zoom-in" ? 0.5 : -0.5;
        if (mode === "follow") changeZoom(d);
        else { toFree(); map.easeTo({ zoom: map.getZoom() + d, duration: 300 }); }
      } else if (b.dataset.act === "full") toggleFull();
    });
    host.tabIndex = 0;
    host.addEventListener("keydown", (e) => {
      if (e.key === " ") { e.preventDefault(); (playing ? pause : play)(); }
      else if (e.key === "ArrowRight") seek(f + 500 / T.step_m);
      else if (e.key === "ArrowLeft") seek(f - 500 / T.step_m);
      else if (e.key === "Escape" && host.classList.contains("fly-max")) toggleFull();
    });

    function toggleFull() {
      const native = document.fullscreenElement === host;
      if (native) { document.exitFullscreen(); return; }
      if (host.classList.contains("fly-max")) { host.classList.remove("fly-max"); document.body.classList.remove("fly-lock"); }
      else if (host.requestFullscreen) host.requestFullscreen().catch(() => maximize());
      else maximize();
      setTimeout(resize, 120);
    }
    function maximize() { host.classList.add("fly-max"); document.body.classList.add("fly-lock"); setTimeout(resize, 50); }
    // plein écran : la molette zoome sans Ctrl
    document.addEventListener("fullscreenchange", () => {
      const full = document.fullscreenElement === host;
      full ? map.cooperativeGestures.disable() : map.cooperativeGestures.enable();
      setTimeout(resize, 60);
    });
    function resize() { map.resize(); needs = {}; loadedUpTo = -1; drawProfile(); if (mode === "overview") { overview = frameAll(); glide(0.6); wake(); } if (mode !== "free") map.jumpTo(cameraOptions(cam)); }
    new ResizeObserver(() => resize()).observe(host);
    // téléphone : fiche d'un sommet posée juste au-dessus du panneau, déplié ou non
    new ResizeObserver(() => $(".fly-summit").style.setProperty("--panel",
      `${host.clientHeight - $(".fly-bottom").offsetTop + 8}px`)).observe($(".fly-bottom"));

    // ---------- ouverture ----------
    setView("follow");
    await new Promise((ok, ko) => {
      map.once("style.load", ok);
      setTimeout(() => ko(new Error("la carte ne répond pas")), 20000);
    });
    // même règle de détail que le préchargement
    for (const id of ["photo", "photo-low", "plan", "plan-low", "hd", "hd-low", "dem", "shade"]) map.getSource(id).calculateTileZoom = scene.tileZoom;
    map.addLayer(layer);
    if (lite && map.terrain) map.terrain.qualityFactor = 1;       // textures du relief moins fines
    if (fine) setMesh(FINE_MESH);
    setMetric(metric);
    setBase(base);
    if (!map.loaded()) await Promise.race([new Promise((ok) => map.once("idle", ok)), new Promise((ok) => setTimeout(ok, 2500))]);
    updateHud(true);
    host.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
    host.classList.add("is-ready");
    orbitLeft = calm ? 0 : ORBIT_S;
    wake();
    return { play, pause, resize };
  }
})();
