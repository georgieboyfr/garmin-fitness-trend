// Scène du survol 3D, sans interface : relief, mise en scène de la caméra, tuiles à précharger,
// tracé WebGL. Tout est exprimé dans un repère local en mètres (x est, y nord, z altitude
// exagérée) centré sur la sortie.

export const FOV = 42;                       // champ vertical de la caméra (degrés)
const CIRC = 40075016.686;
const RAD = Math.PI / 180;
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export const lerp = (a, b, u) => a + (b - a) * u;
export const wrap180 = (d) => ((d % 360) + 540) % 360 - 180;
const mercX = (lon) => (lon + 180) / 360;
const mercY = (lat) => (1 - Math.log(Math.tan(Math.PI / 4 + lat * RAD / 2)) / Math.PI) / 2;

/** Repère local en mètres autour d'un point. */
export function localFrame(lon0, lat0) {
  const mx0 = mercX(lon0), my0 = mercY(lat0), scale = CIRC * Math.cos(lat0 * RAD);
  return {
    mx0, my0, scale,
    fromLngLat: (lon, lat) => [(mercX(lon) - mx0) * scale, (my0 - mercY(lat)) * scale],
    toMerc: (x, y) => [mx0 + x / scale, my0 - y / scale],
    toLngLat: (x, y) => [(mx0 + x / scale) * 360 - 180,
      (2 * Math.atan(Math.exp(Math.PI * (1 - 2 * (my0 - y / scale)))) - Math.PI / 2) / RAD],
  };
}

/** Moyenne glissante gaussienne, bords prolongés par la valeur extrême. */
export function smooth(values, sigma) {
  const n = values.length;
  if (sigma < 0.3 || n < 2) return Float64Array.from(values);
  const r = Math.ceil(3 * sigma), kernel = [];
  let sum = 0;
  for (let i = -r; i <= r; i++) { const w = Math.exp(-0.5 * (i / sigma) ** 2); kernel.push(w); sum += w; }
  const out = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let k = -r; k <= r; k++) s += kernel[k + r] * values[clamp(i + k, 0, n - 1)];
    out[i] = s / sum;
  }
  return out;
}

export function sample(arr, x) {
  const i = clamp(Math.floor(x), 0, arr.length - 2);
  return lerp(arr[i], arr[i + 1], clamp(x - i, 0, 1));
}

// ---------- caméra ----------
/** Position de l'œil : cible (x, y, z), distance d, cap b et inclinaison p en degrés. La cible est
    remontée à l'écran de s/2 (part de la hauteur) pour dégager le panneau du bas. */
export function eyeOf(c) {
  const s = c.d * Math.sin(c.p * RAD);
  return [c.x - Math.sin(c.b * RAD) * s, c.y - Math.cos(c.b * RAD) * s, c.z + c.d * Math.cos(c.p * RAD)];
}

/** Part masquée (0 à 1) de la ligne de vue entre un point au sol et l'œil : nulle tant que le relief ne
    dépasse pas la ligne de `slack` mètres, entière `range` mètres plus haut. */
export function occlusion(ground, from, eye, steps = 14, slack = 12, range = 40) {
  let worst = 0;
  for (let k = 1; k <= steps; k++) {
    const u = (k / steps) ** 1.5;                      // plus serré près du point regardé
    const over = ground(lerp(from[0], eye[0], u), lerp(from[1], eye[1], u)) - (lerp(from[2], eye[2], u) + slack);
    if (over > worst) worst = over;
  }
  return clamp(worst / range, 0, 1);
}

/** Coureur caché : aucune tolérance, et 3 m de marge. Sur un sommet arrondi, quelques mètres de relief
    suffisent à le faire disparaître dès qu'il bascule sur l'autre versant. */
export const hides = (ground, from, eye) => occlusion(ground, from, eye, 26, -3, 18);

const BEARINGS = 24, PITCHES = [71, 64, 56, 46, 34];
export const STEP_S = 0.1;                   // pas du plan de vol (s)
const CLEARANCE_M = 55;                      // hauteur minimale de l'œil au-dessus du sol

/**
 * Plan de vol complet, calculé d'avance : la caméra anticipe le relief au lieu d'y réagir.
 * Une image clé par seconde ; pour chacune, 24 caps et 5 inclinaisons sont notés (coureur ou suite du
 * parcours cachés, œil trop près du sol, versant vu de dos, écart à la vue de derrière), puis
 * l'enchaînement le moins coûteux est retenu en pénalisant les rotations (Viterbi) et lissé.
 * track : {x, y, z} régulier en distance ; ground(x, y) : altitude du relief affiché.
 */
export function planFlight({ track, ground, duration, distance, pitch, shift = 0.1 }) {
  const n = track.x.length, last = n - 1;
  const perS = last / duration;              // points de la trace par seconde de survol
  const at = (t) => clamp(t * perS, 0, last);
  const sx = smooth(track.x, 1.0 * perS), sy = smooth(track.y, 1.0 * perS), sz = smooth(track.z, 1.5 * perS);
  const target = (t) => { const f = at(t + 0.7); return [sample(sx, f), sample(sy, f), sample(sz, f)]; };
  const pointAt = (t) => { const f = at(t); return [sample(track.x, f), sample(track.y, f), sample(track.z, f) + 6]; };

  const K = Math.max(2, Math.ceil(duration) + 1), S = BEARINGS * PITCHES.length;
  const back = new Int16Array(K * S);
  let cost = new Float64Array(S), next = new Float64Array(S);
  let heading = 0;
  for (let k = 0; k < K; k++) {
    const t = Math.min(k, duration), c = target(t);
    const a = pointAt(t - 1.5), b = pointAt(t + 3.5);
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) > 20) heading = Math.atan2(b[0] - a[0], b[1] - a[1]) / RAD;
    const seen = [[pointAt(t), 5], [pointAt(t + 2), 2], [pointAt(t + 4), 1]];
    const g = 180;                           // pente générale du versant
    const gx = (ground(c[0] + g, c[1]) - ground(c[0] - g, c[1])) / (2 * g);
    const gy = (ground(c[0], c[1] + g) - ground(c[0], c[1] - g)) / (2 * g);
    for (let i = 0; i < BEARINGS; i++) {
      const bearing = i * 360 / BEARINGS, rel = Math.abs(wrap180(bearing - heading));
      const uphill = -Math.sin(bearing * RAD) * gx - Math.cos(bearing * RAD) * gy;   // œil côté amont
      for (let j = 0; j < PITCHES.length; j++) {
        const eye = eyeOf({ x: c[0], y: c[1], z: c[2], d: distance, b: bearing, p: PITCHES[j] });
        let own = (Math.max(0, rel - 15) / 55) ** 2 + ((PITCHES[j] - pitch) / 20) ** 2 + 1.2 * clamp(uphill, -0.8, 0.8);
        own += 6 * clamp((ground(eye[0], eye[1]) + CLEARANCE_M * 1.5 - eye[2]) / 60, 0, 1);
        for (const [p, w] of seen) own += w * (w === 5 ? 1.6 * hides(ground, p, eye) : occlusion(ground, p, eye));
        const s = i * PITCHES.length + j;
        let best = Infinity, from = 0;
        if (k === 0) best = 0;
        else for (let q = 0; q < S; q++) {
          const db = wrap180((i - Math.floor(q / PITCHES.length)) * 360 / BEARINGS);
          const v = cost[q] + (db / 17) ** 2 + ((PITCHES[j] - PITCHES[q % PITCHES.length]) / 13) ** 2;
          if (v < best) { best = v; from = q; }
        }
        next[s] = best + own;
        back[k * S + s] = from;
      }
    }
    [cost, next] = [next, cost];
  }
  let s = cost.indexOf(Math.min(...cost));
  const kb = new Float64Array(K), kp = new Float64Array(K);
  for (let k = K - 1; k >= 0; k--) {
    kb[k] = Math.floor(s / PITCHES.length) * 360 / BEARINGS;
    kp[k] = PITCHES[s % PITCHES.length];
    s = back[k * S + s];
  }
  for (let k = 1; k < K; k++) kb[k] = kb[k - 1] + wrap180(kb[k] - kb[k - 1]);     // sans saut à 360°

  const N = Math.ceil(duration / STEP_S) + 1;
  const time = (i) => Math.min(i * STEP_S, duration);
  const fine = (arr, sigmaS) => smooth(Float64Array.from({ length: N }, (_, i) => sample(arr, time(i))), sigmaS / STEP_S);
  const out = { x: new Float64Array(N), y: new Float64Array(N), z: new Float64Array(N), b: fine(kb, 1.8), p: fine(kp, 1.5), d: distance, s: shift, duration };
  // garde-fou après lissage : se redresser, à l'avance, là où le relief gênerait encore
  const limit = new Float64Array(N);
  for (let i = 0; i < N; i++) {
    const t = time(i), c = target(t), me = pointAt(t);
    out.x[i] = c[0]; out.y[i] = c[1]; out.z[i] = c[2];
    let p = out.p[i];
    for (; p > 12; p -= 4) {
      const eye = eyeOf({ x: c[0], y: c[1], z: c[2], d: distance, b: out.b[i], p });
      if (eye[2] > ground(eye[0], eye[1]) + CLEARANCE_M && hides(ground, me, eye) === 0) break;
    }
    limit[i] = p;
  }
  const r = Math.round(1.6 / STEP_S);
  const lowest = limit.map((_, i) => { let m = 90; for (let k = Math.max(0, i - r); k <= Math.min(N - 1, i + r); k++) m = Math.min(m, limit[k]); return m; });
  out.p = smooth(lowest, 0.7 / STEP_S);
  return out;
}

export function planAt(plan, t) {
  const i = t / STEP_S;
  return { x: sample(plan.x, i), y: sample(plan.y, i), z: sample(plan.z, i), b: sample(plan.b, i), p: sample(plan.p, i), d: plan.d, s: plan.s };
}

// ---------- arrêts aux sommets ----------
export const HOLD_S = 3.2;                   // durée d'un arrêt à vitesse 1
const SLOW_S = 1.4;                          // ralentissement avant l'arrêt, puis reprise
const SWING_DEG = 26, PULL = 0.22;

/** Durée d'un arrêt selon la vitesse du survol : plus court quand on va vite, jamais expédié. */
export const holdFor = (speed) => clamp(HOLD_S / Math.sqrt(Math.max(speed, 1)), 1.6, HOLD_S);

/** Prochain arrêt : premier sommet devant la position f, sauf celui où l'on vient de s'arrêter. */
export const nextStop = (stops, f, held) => stops.find((i) => i >= f - 1e-6 && i !== held) ?? null;

/** Part de la vitesse (0 à 1) à `left` secondes du prochain arrêt. */
export const brake = (left) => clamp(left / SLOW_S, 0.12, 1);

/** Caméra pendant l'arrêt (u de 0 à 1) : elle vise le sommet `top` (x, y, z), tourne un peu autour,
    prend du recul, puis revient exactement au plan de vol. */
export function holdPose(cam, u, side, top) {
  const a = Math.sin(Math.PI * clamp(u, 0, 1)) ** 2;
  return { ...cam, x: lerp(cam.x, top[0], a), y: lerp(cam.y, top[1], a), z: lerp(cam.z, top[2], a),
    b: cam.b + side * SWING_DEG * a, d: cam.d * (1 + PULL * a) };
}

/** Sens de rotation de l'arrêt qui garde le coureur visible : 1, -1, ou 0 (recul seul) ; null si
    bouger le cacherait, la caméra reste alors sur le plan de vol. */
export function holdSide({ cam, top, ground, sides = [1, -1, 0] }) {
  const me = [top[0], top[1], top[2] + 6];
  for (const side of sides) {
    if ([0.25, 0.4, 0.5].every((u) => {
      const eye = eyeOf(holdPose(cam, u, side, top));
      return hides(ground, me, eye) === 0 && eye[2] > ground(eye[0], eye[1]) + CLEARANCE_M;
    })) return side;
  }
  return null;
}

/** Vue d'ensemble : distance qui cadre la trace, cap et inclinaison qui en cachent le moins. */
export function planOverview({ track, ground, aspect, shift = 0.26 }) {
  const range = (a) => { let lo = Infinity, hi = -Infinity; for (const v of a) { lo = Math.min(lo, v); hi = Math.max(hi, v); } return [lo, hi]; };
  const [x0, x1] = range(track.x), [y0, y1] = range(track.y), [z0, z1] = range(track.z);
  const c = { x: (x0 + x1) / 2, y: (y0 + y1) / 2, z: (z0 + z1) / 2, s: shift };
  let radius = 200;
  for (let i = 0; i < track.x.length; i++) radius = Math.max(radius, Math.hypot(track.x[i] - c.x, track.y[i] - c.y));
  const half = Math.atan(Math.tan(FOV / 2 * RAD) * Math.min(1 - c.s, aspect));
  c.d = radius / Math.sin(half) * 1.02;
  const step = Math.max(1, Math.floor(track.x.length / 60));
  let best = null;
  for (let b = 0; b < 360; b += 20) for (const p of [58, 48]) {
    const cam = { ...c, b, p }, eye = eyeOf(cam);
    let score = p === 48 ? 1.5 : 0;
    for (let i = 0; i < track.x.length; i += step) score += occlusion(ground, [track.x[i], track.y[i], track.z[i] + 10], eye, 20);
    score += 8 * clamp((ground(eye[0], eye[1]) + 100 - eye[2]) / 100, 0, 1);
    if (!best || score < best.score) best = { ...cam, score };
  }
  return best;
}

// ---------- niveau de détail et tuiles ----------
/** Zoom d'une tuile selon sa distance : même finesse à l'écran, dégradée au loin. Donnée aussi à
    MapLibre, pour que les tuiles préchargées soient bien celles qu'il demandera. */
export function tileZoom(centerZoom, dist2d, distZ, distCenter) {
  const u = Math.log2(distCenter / Math.max(1e-12, Math.hypot(dist2d, distZ)));
  if (!Number.isFinite(u)) return centerZoom;
  return centerZoom + (u < 0 ? 1.3 * u : Math.min(u, 0.6));
}

/** Zoom MapLibre d'une caméra dont la cible est à la distance d (m). */
export function zoomFor(d, height, lat) {
  return Math.log2(0.5 * height / Math.tan(FOV / 2 * RAD) * CIRC * Math.cos(lat * RAD) / (d * 512));
}

/** Tuiles vues par une caméra : [z, x, y], les plus proches d'abord. */
export function tilesFor(cam, { frame, ground, width, height, tileSize, maxzoom, floor = false }) {
  // caméra invalide : aucune comparaison n'arrêterait le découpage, qui remplirait la mémoire
  if (![cam.x, cam.y, cam.z, cam.d, cam.b, cam.p].every(Number.isFinite)) return [];
  const eye = eyeOf(cam), lat = frame.toLngLat(cam.x, cam.y)[1];
  const base = zoomFor(cam.d, height, lat) + Math.log2(512 / tileSize);
  const sb = Math.sin(cam.b * RAD), cb = Math.cos(cam.b * RAD), sp = Math.sin(cam.p * RAD), cp = Math.cos(cam.p * RAD);
  const fwd = [sb * sp, cb * sp, -cp], right = [cb, -sb, 0], up = [sb * cp, cb * cp, sp];
  const tv = Math.tan(FOV / 2 * RAD) * 1.2, th = tv * width / height;       // petite marge
  const kv = Math.hypot(1, tv), kh = Math.hypot(1, th);
  const [ex, ey] = frame.toMerc(eye[0], eye[1]);
  const distZ = Math.abs(eye[2] - cam.z), out = [], s = cam.s || 0;
  const stack = [[0, 0, 0]];
  while (stack.length) {
    const [z, x, y] = stack.pop(), size = 1 / 2 ** z;
    const qx = clamp(ex, x * size, (x + 1) * size), qy = clamp(ey, y * size, (y + 1) * size);
    const d2 = Math.hypot(qx - ex, qy - ey) * frame.scale;
    if (z >= 8) {
      const tx = ((x + 0.5) * size - frame.mx0) * frame.scale, ty = (frame.my0 - (y + 0.5) * size) * frame.scale;
      const r = size * frame.scale * 0.708 + 60;
      const v = [tx - eye[0], ty - eye[1], (z >= 11 ? ground(tx, ty) : cam.z) - eye[2]];
      const dot = (a) => a[0] * v[0] + a[1] * v[1] + a[2] * v[2];
      const f = dot(fwd);
      if (f < -r || dot(up) - f * tv * (1 - s) > r * kv || -dot(up) - f * tv * (1 + s) > r * kv || Math.abs(dot(right)) - f * th > r * kh) continue;
      if (d2 > cam.d * 40) continue;
    } else if (Math.floor(ex * 2 ** z) !== x && d2 > cam.d * 40) continue;
    else if (Math.floor(ey * 2 ** z) !== y && d2 > cam.d * 40) continue;
    const want = tileZoom(base, d2, distZ, cam.d);
    if (z >= Math.min(maxzoom, floor ? Math.floor(want) : Math.round(want))) { out.push([d2, z, x, y]); continue; }
    for (let i = 0; i < 4; i++) stack.push([z + 1, 2 * x + (i & 1), 2 * y + (i >> 1)]);
  }
  return out.sort((a, b) => a[0] - b[0]).map((t) => t.slice(1));
}

/** Tuile entièrement blanche ? Seules les très légères sont décodées : une image unie pèse peu. */
export async function blankTile(data) {
  if (data.byteLength > 6000) return false;
  const bmp = await createImageBitmap(new Blob([data]));
  const g = Object.assign(document.createElement("canvas"), { width: 8, height: 8 }).getContext("2d");
  g.drawImage(bmp, 0, 0, 8, 8);
  return g.getImageData(0, 0, 8, 8).data.every((v) => v >= 252);
}

/** Téléchargements partagés entre le préchargement et MapLibre : les demandes de la carte passent
    devant, une tuile n'est jamais demandée deux fois. */
export class TileCache {
  /** fallback : { fond: remplaçant } quand une tuile est vide ; blank(data) dit si elle l'est. */
  constructor(urls, { parallel = 24, max = 1500, fallback = {}, blank = blankTile } = {}) {
    Object.assign(this, { urls, parallel, max, fallback, blank });
    this.items = new Map(); this.queue = []; this.active = 0;
    this.stats = { hits: 0, misses: 0 }; this.missed = [];
  }
  key(kind, z, x, y) { return `${kind}/${z}/${x}/${y}`; }
  load(key, urgent = false) {
    let it = this.items.get(key);
    if (it) {
      this.items.delete(key); this.items.set(key, it);          // plus récemment utilisée
      if (urgent && it.queued) { this.queue.splice(this.queue.indexOf(it), 1); this.queue.unshift(it); }
      return it.promise;
    }
    it = { key, done: false, queued: true, since: Date.now() };
    it.promise = new Promise((ok, ko) => { it.ok = ok; it.ko = ko; });
    it.promise.catch(() => {});
    this.items.set(key, it);
    urgent ? this.queue.unshift(it) : this.queue.push(it);
    if (this.items.size > this.max) {
      for (const [k, v] of this.items) { if (this.items.size <= this.max * 0.9) break; if (v.done) this.items.delete(k); }
    }
    this.pump();
    return it.promise;
  }
  // arrivée, ou en échec, ou trop lente pour qu'on l'attende encore
  settled(key) { const it = this.items.get(key); return !!it && (it.done || Date.now() - it.since > 7000); }
  pump() {
    while (this.active < this.parallel && this.queue.length) {
      const it = this.queue.shift();
      it.queued = false; this.active++;
      this.fetch(it).finally(() => { this.active--; this.pump(); });
    }
  }
  async fetch(it) {
    const [kind, z, x, y] = it.key.split("/");
    try {
      let data = null, other = this.fallback[kind];
      try { data = await this.download(kind, z, x, y); } catch (e) { if (!other) throw e; }
      // zone pas encore cartographiée : tuile blanche, remplacée par le même carré de l'autre fond
      if (other && (!data || await this.blank(data))) data = await this.download(other, z, x, y);
      it.done = true; it.ok(data);
    } catch (e) { it.done = true; it.ko(e); }
  }
  async download(kind, z, x, y) {
    const url = this.urls[kind].replace("{z}", z).replace("{x}", x).replace("{y}", y);
    let r = null;
    for (let k = 0; k < 3; k++) {
      r = await fetch(url).catch(() => null);
      if (r?.ok || (r && r.status !== 429 && r.status < 500)) break;
      await new Promise((ok) => setTimeout(ok, 400 * 2 ** k));
    }
    if (!r?.ok) throw new Error(`tuile ${r ? r.status : "injoignable"}`);
    return r.arrayBuffer();
  }
  /** Protocole « fly:// » de MapLibre. */
  protocol = async ({ url }) => {
    const key = url.slice(6);
    if (this.items.get(key)?.done) this.stats.hits++; else { this.stats.misses++; this.missed.push(key); }
    return { data: await this.load(key, true) };
  };
}

// ---------- relief ----------
/** Altitudes (tuiles Terrarium) le long du parcours et autour : les mêmes que celles affichées. */
export async function loadRelief({ cache, frame, x, y, margin, exaggeration, onProgress }) {
  const cover = (z) => {
    const set = new Set(), size = 1 / 2 ** z;
    for (let i = 0; i < x.length; i += 4) for (const dx of [-margin, 0, margin]) for (const dy of [-margin, 0, margin]) {
      const [mx, my] = frame.toMerc(x[i] + dx, y[i] + dy);
      set.add(`${Math.floor(mx / size)}/${Math.floor(my / size)}`);
    }
    return set;
  };
  let z = 13, tiles = cover(z);
  while (z > 10 && tiles.size > 45) tiles = cover(--z);
  const grids = new Map();
  let done = 0;
  await Promise.all([...tiles].map(async (t) => {
    try {
      const bmp = await createImageBitmap(new Blob([await cache.load(`dem/${z}/${t}`)]),
        { colorSpaceConversion: "none", premultiplyAlpha: "none" });
      const c = Object.assign(document.createElement("canvas"), { width: 256, height: 256 });
      const g = c.getContext("2d", { willReadFrequently: true });
      g.drawImage(bmp, 0, 0);
      const px = g.getImageData(0, 0, 256, 256).data, h = new Float32Array(65536);
      for (let i = 0; i < 65536; i++) h[i] = px[4 * i] * 256 + px[4 * i + 1] + px[4 * i + 2] / 256 - 32768;
      grids.set(t, h);
    } catch (e) { /* tuile absente : altitude du bord le plus proche */ }
    onProgress?.(++done / tiles.size);
  }));
  if (!grids.size) throw new Error("relief injoignable");
  return { z, ground: reliefSampler({ grids, z, frame, exaggeration }) };
}

/** ground(x, y) : altitude exagérée, interpolée ; hors des tuiles chargées, moyenne du relief. */
export function reliefSampler({ grids, z, frame, exaggeration }) {
  const scale = 2 ** z * 256;
  let mean = 0, cnt = 0;
  for (const h of grids.values()) for (let i = 0; i < h.length; i += 997) { mean += h[i]; cnt++; }
  mean /= cnt;
  let lastKey = null, lastGrid = null;
  const px = (i, j) => {
    const key = `${i >> 8}/${j >> 8}`;
    if (key !== lastKey) { lastKey = key; lastGrid = grids.get(key); }
    return lastGrid ? lastGrid[(j & 255) * 256 + (i & 255)] : mean;
  };
  return (x, y) => {
    const u = (frame.mx0 + x / frame.scale) * scale - 0.5, v = (frame.my0 - y / frame.scale) * scale - 0.5;
    const i = Math.floor(u), j = Math.floor(v), a = u - i, b = v - j;
    return exaggeration * lerp(lerp(px(i, j), px(i + 1, j), a), lerp(px(i, j + 1), px(i + 1, j + 1), a), b);
  };
}

// ---------- tracé ----------
const LIFT = `
uniform mat4 uM; uniform vec3 uEye; uniform vec2 uHalf; uniform float uRef;
vec4 project(vec3 p) { p.z += 3.0 + 0.004 * distance(p, uEye); return uM * vec4(p, 1.0); }
float persp(vec3 p) { return clamp(uRef / distance(p, uEye), 0.45, 1.5); }`;
const LINE_VS = `#version 300 es
precision highp float;${LIFT}
layout(location=0) in vec3 aPrev; layout(location=1) in vec3 aPos; layout(location=2) in vec3 aNext;
layout(location=3) in vec2 aSideIdx; layout(location=4) in vec3 aColor;
uniform float uWidth;
out float vOff; out float vIdx; out float vHalf; out vec3 vColor;
void main() {
  vec4 a = project(aPrev), b = project(aPos), c = project(aNext);
  if (a.w < 0.01) a = b;
  if (c.w < 0.01) c = b;
  vec2 d = c.xy / c.w * uHalf - a.xy / a.w * uHalf;
  d = length(d) > 1e-4 ? normalize(d) : vec2(1.0, 0.0);
  vHalf = 0.5 * uWidth * persp(aPos);
  float w = vHalf + 1.0;
  b.xy += vec2(-d.y, d.x) * aSideIdx.x * w / uHalf * b.w;
  vOff = aSideIdx.x * w; vIdx = aSideIdx.y; vColor = aColor;
  gl_Position = b;
}`;
const LINE_FS = `#version 300 es
precision highp float;
in float vOff; in float vIdx; in float vHalf; in vec3 vColor;
uniform float uHead; uniform float uTail; uniform float uAlpha; uniform int uMode;
out vec4 color;
void main() {
  if (vIdx > uHead) discard;
  float edge = clamp(vHalf + 0.5 - abs(vOff), 0.0, 1.0);
  float hot = uTail > 0.0 ? exp((vIdx - uHead) / uTail) : 0.0;
  vec3 c = vColor; float a = uAlpha * edge;
  if (uMode == 0) c = vec3(0.03, 0.04, 0.06);
  else if (uMode == 1) { float s = 1.0 - abs(vOff) / vHalf; a = uAlpha * s * s * (0.45 + 1.2 * hot) * step(0.0, s); c = mix(c, vec3(1.0), 0.5 * hot); }
  else { float s = 1.0 - abs(vOff) / vHalf; c = mix(c, vec3(1.0), 0.65 * hot + 0.2 * smoothstep(0.35, 1.0, s)); }
  a = min(a, 1.0);
  color = vec4(c * a, a);
}`;
const DOT_VS = `#version 300 es
precision highp float;${LIFT}
uniform vec3 uPos; uniform float uRadius; out vec2 vP; out float vR;
void main() {
  vP = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0;
  vR = uRadius * mix(1.0, persp(uPos), 0.6);
  vec4 b = project(uPos);
  b.xy += vP * vR / uHalf * b.w;
  gl_Position = b;
}`;
const DOT_FS = `#version 300 es
precision highp float;
in vec2 vP; in float vR; uniform vec3 uColor; uniform float uCore; uniform float uPulse; out vec4 color;
void main() {
  float r = length(vP) * vR, core = uCore * vR;
  float disc = clamp(core + 0.5 - r, 0.0, 1.0), inner = clamp(core * 0.68 + 0.5 - r, 0.0, 1.0);
  float shadow = 0.45 * (1.0 - smoothstep(core, core * 1.35, r));
  vec4 c = vec4(vec3(0.0), shadow);
  if (uPulse >= 0.0) {
    float halo = 0.55 * pow(max(0.0, 1.0 - r / vR), 1.6);
    float w = mix(core, vR, uPulse), ring = (1.0 - uPulse) * 0.8 * (1.0 - smoothstep(0.0, 2.5, abs(r - w)));
    float h = clamp(halo + ring, 0.0, 1.0);
    c = vec4(uColor * h, h) + c * (1.0 - h);
  }
  vec3 face = mix(vec3(1.0), uColor, inner);
  color = vec4(face * disc, disc) + c * (1.0 - disc);
}`;

/**
 * Calque MapLibre : trace et coureur dessinés ensemble, à partir de la même position fractionnaire
 * state.f, à chaque image. La ligne s'arrête donc exactement sous le rond.
 * state : { f, head, tail, ref, cam } ; dots : [{ i, color, r, core }] (départ, arrivée, km).
 */
export function trackLayer({ frame, track, state, dots }) {
  const n = track.x.length;
  let gl, line, dot, vao, colorBuf, emptyVao, colors = null;
  const program = (vs, fs) => {
    const p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(p, s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
    }
    gl.linkProgram(p);
    const u = {};
    for (let i = 0; i < (gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0); i++) {
      const { name } = gl.getActiveUniform(p, i);
      u[name] = gl.getUniformLocation(p, name);
    }
    return { p, u };
  };
  const upload = () => { gl.bindBuffer(gl.ARRAY_BUFFER, colorBuf); gl.bufferData(gl.ARRAY_BUFFER, colors, gl.STATIC_DRAW); gl.bindBuffer(gl.ARRAY_BUFFER, null); };
  return {
    id: "fly-track", type: "custom", renderingMode: "3d",
    /** Couleur (r, v, b de 0 à 1) de chaque point. */
    setColors(rgb) {
      colors = new Float32Array(n * 6);
      rgb.forEach((c, i) => { colors.set(c, i * 6); colors.set(c, i * 6 + 3); });
      if (gl) upload();
    },
    onAdd(map, context) {
      gl = context;
      line = program(LINE_VS, LINE_FS); dot = program(DOT_VS, DOT_FS);
      // sommets doublés (deux bords), extrémités répétées : précédent, courant et suivant se
      // lisent dans le même tampon, décalé d'un point
      const pos = new Float32Array((n + 2) * 6), side = new Float32Array(n * 4);
      for (let i = 0; i < n + 2; i++) {
        const k = clamp(i - 1, 0, n - 1);
        for (const o of [0, 3]) pos.set([track.x[k], track.y[k], track.z[k]], i * 6 + o);
      }
      for (let i = 0; i < n; i++) side.set([-1, i, 1, i], i * 4);
      vao = gl.createVertexArray(); emptyVao = gl.createVertexArray(); colorBuf = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
      for (let k = 0; k < 3; k++) { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, 3, gl.FLOAT, false, 12, k * 24); }
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, side, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 2, gl.FLOAT, false, 8, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, colorBuf);
      gl.enableVertexAttribArray(4); gl.vertexAttribPointer(4, 3, gl.FLOAT, false, 12, 0);
      gl.bindVertexArray(null);
      if (colors) upload();
    },
    render(_, args) {
      // matrice ramenée au repère local en double précision, sinon la trace tremble
      const m = args.defaultProjectionData.mainMatrix, k = 1 / frame.scale, M = new Float32Array(16);
      for (let r = 0; r < 4; r++) {
        M[r] = m[r] * k; M[4 + r] = -m[4 + r] * k; M[8 + r] = m[8 + r] * k;
        M[12 + r] = m[r] * frame.mx0 + m[4 + r] * frame.my0 + m[12 + r];
      }
      const canvas = gl.canvas, ratio = canvas.width / canvas.clientWidth, eye = state.eye();
      const common = (P) => {
        gl.useProgram(P.p);
        gl.uniformMatrix4fv(P.u.uM, false, M);
        gl.uniform3fv(P.u.uEye, eye);
        gl.uniform2f(P.u.uHalf, canvas.width / 2, canvas.height / 2);
        gl.uniform1f(P.u.uRef, state.ref());
      };
      gl.disable(gl.CULL_FACE);
      gl.depthMask(false);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      common(line);
      gl.bindVertexArray(vao);
      const strip = (mode, width, alpha, head, tail = 0) => {
        gl.uniform1i(line.u.uMode, mode); gl.uniform1f(line.u.uWidth, width * ratio); gl.uniform1f(line.u.uAlpha, alpha);
        gl.uniform1f(line.u.uHead, head); gl.uniform1f(line.u.uTail, tail);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 2 * Math.min(n, Math.ceil(head) + 1));
      };
      const head = state.head();
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.GREATER);                       // derrière le relief : estompée
      strip(2, 4, 0.28, head);
      gl.depthFunc(gl.LEQUAL);
      strip(1, 30, 0.5, head, state.tail());
      strip(0, 9.5, 0.55, head);
      strip(2, 6, 1, head, state.tail());
      gl.disable(gl.DEPTH_TEST);
      common(dot);
      gl.bindVertexArray(emptyVao);
      const disc = (f, color, r, core, pulse) => {
        gl.uniform3f(dot.u.uPos, sample(track.x, f), sample(track.y, f), sample(track.z, f));
        gl.uniform3fv(dot.u.uColor, color);
        gl.uniform1f(dot.u.uRadius, r * ratio); gl.uniform1f(dot.u.uCore, core); gl.uniform1f(dot.u.uPulse, pulse);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      };
      gl.enable(gl.DEPTH_TEST);
      for (const d of dots) if (d.i <= head) disc(d.i, d.color, d.r, d.core, -1);
      gl.disable(gl.DEPTH_TEST);
      disc(state.f, [1, 0.42, 0.12], 30, 0.33, (performance.now() / 1500) % 1);
      gl.bindVertexArray(null);
      gl.depthMask(true);
    },
  };
}
