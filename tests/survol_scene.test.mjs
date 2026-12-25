// Tests de la mise en scène du survol 3D (app/static/survol_scene.js), lancés par test_survol_js.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
