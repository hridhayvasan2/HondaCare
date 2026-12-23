// HondaCare 3D — procedural isometric fuse tray + intact/blown fuse artwork.

const AMP_COLORS = [
  [5, '#c9a063'], [7.5, '#7a4a2a'], [10, '#d92d20'], [15, '#2f6fed'], [20, '#f2c230'], [25, '#e6e6e6'], [30, '#2e9e4f'],
  [40, '#f08a24'], [50, '#c8372d'], [60, '#2a5fc0'], [70, '#8a5a36'], [80, '#dcdcdc'], [100, '#7c4dbb'], [120, '#d86aa0'], [125, '#d86aa0'], [150, '#8f8f97'],
];
export function ampColor(amps) {
  let best = AMP_COLORS[0];
  for (const row of AMP_COLORS) if (Math.abs(row[0] - amps) < Math.abs(best[0] - amps)) best = row;
  return best[1];
}
export const fmtAmp = (a) => `${a}A`;
const STR = { safe: 'Caution: one exact-amp swap allowed.', stop: 'Mechanic only: look, do not pull.', footer: '{box} · {n} FUSES · ╲ = LOOK ONLY', box: { ENGINE_BAY: 'ENGINE BAY', CABIN_MICU: 'CABIN MICU' } };
/** Swap the tray wording when the app language changes. */
export function setTrayStrings(next) { Object.assign(STR, next); }

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
function hexToRgb(hex) {
  const n = parseInt(hex.trim().replace('#', ''), 16);
  return Number.isNaN(n) ? [250, 250, 250] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const shade = (c, k) => c.map((v) => Math.round(clamp(v * k, 0, 255)));
const COS = Math.cos(Math.PI / 6), SIN = Math.sin(Math.PI / 6);

export class FuseTray {
  constructor(canvas, opts = {}) {
    this.canvas = canvas; this.ctx = canvas.getContext('2d');
    this.opts = { hud: null, live: null, onHover: null, onSelect: null, ...opts };
    this.reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.box = null; this.slots = []; this.lift = new Map();
    this.hoverId = null; this.selectedId = null; this.targetId = null; this.cursorId = null;
    this.w = 0; this.h = 0; this.dpr = 1; this.raf = 0;
    this.colors = { fg: [250, 250, 250], bg: [9, 9, 11], card: [17, 17, 19], muted: [161, 161, 170] };
    this.setTheme();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas);
    this.bind();
    this.resize();
  }

  setTheme() {
    const cs = getComputedStyle(this.canvas);
    const read = (n, fb) => { const v = cs.getPropertyValue(n); return v && v.trim().startsWith('#') ? hexToRgb(v) : fb; };
    this.colors = { fg: read('--fg', [250, 250, 250]), bg: read('--bg', [9, 9, 11]), card: read('--card', [17, 17, 19]), muted: read('--muted', [161, 161, 170]) };
    this.invalidate();
  }

  setBox(box) {
    this.box = box; this.slots = box ? box.slots : [];
    this.lift = new Map(); this.hoverId = null; this.cursorId = null;
    if (!this.slots.some((s) => s.id === this.selectedId)) this.selectedId = null;
    this.layout(); this.invalidate();
  }

  setTarget(id) { this.targetId = id; this.invalidate(); }
  select(id) { this.selectedId = id; this.invalidate(); }

  /** CSS-pixel centre of a fuse's top face (tests + HUD placement). */
  screenPointOf(id) {
    const s = this.slots.find((x) => x.id === id);
    if (!s) return null;
    const g = this.fuseGeom(s, 0);
    return { x: (g.top[0][0] + g.top[2][0]) / 2, y: (g.top[0][1] + g.top[2][1]) / 2 };
  }

  debug() { return { box: this.box && this.box.boxType, slots: this.slots.length, hover: this.hoverId, selected: this.selectedId, target: this.targetId }; }

  // ---- projection
  layout() {
    if (!this.box || !this.w) return;
    const C = this.box.cols + 0.8, R = this.box.rows + 0.8;
    const spanX = (C + R) * COS, spanY = (C + R) * SIN + 1.3;
    this.u = Math.min((this.w - 24) / spanX, (this.h - 34) / spanY);
    this.ox = this.w / 2 - ((C - R) * COS * this.u) / 2;
    this.oy = (this.h - spanY * this.u) / 2 + 0.75 * this.u + 4;
  }

  pt(c, r, y = 0) { return [this.ox + (c - r) * COS * this.u, this.oy + (c + r) * SIN * this.u - y * this.u]; }

  fuseGeom(s, lift) {
    const big = s.amperage >= 40;
    const hc = big ? 0.4 : 0.36, hr = big ? 0.32 : 0.2, ht = big ? 0.5 : 0.56;
    const cc = s.gridCol + 0.5 + 0.4, rc = s.gridRow + 0.5 + 0.4;
    const y0 = lift, y1 = lift + ht;
    const top = [this.pt(cc - hc, rc - hr, y1), this.pt(cc + hc, rc - hr, y1), this.pt(cc + hc, rc + hr, y1), this.pt(cc - hc, rc + hr, y1)];
    const left = [top[3], top[2], this.pt(cc + hc, rc + hr, y0), this.pt(cc - hc, rc + hr, y0)];
    const right = [top[1], top[2], this.pt(cc + hc, rc + hr, y0), this.pt(cc + hc, rc - hr, y0)];
    return { top, left, right, base: this.pt(cc, rc, 0), big };
  }

  // ---- input
  bind() {
    const c = this.canvas;
    const pos = (e) => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    c.addEventListener('pointermove', (e) => { const [x, y] = pos(e); this.setHover(this.hit(x, y), x, y); });
    c.addEventListener('pointerleave', () => this.setHover(null));
    c.addEventListener('click', (e) => {
      const [x, y] = pos(e), s = this.hit(x, y);
      if (s) { this.cursorId = s.id; this.choose(s); }
    });
    c.addEventListener('keydown', (e) => {
      const moves = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
      if (moves[e.key]) {
        e.preventDefault(); e.stopPropagation();
        this.moveCursor(...moves[e.key]);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const s = this.slots.find((x) => x.id === this.cursorId);
        if (s) this.choose(s);
      }
    });
    c.addEventListener('focus', () => { if (this.cursorId == null && this.slots.length) this.moveCursor(0, 0); });
    c.addEventListener('blur', () => this.setHover(null));
  }

  moveCursor(dr, dc) {
    if (!this.slots.length) return;
    const cur = this.slots.find((x) => x.id === this.cursorId) || this.slots.find((x) => x.id === this.selectedId) || this.slots[0];
    let best = cur, bestScore = Infinity;
    if (dr || dc) {
      for (const s of this.slots) {
        const vr = s.gridRow - cur.gridRow, vc = s.gridCol - cur.gridCol;
        const along = vr * dr + vc * dc, across = Math.abs(vr * dc) + Math.abs(vc * dr);
        if (along <= 0) continue;
        const score = along + across * 3;
        if (score < bestScore) { bestScore = score; best = s; }
      }
    }
    this.cursorId = best.id;
    const p = this.screenPointOf(best.id);
    this.setHover(best, p.x, p.y);
  }

  choose(s) {
    this.selectedId = s.id; this.invalidate();
    if (this.opts.onSelect) this.opts.onSelect(s);
  }

  setHover(s, x, y) {
    const id = s ? s.id : null, hud = this.opts.hud;
    if (id !== this.hoverId) {
      this.hoverId = id; this.invalidate();
      if (this.opts.onHover) this.opts.onHover(s || null);
      if (this.opts.live && s) this.opts.live.textContent = `${s.code}, ${fmtAmp(s.amperage)}, ${s.circuitName}. ${s.diySafe ? STR.safe : STR.stop}`;
    }
    if (!hud) return;
    if (!s) { hud.hidden = true; return; }
    hud.textContent = `${s.code} · ${fmtAmp(s.amperage)} · ${s.circuitName}`;
    hud.hidden = false;
    const hw = hud.offsetWidth, hh = hud.offsetHeight;
    hud.style.left = `${clamp(x - hw / 2, 4, this.w - hw - 4)}px`;
    hud.style.top = `${clamp(y - hh - 22, 4, this.h - hh - 4)}px`;
  }

  hit(x, y) {
    if (!this.box) return null;
    const inside = (poly) => {
      let inp = false;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const [xi, yi] = poly[i], [xj, yj] = poly[j];
        if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inp = !inp;
      }
      return inp;
    };
    const order = this.slots.slice().sort((a, b) => (b.gridRow + b.gridCol) - (a.gridRow + a.gridCol));
    for (const s of order) {
      const g = this.fuseGeom(s, this.lift.get(s.id) || 0);
      if (inside(g.top) || inside(g.left) || inside(g.right)) return s;
    }
    return null;
  }

  // ---- frame
  resize() {
    const r = this.canvas.getBoundingClientRect();
    if (!r.width || !r.height) return;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.w = r.width; this.h = r.height;
    this.canvas.width = Math.round(r.width * this.dpr); this.canvas.height = Math.round(r.height * this.dpr);
    this.layout(); this.invalidate();
  }

  invalidate() { if (!this.raf) this.raf = requestAnimationFrame((t) => this.frame(t)); }

  frame(t) {
    this.raf = 0;
    if (!this.w || this.canvas.offsetParent === null) return;
    let again = false;
    for (const s of this.slots) {
      const want = s.id === this.selectedId ? 0.34 : s.id === this.hoverId ? 0.18 : 0;
      const cur = this.lift.get(s.id) || 0;
      const next = this.reduced ? want : cur + (want - cur) * 0.28;
      if (Math.abs(next - want) > 0.004) again = true;
      this.lift.set(s.id, Math.abs(next - want) > 0.004 ? next : want);
    }
    if (this.targetId != null && !this.reduced) again = true;
    this.draw(t);
    if (again) this.invalidate();
  }

  draw(t) {
    const ctx = this.ctx, { fg, bg, card, muted } = this.colors;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, this.w, this.h);
    if (!this.box) return;
    const poly = (pts, fill, stroke, lw = 1) => {
      ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); ctx.closePath();
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
    };
    ctx.lineJoin = 'round';
    const C = this.box.cols + 0.8, R = this.box.rows + 0.8, th = 0.45;
    // tray slab
    poly([this.pt(0, R, 0), this.pt(C, R, 0), this.pt(C, R, -th), this.pt(0, R, -th)], rgba(shade(card, 0.8), 1), rgba(fg, 0.9), 1.2);
    poly([this.pt(C, 0, 0), this.pt(C, R, 0), this.pt(C, R, -th), this.pt(C, 0, -th)], rgba(shade(card, 0.62), 1), rgba(fg, 0.9), 1.2);
    poly([this.pt(0, 0, 0), this.pt(C, 0, 0), this.pt(C, R, 0), this.pt(0, R, 0)], rgba(card, 1), rgba(fg, 0.9), 1.2);
    poly([this.pt(0.22, 0.22, 0), this.pt(C - 0.22, 0.22, 0), this.pt(C - 0.22, R - 0.22, 0), this.pt(0.22, R - 0.22, 0)], null, rgba(muted, 0.5), 1);
    // empty sockets
    const taken = new Set(this.slots.map((s) => `${s.gridRow}:${s.gridCol}`));
    for (let r = 0; r < this.box.rows; r++) for (let c = 0; c < this.box.cols; c++) {
      if (taken.has(`${r}:${c}`)) continue;
      const cc = c + 0.9, rc = r + 0.9;
      poly([this.pt(cc - 0.3, rc - 0.16), this.pt(cc + 0.3, rc - 0.16), this.pt(cc + 0.3, rc + 0.16), this.pt(cc - 0.3, rc + 0.16)], rgba(bg, 0.7), rgba(muted, 0.45), 1);
    }
    // fuses, back to front
    const order = this.slots.slice().sort((a, b) => (a.gridRow + a.gridCol) - (b.gridRow + b.gridCol));
    for (const s of order) {
      const lift = this.lift.get(s.id) || 0, g = this.fuseGeom(s, lift), col = hexToRgb(ampColor(s.amperage));
      const active = s.id === this.hoverId || s.id === this.selectedId, target = s.id === this.targetId;
      if (target) {
        const k = this.reduced ? 0.4 : (t % 1300) / 1300;
        for (const off of [0, 0.5]) {
          const kk = (k + off) % 1, rr = (0.5 + kk * 0.7) * this.u;
          ctx.beginPath(); ctx.ellipse(g.base[0], g.base[1], rr * 1.25, rr * 0.72, 0, 0, Math.PI * 2);
          ctx.strokeStyle = rgba(fg, 1 - kk); ctx.lineWidth = 2; ctx.stroke();
        }
      }
      if (lift > 0.01) { // socket left behind
        const b0 = this.fuseGeom(s, 0);
        poly([b0.left[3], b0.left[2], b0.right[3], this.pt(s.gridCol + 0.9 - (g.big ? 0.4 : 0.36), s.gridRow + 0.9 - (g.big ? 0.32 : 0.2), 0)], rgba(bg, 0.85), rgba(muted, 0.6), 1);
        ctx.strokeStyle = rgba([190, 192, 198], 0.9); ctx.lineWidth = 2;
        for (const f of [0.3, 0.7]) { // metal blades
          const a = [g.left[3][0] + (g.left[2][0] - g.left[3][0]) * f, g.left[3][1] + (g.left[2][1] - g.left[3][1]) * f];
          ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(a[0], a[1] + lift * this.u * 0.8); ctx.stroke();
        }
      }
      const edge = active || target ? rgba(fg, 1) : rgba(shade(col, 0.4), 0.9), lw = active ? 2 : 1;
      poly(g.left, rgba(shade(col, 0.74), 1), edge, lw);
      poly(g.right, rgba(shade(col, 0.5), 1), edge, lw);
      poly(g.top, rgba(col, 1), edge, lw);
      const m = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
      ctx.strokeStyle = rgba(shade(col, 0.45), 0.9); ctx.lineWidth = 1.5; // test points
      const p1 = m(m(g.top[0], g.top[1], 0.25), m(g.top[3], g.top[2], 0.25), 0.5), p2 = m(m(g.top[0], g.top[1], 0.75), m(g.top[3], g.top[2], 0.75), 0.5);
      ctx.beginPath(); ctx.moveTo(p1[0] - 1.5, p1[1]); ctx.lineTo(p1[0] + 1.5, p1[1]); ctx.moveTo(p2[0] - 1.5, p2[1]); ctx.lineTo(p2[0] + 1.5, p2[1]); ctx.stroke();
      if (!s.diySafe) { // lock bar: look only
        ctx.strokeStyle = rgba(shade(col, 0.3), 0.85); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(g.top[0][0], g.top[0][1]); ctx.lineTo(g.top[2][0], g.top[2][1]); ctx.stroke();
      }
      if (s.id === this.cursorId && document.activeElement === this.canvas) {
        ctx.setLineDash([3, 3]); poly(g.top.map((p) => [p[0], p[1] - 4]), null, rgba(fg, 1), 1.5); ctx.setLineDash([]);
      }
    }
    ctx.fillStyle = rgba(muted, 1); ctx.font = '600 10px ui-monospace, Menlo, Consolas, monospace'; ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.fillText(STR.footer.replace('{box}', STR.box[this.box.boxType] || this.box.boxType).replace('{n}', this.slots.length), 8, this.h - 8);
  }
}

// ---------------------------------------------------------------- comparator artwork

const NS = 'http://www.w3.org/2000/svg';
function el(tag, attrs, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.append(n);
  return n;
}

/** Blade-fuse drawing with an intact or melted U-wire. Real amp colour is kept: it is how you match the spare. */
export function fuseSvg(amps, blown, ariaLabel) {
  const color = ampColor(amps), dark = rgba(shade(hexToRgb(color), 0.45), 1);
  const svg = el('svg', { viewBox: '0 0 120 136', role: 'img', 'aria-label': ariaLabel || (blown ? `Blown ${amps} amp fuse: the wire bridge is melted through` : `Intact ${amps} amp fuse: one unbroken U-shaped wire`) });
  for (const x of [28, 78]) el('rect', { x, y: 70, width: 14, height: 58, fill: '#b9bcc4', stroke: '#5c5f66', 'stroke-width': 1.5 }, svg);
  el('path', { d: 'M12 22 Q12 10 24 10 H96 Q108 10 108 22 V70 Q108 80 98 80 H22 Q12 80 12 70 Z', fill: color, 'fill-opacity': 0.5, stroke: dark, 'stroke-width': 2 }, svg);
  const label = el('text', { x: 60, y: 28, 'text-anchor': 'middle', 'font-family': 'ui-monospace, Menlo, Consolas, monospace', 'font-size': 15, 'font-weight': 700, fill: '#0b0b0d' }, svg);
  label.textContent = String(amps);
  const wire = (d) => { el('path', { d, fill: 'none', stroke: '#2a2a2f', 'stroke-width': 7.5, 'stroke-linecap': 'round' }, svg); el('path', { d, fill: 'none', stroke: '#eeeef2', 'stroke-width': 4, 'stroke-linecap': 'round' }, svg); };
  if (!blown) {
    wire('M35 76 V56 Q35 40 60 40 Q85 40 85 56 V76');
  } else {
    el('ellipse', { cx: 60, cy: 44, rx: 24, ry: 13, fill: '#151517', 'fill-opacity': 0.6 }, svg);
    wire('M35 76 V58 Q35 47 44 44');
    wire('M85 76 V58 Q85 47 76 44');
    for (const cx of [46, 74]) el('circle', { cx, cy: 43.5, r: 5, fill: '#3b3b41', stroke: '#eeeef2', 'stroke-width': 1.2 }, svg);
    el('path', { d: 'M54 36 l4 6 l-5 3 l6 7', fill: 'none', stroke: '#eeeef2', 'stroke-width': 1.6, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, svg);
  }
  return svg;
}
