"use strict";

// Photos d'une sortie (archive Strava) : rien n'est demandé au serveur avant le premier clic.
// Galerie sous la carte, vignettes sur la carte 2D, visionneuse, place choisie à la main. Le survol 3D
// (survol.js) passe par window.GFTPhotos.
(() => {
  const D = JSON.parse(document.getElementById("page-data").textContent);
  const section = document.getElementById("photos");
  if (!section) return;
  const openBtn = document.getElementById("photos-open"), strip = document.getElementById("photos-strip");
  const status = document.getElementById("photos-status"), mapBtn = document.getElementById("map-photos");
  const totalKm = D.profiles.km?.length ? D.profiles.km[D.profiles.km.length - 1] : 0;
  const fr = (v, d = 1) => v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const src = (p, small) => `/photos/${p.id}.jpg${small ? "?small=1" : ""}`;
  const listeners = [];
  const placeBtn = document.getElementById("photos-place"), placer = document.getElementById("photo-placer");
  let list = [], pending = null, layer = null, placing = null;

  async function fetchList() {
    const r = await fetch(`/sorties/${D.id}/photos`);
    if (!r.ok) throw new Error(r.status === 401 ? "Session expirée : recharge la page." : "Photos indisponibles, réessaie.");
    list = (await r.json()).photos;
    return list;
  }
  const load = () => (pending ??= fetchList().catch((e) => { pending = null; throw e; }));
  const placed = () => list.filter((p) => p.placed && p.km != null);

  // photos prises au même endroit : une seule vignette, avec leur nombre
  function groups(gapKm) {
    const out = [];
    for (const p of placed()) {
      const last = out[out.length - 1];
      if (last && Math.abs(p.km - last.photos[0].km) <= gapKm) last.photos.push(p);
      else out.push({ km: p.km, lat: p.lat, lon: p.lon, photos: [p] });
    }
    return out;
  }
  function pin(group) {
    const b = document.createElement("button"), img = document.createElement("img");
    b.type = "button";
    b.className = "photo-pin";
    b.setAttribute("aria-label", group.photos.length > 1 ? `${group.photos.length} photos, km ${fr(group.km)}` : `Photo, km ${fr(group.km)}`);
    img.src = src(group.photos[0], true);
    img.alt = "";
    b.appendChild(img);
    if (group.photos.length > 1) b.appendChild(Object.assign(document.createElement("i"), { textContent: group.photos.length }));
    b.addEventListener("click", (e) => { e.stopPropagation(); show(list.indexOf(group.photos[0])); });
    return b;
  }

  // ---------- galerie ----------
  function renderStrip() {
    strip.replaceChildren(...list.map((p, i) => {
      const b = document.createElement("button"), img = document.createElement("img"), tag = document.createElement("span");
      b.type = "button";
      img.src = src(p, true); img.alt = p.caption || `Photo ${i + 1}`; img.loading = "lazy";
      tag.textContent = p.placed && p.km != null ? `km ${fr(p.km)}` : "à placer";
      b.append(img, tag);
      b.addEventListener("click", () => show(i));
      return b;
    }));
    const missing = list.length - placed().length;
    status.textContent = !missing || !totalKm ? ""
      : `${missing === list.length ? "Aucune photo n'a" : missing > 1 ? `${missing} photos n'ont pas` : "1 photo n'a pas"} de position connue.`;
    status.hidden = !status.textContent;
    placeBtn.hidden = !missing || !window.__map || !!placing;
  }
  async function toggle(open) {
    if (open) {
      openBtn.disabled = true;
      try { await load(); renderStrip(); } catch (e) {
        status.textContent = e.message; status.hidden = false;
        return;
      } finally { openBtn.disabled = false; }
    } else { status.hidden = true; placeBtn.hidden = true; }
    strip.hidden = !open;
    openBtn.setAttribute("aria-expanded", String(open));
    openBtn.textContent = open ? "Masquer" : "Afficher";
  }
  openBtn.addEventListener("click", () => toggle(strip.hidden));

  // ---------- carte 2D ----------
  function drawMap() {
    const map = window.__map;
    layer?.remove();
    layer = null;
    if (!map || mapBtn?.getAttribute("aria-pressed") !== "true") return;
    layer = L.layerGroup(groups(Math.max(0.05, totalKm / 30)).map((g) => L.marker([g.lat, g.lon], {
      icon: L.divIcon({ className: "photo-icon", html: pin(g), iconSize: [44, 44], iconAnchor: [22, 52] }), keyboard: false }))).addTo(map);
  }
  mapBtn?.addEventListener("click", async () => {
    const on = mapBtn.getAttribute("aria-pressed") !== "true";
    mapBtn.disabled = true;
    try {
      await load();
      mapBtn.setAttribute("aria-pressed", String(on && placed().length > 0));
      if (on && !placed().length) { await toggle(true); section.scrollIntoView({ block: "center", behavior: "smooth" }); }
    } catch (e) { status.textContent = e.message; status.hidden = false; }
    mapBtn.disabled = false;
    drawMap();
  });

  // ---------- placement rapide : toucher la trace, photo suivante ----------
  const NEAR_PX = 45, SAME_PX = 14, LAP_KM = 0.3;
  const track = D.profiles.track, kms = D.profiles.km;
  const queue = () => list.filter((p) => !p.placed && !placing?.skipped.has(p.id));

  // passages de la trace sous le doigt : plusieurs sur un aller-retour ou une boucle reprise
  function passages(point) {
    const d = track.map((ll) => window.__map.latLngToContainerPoint(ll).distanceTo(point));
    const best = Math.min(...d);
    if (best > NEAR_PX) return [];
    const out = [];
    d.forEach((v, i) => {
      if (v > best + SAME_PX) return;
      const last = out[out.length - 1];
      if (last && kms[i] - last.end <= LAP_KM) { last.end = kms[i]; if (v < last.d) Object.assign(last, { km: kms[i], d: v }); }
      else out.push({ km: kms[i], end: kms[i], d: v });
    });
    return out;
  }
  function drawPlacer(text, choices = []) {
    const p = queue()[0];
    if (!p) return stopPlacing();
    const img = document.createElement("img"), label = document.createElement("span");
    const button = (name, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn-ghost"; b.textContent = name; b.onclick = fn; return b; };
    img.src = src(p, true); img.alt = "Photo à placer";
    img.onclick = () => show(list.indexOf(p));
    label.textContent = text || `Touche la trace là où la photo a été prise (${queue().length} à placer).`;
    placer.replaceChildren(img, label, ...choices.map((c) => button(`km ${fr(c.km)}`, () => putAt(p, c.km))),
      button("Passer", () => { placing.skipped.add(p.id); drawPlacer(); }), button("Terminer", stopPlacing));
  }
  async function putAt(p, km) {
    try { await store(p.id, km); } catch (e) { return drawPlacer("Échec, réessaie."); }
    drawPlacer();
  }
  function onMap(e) {
    const found = passages(e.containerPoint);
    if (!found.length) drawPlacer("Touche plus près de la trace.");
    else if (found.length === 1) putAt(queue()[0], found[0].km);
    else drawPlacer("La trace passe ici plusieurs fois. À quel passage ?", found);
  }
  function stopPlacing() {
    window.__map.off("click", onMap);
    placing = null;
    document.getElementById("map").classList.remove("is-placing");
    placer.hidden = true;
    if (!strip.hidden) renderStrip();
  }
  placeBtn.addEventListener("click", () => {
    document.querySelector('[data-map-mode="2d"]').click();
    placing = { skipped: new Set() };
    document.getElementById("map").classList.add("is-placing");      // vignettes traversées par le doigt
    mapBtn?.setAttribute("aria-pressed", "true");
    drawMap();
    placer.hidden = false;
    placeBtn.hidden = true;
    window.__map.on("click", onMap);
    drawPlacer();
    document.getElementById("map").scrollIntoView({ block: "center", behavior: "smooth" });
  });

  // ---------- visionneuse ----------
  let dialog = null, at = 0;
  const q = (s) => dialog.querySelector(s);
  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "photo-view";
    dialog.innerHTML = `
      <figure><img alt=""><figcaption></figcaption></figure>
      <button type="button" class="photo-nav prev" aria-label="Photo précédente">‹</button>
      <button type="button" class="photo-nav next" aria-label="Photo suivante">›</button>
      <button type="button" class="photo-close" aria-label="Fermer">×</button>
      <form class="photo-place" hidden>
        <label><span></span><input type="range" min="0" step="0.05"></label>
        <button type="submit" class="photo-btn">Enregistrer</button>
        <button type="button" class="photo-btn auto">Place automatique</button>
      </form>
      <button type="button" class="photo-btn photo-edit">Placer sur le tracé</button>`;
    document.body.appendChild(dialog);
    q(".prev").onclick = () => show(at - 1);
    q(".next").onclick = () => show(at + 1);
    q(".photo-close").onclick = () => dialog.close();
    dialog.addEventListener("click", (e) => { if (e.target === dialog || e.target.tagName === "FIGURE") dialog.close(); });
    dialog.addEventListener("keydown", (e) => {
      if (e.target.type === "range") return;
      if (e.key === "ArrowLeft") show(at - 1);
      if (e.key === "ArrowRight") show(at + 1);
    });
    let x0 = null;
    q("figure").addEventListener("pointerdown", (e) => { x0 = e.clientX; });
    q("figure").addEventListener("pointerup", (e) => {
      if (x0 != null && Math.abs(e.clientX - x0) > 50) show(at + (e.clientX < x0 ? 1 : -1));
      x0 = null;
    });
    const range = q("input");
    range.max = totalKm;
    range.addEventListener("input", () => { q("label span").textContent = `km ${fr(+range.value, 2)}`; });
    q(".photo-edit").onclick = () => { q(".photo-place").hidden = false; q(".photo-edit").hidden = true; };
    q(".photo-place").addEventListener("submit", (e) => { e.preventDefault(); save(+range.value); });
    q(".auto").onclick = () => save(null);
  }
  function show(i) {
    if (!list.length) return;
    if (!dialog) build();
    at = (i + list.length) % list.length;
    const p = list[at], img = q("img");
    img.src = src(p);
    img.alt = p.caption || `Photo ${at + 1}`;
    img.draggable = false;
    q("figcaption").textContent = [p.caption, p.placed && p.km != null ? `km ${fr(p.km)}` : null, `${at + 1} / ${list.length}`]
      .filter(Boolean).join(" · ");
    for (const b of dialog.querySelectorAll(".photo-nav")) b.hidden = list.length < 2;
    q(".photo-place").hidden = true;
    q(".photo-edit").hidden = !totalKm || !D.profiles.track.length;
    q(".photo-edit").textContent = p.placed ? "Déplacer sur le tracé" : "Placer sur le tracé";
    q(".auto").hidden = p.placed !== "manual";
    q("input").value = p.km ?? 0;
    q("label span").textContent = `km ${fr(p.km ?? 0, 2)}`;
    if (!dialog.open) dialog.showModal();
  }
  async function store(id, km) {
    const r = await fetch(`/admin/api/photos/${id}/position`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "admin-ui" },
      body: JSON.stringify({ km }),
    });
    if (!r.ok) throw new Error();
    await fetchList();
    if (!strip.hidden) renderStrip();
    drawMap();
    for (const fn of listeners) fn();
  }
  async function save(km) {
    const id = list[at].id;
    try { await store(id, km); } catch (e) { q("figcaption").textContent = "Échec, réessaie."; return; }
    show(list.findIndex((p) => p.id === id));
    if (placing) drawPlacer();
  }

  window.GFTPhotos = { load, groups, pin, src, placed, onChange: (fn) => listeners.push(fn) };
})();
