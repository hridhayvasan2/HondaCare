// HondaCare 3D — custom canvas 3D viewer.
// Perspective camera, depth-sorted wireframe body that morphs between body classes,
// component primitives, ray-cast hover/pick, X-ray cutaway and animated step callouts.

const DEG = Math.PI / 180;
export const ZOOM_MIN = 0.75;
export const ZOOM_MAX = 2.8;

const SHELL_KEYS = ['length', 'width', 'height', 'wheelbase', 'wheelRadius', 'groundClearance', 'frontOverhang',
  'hoodLength', 'hoodHeight', 'noseHeight', 'roofFront', 'roofRear', 'deckStart', 'deckHeight', 'tailHeight'];

export const MOTION_LABEL = {
  pull: 'pull lever', clicks: '3 clicks', swap: 'swap fuse', press: 'press firmly',
  touch: 'touch here', slide: 'slide catch', look: 'look only', pour: 'top up',
};
const TIER_SHORT = { DIY_NOW: 'Safe', TEMP_GET_HOME: 'Caution', MECHANIC_ONLY: 'Stop: mechanic' };
const STR = { click: 'Click to inspect', front: 'FRONT' };
/** Swap the on-canvas wording when the app language changes. */
export function setViewerStrings({ motion, tier, click, front }) {
  Object.assign(MOTION_LABEL, motion); Object.assign(TIER_SHORT, tier);
  STR.click = click; STR.front = front;
}
// Real-world colours, used only inside the diagram.
const REAL = { hv: '#ff7a00', dipstick: '#f2b705', washer: '#2f6fed', coolant: '#3b9cff', positive: '#d92d20' };
const EXTERIOR = new Set(['hood_catch', 'charge_port', 'gas_cap', 'headlights', 'wipers', 'tires']);

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const mul = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const centroid = (pts) => { const c = [0, 0, 0]; for (const p of pts) { c[0] += p[0]; c[1] += p[1]; c[2] += p[2]; } return mul(c, 1 / pts.length); };

// ---- build animation: the car is assembled from the ground up. A level plane rises from the road to the roof and everything below it
// has been "built": wheels first, then sills, body, glass and roof, with the components appearing inside the shell as the plane passes.
const BUILD_MS = 1900, BUILD_FADE_MS = 350;
/** The part of a polygon (close) or of a line (open) that lies at or below height h. Returns a list of point runs. */
function clipBelow(pts, h, close) {
  const n = pts.length, cut = (a, b) => { const k = (h - a[1]) / (b[1] - a[1]); return [a[0] + (b[0] - a[0]) * k, h, a[2] + (b[2] - a[2]) * k]; };
  if (close) {
    const out = [];
    for (let i = 0; i < n; i++) {
      const a = pts[i], b = pts[(i + 1) % n], ain = a[1] <= h, bin = b[1] <= h;
      if (ain) out.push(a);
      if (ain !== bin) out.push(cut(a, b));
    }
    return out.length > 2 ? [out] : [];
  }
  const runs = []; let run = [];
  for (let i = 0; i < n; i++) {
    const a = pts[i], ain = a[1] <= h;
    if (ain) run.push(a);
    if (i < n - 1) {
      const b = pts[i + 1], bin = b[1] <= h;
      if (ain !== bin) { const m = cut(a, b); if (ain) { run.push(m); runs.push(run); run = []; } else run = [m]; }
    }
  }
  if (run.length > 1) runs.push(run);
  return runs;
}

function hexToRgb(hex) {
  const h = hex.trim().replace('#', '');
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  const n = parseInt(full, 16);
  return Number.isNaN(n) ? [250, 250, 250] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const rgba = (rgb, a) => `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`;

// ---------------------------------------------------------------- geometry

function boxFaces(c, s) {
  const [hx, hy, hz] = [s[0] / 2, s[1] / 2, s[2] / 2];
  const v = (x, y, z) => [c[0] + x * hx, c[1] + y * hy, c[2] + z * hz];
  return [
    { pts: [v(1, -1, -1), v(1, 1, -1), v(1, 1, 1), v(1, -1, 1)], n: [1, 0, 0] },
    { pts: [v(-1, -1, -1), v(-1, -1, 1), v(-1, 1, 1), v(-1, 1, -1)], n: [-1, 0, 0] },
    { pts: [v(-1, 1, -1), v(-1, 1, 1), v(1, 1, 1), v(1, 1, -1)], n: [0, 1, 0] },
    { pts: [v(-1, -1, -1), v(1, -1, -1), v(1, -1, 1), v(-1, -1, 1)], n: [0, -1, 0] },
    { pts: [v(-1, -1, 1), v(1, -1, 1), v(1, 1, 1), v(-1, 1, 1)], n: [0, 0, 1] },
    { pts: [v(-1, -1, -1), v(-1, 1, -1), v(1, 1, -1), v(1, -1, -1)], n: [0, 0, -1] },
  ];
}

function cylFaces(c, r, h, axis = 'y', seg = 10) {
  const map = axis === 'y' ? (a, b, t) => [c[0] + a, c[1] + t, c[2] + b]
    : axis === 'x' ? (a, b, t) => [c[0] + t, c[1] + a, c[2] + b]
      : (a, b, t) => [c[0] + a, c[1] + b, c[2] + t];
  const nmap = axis === 'y' ? (a, b, t) => [a, t, b] : axis === 'x' ? (a, b, t) => [t, a, b] : (a, b, t) => [a, b, t];
  const top = [], bot = [], faces = [];
  for (let i = 0; i < seg; i++) {
    const a = (i / seg) * Math.PI * 2;
    top.push(map(Math.cos(a) * r, Math.sin(a) * r, h / 2));
    bot.push(map(Math.cos(a) * r, Math.sin(a) * r, -h / 2));
  }
  for (let i = 0; i < seg; i++) {
    const j = (i + 1) % seg, am = ((i + 0.5) / seg) * Math.PI * 2;
    faces.push({ pts: [bot[i], bot[j], top[j], top[i]], n: nmap(Math.cos(am), Math.sin(am), 0) });
  }
  faces.push({ pts: top, n: nmap(0, 0, 1) }, { pts: bot.slice().reverse(), n: nmap(0, 0, -1) });
  return faces;
}

function ringPts(c, r, U, V, seg = 20) {
  const pts = [];
  for (let i = 0; i <= seg; i++) {
    const a = (i / seg) * Math.PI * 2;
    pts.push(add(c, add(mul(U, Math.cos(a) * r), mul(V, Math.sin(a) * r))));
  }
  return pts;
}

function dims(s) {
  const xN = s.length / 2, xR = -s.length / 2, hw = s.width / 2;
  const cowl = xN - s.hoodLength, fAx = xN - s.frontOverhang, rAx = fAx - s.wheelbase;
  const gc = s.groundClearance, floorY = gc + 0.1, bayY = gc + 0.2;
  const hoodAt = (x) => lerp(s.noseHeight, s.hoodHeight, clamp((xN - 0.06 - x) / (s.hoodLength - 0.06), 0, 1));
  return { xN, xR, hw, cowl, fAx, rAx, gc, floorY, bayY, hoodAt, W: s.width, hl: s.hoodLength };
}

function buildBody(s) {
  const { xN, xR, hw, gc, fAx, rAx } = dims(s);
  const P = [
    [xN - 0.03, gc + 0.04, 0.9], [xN, gc + 0.24, 0.94], [xN - 0.06, s.noseHeight, 0.95],
    [xN - s.hoodLength, s.hoodHeight, 1], [xN - s.roofFront, s.height, 0.8], [xN - s.roofRear, s.height - 0.02, 0.8],
    [xN - s.deckStart, s.deckHeight, 0.98], [xR + 0.04, s.tailHeight, 0.96], [xR, gc + 0.3, 0.94], [xR + 0.03, gc + 0.04, 0.9],
  ];
  const L = P.map(([x, y, w]) => [x, y, -hw * w]);
  const R = P.map(([x, y, w]) => [x, y, hw * w]);
  const faces = [];
  const glassIdx = new Set([3, 5]);
  for (let i = 0; i < P.length; i++) {
    const j = (i + 1) % P.length;
    faces.push({ pts: [L[i], L[j], R[j], R[i]], glass: glassIdx.has(i) });
  }
  const lower = [0, 1, 2, 3, 6, 7, 8, 9], green = [3, 4, 5, 6];
  faces.push({ pts: lower.map((i) => L[i]) }, { pts: lower.map((i) => R[i]) });
  faces.push({ pts: green.map((i) => L[i]), glass: true }, { pts: green.map((i) => R[i]), glass: true });

  const lines = [];
  const roofLen = s.roofRear - s.roofFront;
  const pillars = roofLen > 2.1 ? [0.36, 0.7] : [0.52];
  for (const side of [-1, 1]) {
    for (const f of pillars) {
      const xr = lerp(P[4][0], P[5][0], f), yr = lerp(P[4][1], P[5][1], f);
      const t = clamp((P[3][0] - xr) / (P[3][0] - P[6][0]), 0, 1), yb = lerp(P[3][1], P[6][1], t);
      lines.push([[xr, yr, side * hw * 0.8], [xr, yb, side * hw * 0.99]], [[xr, yb, side * hw * 0.99], [xr, gc + 0.16, side * hw * 0.93]]);
    }
    lines.push([[P[3][0] - 0.04, P[3][1], side * hw], [P[3][0] + 0.02, gc + 0.2, side * hw * 0.94]]);
    // tail lamps
    const ty = s.tailHeight, tx = xR + 0.02;
    lines.push([[tx, ty - 0.04, side * hw * 0.55], [tx, ty - 0.04, side * hw * 0.92]], [[tx, ty - 0.2, side * hw * 0.55], [tx, ty - 0.2, side * hw * 0.92]],
      [[tx, ty - 0.04, side * hw * 0.55], [tx, ty - 0.2, side * hw * 0.55]]);
  }
  lines.push([[xN - 0.01, s.noseHeight - 0.16, -hw * 0.5], [xN - 0.01, s.noseHeight - 0.16, hw * 0.5]],
    [[xN - 0.01, s.noseHeight - 0.26, -hw * 0.5], [xN - 0.01, s.noseHeight - 0.26, hw * 0.5]]);
  if (s.length - s.deckStart > 1.2) { // pickup bed
    const y = s.deckHeight - 0.42, x0 = xN - s.deckStart - 0.06, x1 = xR + 0.1, z = hw * 0.8;
    lines.push([[x0, y, -z], [x1, y, -z]], [[x0, y, z], [x1, y, z]], [[x0, y, -z], [x0, y, z]], [[x1, y, -z], [x1, y, z]],
      [[x0, y, -z], [x0, s.deckHeight, -z]], [[x0, y, z], [x0, s.deckHeight, z]], [[x1, y, -z], [x1, s.deckHeight, -z]], [[x1, y, z], [x1, s.deckHeight, z]]);
  }
  const wheels = [];
  for (const x of [fAx, rAx]) for (const side of [-1, 1]) wheels.push({ c: [x, s.wheelRadius, side * (hw - 0.02)], r: s.wheelRadius, side });
  return { faces, lines, wheels, center: [0, s.height * 0.5, 0] };
}

function buildParts(s, drv, pt) {
  const d = dims(s);
  const { xN, xR, hw, cowl, fAx, rAx, gc, floorY, bayY, hoodAt, W, hl } = d;
  const ev = pt === 'EV', electrified = pt !== 'GAS', floorPack = pt === 'EV' || pt === 'PHEV';
  const parts = {}, ghosts = { solids: [], lines: [] };
  const box = (c, sz, o = {}) => ({ faces: boxFaces(c, sz), c, ...o });
  const cyl = (c, r, h, axis, o = {}) => ({ faces: cylFaces(c, r, h, axis), c, ...o });
  const def = (id, c, sz, solids = [], lines = []) => { parts[id] = { id, c, s: sz, solids, lines }; };

  // ---- engine bay
  const ex = xN - hl * 0.5;
  const eTop = hoodAt(ex + hl * 0.19) - 0.1, eh = eTop - bayY;
  const eC = [ex, bayY + eh / 2, electrified ? -0.04 * W : 0.05 * W], eS = [hl * 0.38, eh, electrified ? W * 0.3 : W * 0.4];
  if (!ev) {
    def('engine', eC, eS, [box(eC, eS)], [{ pts: [[ex - eS[0] * 0.3, eTop, eC[2] - eS[2] * 0.35], [ex + eS[0] * 0.3, eTop, eC[2] - eS[2] * 0.35]] },
      { pts: [[ex - eS[0] * 0.3, eTop, eC[2] + eS[2] * 0.35], [ex + eS[0] * 0.3, eTop, eC[2] + eS[2] * 0.35]] }]);
    const dx = ex + eS[0] * 0.32, dz = eC[2] - eS[2] * 0.2;
    def('oil_dipstick', [dx, eTop + 0.08, dz], [0.1, 0.2, 0.1], [], [
      { pts: [[dx, eTop - 0.02, dz], [dx, eTop + 0.12, dz]], width: 2 },
      { pts: ringPts([dx, eTop + 0.15, dz], 0.032, [1, 0, 0], [0, 1, 0], 12), color: REAL.dipstick, width: 3 }]);
    const tank = { c: [rAx + 0.55, gc + 0.16, 0], s: [0.6, 0.18, W * 0.5] };
    ghosts.solids.push(box(tank.c, tank.s, { ghost: true }));
    parts.__tank = tank;
  } else {
    ghosts.solids.push(box([fAx, gc + 0.3, 0], [0.46, 0.28, W * 0.4], { ghost: true }));
  }
  const radTop = s.noseHeight - 0.06;
  ghosts.solids.push(box([xN - 0.22, radTop - 0.18, 0], [0.04, 0.36, W * 0.6], { ghost: true }));
  def('radiator_cap', [xN - 0.22, radTop + 0.02, -0.1 * W], [0.09, 0.07, 0.09], [cyl([xN - 0.22, radTop + 0.02, -0.1 * W], 0.035, 0.04, 'y')]);

  const bx = cowl + hl * 0.25, bTop = hoodAt(bx) - 0.1, bC = [bx, bTop - 0.09, -0.3 * W];
  def('battery_12v', bC, [0.24, 0.18, 0.17], [box(bC, [0.24, 0.18, 0.17]),
    cyl([bx - 0.07, bTop + 0.012, -0.3 * W], 0.02, 0.025, 'y', { color: REAL.positive }),
    cyl([bx + 0.07, bTop + 0.012, -0.3 * W], 0.02, 0.025, 'y')]);
  const fx = cowl + hl * 0.54, fC = [fx, hoodAt(fx) - 0.15, -0.31 * W];
  def('engine_fuse', fC, [0.2, 0.09, 0.14], [box(fC, [0.2, 0.09, 0.14])],
    [{ pts: [[fx - 0.07, fC[1] + 0.046, fC[2] - 0.04], [fx + 0.07, fC[1] + 0.046, fC[2] - 0.04]] }, { pts: [[fx - 0.07, fC[1] + 0.046, fC[2] + 0.02], [fx + 0.07, fC[1] + 0.046, fC[2] + 0.02]] }]);
  const cx = xN - 0.36, cC = [cx, hoodAt(cx) - 0.21, 0.3 * W];
  def('coolant_reservoir', cC, [0.13, 0.2, 0.15], [box([cx, cC[1] - 0.045, cC[2]], [0.11, 0.09, 0.13], { color: REAL.coolant, fillAlpha: 0.55, noStroke: true }), box(cC, [0.13, 0.2, 0.15], { fillAlpha: 0.12 })]);
  const wx = xN - 0.3, wC = [wx, hoodAt(wx) - 0.1, 0.41 * W];
  def('washer_fluid', wC, [0.09, 0.12, 0.09], [cyl(wC, 0.036, 0.04, 'y', { color: REAL.washer })], [{ pts: [wC, [wx, wC[1] - 0.22, wC[2]]], width: 2 }]);
  const kC = [cowl + 0.12, s.hoodHeight - 0.15, drv * 0.27 * W];
  def('brake_fluid', kC, [0.11, 0.11, 0.11], [cyl(kC, 0.05, 0.09, 'y')]);
  const hcC = [xN - 0.08, s.noseHeight + 0.005, 0];
  def('hood_catch', hcC, [0.06, 0.05, 0.12], [box(hcC, [0.04, 0.025, 0.1])]);
  const hlS = [0.06, 0.1, 0.22 * W];
  const hlC = (side) => [xN - 0.045, s.noseHeight - 0.08, side * 0.35 * W];
  def('headlights', hlC(drv), hlS, [box(hlC(-1), hlS, { fillAlpha: 0.2 }), box(hlC(1), hlS, { fillAlpha: 0.2 })]);
  parts.headlights.zoneBoxes = [{ c: hlC(-1), s: hlS }, { c: hlC(1), s: hlS }];
  const wdir = norm([-(s.roofFront - hl), s.height - s.hoodHeight, 0]);
  const blade = (z0, z1) => ({ pts: [[cowl - 0.03, s.hoodHeight + 0.03, z0], add([cowl - 0.03, s.hoodHeight + 0.03, z1], mul(wdir, 0.42))], width: 2 });
  def('wipers', [cowl - 0.1, s.hoodHeight + 0.1, 0], [0.26, 0.2, W * 0.7], [], [blade(-0.32 * W, -0.08 * W), blade(0.02 * W, 0.26 * W)]);

  // ---- cabin
  const swC = [cowl - 0.58, floorY + 0.62, drv * 0.27 * W];
  const tilt = norm([-0.38, 0.92, 0]);
  ghosts.lines.push({ pts: ringPts(swC, 0.18, [0, 0, 1], tilt, 22), width: 1.5 },
    { pts: [swC, [cowl - 0.34, floorY + 0.5, swC[2]]] },
    { pts: [[cowl - 0.3, s.hoodHeight - 0.03, -hw * 0.9], [cowl - 0.3, s.hoodHeight - 0.03, hw * 0.9]] });
  const sbC = [cowl - 0.42, floorY + 0.6, drv * (0.27 * W - 0.2)];
  def('start_button', sbC, [0.08, 0.08, 0.08], [cyl(sbC, 0.03, 0.03, 'x')]);
  const hlaC = [cowl - 0.36, floorY + 0.28, drv * (hw - 0.15)];
  def('hood_latch', hlaC, [0.08, 0.07, 0.12], [box(hlaC, [0.04, 0.035, 0.1])], [{ pts: [hlaC, [hlaC[0] + 0.1, hlaC[1] + 0.03, hlaC[2]]] }]);
  const cfC = [cowl - 0.33, floorY + 0.44, drv * (hw - 0.2)];
  def('cabin_fuse', cfC, [0.06, 0.16, 0.2], [box(cfC, [0.05, 0.16, 0.2])], [{ pts: [[cfC[0] - 0.026, cfC[1] + 0.03, cfC[2] - 0.07], [cfC[0] - 0.026, cfC[1] + 0.03, cfC[2] + 0.07]] }, { pts: [[cfC[0] - 0.026, cfC[1] - 0.03, cfC[2] - 0.07], [cfC[0] - 0.026, cfC[1] - 0.03, cfC[2] + 0.07]] }]);
  const bpC = [cowl - 0.3, floorY + 0.16, drv * 0.24 * W];
  def('brake_pedal', bpC, [0.07, 0.1, 0.13], [box(bpC, [0.025, 0.08, 0.11])], [{ pts: [bpC, [cowl - 0.2, floorY + 0.44, bpC[2]]], width: 2 }]);
  const conC = [cowl - 0.95, floorY + 0.14, 0], conS = [0.72, 0.26, 0.2];
  ghosts.solids.push(box(conC, conS, { ghost: true }));
  const shC = [cowl - 0.92, floorY + 0.34, 0];
  def('shifter', shC, [0.09, 0.14, 0.09], [cyl(shC, 0.035, 0.13, 'y')]);
  const soC = [cowl - 0.6, floorY + 0.3, 0];
  def('socket_12v', soC, [0.08, 0.08, 0.08], [cyl(soC, 0.03, 0.05, 'x')]);
  const seatBoxes = [];
  for (const side of [-1, 1]) {
    const cu = { c: [cowl - 1.05, floorY + 0.24, side * 0.27 * W], s: [0.48, 0.12, 0.46] };
    const bk = { c: [cowl - 1.32, floorY + 0.55, side * 0.27 * W], s: [0.12, 0.62, 0.46] };
    ghosts.solids.push(box(cu.c, cu.s, { ghost: true }), box(bk.c, bk.s, { ghost: true }));
    seatBoxes.push(cu, bk);
  }

  // ---- rear / exterior
  const gcC = [rAx + 0.1, Math.max(s.deckHeight, s.hoodHeight) * 0.84, -hw * 0.985];
  def('gas_cap', gcC, [0.17, 0.17, 0.06], [cyl(gcC, 0.075, 0.02, 'z')],
    parts.__tank ? [{ pts: [gcC, [gcC[0] + 0.25, gc + 0.3, -hw * 0.6], [parts.__tank.c[0], gc + 0.25, -0.2 * W]], dash: [4, 4] }] : []);
  const cpC = [cowl + 0.1, s.hoodHeight - 0.2, -hw * 0.99];
  def('charge_port', cpC, [0.16, 0.16, 0.06], [cyl(cpC, 0.07, 0.02, 'z')], [{ pts: ringPts(cpC, 0.04, [1, 0, 0], [0, 1, 0], 12) }]);
  const tC = [fAx, s.wheelRadius, drv * hw];
  def('tires', tC, [s.wheelRadius * 2, s.wheelRadius * 2, 0.26]);

  // ---- high voltage
  const pack = floorPack
    ? { c: [(fAx + rAx) / 2, gc + 0.09, 0], s: [s.wheelbase * 0.7, 0.13, W * 0.7] }
    : { c: [rAx + 0.3, gc + 0.42, 0], s: [0.32, 0.34, W * 0.55] };
  def('hv_battery', pack.c, pack.s, [box(pack.c, pack.s, { fillAlpha: 0.5 })],
    [{ pts: [[pack.c[0] - pack.s[0] * 0.3, pack.c[1] + pack.s[1] / 2 + 0.004, 0], [pack.c[0] + pack.s[0] * 0.3, pack.c[1] + pack.s[1] / 2 + 0.004, 0]], color: REAL.hv, width: 2 }]);
  const ivx = cowl + hl * 0.42, ivC = [ivx, hoodAt(ivx) - 0.17, 0.26 * W], ivS = [0.26, 0.12, 0.2 * W];
  const fy = gc + 0.1, cz = 0.1 * W;
  const run = [[ivx - 0.13, ivC[1], ivC[2]], [cowl + 0.05, ivC[1], cz * 1.6], [cowl + 0.03, fy, cz]];
  if (floorPack) run.push([pack.c[0] + pack.s[0] / 2, fy, cz]);
  else run.push([pack.c[0] + 0.16, fy, cz], [pack.c[0] + 0.16, pack.c[1], cz]);
  def('hv_cables', ivC, ivS, [box(ivC, ivS)], [{ pts: run, color: REAL.hv, width: 3.2 },
    { pts: [[ivx + 0.05, ivC[1] - 0.06, ivC[2]], [ivx + 0.08, bayY + 0.2, ivC[2] * 0.5]], color: REAL.hv, width: 3.2 }]);

  const zones = {
    FRONT_LAMPS: parts.headlights.zoneBoxes,
    REAR_LAMPS: [-1, 1].map((side) => ({ c: [xR + 0.05, s.tailHeight - 0.12, side * 0.36 * W], s: [0.1, 0.18, 0.22 * W] })),
    WINDSHIELD: [{ c: [cowl - 0.14, s.hoodHeight + 0.12, 0], s: [0.34, 0.26, W * 0.8] }],
    CONSOLE: [{ c: conC, s: [conS[0], conS[1] + 0.2, conS[2] + 0.06] }],
    DASH: [{ c: [cowl - 0.32, s.hoodHeight - 0.16, 0], s: [0.3, 0.32, W * 0.86] }],
    CABIN: [{ c: [xN - (s.roofFront + s.roofRear) / 2, (floorY + s.height) / 2, 0], s: [s.roofRear - hl - 0.2, s.height - floorY - 0.14, W * 0.8] }],
    DOORS: [-1, 1].map((side) => ({ c: [xN - (hl + Math.min(s.roofRear, s.deckStart)) / 2, (gc + s.hoodHeight) / 2 + 0.08, side * hw * 0.95], s: [Math.min(s.roofRear, s.deckStart) - hl - 0.1, s.hoodHeight - gc - 0.1, 0.1] })),
    ROOF: [{ c: [xN - (s.roofFront + s.roofRear) / 2, s.height - 0.04, 0], s: [s.roofRear - s.roofFront, 0.08, W * 0.72] }],
    SEATS: seatBoxes,
    ENGINE: [{ c: [xN - hl * 0.52, (bayY + s.hoodHeight) / 2, 0], s: [hl * 0.78, s.hoodHeight - bayY - 0.08, W * 0.8] }],
    FRONT: [{ c: [xN - 0.2, s.noseHeight * 0.68, 0], s: [0.3, 0.46, W * 0.74] }],
    REAR: [{ c: [xR + 0.22, s.deckHeight * 0.74, 0], s: [0.42, 0.54, W * 0.82] }],
    FUEL: [parts.__tank || { c: [rAx + 0.55, gc + 0.16, 0], s: [0.6, 0.18, W * 0.5] }],
    WHEELS: [fAx, rAx].flatMap((x) => [-1, 1].map((side) => ({ c: [x, s.wheelRadius, side * (hw - 0.12)], s: [s.wheelRadius * 2.1, s.wheelRadius * 2.1, 0.28] }))),
    HV: [pack],
    CHARGE: [{ c: cpC, s: [0.22, 0.22, 0.12] }],
  };
  delete parts.__tank;
  return { parts, ghosts, zones, d };
}

// ---------------------------------------------------------------- viewer

export class Viewer3D {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.opts = { interactive: true, autoRotate: false, hud: null, onPick: null, onHover: null, onCamera: null, ...opts };
    this.reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.shell = null; this.shellFrom = null; this.shellTo = null; this.morphStart = 0;
    this.build = null; // { t0 } while the car is being assembled on screen; t0 stays null until this view is actually visible
    this.cam = { yaw: -40 * DEG, pitch: 20 * DEG, zoom: 1, tx: 0, ty: 0.6, tz: 0 };
    this.vel = { yaw: 0, pitch: 0 };
    this.glide = null;
    this.cutaway = 0.45;
    this.hotspots = []; this.driveSide = 'LHD'; this.powertrain = 'GAS';
    this.hoverId = null; this.focus = null; this.zone = null;
    this.geo = null; this.geoKey = '';
    this.w = 0; this.h = 0; this.dpr = 1;
    this.raf = 0; this.drag = null; this.lastT = 0;
    this.colors = { fg: [250, 250, 250], bg: [9, 9, 11], card: [17, 17, 19], muted: [161, 161, 170] };
    this.setTheme();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas);
    if (this.opts.interactive) this.bind();
    this.resize();
  }

  // ---- public API
  setTheme() {
    const cs = getComputedStyle(this.canvas);
    const read = (name, fb) => { const v = cs.getPropertyValue(name); return v && v.trim().startsWith('#') ? hexToRgb(v) : fb; };
    this.colors = { fg: read('--fg', [250, 250, 250]), bg: read('--bg', [9, 9, 11]), card: read('--card', [17, 17, 19]), muted: read('--muted', [161, 161, 170]) };
    this.invalidate();
  }

  setVehicle({ shell, hotspots = [], driveSide = 'LHD', powertrain = 'GAS' }) {
    const next = {}; for (const k of SHELL_KEYS) next[k] = shell[k];
    if (!this.shell) this.build = this.reduced || this.opts.build === false ? null : { t0: null }; // a car appearing in an empty view is built from the ground up
    if (this.shell && !this.reduced) { this.shellFrom = { ...this.shell }; this.shellTo = next; this.morphStart = performance.now(); }
    else { this.shell = next; this.shellTo = null; }
    const sideChanged = this.driveSide !== driveSide;
    this.hotspots = hotspots; this.driveSide = driveSide; this.powertrain = powertrain;
    this.geoKey = '';
    if (this.focus && !hotspots.some((h) => h.id === this.focus.id)) this.focus = null;
    if (!this.cam.init || sideChanged) { this.cam.init = true; if (!this.focus) this.setPreset(this.presetName || 'overview', { immediate: !this.shellTo }); }
    this.invalidate();
  }

  clearVehicle() { this.build = null; this.pendingGlide = null; this.shell = null; this.shellTo = null; this.hotspots = []; this.focus = null; this.zone = null; this.cam.init = false; this.invalidate(); }

  /** Finish the assembly at once (a press on the view does this, so the animation never gets in the way of using it). */
  finishBuild() { if (this.build) { this.build = null; this.afterBuild(); this.invalidate(); } }
  /** Play the assembly again from the start. Asked for explicitly, so it plays even where motion is otherwise reduced. */
  rebuild() { if (this.shell) { this.build = { t0: null }; this.invalidate(); } }
  /** Once the car is whole, move the camera to the part the current step is about (kept back until then so the build is seen in full). */
  afterBuild() { const go = this.pendingGlide; this.pendingGlide = null; if (go) go(); }
  /**
   * Is enough of this view really in front of the visitor to start the assembly? The canvas being laid out is not enough: on a phone
   * the car sits below the form, and the animation used to play out of sight. It starts once a good part of the view is inside the
   * visible window (the app says where its fixed bars are), or after the visitor has been looking at a sliver of it for a while.
   */
  buildCanStart(t) {
    const r = this.canvas.getBoundingClientRect(), box = this.opts.viewport ? this.opts.viewport() : { top: 0, bottom: window.innerHeight };
    const top = Math.max(0, box.top), bottom = Math.min(window.innerHeight, box.bottom);
    const seen = Math.max(0, Math.min(r.bottom, bottom) - Math.max(r.top, top));
    if (seen >= 0.5 * r.height || seen >= 0.6 * (bottom - top)) return true;
    if (seen < 40) { this.build.peek = null; return false; }
    if (this.build.peek == null) this.build.peek = t;
    return t - this.build.peek > 2500;
  }

  setCutaway(v) { this.cutaway = clamp(v, 0, 1); this.invalidate(); }

  setPreset(name, { immediate = false } = {}) {
    this.pendingGlide = null;
    if (!this.shell) return;
    this.presetName = name;
    this.glideTo(this.presetCam(name), immediate);
    if (this.opts.onCamera) this.opts.onCamera(name);
  }

  resetView() { this.vel.yaw = this.vel.pitch = 0; this.setPreset('overview'); }

  zoomBy(factor) { this.glide = null; this.cam.zoom = clamp(this.cam.zoom * factor, ZOOM_MIN, ZOOM_MAX); this.invalidate(); }

  focusPart(id, { motion = null, label = null, glide = true } = {}) {
    const hs = this.hotspots.find((h) => h.id === id);
    if (!hs || !this.shell) { this.focus = null; this.invalidate(); return false; }
    this.focus = { id, motion, label: label || hs.name, t0: performance.now() };
    if (glide) {
      const g = this.geometry();
      const part = g.parts[id];
      const zone = hs.zone || 'overview';
      const cam = this.presetCam(zone);
      if (part) {
        const k = zone === 'overview' ? 0.55 : 0.85;
        cam.tx = lerp(cam.tx, part.c[0], k); cam.ty = lerp(cam.ty, part.c[1], k); cam.tz = lerp(cam.tz, part.c[2], k);
        if (zone === 'overview') { cam.zoom = 1.3; cam.yaw = (part.c[2] >= 0 ? 1 : -1) * (part.c[0] < 0 ? 125 : 42) * DEG; }
      }
      const go = () => { this.presetName = zone; this.glideTo(cam, false); if (this.opts.onCamera) this.opts.onCamera(zone); };
      if (this.build) this.pendingGlide = go; else go();
    }
    this.invalidate();
    return true;
  }

  clearFocus() { this.focus = null; this.invalidate(); }
  highlightZone(zone, label) { this.zone = zone ? { zone, label } : null; this.invalidate(); }

  /** CSS-pixel position of a hotspot inside the canvas (used by tests and keyboard help). */
  screenPointOf(id) {
    if (!this.shell) return null;
    const part = this.geometry().parts[id];
    if (!part) return null;
    const p = this.project(part.c, this.basis());
    return { x: p[0], y: p[1] };
  }

  debug() { return { cutaway: this.cutaway, zoom: this.cam.zoom, yaw: this.cam.yaw, pitch: this.cam.pitch, preset: this.presetName, focus: this.focus && this.focus.id, zone: this.zone && this.zone.zone, hover: this.hoverId, hotspots: this.hotspots.length, bodyLength: this.shell && this.shell.length, building: Boolean(this.build), built: this.build ? (this.build.t0 === null ? 0 : this.builtFrac ?? 0) : 1 }; }

  destroy() { cancelAnimationFrame(this.raf); this.ro.disconnect(); }

  // ---- camera
  presetCam(name) {
    const s = this.shellTo || this.shell, d = dims(s), drv = this.driveSide === 'LHD' ? -1 : 1;
    switch (name) {
      case 'hood': return { yaw: -28 * DEG, pitch: 46 * DEG, zoom: 1.95, tx: d.xN - d.hl * 0.5, ty: s.hoodHeight * 0.82, tz: 0 };
      case 'cabin': return { yaw: drv * 112 * DEG, pitch: 16 * DEG, zoom: 2.3, tx: d.cowl - 0.45, ty: d.floorY + 0.42, tz: drv * d.hw * 0.5 };
      case 'rear': return { yaw: -146 * DEG, pitch: 17 * DEG, zoom: 1.7, tx: d.rAx + 0.1, ty: s.height * 0.45, tz: -d.hw * 0.4 };
      default: return { yaw: -40 * DEG, pitch: 20 * DEG, zoom: 1, tx: 0, ty: s.height * 0.42, tz: 0 };
    }
  }

  glideTo(to, immediate) {
    this.vel.yaw = this.vel.pitch = 0;
    if (immediate || this.reduced) { Object.assign(this.cam, to); this.glide = null; this.invalidate(); return; }
    const from = { yaw: this.cam.yaw, pitch: this.cam.pitch, zoom: this.cam.zoom, tx: this.cam.tx, ty: this.cam.ty, tz: this.cam.tz };
    let dy = (to.yaw - from.yaw) % (Math.PI * 2);
    if (dy > Math.PI) dy -= Math.PI * 2; if (dy < -Math.PI) dy += Math.PI * 2;
    this.glide = { from, to: { ...to, yaw: from.yaw + dy }, t0: performance.now(), dur: 760 };
    this.invalidate();
  }

  basis() {
    const { yaw, pitch, tx, ty, tz } = this.cam;
    const cp = Math.cos(pitch), dir = [cp * Math.cos(yaw), Math.sin(pitch), cp * Math.sin(yaw)];
    const dist = 9;
    const eye = add([tx, ty, tz], mul(dir, dist));
    const f = mul(dir, -1), r = norm(cross(f, [0, 1, 0])), u = cross(r, f);
    const fit = Math.max((this.shellTo || this.shell || { length: 4.6 }).length, 4.3) + 0.7;
    const F = Math.min((0.86 * this.w * dist) / fit, (0.6 * this.h * dist) / 2.5) * this.cam.zoom;
    return { eye, f, r, u, F, cx: this.w / 2, cy: this.h * 0.52 };
  }

  project(p, b) {
    const dv = sub(p, b.eye);
    const z = Math.max(dot(dv, b.f), 0.2);
    return [b.cx + (b.F * dot(dv, b.r)) / z, b.cy - (b.F * dot(dv, b.u)) / z, z];
  }

  geometry() {
    const s = this.shell, key = SHELL_KEYS.map((k) => s[k].toFixed(4)).join(',') + this.driveSide + this.powertrain;
    if (key !== this.geoKey) {
      this.geoKey = key;
      this.geo = { body: buildBody(s), ...buildParts(s, this.driveSide === 'LHD' ? -1 : 1, this.powertrain) };
    }
    return this.geo;
  }

  // ---- input
  bind() {
    const c = this.canvas, host = c.parentElement;
    const pos = (e) => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    c.addEventListener('pointerdown', (e) => {
      if (!this.shell || (e.pointerType === 'mouse' && e.button !== 0)) return;
      this.finishBuild();
      const [x, y] = pos(e);
      this.drag = { x, y, sx: x, sy: y, moved: false, t: performance.now() };
      this.glide = null; this.vel.yaw = this.vel.pitch = 0;
      try { c.setPointerCapture(e.pointerId); } catch { /* synthetic events have no capture */ }
      host.classList.add('dragging');
    });
    c.addEventListener('pointermove', (e) => {
      const [x, y] = pos(e);
      if (this.drag) {
        const dx = x - this.drag.x, dy = y - this.drag.y;
        if (Math.hypot(x - this.drag.sx, y - this.drag.sy) > 4) this.drag.moved = true;
        if (this.drag.moved) {
          const now = performance.now(), dt = Math.max(now - this.drag.t, 1);
          this.cam.yaw += dx * 0.0085; this.cam.pitch = clamp(this.cam.pitch + dy * 0.006, -4 * DEG, 82 * DEG);
          this.vel.yaw = (dx * 0.0085) / dt * 16; this.vel.pitch = (dy * 0.006) / dt * 16;
          this.drag.t = now; this.setHover(null);
        }
        this.drag.x = x; this.drag.y = y; this.invalidate();
      } else if (e.pointerType !== 'touch') {
        this.setHover(this.pick(x, y), x, y);
      }
    });
    const end = (e) => {
      if (!this.drag) return;
      const [x, y] = pos(e), wasClick = !this.drag.moved;
      this.drag = null; host.classList.remove('dragging');
      if (wasClick) {
        this.vel.yaw = this.vel.pitch = 0;
        const id = this.pick(x, y);
        if (id && this.opts.onPick) this.opts.onPick(id);
      } else if (this.reduced || performance.now() - this.lastMoveT > 120) { this.vel.yaw = this.vel.pitch = 0; }
      this.invalidate();
    };
    c.addEventListener('pointermove', () => { this.lastMoveT = performance.now(); });
    c.addEventListener('pointerup', end);
    c.addEventListener('pointercancel', () => { this.drag = null; host.classList.remove('dragging'); });
    c.addEventListener('pointerleave', () => { if (!this.drag) this.setHover(null); });
    c.addEventListener('wheel', (e) => {
      if (!this.shell) return;
      e.preventDefault();
      this.glide = null;
      this.cam.zoom = clamp(this.cam.zoom * Math.exp(-e.deltaY * 0.0014), ZOOM_MIN, ZOOM_MAX);
      this.invalidate();
    }, { passive: false });
    c.addEventListener('dblclick', (e) => { e.preventDefault(); this.resetView(); });
  }

  setHover(id, x, y) {
    const hud = this.opts.hud, host = this.canvas.parentElement;
    if (id !== this.hoverId) {
      this.hoverId = id; this.invalidate();
      host.classList.toggle('hot', !!id);
      if (this.opts.onHover) this.opts.onHover(id);
    }
    if (!hud) return;
    if (!id) { hud.hidden = true; return; }
    const hs = this.hotspots.find((h) => h.id === id);
    hud.textContent = `${hs.name} • ${TIER_SHORT[hs.tier] || hs.tier} • ${STR.click}`;
    hud.hidden = false;
    const hw = hud.offsetWidth, hh = hud.offsetHeight;
    hud.style.left = `${clamp(x + 14, 4, this.w - hw - 4)}px`;
    hud.style.top = `${clamp(y - hh - 12, 4, this.h - hh - 4)}px`;
  }

  visibleHotspots() {
    const g = this.geometry();
    return this.hotspots.filter((h) => g.parts[h.id] && (EXTERIOR.has(h.id) || this.cutaway > 0.12 || (this.focus && this.focus.id === h.id)));
  }

  /** Ray-cast from the camera through a canvas pixel against each part's bounding box. */
  pick(px, py) {
    if (!this.shell || this.build) return null; // parts cannot be pointed at until the car is whole
    const b = this.basis(), g = this.geometry();
    const dir = norm(add(add(mul(b.r, (px - b.cx) / b.F), mul(b.u, -(py - b.cy) / b.F)), b.f));
    let best = null, bestT = Infinity;
    const list = this.visibleHotspots();
    for (const h of list) {
      const p = g.parts[h.id], pad = 0.035;
      let t0 = 0, t1 = Infinity, hit = true;
      for (let i = 0; i < 3; i++) {
        const lo = p.c[i] - p.s[i] / 2 - pad, hi = p.c[i] + p.s[i] / 2 + pad;
        if (Math.abs(dir[i]) < 1e-9) { if (b.eye[i] < lo || b.eye[i] > hi) { hit = false; break; } continue; }
        let a = (lo - b.eye[i]) / dir[i], c = (hi - b.eye[i]) / dir[i];
        if (a > c) [a, c] = [c, a];
        t0 = Math.max(t0, a); t1 = Math.min(t1, c);
        if (t0 > t1) { hit = false; break; }
      }
      if (hit && t0 < bestT) { bestT = t0; best = h.id; }
    }
    if (best) return best;
    let bestD = 16;
    for (const h of list) {
      const sp = this.project(g.parts[h.id].c, b), dd = Math.hypot(sp[0] - px, sp[1] - py);
      if (dd < bestD) { bestD = dd; best = h.id; }
    }
    return best;
  }

  // ---- frame loop
  resize() {
    const r = this.canvas.getBoundingClientRect();
    if (!r.width || !r.height) return;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.w = r.width; this.h = r.height;
    this.canvas.width = Math.round(r.width * this.dpr); this.canvas.height = Math.round(r.height * this.dpr);
    this.invalidate();
  }

  invalidate() { if (!this.raf) this.raf = requestAnimationFrame((t) => this.frame(t)); }

  frame(t) {
    this.raf = 0;
    if (!this.w || !this.canvas.isConnected || this.canvas.offsetParent === null) return;
    let again = false;
    const dt = Math.min(t - (this.lastT || t), 50); this.lastT = t;
    if (this.shellTo) {
      const k = clamp((t - this.morphStart) / 620, 0, 1), e = ease(k), s = {};
      for (const key of SHELL_KEYS) s[key] = lerp(this.shellFrom[key], this.shellTo[key], e);
      this.shell = s;
      if (k >= 1) { this.shell = this.shellTo; this.shellTo = null; } else again = true;
    }
    if (this.glide) {
      const g = this.glide, k = clamp((t - g.t0) / g.dur, 0, 1), e = ease(k);
      for (const key of ['yaw', 'pitch', 'zoom', 'tx', 'ty', 'tz']) this.cam[key] = lerp(g.from[key], g.to[key], e);
      if (k >= 1) this.glide = null; else again = true;
    } else if (!this.drag && (Math.abs(this.vel.yaw) > 0.0004 || Math.abs(this.vel.pitch) > 0.0004)) {
      this.cam.yaw += this.vel.yaw; this.cam.pitch = clamp(this.cam.pitch + this.vel.pitch, -4 * DEG, 82 * DEG);
      this.vel.yaw *= 0.93; this.vel.pitch *= 0.9; again = true;
    } else if (this.opts.autoRotate && this.shell && !this.reduced && !this.drag) {
      this.cam.yaw += dt * 0.00022; again = true;
    }
    if ((this.focus || this.zone) && !this.reduced) again = true;
    if (this.build) {
      if (this.build.t0 === null && this.buildCanStart(t)) this.build.t0 = t; // the clock starts when the car can actually be seen
      if (this.build.t0 !== null && t - this.build.t0 >= BUILD_MS + BUILD_FADE_MS) { this.build = null; this.afterBuild(); }
      again = true;
    }
    this.draw(t);
    if (again) this.invalidate();
  }

  // ---- drawing
  draw(t) {
    const ctx = this.ctx, { fg, bg, card, muted } = this.colors;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, this.w, this.h);
    if (!this.shell) return;
    const b = this.basis(), g = this.geometry(), s = this.shell, cut = this.cutaway;
    const P = (p) => this.project(p, b);
    // assembly: how far the build plane has risen (0 = road, 1 = above the roof) and how much of its frame is still showing
    const bt = this.build ? (this.build.t0 === null ? 0 : t - this.build.t0) : Infinity;
    const built = this.build ? ease(clamp(bt / BUILD_MS, 0, 1)) : 1, building = built < 1;
    const topY = s.height + 0.1, cutH = building ? built * topY : Infinity;
    const frameA = this.build ? (building ? 1 : clamp(1 - (bt - BUILD_MS) / BUILD_FADE_MS, 0, 1)) : 0;
    this.builtFrac = built;
    const path = (pts, close) => {
      ctx.beginPath();
      const runs = cutH === Infinity ? [pts] : clipBelow(pts, cutH, close);
      for (const run of runs) { run.forEach((p, i) => { const q = P(p); if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); }); if (close) ctx.closePath(); }
    };
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';

    // ground: footprint + centre line + wheel shadows
    const { xN, xR, hw } = g.d;
    ctx.setLineDash([2, 5]); ctx.lineWidth = 1; ctx.strokeStyle = rgba(muted, 0.55);
    path([[xN + 0.25, 0, -hw - 0.25], [xN + 0.25, 0, hw + 0.25], [xR - 0.25, 0, hw + 0.25], [xR - 0.25, 0, -hw - 0.25]], true); ctx.stroke();
    path([[xN + 0.6, 0, 0], [xR - 0.6, 0, 0]]); ctx.stroke();
    ctx.setLineDash([]);
    const tick = P([xN + 0.62, 0, 0]);
    ctx.fillStyle = rgba(muted, 0.9); ctx.font = '600 10px ui-monospace, Menlo, Consolas, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(STR.front, tick[0], tick[1]);

    const bodyFill = 0.95 * Math.pow(1 - cut, 1.4);
    const edgeA = cut >= 0.99 ? 0.07 : lerp(1, 0.2, cut);
    const faces = g.body.faces.map((f) => {
      const c = centroid(f.pts);
      let n = cross(sub(f.pts[1], f.pts[0]), sub(f.pts[2], f.pts[0]));
      if (dot(n, sub(c, g.body.center)) < 0) n = mul(n, -1);
      return { f, front: dot(n, sub(b.eye, c)) > 0, z: P(c)[2] };
    }).sort((a, c) => c.z - a.z);
    const drawFace = ({ f }) => {
      path(f.pts, true);
      const a = f.glass ? bodyFill * 0.5 : bodyFill;
      if (a > 0.004) { ctx.fillStyle = rgba(f.glass ? bg : card, a); ctx.fill(); }
      ctx.strokeStyle = rgba(fg, edgeA); ctx.lineWidth = 1.2; ctx.stroke();
    };
    const drawWheel = (w) => {
      const zin = w.c[2] - w.side * 0.22;
      const outer = ringPts(w.c, w.r, [1, 0, 0], [0, 1, 0], 22), inner = ringPts([w.c[0], w.c[1], zin], w.r, [1, 0, 0], [0, 1, 0], 22);
      ctx.lineWidth = 1.2; ctx.strokeStyle = rgba(fg, Math.max(edgeA, 0.3));
      path(inner, true); ctx.fillStyle = rgba(card, Math.max(bodyFill, 0.15)); ctx.fill(); ctx.stroke();
      path(outer, true); ctx.fillStyle = rgba(bg, Math.max(bodyFill, 0.25)); ctx.fill(); ctx.stroke();
      path(ringPts(w.c, w.r * 0.52, [1, 0, 0], [0, 1, 0], 16), true); ctx.stroke();
    };

    faces.filter((x) => !x.front).forEach(drawFace);
    g.body.wheels.filter((w) => w.side * b.eye[2] <= 0).forEach(drawWheel);

    // interior: parts + ghosts, painter-sorted
    const partAlpha = clamp(0.25 + cut * 2.2, 0.25, 1);
    const items = [];
    const pushSolid = (so, id) => items.push({ z: P(so.c)[2], kind: 'solid', so, id });
    const pushLine = (ln, id) => items.push({ z: P(centroid(ln.pts))[2] - 0.02, kind: 'line', ln, id });
    g.ghosts.solids.forEach((so) => pushSolid(so, null));
    g.ghosts.lines.forEach((ln) => pushLine({ ...ln, ghost: true }, null));
    const shown = new Set(this.hotspots.map((h) => h.id));
    for (const id of Object.keys(g.parts)) {
      if (!shown.has(id)) continue;
      g.parts[id].solids.forEach((so) => pushSolid(so, id));
      g.parts[id].lines.forEach((ln) => pushLine(ln, id));
    }
    items.sort((a, c) => c.z - a.z);
    for (const it of items) {
      const active = it.id && (it.id === this.hoverId || (this.focus && this.focus.id === it.id));
      const ext = it.id && EXTERIOR.has(it.id);
      const al = ext ? 1 : partAlpha;
      if (it.kind === 'solid') {
        const so = it.so;
        for (const f of so.faces) {
          if (dot(f.n, sub(b.eye, centroid(f.pts))) <= 0) continue;
          path(f.pts, true);
          if (so.ghost) { ctx.strokeStyle = rgba(muted, 0.42 * al); ctx.lineWidth = 1; ctx.stroke(); continue; }
          const base = so.color ? hexToRgb(so.color) : card;
          ctx.fillStyle = rgba(base, (so.fillAlpha ?? (so.color ? 0.95 : 0.9)) * al); ctx.fill();
          if (!so.noStroke) { ctx.strokeStyle = rgba(fg, al); ctx.lineWidth = active ? 2.2 : 1.1; ctx.stroke(); }
        }
      } else {
        const ln = it.ln;
        path(ln.pts, false);
        ctx.setLineDash(ln.dash || []);
        ctx.strokeStyle = ln.color ? rgba(hexToRgb(ln.color), Math.max(al, 0.75)) : rgba(ln.ghost ? muted : fg, (ln.ghost ? 0.5 : 1) * al);
        ctx.lineWidth = (ln.width || 1.1) + (active ? 1 : 0); ctx.stroke(); ctx.setLineDash([]);
      }
    }

    faces.filter((x) => x.front).forEach(drawFace);
    ctx.strokeStyle = rgba(fg, edgeA * 0.85); ctx.lineWidth = 1;
    for (const ln of g.body.lines) { path(ln, false); ctx.stroke(); }
    g.body.wheels.filter((w) => w.side * b.eye[2] > 0).forEach(drawWheel);

    if (frameA > 0) { // the build plane: a frame at the current height on four corner posts, like a gantry lifting through the car
      const y = Math.min(built * topY, topY), x0 = xN + 0.25, x1 = xR - 0.25, z = hw + 0.25;
      const line = (a, c) => { ctx.beginPath(); const qa = P(a), qc = P(c); ctx.moveTo(qa[0], qa[1]); ctx.lineTo(qc[0], qc[1]); ctx.stroke(); };
      ctx.setLineDash([]); ctx.lineWidth = 1; ctx.strokeStyle = rgba(muted, 0.5 * frameA);
      for (const [x, zz] of [[x0, -z], [x0, z], [x1, z], [x1, -z]]) line([x, 0, zz], [x, y, zz]);
      ctx.lineWidth = 1.6; ctx.strokeStyle = rgba(fg, 0.9 * frameA);
      ctx.beginPath(); [[x0, y, -z], [x0, y, z], [x1, y, z], [x1, y, -z]].forEach((p, i) => { const q = P(p); if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); }); ctx.closePath();
      ctx.fillStyle = rgba(fg, 0.05 * frameA); ctx.fill(); ctx.stroke();
    }
    if (building) return; // part markers and the step callout appear once the car is whole
    if (this.zone && g.zones[this.zone.zone]) this.drawZone(g.zones[this.zone.zone], P, t);
    if (this.opts.interactive) this.drawMarkers(g, P, t);
  }

  drawZone(boxes, P, t) {
    const ctx = this.ctx, { fg, bg } = this.colors;
    const pulse = this.reduced ? 0.6 : 0.45 + 0.3 * Math.sin(t / 220);
    let labelAt = null;
    for (const bx of boxes) {
      for (const f of boxFaces(bx.c, [bx.s[0] + 0.04, bx.s[1] + 0.04, bx.s[2] + 0.04])) {
        ctx.beginPath(); f.pts.forEach((p, i) => { const q = P(p); if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); }); ctx.closePath();
        ctx.fillStyle = rgba(fg, 0.07 * pulse); ctx.fill();
        ctx.setLineDash([5, 4]); ctx.lineDashOffset = this.reduced ? 0 : -t / 60;
        ctx.strokeStyle = rgba(fg, 0.5 + 0.5 * pulse); ctx.lineWidth = 1.4; ctx.stroke(); ctx.setLineDash([]);
      }
      const q = P([bx.c[0], bx.c[1] + bx.s[1] / 2, bx.c[2]]);
      if (!labelAt || q[1] < labelAt[1]) labelAt = q;
    }
    if (labelAt && this.zone.label) this.label(this.zone.label, labelAt[0], labelAt[1] - 16, fg, bg);
  }

  label(text, x, y, fgc, bgc) {
    const ctx = this.ctx;
    ctx.font = '600 11px ui-monospace, Menlo, Consolas, monospace'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    const w = ctx.measureText(text).width + 12, h = 20;
    const lx = clamp(x - w / 2, 4, this.w - w - 4), ly = clamp(y - h / 2, 4, this.h - h - 4);
    ctx.fillStyle = rgba(fgc, 1); ctx.fillRect(lx, ly, w, h);
    ctx.fillStyle = rgba(bgc, 1); ctx.fillText(text, lx + 6, ly + h / 2 + 0.5);
    return { x: lx, y: ly, w, h };
  }

  drawMarkers(g, P, t) {
    const ctx = this.ctx, { fg, bg } = this.colors;
    for (const h of this.visibleHotspots()) {
      const q = P(g.parts[h.id].c), hov = h.id === this.hoverId, foc = this.focus && this.focus.id === h.id;
      if (foc) continue;
      const r = hov ? 8.5 : 5.5;
      ctx.beginPath(); ctx.arc(q[0], q[1], r, 0, Math.PI * 2); ctx.fillStyle = rgba(bg, 0.85); ctx.fill();
      ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 1.5;
      if (h.tier === 'TEMP_GET_HOME') ctx.setLineDash([3, 2.5]);
      ctx.stroke(); ctx.setLineDash([]);
      if (h.tier === 'MECHANIC_ONLY') { ctx.beginPath(); ctx.arc(q[0], q[1], r + 3, 0, Math.PI * 2); ctx.stroke(); }
      if (h.tier === 'DIY_NOW') { ctx.beginPath(); ctx.arc(q[0], q[1], 1.6, 0, Math.PI * 2); ctx.fillStyle = rgba(fg, 1); ctx.fill(); }
    }
    if (!this.focus || !g.parts[this.focus.id]) return;
    const part = g.parts[this.focus.id], q = P(part.c);
    const ph = this.reduced ? 0.35 : ((t - this.focus.t0) % 1500) / 1500;
    // pulsing target halo
    for (const off of [0, 0.5]) {
      const k = (ph + off) % 1;
      ctx.beginPath(); ctx.arc(q[0], q[1], 10 + k * 26, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(fg, (1 - k) * 0.9); ctx.lineWidth = 2; ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(q[0], q[1], 9, 0, Math.PI * 2); ctx.fillStyle = rgba(bg, 0.9); ctx.fill(); ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 2.2; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(q[0] - 14, q[1]); ctx.lineTo(q[0] - 5, q[1]); ctx.moveTo(q[0] + 5, q[1]); ctx.lineTo(q[0] + 14, q[1]);
    ctx.moveTo(q[0], q[1] - 14); ctx.lineTo(q[0], q[1] - 5); ctx.moveTo(q[0], q[1] + 5); ctx.lineTo(q[0], q[1] + 14); ctx.lineWidth = 1.4; ctx.stroke();
    // leader + label
    const right = q[0] < this.w * 0.62, up = q[1] > 90;
    const ex = q[0] + (right ? 64 : -64), ey = q[1] + (up ? -58 : 58);
    ctx.beginPath(); ctx.moveTo(q[0] + (right ? 8 : -8), q[1] + (up ? -8 : 8)); ctx.lineTo(ex, ey); ctx.lineTo(ex + (right ? 18 : -18), ey);
    ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 1.3; ctx.stroke();
    ctx.font = '600 11px ui-monospace, Menlo, Consolas, monospace';
    const lw = ctx.measureText(this.focus.label).width + 12;
    this.label(this.focus.label, ex + (right ? 18 + lw / 2 : -18 - lw / 2), ey, fg, bg);
    if (this.focus.motion) this.drawMotion(this.focus.motion, q, ph, right);
  }

  /** Micro-motion vector beside the active component. */
  drawMotion(motion, q, ph, labelRight) {
    const ctx = this.ctx, { fg, bg } = this.colors;
    const side = labelRight ? -1 : 1;
    const ox = q[0] + side * 44, oy = q[1] + 30;
    const arrow = (x0, y0, x1, y1, a = 1) => {
      const ang = Math.atan2(y1 - y0, x1 - x0);
      ctx.strokeStyle = rgba(fg, a); ctx.fillStyle = rgba(fg, a); ctx.lineWidth = 2.4;
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x1 - 8 * Math.cos(ang - 0.45), y1 - 8 * Math.sin(ang - 0.45)); ctx.lineTo(x1 - 8 * Math.cos(ang + 0.45), y1 - 8 * Math.sin(ang + 0.45)); ctx.closePath(); ctx.fill();
    };
    const e = ease(Math.min(ph * 1.6, 1));
    ctx.save();
    ctx.beginPath(); ctx.arc(ox, oy, 24, 0, Math.PI * 2); ctx.fillStyle = rgba(bg, 0.82); ctx.fill(); ctx.strokeStyle = rgba(fg, 0.5); ctx.lineWidth = 1; ctx.stroke();
    if (motion === 'pull') arrow(ox - 12 + e * 4, oy, ox - 12 + e * 4 + 6 + e * 16, oy);
    else if (motion === 'slide') { arrow(ox + 12 - e * 22, oy - 2, ox - 14, oy - 2, 0.35); arrow(ox + 12, oy - 2, ox + 12 - 8 - e * 16, oy - 2); }
    else if (motion === 'press') { arrow(ox, oy - 15, ox, oy - 15 + 8 + e * 14); ctx.fillStyle = rgba(fg, 1); ctx.fillRect(ox - 10, oy + 11, 20, 2.5); }
    else if (motion === 'pour') { arrow(ox, oy - 16, ox, oy - 16 + 8 + e * 12); ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 2; ctx.strokeRect(ox - 9, oy + 6, 18, 9); }
    else if (motion === 'swap') { const upPhase = ph < 0.5; const k = ease(upPhase ? ph * 2 : (ph - 0.5) * 2); if (upPhase) arrow(ox - 6, oy + 12, ox - 6, oy + 12 - 8 - k * 14); else arrow(ox + 6, oy - 12, ox + 6, oy - 12 + 8 + k * 14); ctx.strokeStyle = rgba(fg, 0.5); ctx.lineWidth = 1.5; ctx.strokeRect(ox - 12, oy + 14, 24, 3); }
    else if (motion === 'clicks') {
      const n = Math.min(3, Math.floor(ph * 4) + 1), a0 = -Math.PI * 0.75, a1 = a0 + (Math.PI * 1.4 * Math.min(ph * 1.3, 1));
      ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 2.4; ctx.beginPath(); ctx.arc(ox, oy, 13, a0, a1); ctx.stroke();
      const hx = ox + 13 * Math.cos(a1), hy = oy + 13 * Math.sin(a1);
      ctx.beginPath(); ctx.moveTo(hx, hy); ctx.lineTo(hx - 7 * Math.cos(a1 + 1.1), hy - 7 * Math.sin(a1 + 1.1)); ctx.lineTo(hx - 7 * Math.cos(a1 + 2.2), hy - 7 * Math.sin(a1 + 2.2)); ctx.closePath(); ctx.fillStyle = rgba(fg, 1); ctx.fill();
      for (let i = 0; i < 3; i++) { ctx.fillStyle = rgba(fg, i < n ? 1 : 0.25); ctx.fillRect(ox - 8 + i * 6.5, oy - 2, 3.5, 5); }
    } else if (motion === 'touch') { for (const off of [0, 0.5]) { const k = (ph + off) % 1; ctx.beginPath(); ctx.arc(ox, oy, 3 + k * 16, 0, Math.PI * 2); ctx.strokeStyle = rgba(fg, 1 - k); ctx.lineWidth = 2; ctx.stroke(); } ctx.beginPath(); ctx.arc(ox, oy, 3, 0, Math.PI * 2); ctx.fillStyle = rgba(fg, 1); ctx.fill(); }
    else { // look
      const k = 0.5 + 0.5 * Math.sin(ph * Math.PI * 2);
      ctx.strokeStyle = rgba(fg, 1); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(ox - 14, oy); ctx.quadraticCurveTo(ox, oy - 12, ox + 14, oy); ctx.quadraticCurveTo(ox, oy + 12, ox - 14, oy); ctx.stroke();
      ctx.beginPath(); ctx.arc(ox - 3 + k * 6, oy, 3.5, 0, Math.PI * 2); ctx.fillStyle = rgba(fg, 1); ctx.fill();
    }
    ctx.restore();
    const text = MOTION_LABEL[motion] || motion;
    this.label(text, ox, oy + 38, fg, bg);
  }
}
