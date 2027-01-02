// Tests de la mise en scène du survol 3D (app/static/survol_scene.js), lancés par test_survol_js.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { crc32, inflateSync } from "node:zlib";
import test from "node:test";

const source = readFileSync(new URL("../app/static/survol_scene.js", import.meta.url), "utf8");
const s = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));

const trackOn = (ground, points) => ({ x: points.map((p) => p[0]), y: points.map((p) => p[1]), z: points.map((p) => ground(...p)) });
const line = (n, step) => Array.from({ length: n }, (_, i) => [0, i * step]);
const flat = () => 100;

test("repère local : aller-retour et distances en mètres", () => {
  const f = s.localFrame(6, 45), [x, y] = f.fromLngLat(6.01, 45.01), [lon, lat] = f.toLngLat(x, y);
  assert.ok(Math.abs(lon - 6.01) < 1e-9 && Math.abs(lat - 45.01) < 1e-9);
  assert.ok(Math.abs(x - 787) < 3 && Math.abs(y - 1113) < 4);
});

test("terrain plat, ligne droite : caméra derrière, stable, inclinaison demandée", () => {
  const p = s.planFlight({ track: trackOn(flat, line(600, 10)), ground: flat, duration: 40, distance: 900, pitch: 66 });
  for (let t = 0; t <= 40; t += 1) {
    const c = s.planAt(p, t);
    assert.ok(Math.abs(s.wrap180(c.b)) <= 16, `cap ${c.b}`);
    assert.ok(Math.abs(c.p - 64) < 3, `inclinaison ${c.p}`);
  }
});

test("lacets : la caméra ne suit pas chaque virage", () => {
  const pts = [];
  for (let k = 0; k < 20; k++) for (let i = 0; i < 20; i++) pts.push([(k % 2 ? 20 - i : i) * 10, k * 30 + i * 1.5]);
  const p = s.planFlight({ track: trackOn(flat, pts), ground: flat, duration: 40, distance: 900, pitch: 66 });
  let turn = 0;
  for (let i = 1; i < p.b.length; i++) turn = Math.max(turn, Math.abs(p.b[i] - p.b[i - 1]) / s.STEP_S);
  assert.ok(turn < 25, `${turn}°/s`);
});

test("relief : coureur visible et œil au-dessus du sol, même au pied d'une crête", () => {
  // crête de 500 m en travers du parcours, juste derrière le départ de la seconde moitié
  const ground = (x, y) => 500 * Math.exp(-(((y - 3000) / 250) ** 2));
  const track = trackOn(ground, line(600, 10));
  const p = s.planFlight({ track, ground, duration: 60, distance: 900, pitch: 66 });
  let hidden = 0;
  for (let i = 0; i < p.b.length; i++) {
    const t = Math.min(60, i * s.STEP_S), eye = s.eyeOf(s.planAt(p, t)), f = t / 60 * 599;
    assert.ok(eye[2] > ground(eye[0], eye[1]) + 30);
    const me = [s.sample(track.x, f), s.sample(track.y, f), s.sample(track.z, f) + 6];
    if (s.occlusion(ground, me, eye, 30) > 0.3) hidden++;
  }
  assert.ok(hidden / p.b.length < 0.02, `caché ${hidden}/${p.b.length}`);
});

test("à flanc : vue depuis l'aval, versant de face", () => {
  const ground = (x) => 1000 + 0.6 * x;                 // monte vers l'est, parcours vers le nord
  const p = s.planFlight({ track: trackOn(ground, line(600, 10)), ground, duration: 40, distance: 900, pitch: 66 });
  const eye = s.eyeOf(s.planAt(p, 20));
  assert.ok(eye[0] < 0, "œil à l'ouest, côté aval");
});

test("vue d'ensemble : toute la trace dans le cadre, au-dessus du panneau", () => {
  const track = trackOn(flat, Array.from({ length: 400 }, (_, i) => [2000 * Math.cos(i / 63.6), 900 * Math.sin(i / 63.6)]));
  const c = s.planOverview({ track, ground: flat, aspect: 1.8 }), e = s.eyeOf(c), r = Math.PI / 180;
  const sb = Math.sin(c.b * r), cb = Math.cos(c.b * r), sp = Math.sin(c.p * r), cp = Math.cos(c.p * r), k = Math.tan(s.FOV / 2 * r);
  track.x.forEach((x, i) => {
    const v = [x - e[0], track.y[i] - e[1], track.z[i] - e[2]], depth = v[0] * sb * sp + v[1] * cb * sp - v[2] * cp;
    const up = (v[0] * sb * cp + v[1] * cb * cp + v[2] * sp) / depth / k, right = (v[0] * cb - v[1] * sb) / depth / k / 1.8;
    assert.ok(Math.abs(right) < 1 && up < 1 - c.s && up > -(1 - c.s), `${right} ${up}`);
  });
});

test("tuiles : celle visée est présente, sans doublon, en nombre raisonnable", () => {
  const frame = s.localFrame(6, 45), cam = { x: 0, y: 0, z: 100, d: 900, b: 30, p: 64, s: 0.1 };
  const t = s.tilesFor(cam, { frame, ground: flat, width: 1100, height: 560, tileSize: 256, maxzoom: 18 });
  const keys = new Set(t.map(String));
  assert.equal(keys.size, t.length);
  assert.ok(t.length > 10 && t.length < 150, String(t.length));
  assert.ok(t.some(([z, x, y]) => Math.floor(frame.mx0 * 2 ** z) === x && Math.floor(frame.my0 * 2 ** z) === y));
  assert.equal(s.tileZoom(16, NaN, NaN, 1), 16);        // jamais NaN : MapLibre bouclerait sans fin
});

test("cache de tuiles : une seule requête par tuile, échec signalé sans blocage", async () => {
  let calls = 0;
  globalThis.fetch = async (url) => { calls++; return url.includes("/9/") ? { ok: false, status: 404 } : { ok: true, arrayBuffer: async () => new ArrayBuffer(3) }; };
  const c = new s.TileCache({ photo: "http://x/{z}/{x}/{y}" });
  await Promise.all([c.load("photo/1/2/3"), c.load("photo/1/2/3", true)]);
  assert.equal((await c.protocol({ url: "fly://photo/1/2/3" })).data.byteLength, 3);
  assert.equal(calls, 1);
  await assert.rejects(c.load("photo/9/1/1"));
  assert.ok(c.settled("photo/9/1/1"));
});

test("caméra invalide : aucune tuile, sans boucle sans fin", () => {
  let calls = 0;
  const ground = () => { if (++calls > 1e5) throw new Error("découpage sans fin"); return 100; };
  const opts = { frame: s.localFrame(6, 45), ground, width: 390, height: 480, tileSize: 256, maxzoom: 18 };
  const cam = { x: 0, y: 0, z: 100, d: 900, b: 0, p: 60, s: 0.2 };
  assert.ok(s.tilesFor(cam, opts).length > 0);
  for (const k of ["x", "y", "z", "d", "b", "p"]) assert.deepEqual(s.tilesFor({ ...cam, [k]: NaN }, opts), []);
});

test("arrêts : prochain sommet, pas deux fois le même, reprise après un saut", () => {
  assert.equal(s.nextStop([100, 300], 0, null), 100);
  assert.equal(s.nextStop([100, 300], 100, 100), 300);
  assert.equal(s.nextStop([100, 300], 301, 300), null);
  assert.equal(s.nextStop([100, 300], 50, null), 100);          // retour en arrière sur le profil
  assert.equal(s.nextStop([], 0, null), null);
  assert.ok(s.brake(5) === 1 && s.brake(0.2) < 1 && s.brake(0) > 0 && s.brake(Infinity) === 1);
  assert.ok(s.holdFor(1) > s.holdFor(4) && s.holdFor(8) >= 1.2 && s.holdFor(1) <= 2);
});

test("freinage avant un arrêt : court, régulier, sans ramper", () => {
  let left = 2, wall = 0, before = 1, jump = 0;
  while (left > 1e-4 && wall < 10) {
    const v = s.brake(left);
    jump = Math.max(jump, before - v); before = v;
    left -= v / 60; wall += 1 / 60;
  }
  assert.ok(wall < 2.7, `deux secondes de parcours en ${wall.toFixed(1)} s`);
  assert.ok(jump < 0.06, `à-coup ${jump.toFixed(2)}`);
});

test("recul du suivi : large, stable d'une vitesse à l'autre, plus près que la vue d'ensemble", () => {
  const run = { metres: 7000, seconds: 48 }, d = s.followDistance(run);
  assert.ok(d > 2000 && d < 3000, String(d));
  assert.equal(s.followDistance({ ...run, speed: 2 }), d);
  assert.ok(s.followDistance({ ...run, speed: 8 }) > d);                        // défilement encore lisible
  assert.ok(s.followDistance({ ...run, far: 1.9 }) > 1.5 * d);
  assert.ok(Math.abs(s.followDistance({ ...run, zoom: 1 }) - d / 2) < 1e-6);
  assert.equal(s.followDistance({ ...run, whole: 2000 }), 1200);                // petite boucle
  assert.ok(s.followDistance({ metres: 160000, seconds: 150 }) < 7000);
});

test("vue d'ensemble : toute la trace à l'écran, en carte comme en plein écran, même en tournant", () => {
  const track = trackOn(flat, line(300, 10));
  for (const [width, height] of [[356, 480], [390, 800], [1200, 600]]) {
    const shift = 180 / height, o = s.planOverview({ track, ground: flat, aspect: width / height, shift });
    for (const turn of [0, 90, 225]) {
      const cam = { ...o, b: o.b + turn }, eye = s.eyeOf(cam), R = Math.PI / 180;
      const fwd = [cam.x - eye[0], cam.y - eye[1], cam.z - eye[2]].map((v) => v / cam.d);
      const right = [Math.cos(cam.b * R), -Math.sin(cam.b * R), 0];
      const up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0]];
      const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], k = Math.tan(s.FOV / 2 * R);
      for (const i of [0, 75, 150, 225, 299]) {
        const v = [track.x[i] - eye[0], track.y[i] - eye[1], track.z[i] - eye[2]], far = dot(v, fwd);
        const px = dot(v, right) / far / k / (width / height), py = dot(v, up) / far / k;
        assert.ok(Math.abs(px) <= 1 && Math.abs(py) <= 1 - shift, `${width}x${height} à ${turn}° : ${px.toFixed(2)}, ${py.toFixed(2)}`);
      }
    }
  }
});

test("arrêt : la caméra part du plan de vol et y revient, sans balayage", () => {
  const cam = { x: 1, y: 2, z: 3, b: 350, p: 60, d: 800, s: 0.1 };
  for (const u of [0, 1]) {
    const c = s.holdPose(cam, u, [50, 60, 70]);
    assert.ok(Math.abs(c.x - cam.x) < 1e-9 && Math.abs(c.d - cam.d) < 1e-9);
  }
  const mid = s.holdPose(cam, 0.5, [50, 60, 70]);
  assert.deepEqual([mid.x, mid.y, mid.z], [50, 60, 70]);
  assert.ok(mid.b === cam.b && mid.p === cam.p && mid.d > cam.d);
});

const walk = (corners, step = 10) => corners.slice(1).flatMap(([c, d], k) => {
  const [a, b] = corners[k], m = Math.round(Math.hypot(c - a, d - b) / step);
  return Array.from({ length: m }, (_, i) => [s.lerp(a, c, i / m), s.lerp(b, d, i / m)]);
});

// côté de l'œil : 1 en pleine vallée, face au versant ; -1 en amont, versant de dos
const sideOf = (ground, [x, y], eye) => {
  const e = 60, gx = ground(x + e, y) - ground(x - e, y), gy = ground(x, y + e) - ground(x, y - e);
  return -((eye[0] - x) * gx + (eye[1] - y) * gy) / (Math.hypot(gx, gy) * Math.hypot(eye[0] - x, eye[1] - y));
};

test("crête franchie : versant toujours de face, demi-tour commencé avant, sans à-coup ni tracé caché", () => {
  const ground = (x) => 1.3 * 420 / (1 + (x / 260) ** 2);          // crête nord-sud
  const west = [[-700, -2600], [-250, -1500], [-180, -200]], east = [[180, 0], [250, 1300], [700, 2400]];
  for (const corners of [[...west, ...east], [...west, [180, -100], [250, -1500], [700, -2600]], [...east].reverse().concat([...west].reverse())]) {
    const pts = walk(corners), track = trackOn(ground, pts), last = pts.length - 1;
    for (const duration of [40, 20]) {
      const plan = s.planFlight({ track, ground, duration, distance: last * 10 / duration * 4.5 * 1.3, pitch: 66 });
      let back = 0, all = 0, hidden = 0, seen = 0, prev = null, speed = 0, jerk = 0;
      for (let w = 0; w < plan.clock.total; w += 0.1) {
        const cam = s.filmAt(plan, w), eye = s.eyeOf(cam), f = plan.clock.course(w).t / duration * last;
        const at = [s.sample(track.x, f), s.sample(track.y, f)];
        if (Math.abs(at[0]) > 100) { all++; if (sideOf(ground, at, eye) < 0) back++; }
        for (let q = 0; q <= 4; q++) {           // suite du parcours ; de l'autre côté de la crête, elle se cache forcément un instant
          const k = f + q * last / duration;
          if (k < 0 || k > last) continue;
          seen++;
          if (s.occlusion(ground, [s.sample(track.x, k), s.sample(track.y, k), s.sample(track.z, k) + 6], eye, 60, 0, 1) > 0) hidden++;
        }
        if (prev != null) { const v = (cam.b - prev) / 0.1; jerk = Math.max(jerk, Math.abs(v - speed)); speed = v; }
        prev = cam.b;
      }
      assert.ok(back / all < 0.04, `de dos ${back}/${all} sur ${duration}`);
      assert.ok(hidden / seen < 0.1, `suite cachée ${hidden}/${seen}`);
      assert.ok(jerk < 1, `à-coup ${jerk.toFixed(2)}`);
      const cross = pts.findIndex((p, k) => k && Math.sign(p[0]) !== Math.sign(pts[k - 1][0])) / last * duration;
      const mid = s.planAt(plan, cross).b, start = s.planAt(plan, cross - 5 * duration / 40).b, end = s.planAt(plan, cross + 5 * duration / 40).b;
      assert.ok(Math.abs(mid - start) > 0.2 * Math.abs(end - start), "déjà en train de tourner au passage de la crête");
    }
  }
});

test("le coureur ralentit pendant un demi-tour de caméra, pas ailleurs", () => {
  const ground = (x) => 1.3 * 420 / (1 + (x / 260) ** 2);
  const pts = walk([[-700, -2600], [-250, -1500], [-180, -200], [180, 0], [250, 1300], [700, 2400]]), track = trackOn(ground, pts);
  const plan = s.planFlight({ track, ground, duration: 40, distance: 700, pitch: 66 });
  const pace = Array.from({ length: 81 }, (_, i) => s.paceAt(plan, i / 2));
  assert.ok(Math.min(...pace) < 0.8 && Math.min(...pace) >= 0.49, String(Math.min(...pace)));
  assert.ok(pace[4] > 0.99);
});

test("arrêt au sommet : la caméra s'y tourne vers la suite, toujours dans le même sens", () => {
  const ground = (x, y) => 60 * Math.exp(-(x * x + y * y) / (2 * 900 ** 2));      // presque plat : vue de derrière
  for (const side of [-1, 1]) {
    const pts = walk([[0, -2600], [0, 0], [side * 1300, -2250]]), track = trackOn(ground, pts);
    const stop = { t: 260 / (pts.length - 1) * 40, hold: 3.2 };
    const plan = s.planFlight({ track, ground, duration: 40, distance: 800, pitch: 66, stops: [stop] });
    const off = (u) => Math.abs(s.wrap180(s.planAt(plan, stop.t, u).b - side * 150));
    assert.ok(off(0) - off(1) > 15 && off(1) < 70, `${off(0)} puis ${off(1)}`);
    let prev = s.planAt(plan, stop.t - 2).b;
    for (let u = 0; u <= 1; u += 0.05) {
      const b = s.planAt(plan, stop.t, u).b;
      assert.ok((b - prev) * side > -0.5);
      prev = b;
    }
    assert.ok(Math.abs(s.planAt(plan, stop.t, 1).b - s.planAt(plan, stop.t + 1e-3).b) < 0.1, "reprise sans saut");
  }
});

test("horloge du film : arrêts et ralentis comptés, aller-retour exact", () => {
  const plan = s.planFlight({ track: trackOn(flat, line(600, 10)), ground: flat, duration: 40, distance: 900, pitch: 66, stops: [{ t: 25, hold: 2 }, { t: 10, hold: 3 }] });
  const c = plan.clock;
  assert.ok(Math.abs(c.total - 45) < 1e-6);
  assert.ok(Math.abs(c.film(10, 0) - 10) < 1e-6 && Math.abs(c.film(10, 1) - 13) < 1e-6 && Math.abs(c.film(30) - 35) < 1e-6);
  assert.deepEqual(c.course(11.5), { t: 10, still: true });
  for (const t of [0, 5, 12.34, 24.9, 33, 40]) assert.ok(Math.abs(c.course(c.film(t)).t - t) < 1e-6);
});

test("changement de versant : coureur jamais caché, rotation douce, arrêts compris", () => {
  const tops = [[0, 1500, 520, 500], [1900, 2600, 640, 550], [3300, 900, 380, 450]];
  const ground = (x, y) => 1.3 * tops.reduce((h, [a, b, up, r]) => h + up * Math.exp(-((x - a) ** 2 + (y - b) ** 2) / (2 * r * r)), 0);
  const corners = [[-900, -900], [-300, 200], [0, 1500], [900, 2000], [1900, 2600], [2500, 1700], [3300, 900], [2500, -300], [900, -800]];
  const pts = corners.slice(1).flatMap(([c, d], k) => {
    const [a, b] = corners[k], m = Math.round(Math.hypot(c - a, d - b) / 10);
    return Array.from({ length: m }, (_, i) => [s.lerp(a, c, i / m), s.lerp(b, d, i / m)]);
  });
  const track = trackOn(ground, pts), last = pts.length - 1;
  const nearest = (a, b) => pts.reduce((m, p, k) => Math.hypot(p[0] - a, p[1] - b) < Math.hypot(pts[m][0] - a, pts[m][1] - b) ? k : m, 0);
  // contrôle plus fin que celui du plan de vol : le relief ne dépasse jamais la ligne de vue
  const visible = (me, eye) => Array.from({ length: 120 }, (_, k) => ((k + 1) / 120) ** 1.5)
    .every((u) => ground(s.lerp(me[0], eye[0], u), s.lerp(me[1], eye[1], u)) <= s.lerp(me[2], eye[2], u));
  for (const duration of [60, 15]) {
    const plan = s.planFlight({ track, ground, duration, distance: duration === 60 ? 980 : 3900, pitch: 66,
      stops: tops.map(([a, b]) => ({ t: nearest(a, b) / last * duration, hold: 2 })) });
    for (let t = 0; t < duration; t += 0.1) {
      const f = t / duration * last, cam = s.planAt(plan, t);
      const me = [s.sample(track.x, f), s.sample(track.y, f), s.sample(track.z, f) + 6];
      assert.ok(visible(me, s.eyeOf(cam)), `caché à ${t.toFixed(1)} s sur ${duration}`);
      assert.ok(Math.abs(s.filmAt(plan, plan.clock.film(t) + 0.1).b - cam.b) < 3);
    }
    for (const [a, b] of tops) {
      const i = nearest(a, b);
      const at = i / last * duration, top = [track.x[i], track.y[i], track.z[i]];
      assert.ok(s.holdClear({ plan, t: at, top, ground }));
      for (let u = 0; u <= 1; u += 0.05) assert.ok(visible([top[0], top[1], top[2] + 6], s.eyeOf(s.holdPose(s.planAt(plan, at, u), u, top))));
    }
  }
  const pit = (x, y) => Math.hypot(x, y) * 3, hole = s.planFlight({ track: trackOn(flat, line(20, 1)), ground: flat, duration: 5, distance: 500, pitch: 66 });
  assert.equal(s.holdClear({ plan: hole, t: 0, top: [0, 0, 0], ground: pit }), false);
});

test("Plan HD : tuile blanche ou absente remplacée par l'autre fond, une seule fois", async () => {
  const asked = [];
  globalThis.fetch = async (url) => {
    asked.push(url);
    if (url.startsWith("hd/3/")) return { ok: false, status: 404 };
    return { ok: true, arrayBuffer: async () => new ArrayBuffer(url.startsWith("plan") ? 7 : url.startsWith("hd/1/") ? 1 : 5) };
  };
  const c = new s.TileCache({ hd: "hd/{z}/{x}/{y}", plan: "plan/{z}/{x}/{y}" },
    { fallback: { hd: "plan" }, blank: async (d) => d.byteLength === 1 });
  assert.equal((await c.load("hd/1/2/3")).byteLength, 7);            // blanche
  assert.equal((await c.load("hd/2/2/3")).byteLength, 5);            // dessinée
  assert.equal((await c.load("hd/3/2/3")).byteLength, 7);            // absente
  await c.load("hd/1/2/3");
  assert.equal(asked.length, 5);
  assert.equal(await s.blankTile(new ArrayBuffer(9000)), false);     // image chargée en détails : pas décodée
});

// ---------- relief fin de l'IGN ----------
const grid = (f) => Float32Array.from({ length: 65536 }, (_, k) => f(k % 256, k >> 8));
const bil = (h) => { const v = new DataView(new ArrayBuffer(h.length * 4)); h.forEach((x, i) => v.setFloat32(i * 4, x, true)); return v.buffer; };
// lecture indépendante d'un PNG RVB sans entrelacement, filtre « Sub », sommes de contrôle comprises
function pngHeights(data) {
  const b = Buffer.from(data), chunks = {};
  for (let o = 8; o < b.length;) {
    const n = b.readUInt32BE(o), name = b.toString("latin1", o + 4, o + 8), body = b.subarray(o + 8, o + 8 + n);
    assert.equal(b.readUInt32BE(o + 8 + n), crc32(b.subarray(o + 4, o + 8 + n)), `CRC ${name}`);
    chunks[name] = body; o += n + 12;
  }
  const raw = inflateSync(chunks.IDAT), line = 769, h = new Float32Array(65536);
  for (let y = 0; y < 256; y++) for (let x = 0, p = [0, 0, 0]; x < 256; x++) {
    p = p.map((v, c) => (v + raw[y * line + 1 + x * 3 + c]) & 255);
    h[y * 256 + x] = p[0] * 256 + p[1] + p[2] / 256 - 32768;
  }
  return h;
}

test("relief : altitudes de l'IGN relues, puis recodées en image au huitième de mètre", async () => {
  const src = grid((x, y) => 200 + x * 3.37 - y * 0.91 + (x === 100 ? 40 : 0));
  const h = s.readBil(bil(src));
  assert.deepEqual([h[0], h[255], h[65280]], [src[0], src[255], src[65280]]);
  const png = await s.demPng(h), back = pngHeights(png);
  assert.ok(back.every((v, i) => Math.abs(v - src[i]) <= 0.0626));
  assert.ok(png.byteLength < 130000, `${png.byteLength} octets`);
  assert.throws(() => s.readBil(new ArrayBuffer(300)));                          // message d'erreur du service
});

test("relief : carré d'une tuile, nord en haut", () => {
  const [w, so, e, no] = s.tileBox(1, 0, 0), half = 20037508.342789244;
  assert.ok(Math.abs(w + half) < 1 && Math.abs(no - half) < 1 && Math.abs(e) < 1 && Math.abs(so) < 1);
  const [, a, , b] = s.tileBox(14, 8452, 5880), [, c] = s.tileBox(14, 8452, 5879);
  assert.ok(b > a && Math.abs(c - b) < 1e-6);
});

test("relief : LiDAR, trous bouchés par le RGE ALTI puis Terrarium, lointain en Terrarium seul", async () => {
  const asked = [];
  const layers = { lidar: grid((x) => x < 100 ? 500 : -9999), alti: grid((x) => x < 200 ? 510 : -99999), far: grid(() => 520) };
  const maker = (over = {}) => s.reliefMaker({ fine: ["lidar?{bbox}", "alti?{bbox}"], coarse: "far/{z}/{x}/{y}",
    get: async (url) => { const k = url.match(/^\w+/)[0]; asked.push(k); const v = { ...layers, ...over }[k]; if (!v) throw new Error("panne"); return bil(v); },
    decode: async (d) => s.readBil(d) });
  const h = pngHeights(await maker()(14, 8452, 5880));
  assert.deepEqual([h[50], h[150], h[250]], [500, 510, 520]);
  assert.deepEqual(asked.splice(0), ["lidar", "alti", "far"]);
  await maker({ lidar: grid(() => 700) })(14, 1, 1);
  assert.deepEqual(asked.splice(0), ["lidar"]);                                 // complet : une seule demande
  assert.equal((await maker()(11, 1, 1)).byteLength, 262144);
  assert.deepEqual(asked.splice(0), ["far"]);
  // hors de France : rien de connu, tuile Terrarium telle quelle
  const abroad = maker({ lidar: grid(() => -9999), alti: grid(() => 0) });
  assert.equal((await abroad(14, 1, 1)).byteLength, 262144);
  // LiDAR en panne : RGE ALTI seul
  assert.equal(pngHeights(await maker({ lidar: null, alti: grid(() => 610) })(14, 1, 1))[0], 610);
  // tout l'IGN en panne : abandonné après trois échecs
  asked.length = 0;
  const down = maker({ lidar: null, alti: null });
  for (let k = 0; k < 4; k++) await down(14, k, 1);
  assert.deepEqual(asked, ["lidar", "alti", "far", "lidar", "far", "far", "far"]);
});

test("relief : niveau fin près de la trace, grossier ailleurs", () => {
  const frame = s.localFrame(5.72, 45.2), key = (z, x, y) => { const [mx, my] = frame.toMerc(x, y); return `${Math.floor(mx * 2 ** z)}/${Math.floor(my * 2 ** z)}`; };
  const levels = [{ z: 14, grids: new Map([[key(14, 0, 0), grid(() => 300)]]) }, { z: 12, grids: new Map([[key(12, 0, 0), grid(() => 200)]]) }];
  const ground = s.reliefSampler({ levels, frame, exaggeration: 1 });
  const seen = new Set();
  for (let x = -6000; x <= 6000; x += 50) { const v = ground(x, 0); assert.ok(Number.isFinite(v)); seen.add(v); }
  assert.ok(seen.has(300) && seen.has(200) && ground(0, 0) === 300);
  assert.ok(ground(1e5, 1e5) >= 200 && ground(1e5, 1e5) <= 300);                // hors des tuiles : moyenne
});

test("tuile : nouvel essai si le serveur est surchargé, pas si elle n'existe pas", async () => {
  const real = globalThis.fetch;
  let codes = [503, 200], n = 0;
  globalThis.fetch = async () => { n++; const c = codes.shift(); return { ok: c === 200, status: c, arrayBuffer: async () => new ArrayBuffer(2) }; };
  try {
    assert.equal((await s.fetchTile("x")).byteLength, 2);
    codes = [404, 200]; n = 0;
    await assert.rejects(s.fetchTile("x"), /404/);
    assert.equal(n, 1);
  } finally { globalThis.fetch = real; }
});

test("trace posée sur le relief affiché, même plus grossier que celui du plan de vol", () => {
  const frame = s.localFrame(5.72, 44.73), n = 40;
  const track = { x: Float64Array.from({ length: n }, (_, i) => i * 10), y: new Float64Array(n), z: new Float64Array(n).fill(900) };
  const [mx, my] = frame.toMerc(200, 0), tile = (z) => ({ key: `k${z}`, canonical: { z, x: Math.floor(mx * 2 ** z), y: Math.floor(my * 2 ** z) } });
  // relief affiché : plan incliné, donc exact dans chaque triangle du maillage
  const plane = (id, x, y) => 300 + 50 * x / 8192 + 80 * y / 8192 + id.canonical.z;
  const terrain = (z, source, dem = {}) => ({ meshSize: 128, getElevation: plane, tileManager: {
    getRenderableTiles: () => [{ tileID: tile(z) }], getSourceTile: () => ({ tileID: { key: source }, dem }) } });
  const drape = s.draper({ frame, track });
  const coarse = Float64Array.from(drape(terrain(12, "a")));
  const u = mx * 4096 % 1, v = my * 4096 % 1;
  assert.ok(Math.abs(coarse[20] - (312 + 50 * u + 80 * v)) < 1e-6);
  assert.equal(drape(terrain(12, "a")), null);                                  // rien de neuf : rien à refaire
  assert.ok(drape(terrain(12, "b")));                                           // relief plus fin arrivé
  assert.ok(Math.abs(drape(terrain(14, "b"))[20] - coarse[20]) > 1);
  assert.equal(drape(terrain(14, "c", null))[20], 900);                         // pas encore de relief : plan de vol
  assert.equal(track.z[20], 900);                                               // la caméra garde son relief
});

test("trace sur une arête : hauteur du triangle dessiné, pas du relief exact", () => {
  const frame = s.localFrame(5.72, 44.73), [mx, my] = frame.toMerc(0, 0), z = 12, mesh = 128;
  const id = { key: "k", canonical: { z, x: Math.floor(mx * 4096), y: Math.floor(my * 4096) } };
  const bump = (_, x, y) => Math.round(x / 64) % 2 ? 100 : 0;                    // un sommet de maille sur deux
  const track = { x: Float64Array.from({ length: 60 }, (_, i) => i * 5), y: new Float64Array(60), z: new Float64Array(60) };
  const h = s.draper({ frame, track })({ meshSize: mesh, getElevation: bump, tileManager: {
    getRenderableTiles: () => [{ tileID: id }], getSourceTile: () => ({ tileID: id, dem: {} }) } });
  track.x.forEach((x, i) => {
    const a = (frame.toMerc(x, 0)[0] * 4096 % 1) * mesh, f = a % 1, want = Math.floor(a) % 2 ? 100 * (1 - f) : 100 * f;
    assert.ok(Math.abs(h[i] - want) < 1e-6, `${i} : ${h[i]} au lieu de ${want}`);
  });
});
