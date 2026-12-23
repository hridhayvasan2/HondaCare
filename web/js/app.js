// HondaCare 3D — application shell: sequential vehicle lock, five-page wizard, guide mode.
import { Viewer3D, setViewerStrings } from './viewer3d.js';
import { FuseTray, fuseSvg, fmtAmp, setTrayStrings } from './fusebox3d.js';
import { LANGS, t, currentLang, initialLang, saveLang, loadLang, applyStatic, localiseVehicle, localiseTriage } from './i18n.js';

const YEAR_MIN = 1996, YEAR_MAX = 2026;
const TIER = {
  DIY_NOW: { cls: 'sev-safe', glyph: '✓' },
  TEMP_GET_HOME: { cls: 'sev-caution', glyph: '!' },
  MECHANIC_ONLY: { cls: 'sev-stop', glyph: '✕' },
};
const TIER_RANK = ['DIY_NOW', 'TEMP_GET_HOME', 'MECHANIC_ONLY'];
const MOTIONS = ['pull', 'clicks', 'swap', 'press', 'touch', 'slide', 'look', 'pour'];
const EXTERIOR_PARTS = new Set(['hood_catch', 'charge_port', 'gas_cap', 'headlights', 'wipers', 'tires']);
const GUIDE_SITUATION = { lights: 'warning_light', stops: 'stopped', hood: 'under_hood' };

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const put = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k != null && k !== false));
const tierLabel = (tier) => t(`tier.${tier}.label`);
const tierBadge = (tier) => h('span', { class: `tier ${TIER[tier].cls}`, title: tierLabel(tier) }, h('span', { class: 'g', 'aria-hidden': 'true' }, TIER[tier].glyph), t(`tier.${tier}.short`));
const stricter = (a, b) => (TIER_RANK.indexOf(a) >= TIER_RANK.indexOf(b) ? a : b);
const upper = (s) => String(s).toLocaleUpperCase(currentLang());

const state = {
  year: null, modelSlug: null, variantId: null, driveSide: 'LHD',
  rawVehicle: null, rawTriage: null, vehicle: null, triage: null,
  mode: 'fix', page: 1,
  situation: null, option: null, sequence: null, stepIndex: 0,
  checks: new Map(), outcome: null,
  view: '3d', boxType: 'ENGINE_BAY', slotId: null, blown: false, exploredPart: null,
  guideTab: 'lights', req: 0, status: null, modelCount: 0, showing: 'home', catalog: null,
};
let viewer = null, preview = null, tray = null, baseTriage = null;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---------------------------------------------------------------- api
async function api(path, params = {}) {
  const url = new URL(path, window.location.origin);
  for (const [k, v] of Object.entries(params)) if (v != null && v !== '') url.searchParams.set(k, v);
  let res;
  try { res = await fetch(url); } catch { throw new Error(t('err.network')); }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error((data && data.error) || t('err.server', { status: res.status }));
  return data;
}
function showError(message) { const el = $('#appError'); el.textContent = message; el.hidden = false; }
function clearError() { $('#appError').hidden = true; }

// ---------------------------------------------------------------- language
function syncEngineStrings() {
  setViewerStrings({
    motion: Object.fromEntries(MOTIONS.map((m) => [m, t(`motion.${m}`)])),
    tier: Object.fromEntries(TIER_RANK.map((k) => [k, t(`hud.tier.${k}`)])),
    click: t('hud.click'), front: t('view.front'),
  });
  setTrayStrings({ safe: t('tray.live.safe'), stop: t('tray.live.stop'), footer: t('tray.footer'),
    box: { ENGINE_BAY: t('tray.box.ENGINE_BAY'), CABIN_MICU: t('tray.box.CABIN_MICU') } });
}

async function setLanguage(code, { save = true } = {}) {
  try {
    await loadLang(code);
    if (currentLang() !== 'en' && !baseTriage) baseTriage = await api('/api/triage');
  } catch {
    await loadLang('en');
    showError(t('err.lang'));
  }
  if (save) saveLang(currentLang());
  $('#langSelect').value = currentLang();
  applyStatic();
  syncEngineStrings();
  relocalise();
}

/** Re-render everything the scripts wrote, in the current language, without losing progress. */
function relocalise() {
  renderThemeControls();
  renderHome();
  renderStatus();
  renderSoundToggle();
  const first = $('#modelSelect option'); if (first && first.value === '') first.textContent = t('opt.model');
  if (!state.rawVehicle) {
    $('#vehicleBadgeText').textContent = t('badge.none');
    $('#previewCap').textContent = t('preview.capEmpty');
    setCadence(null);
    if (viewer) viewer.invalidate();
    return;
  }
  state.vehicle = localiseVehicle(state.rawVehicle);
  state.triage = localiseTriage(state.rawTriage, baseTriage);
  if (state.option) { state.option = refreshOption(); state.sequence = buildSequence(state.option); }
  renderLockPanel();
  const scene = { shell: state.vehicle.shell, hotspots: state.vehicle.hotspots, driveSide: state.vehicle.driveSide, powertrain: state.vehicle.variant.powertrain };
  preview.setVehicle(scene); viewer.setVehicle(scene);
  renderCurrent();
  if (tray) tray.invalidate();
}

// ---------------------------------------------------------------- vehicle lock (page 1)
const vehicleName = () => (state.vehicle ? `${state.vehicle.year} ${state.vehicle.model.name}` : 'Honda');

function setStatus(key, vars) { state.status = key ? { key, vars } : null; renderStatus(); }
function renderStatus() { $('#lockStatus').textContent = state.status ? t(state.status.key, state.status.vars) : ''; }

// ---------------------------------------------------------------- menu (slide-in panel holding every destination and setting)
function renderMenu() {
  const locked = !state.vehicle, showing = state.showing || 'home';
  $('#menuCar').dataset.locked = String(locked);
  $('#menuCarName').textContent = $('#vehicleBadgeText').textContent;
  $('#menuCarBtn').textContent = t(locked ? 'menu.pick' : 'menu.change');
  $('#menuLock').hidden = !locked;
  $('#menuHandoffCount').textContent = String(state.checks.size);
  $$('#menuNav .menu-item').forEach((b) => {
    const kind = b.dataset.menu;
    b.disabled = locked && ((kind === 'page' && b.dataset.goto !== '1') || ['guide', 'search', 'handoff'].includes(kind));
    const here = (kind === 'home' && showing === 'home') || (kind === 'page' && Number(b.dataset.goto) === showing) || (kind === 'guide' && showing === 'guide' && b.dataset.goto === state.guideTab);
    if (here) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
}
function openMenu() {
  renderMenu();
  $('#menuDialog').showModal();
  $('#menuBtn').setAttribute('aria-expanded', 'true');
  $('#menuDialog .menu-scroll').scrollTop = 0;
  const here = $('#menuNav [aria-current="page"]'); // keep the "you are here" row in view on short screens
  if (here) here.scrollIntoView({ block: 'nearest' });
}
function menuGo(b) {
  const kind = b.dataset.menu;
  $('#menuDialog').close();
  $('#menuBtn').setAttribute('aria-expanded', 'false'); // the dialog's own close event arrives a moment later; don't leave the state stale meanwhile
  if (kind === 'home') goPage('home');
  else if (kind === 'page') goPage(Number(b.dataset.goto));
  else if (kind === 'guide') { state.mode = 'guide'; state.guideTab = b.dataset.goto; goPage('guide'); }
  else if (kind === 'search') openSearch();
  else if (kind === 'handoff') openHandoff();
  else if (kind === 'credits') $('#creditsDialog').showModal();
  else if (kind === 'download') openDownload();
}

function setLocked(locked) {
  for (const id of ['guideBtn', 'handoffBtn', 'searchBtn']) $(`#${id}`).disabled = locked;
  $$('#wizard button').forEach((b) => { if (b.dataset.page !== '1') b.disabled = locked; });
  $('#vehicleBadge').dataset.locked = String(locked);
}

function resetProgress({ keepChecks = false } = {}) {
  state.situation = null; state.option = null; state.sequence = null; state.stepIndex = 0;
  state.outcome = null; state.exploredPart = null; state.slotId = null; state.blown = false;
  if (!keepChecks) state.checks.clear();
  updateHandoffCount();
}

function resetVehicle({ keepModels = false } = {}) {
  state.req++;
  state.modelSlug = null; state.variantId = null; state.driveSide = 'LHD';
  state.rawVehicle = null; state.rawTriage = null; state.vehicle = null; state.triage = null; state.mode = 'fix';
  resetProgress();
  for (const id of ['modelField', 'variantField', 'driveSideField', 'genSummary', 'pathCards']) $(`#${id}`).hidden = true;
  if (!keepModels) put($('#modelSelect'), h('option', { value: '' }, t('opt.model')));
  put($('#variantSelect'));
  $$('#driveSideSeg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.side === 'LHD')));
  $('#vehicleBadgeText').textContent = t('badge.none');
  $('#hvChip').hidden = true;
  $('#previewEmpty').hidden = false;
  $('#previewCap').textContent = t('preview.capEmpty');
  setLocked(true);
  if (preview) preview.clearVehicle();
  if (viewer) viewer.clearVehicle();
  if (tray) tray.setBox(null);
}

async function onYearChange() {
  const year = Number($('#yearSelect').value) || null;
  resetVehicle(); clearError();
  state.year = year;
  if (!year) { setStatus('status.step1'); return; }
  const req = state.req;
  setStatus('status.loadingModels', { year });
  try {
    const data = await api('/api/models', { year });
    if (req !== state.req) return;
    put($('#modelSelect'), h('option', { value: '' }, t('opt.model')), ...data.models.map((m) => h('option', { value: m.slug }, m.name)));
    $('#modelField').hidden = false;
    state.modelCount = data.models.length;
    setStatus('status.step2', { count: data.models.length, year });
  } catch (err) {
    if (req !== state.req) return;
    setStatus(null); showError(err.message);
  }
}

async function onModelChange() {
  const slug = $('#modelSelect').value;
  const year = state.year;
  resetVehicle({ keepModels: true });
  state.year = year; state.modelSlug = slug || null;
  $('#modelField').hidden = false;
  if (!slug) { setStatus('status.chooseModel'); return; }
  await loadVehicle();
}

async function loadVehicle({ keepProgress = false } = {}) {
  const req = ++state.req;
  clearError();
  setStatus('status.loadingVehicle');
  try {
    const vehicle = await api('/api/vehicle', { model: state.modelSlug, year: state.year, variantId: state.variantId, driveSide: state.driveSide });
    const triage = await api('/api/triage', { powertrain: vehicle.variant.powertrain, pushStart: vehicle.variant.hasPushStart ? 1 : 0 });
    if (req !== state.req) return;
    applyVehicle(vehicle, triage, keepProgress);
  } catch (err) {
    if (req !== state.req) return;
    setStatus(null); showError(err.message);
  }
}

function applyVehicle(rawVehicle, rawTriage, keepProgress) {
  state.rawVehicle = rawVehicle; state.rawTriage = rawTriage;
  state.vehicle = localiseVehicle(rawVehicle); state.triage = localiseTriage(rawTriage, baseTriage);
  state.variantId = rawVehicle.variant.id;
  if (!keepProgress) resetProgress();
  else if (state.option) { // steering side changed: rebuild text for the new side
    state.option = refreshOption();
    state.sequence = buildSequence(state.option);
    state.stepIndex = Math.min(state.stepIndex, state.sequence ? state.sequence.steps.length - 1 : 0);
  }
  const vehicle = state.vehicle;
  for (const id of ['variantField', 'driveSideField', 'genSummary', 'pathCards']) $(`#${id}`).hidden = false;
  $('#previewEmpty').hidden = true;
  setLocked(false);
  renderLockPanel();
  const scene = { shell: vehicle.shell, hotspots: vehicle.hotspots, driveSide: vehicle.driveSide, powertrain: vehicle.variant.powertrain };
  preview.setVehicle(scene);
  viewer.setVehicle(scene);
  if (!vehicle.fuseBoxes.some((b) => b.boxType === state.boxType)) state.boxType = vehicle.fuseBoxes[0].boxType;
  renderCurrent();
}

/** Everything on page 1 and in the header that describes the locked vehicle. */
function renderLockPanel() {
  const vehicle = state.vehicle;
  if (!vehicle) return;
  const { variant, generation: gen, safety } = vehicle;
  put($('#variantSelect'), ...vehicle.variants.map((v) => h('option', { value: v.id, selected: v.id === variant.id }, v.name)));
  $('#variantSelect').value = String(variant.id);
  $$('#driveSideSeg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.side === vehicle.driveSide)));
  const body = t(`body.${variant.bodyStyle}`), power = t(`power.${variant.powertrain}`);
  put($('#genSummary'),
    h('div', { class: 'gen-line' }, h('span', { class: 'gen-name' }, `${vehicle.model.name} · ${gen.name}`),
      h('span', { class: 'gen-meta mono' }, `${gen.genCode} · ${gen.yearStart}–${gen.yearEnd}`)),
    h('p', { class: 'gen-notes' }, gen.notes),
    h('p', { class: 'gen-meta mono' }, `${body} · ${power} · ${t(variant.hasPushStart ? 'start.push' : 'start.key')} · ${t(`gen.driver.${vehicle.driverSide}`)}`),
    safety.hvGuard && h('div', { class: 'hv-guard', id: 'hvGuard' }, h('strong', {}, `✕ ${safety.hvBadge}`), h('p', {}, safety.hvWarning),
      safety.isFullEv && h('p', { class: 'hidden-items mono', id: 'hiddenItems' }, t('gen.hidden', { list: safety.hiddenPartNames.join(', ') }))),
  );
  $('#vehicleBadgeText').textContent = `${vehicleName()} · ${power} · ${vehicle.driveSide}`;
  $('#hvChip').hidden = !safety.hvGuard;
  $('#hvChip').textContent = safety.hvBadge || ''; $('#hvChip').title = safety.hvBadge || ''; $('#vehicleBadgeText').title = $('#vehicleBadgeText').textContent; // full text on hover when a narrow window shortens them
  $('#pathQuestion').textContent = t('path.question', { vehicle: vehicleName() });
  setStatus('status.locked', { vehicle: vehicleName(), gen: gen.genCode });
  $('#previewCap').textContent = t('preview.cap', { vehicle: vehicleName(), body, length: vehicle.shell.length.toFixed(2), side: vehicle.driveSide });
}

// ---------------------------------------------------------------- navigation
/** Front-page coverage line, filled from the live model catalogue. */
function renderHome() {
  const el = $('#homeStat');
  el.hidden = !state.catalog;
  if (state.catalog) el.textContent = t('home.stat', { ...state.catalog, langs: LANGS.length });
}

function goPage(page, { focus = true } = {}) {
  if (page !== 1 && page !== 'home' && !state.vehicle) return;
  if (typeof page === 'number') state.page = page;
  const target = page === 'guide' ? 'guidePage' : page === 'home' ? 'homePage' : `page${page}`;
  $$('.page').forEach((sec) => { sec.hidden = sec.id !== target; });
  $$('#wizard button').forEach((b) => {
    if (page !== 'guide' && Number(b.dataset.page) === page) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current');
    b.dataset.passed = String(typeof page === 'number' && Number(b.dataset.page) < page); // steps behind you get a progress bar
  });
  $('#guideBtn').setAttribute('aria-pressed', String(page === 'guide'));
  if (page !== 3) stopCadence();
  state.showing = page;
  renderCurrent();
  window.scrollTo(0, 0);
  if (focus) { const title = $(`#${target} h1`); if (title) title.focus({ preventScroll: true }); }
}

function renderCurrent() {
  if (!state.vehicle) return;
  const p = state.showing || 1;
  if (p === 2) renderPage2();
  else if (p === 3) renderPage3();
  else if (p === 4) renderWorkspace();
  else if (p === 5) renderPage5();
  else if (p === 'guide') renderGuide();
}

// ---------------------------------------------------------------- page 2
function renderPage2() {
  put($('#situationCards'), ...state.triage.situations.map((s, i) => h('button', {
    type: 'button', class: `situation${s.priority ? ' priority' : ''}`, 'data-situation': s.id,
    onclick: () => { state.mode = 'fix'; state.situation = s.id; state.option = null; state.sequence = null; state.stepIndex = 0; state.outcome = null; goPage(3); },
  },
  h('span', { class: 's-num mono' }, String(i + 1).padStart(2, '0')),
  h('span', { class: 's-title' }, s.title),
  h('span', { class: 's-arrow', 'aria-hidden': 'true' }, '→'),
  s.priority && h('span', { class: 's-flag' }, t('p2.flag')),
  h('span', { class: 's-blurb' }, s.blurb))));
}

// ---------------------------------------------------------------- options, sequences, verdicts
function normalise(item) {
  return { id: item.id, title: item.title || item.name, detail: item.detail || item.meaning, lamp: item.lamp, abbr: item.abbr, action: item.action,
    tier: item.tier, sequenceId: item.sequenceId, partId: item.partId, driveLimit: item.driveLimit, pattern: item.pattern, loop: item.loop, sound: item.sound };
}
function optionsFor(situationId) {
  const sit = state.triage.situations.find((s) => s.id === situationId);
  if (!sit) return [];
  const list = sit.source === 'startMatcher' ? state.triage.startMatcher.options : state.triage[sit.source];
  return (list || []).map(normalise);
}

/** One decoded Maintenance Minder item (label is A, B or 1-7) for the current vehicle and language. */
function minderItem(label) {
  const mm = state.triage.maintenanceMinder, item = mm.main[label] || mm.sub[label];
  if (!item) return null;
  const isEv = state.vehicle.safety.isFullEv;
  const title = isEv && item.evTitle ? item.evTitle : item.title;
  const partId = isEv && item.evPartId ? item.evPartId : item.partId;
  return { na: isEv && !!item.ice && !item.evTitle, title, detail: item.detail, partId,
    option: { id: `minder_${label}`, minderLabel: label, title: t('minder.title', { label, title }), detail: item.detail, tier: mm.tier, sequenceId: mm.sequenceId, partId } };
}

/** The selected option again, in the current language and for the current vehicle. */
function refreshOption() {
  const o = state.option;
  if (!o) return null;
  if (o.minderLabel) { const m = minderItem(o.minderLabel); return m ? m.option : o; }
  return optionsFor(state.situation).find((x) => x.id === o.id) || o;
}

function findFuse(match) {
  for (const box of state.vehicle.fuseBoxes) {
    const slot = box.slots.find((s) => s.diySafe && (s.circuitNameEn || s.circuitName).toLowerCase().includes(match));
    if (slot) return { slot, box };
  }
  return null;
}

function buildSequence(option) {
  const base = option && state.triage.solveSequences[option.sequenceId];
  if (!base) return null;
  const have = new Set(state.vehicle.hotspots.map((p) => p.id));
  const fuse = base.fuse ? findFuse(base.fuse.match) : null;
  const fill = (text) => text
    .replaceAll('{driverSide}', t(`side.${state.vehicle.driverSide}`))
    .replaceAll('{fuseAmp}', fuse ? fmtAmp(fuse.slot.amperage) : t('fill.fuseAmp'))
    .replaceAll('{fuse}', fuse ? `${fuse.slot.code} · ${fmtAmp(fuse.slot.amperage)} (${fuse.slot.circuitName})` : t('fill.fuse'));
  const steps = base.steps.map((st) => {
    let part = st.part;
    if (option.partId && part === base.partId) part = option.partId;
    if (!have.has(part)) part = have.has(option.partId) ? option.partId : null;
    return { title: fill(st.t), text: fill(st.d), part, motion: st.motion, fuse: !!st.fuse };
  });
  return {
    id: base.id, title: base.title, tier: stricter(base.tier, option.tier), verdict: fill(base.verdict),
    driveLimit: option.driveLimit || base.driveLimit || null, stopIf: base.stopIf || null,
    fuse, hasSwap: base.steps.some((s) => s.motion === 'swap'), steps,
  };
}

function verdictRows(seq) {
  const rows = [];
  if (seq.driveLimit) rows.push([t('row.driveLimit'), seq.driveLimit]);
  if (seq.stopIf) rows.push([t('row.stopIf'), seq.stopIf]);
  if (seq.hasSwap) rows.push([t('row.fuseRule'), state.triage.fuseSwapWarning]);
  if (state.vehicle.safety.hvGuard) rows.push([state.vehicle.safety.hvBadge, state.vehicle.safety.hvWarning]);
  return rows;
}

function fillVerdict(el, { tier, kicker, title, text, rows = [], mini = false }) {
  el.className = `verdict ${TIER[tier].cls}${mini ? ' verdict-mini' : ''}`;
  el.dataset.tier = tier;
  put(el,
    h('div', { class: 'verdict-head' }, tierBadge(tier), h('span', { class: 'verdict-kicker' }, kicker)),
    h('p', { class: 'verdict-title' }, title),
    h('p', { class: 'verdict-text' }, text),
    rows.length > 0 && h('dl', { class: 'verdict-rows' }, rows.map(([k, v]) => h('div', { class: 'vrow' }, h('dt', {}, k), h('dd', {}, v)))),
  );
}

// ---------------------------------------------------------------- page 3
function renderPage3() {
  renderNearby();
  const sit = state.triage.situations.find((s) => s.id === state.situation);
  const list = $('#optionList'), box = $('#verdictBox');
  $('#p3Empty').hidden = !!sit;
  $('#matcher').hidden = !sit || sit.source !== 'startMatcher';
  if (!sit) {
    $('#p3Title').textContent = t('p3.title'); $('#p3Lede').textContent = t('p3.lede');
    put(list); box.className = 'verdict pending'; put(box, h('p', {}, t('p3.none')));
    $('#open3d').disabled = true; $('#openText').disabled = true;
    return;
  }
  $('#p3Title').textContent = sit.title;
  $('#p3Lede').textContent = t('p3.ledeFor', { prompt: sit.prompt, vehicle: vehicleName() });
  if (sit.source === 'startMatcher') {
    $('#matcherIntro').textContent = state.triage.startMatcher.intro;
    setCadence(state.option && state.option.pattern ? state.option : null);
  }
  const options = optionsFor(sit.id);
  put(list, ...options.map((o) => h('button', {
    type: 'button', role: 'radio', class: `option ${TIER[o.tier].cls}`, 'data-option': o.id,
    'aria-checked': String(!!state.option && state.option.id === o.id),
    onclick: () => chooseOption(o),
  },
  h('span', { class: 'o-title' }, o.title), tierBadge(o.tier),
  o.lamp && h('span', { class: 'o-lamp mono' }, `${o.abbr} · ${t('lamp.suffix', { lamp: o.lamp })}`),
  h('span', { class: 'o-detail' }, o.detail))));
  renderVerdictBox();
}

function chooseOption(o) {
  state.option = o; state.sequence = buildSequence(o); state.stepIndex = 0; state.outcome = null; state.exploredPart = null;
  state.slotId = null; state.blown = false;
  $$('#optionList .option').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.option === o.id)));
  if (o.pattern) setCadence(o);
  renderVerdictBox();
}

function renderVerdictBox() {
  const box = $('#verdictBox'), seq = state.sequence;
  const ready = !!(state.option && seq);
  $('#open3d').disabled = !ready; $('#openText').disabled = !ready;
  renderNearby();
  if (!ready) {
    box.className = 'verdict pending'; delete box.dataset.tier;
    put(box, h('span', { class: 'verdict-kicker' }, t('verdict.kicker')), h('p', {}, t('verdict.pending')));
    return;
  }
  fillVerdict(box, { tier: seq.tier, kicker: t('verdict.kicker'), title: tierLabel(seq.tier), text: seq.verdict, rows: verdictRows(seq) });
}

// ---- sound / behaviour matcher
let cadenceTimer = 0, audioCtx = null, soundOn = false;
function stopCadence() { clearInterval(cadenceTimer); cadenceTimer = 0; }
function setCadence(opt) {
  stopCadence();
  const strip = $('#cadenceStrip'), lamp = $('#cadenceLamp'), label = $('#cadenceLabel'), N = 32;
  lamp.classList.remove('on');
  if (!opt) { put(strip, ...Array.from({ length: N }, () => h('i'))); label.textContent = t('cad.pick'); return; }
  const hits = new Set(opt.pattern.map((ms) => Math.min(N - 1, Math.round((ms / opt.loop) * N))));
  const cells = Array.from({ length: N }, (_, i) => h('i', { class: hits.has(i) ? 'hit' : null }));
  put(strip, ...cells);
  const secs = (opt.loop / 1000).toFixed(1), n = opt.pattern.length;
  label.textContent = `${upper(opt.title)} · ${n === 0 ? t('cad.none') : n === 1 ? t('cad.pulse1', { s: secs }) : t('cad.pulses', { n, s: secs })}`;
  if (reducedMotion) return;
  let i = 0;
  const tick = () => {
    cells.forEach((c, k) => c.classList.toggle('now', k === i));
    if (hits.has(i)) { lamp.classList.add('on'); setTimeout(() => lamp.classList.remove('on'), 70); if (soundOn) playClick(opt.sound); }
    i = (i + 1) % N;
  };
  tick();
  cadenceTimer = setInterval(tick, opt.loop / N);
}
function playClick(kind) {
  if (!audioCtx || kind === 'none') return;
  const now = audioCtx.currentTime, osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
  const cfg = kind === 'clunk' ? ['triangle', 120, 55, 0.11, 0.3] : kind === 'chime' ? ['sine', 880, 880, 0.14, 0.12] : ['square', 1500, 900, 0.022, 0.07];
  osc.type = cfg[0]; osc.frequency.setValueAtTime(cfg[1], now); osc.frequency.exponentialRampToValueAtTime(cfg[2], now + cfg[3]);
  gain.gain.setValueAtTime(cfg[4], now); gain.gain.exponentialRampToValueAtTime(0.0001, now + cfg[3]);
  osc.connect(gain).connect(audioCtx.destination); osc.start(now); osc.stop(now + cfg[3] + 0.02);
}
function renderSoundToggle() {
  $('#soundToggle').setAttribute('aria-pressed', String(soundOn));
  $('#soundToggle').textContent = t(soundOn ? 'sound.on' : 'sound.off');
}
function toggleSound() {
  soundOn = !soundOn;
  if (soundOn && !audioCtx) { const AC = window.AudioContext || window.webkitAudioContext; if (AC) audioCtx = new AC(); else soundOn = false; }
  if (audioCtx && soundOn && audioCtx.state === 'suspended') audioCtx.resume();
  renderSoundToggle();
}

// ---------------------------------------------------------------- page 4 workspace
const partById = (id) => state.vehicle.hotspots.find((p) => p.id === id);
const currentBox = () => state.vehicle.fuseBoxes.find((b) => b.boxType === state.boxType) || state.vehicle.fuseBoxes[0];
const currentStep = () => (state.sequence ? state.sequence.steps[state.stepIndex] : null);

function openWorkspace(view) {
  state.view = view; state.exploredPart = null; state.outcome = null;
  goPage(4);
}

function setView(view) {
  state.view = view;
  $('#workspace').dataset.view = view;
  $('#view3d').setAttribute('aria-pressed', String(view === '3d'));
  $('#viewText').setAttribute('aria-pressed', String(view === 'text'));
  $('#textPanel').hidden = view !== 'text';
  $('#fuseGrid2d').hidden = view !== 'text';
  if (view === '3d') { viewer.resize(); tray.resize(); }
}

function setCutaway(pct) {
  const v = Math.max(0, Math.min(100, Math.round(pct)));
  $('#cutaway').value = String(v); $('#cutawayValue').textContent = `${v}%`;
  $$('#cutPresets button').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.cut) === v)));
  viewer.setCutaway(v / 100);
}

function renderWorkspace() {
  const seq = state.sequence;
  $('#p4Title').textContent = seq ? seq.title : t('p4.free', { vehicle: vehicleName() });
  $('#backToGuide').hidden = state.mode !== 'guide';
  setView(state.view);
  const mini = $('#verdictMini');
  if (seq) fillVerdict(mini, { tier: seq.tier, kicker: state.option.title, title: tierLabel(seq.tier), text: seq.verdict, mini: true });
  else { mini.className = 'verdict verdict-mini pending'; delete mini.dataset.tier; put(mini, h('span', { class: 'verdict-kicker' }, t('free.kicker')), h('p', {}, t('free.text'))); }
  $('#solvedCard').hidden = !seq;
  $('#solvedQuestion').textContent = t(seq && seq.tier === 'MECHANIC_ONLY' ? 'solved.qStop' : 'solved.q');
  renderPartBar();
  renderStep();
  renderTextSteps();
  renderNearby();
}

function renderStep() {
  const seq = state.sequence, step = currentStep();
  const check = $('#stepCheck'), meta = $('#stepMeta');
  if (!seq) {
    $('#stepCounter').textContent = t('step.counter', { i: 0, n: 0 });
    $('#stepTitle').textContent = t('step.noneTitle');
    $('#stepText').textContent = t('step.noneText');
    put(meta); check.hidden = true; $('#stepPrev').disabled = true; $('#stepNext').disabled = true;
    tray.setTarget(null);
    if (state.exploredPart) viewer.focusPart(state.exploredPart, {}); else viewer.clearFocus();
    renderFusePanel(); renderPartInfo();
    return;
  }
  const n = seq.steps.length, i = state.stepIndex, key = `${seq.id}:${i}`;
  $('#stepCounter').textContent = t('step.counter', { i: i + 1, n });
  $('#stepTitle').textContent = step.title;
  $('#stepText').textContent = step.text;
  const part = step.part && partById(step.part);
  put(meta,
    part && tierBadge(part.tier), part && h('span', { class: 'motion-tag' }, part.name),
    step.motion && h('span', { class: 'motion-tag' }, `↗ ${t(`motion.${step.motion}`)}`),
    step.motion === 'swap' && h('p', { class: 'step-warning', id: 'stepFuseWarning' }, state.triage.fuseSwapWarning),
  );
  check.hidden = false;
  const done = state.checks.has(key);
  check.setAttribute('aria-pressed', String(done));
  check.textContent = t(done ? 'step.done' : 'step.mark');
  $('#stepPrev').disabled = i === 0; $('#stepNext').disabled = i === n - 1;

  if (step.fuse && seq.fuse) {
    state.boxType = seq.fuse.box.boxType;
    if (state.slotId == null || !currentBox().slots.some((s) => s.id === state.slotId)) state.slotId = seq.fuse.slot.id;
  }
  renderFusePanel();
  tray.setTarget(step.fuse && seq.fuse ? seq.fuse.slot.id : null);

  const focusId = state.exploredPart || step.part;
  if (focusId && partById(focusId)) {
    if (!EXTERIOR_PARTS.has(focusId) && Number($('#cutaway').value) < 40) setCutaway(60);
    viewer.focusPart(focusId, state.exploredPart ? {} : { motion: step.motion });
  } else viewer.clearFocus();
  renderPartInfo();
  $$('#partBar .chip').forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.part === focusId)));
  $$('#textSteps li').forEach((li, k) => { if (k === i) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current'); });
}

function gotoStep(delta) {
  if (!state.sequence) return;
  const next = state.stepIndex + delta;
  if (next < 0 || next >= state.sequence.steps.length) return;
  state.stepIndex = next; state.exploredPart = null;
  renderStep(); renderTextSteps();
}

function toggleCheck() {
  const seq = state.sequence; if (!seq) return;
  const key = `${seq.id}:${state.stepIndex}`;
  if (state.checks.has(key)) state.checks.delete(key);
  else state.checks.set(key, { seqId: seq.id, index: state.stepIndex });
  updateHandoffCount(); renderStep(); renderTextSteps();
}

function updateHandoffCount() {
  const n = state.checks.size;
  $('#handoffCount').textContent = String(n);
  $('#menuCount').textContent = String(n); $('#menuCount').hidden = n === 0; // phones have no header button, so the Menu button carries the count
}

function renderTextSteps() {
  const seq = state.sequence, list = $('#textSteps'), info = $('#textBoxInfo');
  if (!seq) put(list, h('li', {}, h('span', { class: 'ts-num' }, '–'), h('span', { class: 'ts-title' }, t('step.noneTitle')), h('span', { class: 'ts-text' }, t('ts.noneText'))));
  else put(list, ...seq.steps.map((st, i) => h('li', { 'aria-current': i === state.stepIndex ? 'step' : null },
    h('span', { class: 'ts-num' }, `${i + 1}/${seq.steps.length}`), h('span', { class: 'ts-title' }, st.title), h('span', { class: 'ts-text' }, st.text),
    st.motion === 'swap' && h('span', { class: 'ts-text' }, h('em', {}, state.triage.fuseSwapWarning)),
    state.checks.has(`${seq.id}:${i}`) && h('span', { class: 'ts-done' }, t('ts.done')))));
  const box = currentBox();
  put(info, h('h3', {}, t('box.where', { title: box.title })), h('p', { class: 'fuse-loc' }, box.location),
    h('h3', {}, t('box.how')), h('ol', { class: 'access-list' }, box.accessSteps.map((s) => h('li', {}, s))));
}

// ---- free explore
function renderPartBar() {
  const parts = state.vehicle.hotspots;
  $('#exploreCount').textContent = t('explore.count', { n: parts.length, power: upper(t(`power.${state.vehicle.variant.powertrain}`)) });
  put($('#partBar'), ...parts.map((p) => h('button', {
    type: 'button', class: `chip ${TIER[p.tier].cls}`, 'data-part': p.id, 'aria-pressed': 'false', onclick: () => inspectPart(p.id),
  }, h('span', { class: 'g', 'aria-hidden': 'true' }, TIER[p.tier].glyph), p.name)));
}

function inspectPart(id, { fromCanvas = false } = {}) {
  if (!partById(id)) return;
  state.exploredPart = id;
  if (id === 'cabin_fuse') state.boxType = 'CABIN_MICU';
  if (id === 'engine_fuse') state.boxType = 'ENGINE_BAY';
  if (!EXTERIOR_PARTS.has(id) && Number($('#cutaway').value) < 40) setCutaway(60);
  viewer.focusPart(id, { glide: !fromCanvas });
  renderFusePanel(); renderPartInfo();
  $$('#partBar .chip').forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.part === id)));
}

function renderPartInfo() {
  const id = state.exploredPart || (currentStep() && currentStep().part);
  const p = id && partById(id), el = $('#partInfo');
  if (!p) { put(el); return; }
  put(el, h('div', { class: 'pi-head' }, h('span', { class: 'pi-name' }, p.name), tierBadge(p.tier),
    state.exploredPart && state.sequence && h('button', { type: 'button', class: 'btn btn-small', onclick: () => { state.exploredPart = null; renderStep(); } }, t('part.back'))),
  h('p', {}, p.blurb),
  state.vehicle.safety.hvGuard && p.tier === 'MECHANIC_ONLY' && p.id.startsWith('hv_') && h('p', {}, h('em', {}, `${state.vehicle.safety.hvBadge}: `), t('part.hv')));
}

// ---- fuse tray
function renderFusePanel() {
  const box = currentBox();
  $$('#fuseTabs button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.box === box.boxType)));
  put($('#fuseLocation'), h('em', {}, `${box.title}. `), box.location);
  if (tray.box !== box) tray.setBox(box);
  if (!box.slots.some((s) => s.id === state.slotId)) state.slotId = null;
  tray.select(state.slotId);
  const target = state.sequence && state.sequence.fuse && currentStep() && currentStep().fuse ? state.sequence.fuse.slot.id : null;
  const grid = $('#fuseGrid2d');
  grid.style.gridTemplateColumns = `repeat(${box.cols}, minmax(0, 1fr))`;
  const cells = [];
  for (let r = 0; r < box.rows; r++) for (let c = 0; c < box.cols; c++) {
    const s = box.slots.find((x) => x.gridRow === r && x.gridCol === c);
    cells.push(s ? h('button', {
      type: 'button', class: `fuse-cell ${TIER[s.tier].cls}${s.id === target ? ' target' : ''}`, 'data-slot': s.id, 'aria-pressed': String(s.id === state.slotId),
      'aria-label': `${s.code}, ${fmtAmp(s.amperage)}, ${s.circuitName}`, title: s.circuitName,
      onclick: () => selectSlot(s), onmouseenter: () => hoverSlot(s), onmouseleave: () => hoverSlot(null), onfocus: () => hoverSlot(s), onblur: () => hoverSlot(null),
    }, s.code, h('span', {}, fmtAmp(s.amperage))) : h('div', { class: 'fuse-void', 'aria-hidden': 'true' }));
  }
  put(grid, ...cells);
  renderComparator();
}

function hoverSlot(s) { viewer.highlightZone(s ? s.zone : null, s ? `${s.code} · ${s.circuitName}` : null); }

function selectSlot(s) {
  state.slotId = s.id; state.blown = false;
  tray.select(s.id);
  $$('#fuseGrid2d .fuse-cell').forEach((c) => c.setAttribute('aria-pressed', String(Number(c.dataset.slot) === s.id)));
  renderComparator();
}

function renderComparator() {
  const el = $('#comparator'), box = currentBox();
  const s = box.slots.find((x) => x.id === state.slotId);
  if (!s) { el.hidden = true; put(el); return; }
  el.hidden = false;
  el.className = `comparator ${TIER[s.tier].cls}`;
  el.dataset.state = state.blown ? 'blown' : 'intact';
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': t('cmp.condition') },
    h('button', { type: 'button', id: 'cmpIntact', 'aria-pressed': String(!state.blown), onclick: () => { state.blown = false; renderComparator(); } }, t('cmp.intact')),
    h('button', { type: 'button', id: 'cmpBlown', 'aria-pressed': String(state.blown), onclick: () => { state.blown = true; renderComparator(); } }, t('cmp.blown')));
  put(el,
    h('div', { class: 'cmp-head' }, h('div', {}, h('p', { class: 'cmp-code mono' }, `${s.code} · ${fmtAmp(s.amperage)}`), h('p', { class: 'cmp-name' }, s.circuitName)), tierBadge(s.tier)),
    h('div', { class: 'cmp-body' },
      h('div', { class: 'cmp-art', id: 'cmpArt' }, fuseSvg(s.amperage, state.blown, t(state.blown ? 'fuse.svg.blown' : 'fuse.svg.intact', { amps: s.amperage }))),
      h('div', { class: 'cmp-side' }, seg, h('p', { class: 'cmp-caption' }, t(state.blown ? 'cmp.capBlown' : 'cmp.capIntact')))),
    s.diySafe
      ? h('p', { class: 'cmp-warning sev-caution', id: 'cmpWarning' }, `${state.triage.fuseSwapWarning} ${t('cmp.slotTakes', { amp: fmtAmp(s.amperage) })}`)
      : h('p', { class: 'cmp-warning sev-stop', id: 'cmpWarning' }, `${t('cmp.lookOnly')} ${s.notes}`),
  );
}

// ---------------------------------------------------------------- page 5 + handoff
function outcomeSummary() {
  const seq = state.sequence;
  const pick = (tier, group, statusKey = 'status', vars) => ({ tier, title: t(`out.${group}.title`), text: t(`out.${group}.text`, vars), status: t(`out.${group}.${statusKey}`) });
  if (!seq) return pick('TEMP_GET_HOME', 'none');
  if (seq.tier === 'MECHANIC_ONLY') {
    return { tier: 'MECHANIC_ONLY', title: t('out.stop.title'),
      text: t(state.outcome === 'solved' ? 'out.stop.textSolved' : 'out.stop.text'),
      status: t(state.outcome === 'solved' ? 'out.stop.statusSolved' : state.outcome === 'unsolved' ? 'out.stop.statusUnsolved' : 'out.stop.statusPending') };
  }
  if (state.outcome === 'solved') return seq.tier === 'DIY_NOW' ? pick('DIY_NOW', 'diy') : pick('TEMP_GET_HOME', 'temp', 'status', { limit: seq.driveLimit || '' });
  if (state.outcome === 'unsolved') return pick('MECHANIC_ONLY', 'unsolved');
  return pick(seq.tier, 'pending');
}

function buildReport() {
  const v = state.vehicle, seq = state.sequence, out = outcomeSummary(), now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
  const sit = state.triage.situations.find((s) => s.id === state.situation);
  const labels = ['yearModel', 'generation', 'powertrain', 'side', 'hv', 'situation', 'detail', 'tier', 'verdict', 'driveLimit', 'stopIf', 'fuseChecked', 'position', 'map'];
  const W = Math.max(...labels.map((k) => t(`rep.${k}`).length));
  const row = (k, value) => `  ${t(`rep.${k}`).padEnd(W)} : ${value}`;
  const lines = [
    t('rep.title'), `${t('rep.generated').padEnd(W + 2)} : ${stamp} ${t('rep.local')}`, '----------------------------------------',
    t('rep.vehicle'),
    row('yearModel', `${v.year} Honda ${v.model.name}`),
    row('generation', `${v.generation.name} (${v.generation.genCode}), ${v.generation.yearStart}-${v.generation.yearEnd}`),
    row('powertrain', `${v.variant.powertrain} · ${v.variant.name}`),
    row('side', `${v.driveSide} (${t(`gen.driver.${v.driverSide}`)})`),
    row('hv', v.safety.hvGuard ? t('rep.hvYes') : t('rep.no')),
    ...(nearby.pos ? ['', t('rep.location'), row('position', `${coordText(nearby.pos)} (±${nearby.pos.acc} m) · ${clock(nearby.pos.time)}`), row('map', mapsPoint(nearby.pos))] : []),
    '', t('rep.symptom'),
    row('situation', sit ? sit.title : state.mode === 'guide' ? t('rep.guide') : t('rep.notSelected')),
    row('detail', state.option ? state.option.title : t('rep.notSelected')),
    '', t('rep.boundary'),
  ];
  if (seq) {
    lines.push(row('tier', `${seq.tier} (${tierLabel(seq.tier)})`), row('verdict', seq.verdict));
    if (seq.driveLimit) lines.push(row('driveLimit', seq.driveLimit));
    if (seq.stopIf) lines.push(row('stopIf', seq.stopIf));
    if (seq.fuse) lines.push(row('fuseChecked', `${seq.fuse.slot.code} · ${fmtAmp(seq.fuse.slot.amperage)} · ${seq.fuse.slot.circuitName} (${seq.fuse.box.title}; ${t('rep.fuseNote')})`));
  } else lines.push(row('tier', t('rep.na')));
  const mine = seq ? seq.steps.filter((_, i) => state.checks.has(`${seq.id}:${i}`)).length : 0;
  lines.push('', t('rep.checks', { n: state.checks.size }));
  if (seq) {
    lines.push(`  ${t('rep.stepsDone', { title: seq.title, done: mine, total: seq.steps.length })}`);
    seq.steps.forEach((st, i) => lines.push(`    [${state.checks.has(`${seq.id}:${i}`) ? 'x' : ' '}] ${i + 1}. ${st.title}`));
  }
  const others = [...state.checks.values()].filter((c) => !seq || c.seqId !== seq.id);
  if (others.length) {
    lines.push(`  ${t('rep.earlier')}`);
    for (const c of others) {
      const s = state.triage.solveSequences[c.seqId], st = s && s.steps[c.index];
      lines.push(`    [x] ${s ? s.title : c.seqId}: ${c.index + 1}. ${st ? st.t : ''}`);
    }
  }
  if (!seq && !others.length) lines.push(`  ${t('rep.noneYet')}`);
  lines.push('', t('rep.status'), `  ${out.status}`, '----------------------------------------', t('rep.foot'));
  return lines.join('\n');
}

function renderPage5() {
  const out = outcomeSummary(), seq = state.sequence;
  fillVerdict($('#outcome'), { tier: out.tier, kicker: t('out.kicker'), title: out.title, text: out.text,
    rows: seq ? [[t('out.row.symptom'), state.option.title], [t('out.row.checks'), t('out.row.checksVal', { n: state.checks.size })], ...verdictRows(seq)] : [] });
  $('#outcome').dataset.outcome = state.outcome || 'pending';
  $('#reportText').value = buildReport();
  $('#copyStatus').textContent = '';
  renderNearby();
}

async function copyText(text, field, statusEl) {
  let ok = false;
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); ok = true; } } catch { ok = false; }
  if (!ok) { field.focus(); field.select(); try { ok = document.execCommand('copy'); } catch { ok = false; } }
  statusEl.textContent = t(ok ? 'copy.ok' : 'copy.fail');
}

// ---------------------------------------------------------------- download the project as a ZIP
const ZIP_PATH = 'download/hondacare-3d.zip';
async function openDownload() {
  $('#downloadLink').value = new URL(ZIP_PATH, location.href).href;
  $('#downloadCopyStatus').textContent = '';
  $('#downloadFrameNote').hidden = !framed;            // a preview frame usually blocks downloads: say so, and offer the link to copy
  $('#downloadFile').textContent = 'hondacare-3d.zip';
  $('#downloadGet').hidden = false; $('#downloadMissing').hidden = true;
  $('#downloadDialog').showModal();
  try { // show the size, and notice a copy of the site that has not had its ZIP built
    const res = await fetch(ZIP_PATH, { method: 'HEAD', cache: 'no-store' }), size = Number(res.headers.get('content-length')) || 0;
    if (!res.ok) { $('#downloadGet').hidden = true; $('#downloadMissing').hidden = false; }
    else if (size) $('#downloadFile').textContent = `hondacare-3d.zip · ${Math.round(size / 1024)} KB`;
  } catch { /* offline: the button is still there to try */ }
}

function openHandoff() {
  $('#handoffText').value = buildReport(); $('#handoffCopyStatus').textContent = '';
  $('#handoffDialog').showModal();
}

// ---------------------------------------------------------------- help nearby (location + Honda service places)
// Nothing here runs until the driver presses the button. The exact position never leaves the page on its own;
// the place search sends only a box built from the position rounded to two decimals (about 1 km).
const NOMINATIM = 'https://nominatim.openstreetmap.org/search';
const NEARBY_STAGES_KM = [8, 30, 120];
const NEARBY_HOSTS = ['nearby3', 'nearby4', 'nearby5'];
const nearby = { loc: 'idle', search: 'idle', pos: null, places: [], km: 0, key: null, run: 0, locRun: 0, lastCall: 0, link: null };

const haversineKm = (a, b) => {
  const rad = Math.PI / 180, dLat = (b.lat - a.lat) * rad, dLon = (b.lon - a.lon) * rad;
  const x = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(x));
};
const fmtKm = (km) => { const f = (v) => (v < 100 ? v.toFixed(1) : String(Math.round(v))); return `${f(km)} km · ${f(km * 0.621371)} mi`; };
const clock = (ts) => { const d = new Date(ts); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const coordText = (p) => `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
const mapsPoint = (p) => `https://www.google.com/maps?q=${p.lat.toFixed(5)},${p.lon.toFixed(5)}`;
// Google Maps link text: spaces as +, commas left readable (Honda+service+center instead of Honda%20service%20center).
// Characters that are not safe in a web address (accents, other scripts, &, #) still have to stay percent-encoded.
const mapsText = (s) => encodeURIComponent(s).replace(/%20/g, '+').replace(/%2C/gi, ',');
const mapsSearch = (query) => (nearby.pos
  ? `https://www.google.com/maps/search/${mapsText(query)}/@${nearby.pos.lat.toFixed(4)},${nearby.pos.lon.toFixed(4)},12z`
  : `https://www.google.com/maps/search/${mapsText(`${query} near me`)}`);
const announceNearby = (text) => { $('#nearbyLive').textContent = text; };

// Inside a preview frame a Google Maps link cannot work: Google refuses to load in a tab opened from a sandboxed
// frame (the click gives an error tab or nothing). The links stay normal links, and the address is also offered as text to copy.
const framed = (() => { try { return window.self !== window.top; } catch { return true; } })();
function noteFrameLink(href) {
  nearby.link = href;
  const field = $('#nbFrameLink');
  if (!field) return;
  field.value = href; $('#nbFrameStatus').textContent = '';
  $('#nbFrame').scrollIntoView({ block: 'nearest', behavior: reducedMotion ? 'auto' : 'smooth' });
}

/** Which page's panel should be showing right now: only when a tow or a mechanic is part of the answer. */
function nearbyHostId() {
  const seq = state.sequence, p = state.showing;
  if (!seq || !state.option || ![3, 4, 5].includes(p)) return null;
  if (p === 3 && !state.situation) return null;
  const tier = p === 5 ? outcomeSummary().tier : seq.tier;
  return tier === 'DIY_NOW' ? null : `nearby${p}`;
}

function locateUser() {
  if (nearby.loc === 'locating') return; // already asking; the button stays focusable instead of being disabled
  if (!('geolocation' in navigator) || !window.isSecureContext) { nearby.loc = 'unsupported'; announceNearby(t('nb.err.unsupported')); renderNearby(); return; }
  const run = ++nearby.locRun;
  nearby.loc = 'locating'; announceNearby(t('nb.locating')); renderNearby();
  const fail = (kind) => { if (run !== nearby.locRun) return; clearTimeout(timer); nearby.locRun++; nearby.loc = kind; announceNearby(t(`nb.err.${kind}`)); renderNearby(); };
  const timer = setTimeout(() => fail('timeout'), 20000);
  navigator.geolocation.getCurrentPosition((p) => {
    if (run !== nearby.locRun) return;
    clearTimeout(timer);
    nearby.pos = { lat: p.coords.latitude, lon: p.coords.longitude, acc: Math.max(1, Math.round(p.coords.accuracy || 0)), time: Date.now() };
    nearby.loc = 'ok'; nearby.link = null;
    refreshReport();
    searchNearby();
  }, (err) => fail(err && err.code === 1 ? 'denied' : err && err.code === 3 ? 'timeout' : 'unavailable'),
  { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
}

/** One OpenStreetMap (Nominatim) search for "Honda" inside a box of +-km around the rounded position. */
async function fetchPlaces(lat, lon, km) {
  const wait = nearby.lastCall + 1100 - Date.now(); // the public service allows one request per second
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  nearby.lastCall = Date.now();
  const dLat = km / 111.2, dLon = km / (111.2 * Math.max(0.2, Math.cos(lat * Math.PI / 180)));
  const clampLat = (v) => Math.max(-89.9, Math.min(89.9, v)), clampLon = (v) => Math.max(-180, Math.min(180, v));
  const box = [clampLon(lon - dLon), clampLat(lat + dLat), clampLon(lon + dLon), clampLat(lat - dLat)].map((v) => v.toFixed(3)).join(',');
  const url = new URL(NOMINATIM);
  for (const [k, v] of Object.entries({ q: 'Honda', format: 'jsonv2', limit: 40, bounded: 1, extratags: 1, layer: 'poi', 'accept-language': currentLang(), viewbox: box })) url.searchParams.set(k, v);
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 15000);
  try {
    const res = await fetch(url, { signal: ctl.signal });
    const data = res.ok ? await res.json() : null;
    if (!Array.isArray(data)) throw new Error('search unavailable');
    return data;
  } finally { clearTimeout(timer); }
}

/** Map-data rows are untrusted text: keep car dealers and car repair shops only, and cap every field. */
function toPlace(e) {
  if (!e || e.category !== 'shop' || !['car', 'car_repair'].includes(e.type)) return null;
  const lat = Number(e.lat), lon = Number(e.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  const x = e.extratags || {};
  const parts = String(e.display_name || '').split(', ');
  if (e.name && parts[0] === e.name) parts.shift();
  const phone = String(x.phone || x['contact:phone'] || x['contact:mobile'] || '').split(/[;,]/)[0].trim().slice(0, 30);
  const tel = phone.replace(/[^\d+]/g, '');
  const ok = tel.replace(/\D/g, '').length >= 5;
  return { name: String(e.name || x.brand || 'Honda').slice(0, 80), kinds: [e.type], lat, lon, addr: parts.slice(0, 4).join(', ').slice(0, 140),
    phone: ok ? phone : '', tel: ok ? tel : '', hours: String(x.opening_hours || '').slice(0, 80) };
}

function mergePlaces(list, more) {
  for (const p of more) {
    const dup = list.find((q) => q.name.toLowerCase() === p.name.toLowerCase() && haversineKm(q, p) < 0.3);
    if (!dup) { list.push(p); continue; }
    if (!dup.phone && p.phone) { dup.phone = p.phone; dup.tel = p.tel; }
    if (!dup.hours) dup.hours = p.hours;
    if (!dup.addr) dup.addr = p.addr;
    for (const k of p.kinds) if (!dup.kinds.includes(k)) dup.kinds.push(k);
  }
}

async function searchNearby({ force = false } = {}) {
  const pos = nearby.pos;
  if (!pos) return;
  const qLat = Number(pos.lat.toFixed(2)), qLon = Number(pos.lon.toFixed(2)), key = `${qLat},${qLon}`;
  const rank = (list) => list.map((p) => ({ ...p, kinds: [...p.kinds].sort(), km: haversineKm(pos, p) })).sort((a, b) => a.km - b.km).slice(0, 5);
  if (!force && nearby.search === 'done' && nearby.key === key) { nearby.places = rank(nearby.places); renderNearby(); return; }
  const run = ++nearby.run, found = [];
  nearby.search = 'searching'; nearby.places = [];
  try {
    for (const km of NEARBY_STAGES_KM) {
      nearby.km = km; announceNearby(t('nb.searching', { km })); renderNearby();
      const rows = await fetchPlaces(qLat, qLon, km);
      if (run !== nearby.run) return;
      mergePlaces(found, rows.map(toPlace).filter(Boolean));
      if (found.length >= 3) break;
    }
    nearby.places = rank(found); nearby.key = key; nearby.search = 'done';
    announceNearby(found.length ? t('nb.found', { n: nearby.places.length, km: nearby.km }) : t('nb.empty', { km: nearby.km }));
  } catch {
    if (run !== nearby.run) return;
    nearby.search = 'failed'; announceNearby(t('nb.failed'));
  }
  renderNearby();
  // The driver just pressed the button: bring the answer into view (the side column scrolls on its own on wide screens).
  const host = nearbyHostId();
  if (host) $(`#${host}`).scrollIntoView({ block: 'start', behavior: reducedMotion ? 'auto' : 'smooth' });
}

function refreshReport() { if (state.showing === 5 && state.vehicle) $('#reportText').value = buildReport(); }

function renderNearby() {
  const hostId = nearbyHostId();
  for (const id of NEARBY_HOSTS) if (id !== hostId) { const other = $(`#${id}`); other.hidden = true; put(other); }
  if (!hostId) return;
  const el = $(`#${hostId}`), focusId = el.contains(document.activeElement) ? (document.activeElement.id || 'nbTitle') : null;
  const { pos, loc, search, places } = nearby, busy = loc === 'locating';
  const link = (href, text, cls) => h('a', { href, target: '_blank', rel: 'noopener noreferrer', class: cls || null, onclick: framed ? () => noteFrameLink(href) : null }, text);
  const item = (p) => h('li', { class: 'nb-item' },
    h('div', { class: 'nb-item-head' }, h('span', { class: 'nb-name' }, p.name), h('span', { class: 'nb-dist mono' }, fmtKm(p.km))),
    h('p', { class: 'nb-kind' }, p.kinds.map((k) => t(`nb.kind.${k}`)).join(' · ')),
    p.addr && h('p', { class: 'nb-addr' }, p.addr),
    p.hours && h('p', { class: 'nb-small mono' }, t('nb.hours', { hours: p.hours })),
    !p.phone && h('p', { class: 'nb-small nb-nophone' }, t('nb.nophone')),
    h('div', { class: 'nb-actions' },
      p.phone ? h('a', { class: 'btn primary btn-small nb-call', href: `tel:${p.tel}` }, t('nb.call', { phone: p.phone }))
        : link(`https://www.google.com/maps/search/?api=1&query=${mapsText(`${p.name} ${p.addr}`.trim())}`, t('nb.findphone'), 'btn btn-small nb-findphone'),
      link(`https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lon}`, t('nb.directions'), 'btn btn-small nb-directions')));
  el.hidden = false; el.dataset.loc = loc; el.dataset.search = search;
  put(el,
    h('h2', { id: 'nbTitle', tabindex: '-1' }, t('nb.title')),
    h('p', { class: 'nb-emergency' }, t('nb.emergency')),
    !pos && h('p', { class: 'nb-intro' }, t('nb.intro')),
    pos && h('div', { class: 'nb-pos' },
      h('label', { class: 'verdict-kicker', for: 'nbCoords' }, t('nb.pos.kicker')),
      h('input', { id: 'nbCoords', class: 'mono', type: 'text', readonly: true, value: coordText(pos), 'aria-label': t('nb.pos.label') }),
      h('p', { class: 'nb-small mono', id: 'nbAcc' }, t('nb.pos.acc', { m: pos.acc, time: clock(pos.time) })),
      pos.acc > 1000 && h('p', { class: 'nb-msg', id: 'nbLow' }, t('nb.pos.low')),
      h('p', {}, t('nb.pos.say')),
      h('div', { class: 'nb-actions' },
        h('button', { type: 'button', class: 'btn btn-small', id: 'nbCopy', onclick: () => copyText(coordText(pos), $('#nbCoords'), $('#nbCopyStatus')) }, t('nb.pos.copy')),
        link(mapsPoint(pos), t('nb.pos.map'), 'btn btn-small'),
        h('span', { class: 'mono copy-status', id: 'nbCopyStatus', role: 'status' }))),
    h('button', { type: 'button', class: `btn${pos ? '' : ' primary'} nb-locate`, id: 'nbLocate', 'aria-disabled': busy ? 'true' : null, onclick: locateUser }, t(busy ? 'nb.locating' : pos ? 'nb.relocate' : 'nb.locate')),
    ['denied', 'unavailable', 'timeout', 'unsupported'].includes(loc) && h('p', { class: 'nb-msg', id: 'nbError' }, t(`nb.err.${loc}`)),
    search === 'searching' && h('p', { class: 'nb-small mono', id: 'nbSearching' }, t('nb.searching', { km: nearby.km })),
    search === 'failed' && h('div', { class: 'nb-msg', id: 'nbFailed' }, h('p', {}, t('nb.failed')),
      h('button', { type: 'button', class: 'btn btn-small', id: 'nbRetry', onclick: () => searchNearby({ force: true }) }, t('nb.retry'))),
    search === 'done' && !places.length && h('p', { class: 'nb-msg', id: 'nbEmpty' }, t('nb.empty', { km: nearby.km })),
    search === 'done' && places.length > 0 && h('p', { class: 'sr-group' }, t('nb.results', { n: places.length })),
    search === 'done' && places.length > 0 && h('ol', { class: 'nb-list', id: 'nbList' }, places.map(item)),
    h('div', { class: 'nb-links' }, link(mapsSearch('Honda service center'), t('nb.link.honda')), link(mapsSearch('tow truck'), t('nb.link.tow'))),
    framed && h('div', { class: 'nb-msg nb-frame', id: 'nbFrame' },
      h('p', {}, t('nb.frame.note')),
      h('label', { class: 'verdict-kicker', for: 'nbFrameLink' }, t('nb.frame.label')),
      h('input', { id: 'nbFrameLink', class: 'mono', type: 'text', readonly: true, value: nearby.link || mapsSearch('Honda service center') }),
      h('div', { class: 'nb-actions' },
        h('button', { type: 'button', class: 'btn btn-small', id: 'nbFrameCopy', onclick: () => copyText($('#nbFrameLink').value, $('#nbFrameLink'), $('#nbFrameStatus')) }, t('nb.frame.copy')),
        h('span', { class: 'mono copy-status', id: 'nbFrameStatus', role: 'status' }))),
    search === 'done' && places.length > 0 && h('p', { class: 'nb-small', id: 'nbSource' }, t('nb.source')),
    h('p', { class: 'nb-small', id: 'nbPrivacy' }, t('nb.privacy')),
  );
  if (focusId) { const target = $(`#${focusId}`, el); (target && !target.disabled ? target : $('#nbTitle', el)).focus({ preventScroll: true }); }
}

// ---------------------------------------------------------------- car safety guide
const openLabel = () => t('guide.open', { model: state.vehicle.model.name });

function guideEntry(kind, item) {
  const o = normalise(item), seq = state.triage.solveSequences[o.sequenceId];
  const open = h('button', { type: 'button', class: 'btn btn-small guide-open', 'data-kind': kind, 'data-id': o.id, onclick: () => openItem(GUIDE_SITUATION[kind], o, 'guide') }, openLabel());
  if (kind === 'lights') {
    return h('article', { class: `entry ${TIER[o.tier].cls}`, 'data-entry': o.id },
      h('div', { class: 'lamp-tile', 'aria-hidden': 'true' }, o.abbr), h('h3', { class: 'entry-title' }, o.title), h('p', { class: 'entry-lamp mono' }, t('lamp.suffix', { lamp: o.lamp })),
      h('div', { class: 'entry-body' }, h('p', { class: 'mean' }, o.detail), h('p', {}, o.action)),
      h('div', { class: 'entry-foot' }, tierBadge(o.tier), open));
  }
  return h('article', { class: `entry plain ${TIER[o.tier].cls}`, 'data-entry': o.id },
    h('h3', { class: 'entry-title' }, o.title),
    h('div', { class: 'entry-body' }, h('p', { class: 'mean' }, o.detail), seq && h('p', {}, seq.verdict)),
    h('div', { class: 'entry-foot' }, tierBadge(o.tier), open));
}

function renderGuide() {
  const tr = state.triage;
  $('#guideLede').textContent = t('guide.lede', { vehicle: vehicleName() });
  put($('#tab-lights'), h('div', { class: 'annunciator' }, tr.warningLights.map((l) => guideEntry('lights', l))));
  put($('#tab-stops'), h('div', { class: 'annunciator' }, tr.stopCauses.map((c) => guideEntry('stops', c))));
  put($('#tab-hood'), h('div', { class: 'annunciator' }, tr.underHoodChecks.map((c) => guideEntry('hood', c))));
  $('#minderHint').textContent = tr.maintenanceMinder.intro;
  setGuideTab(state.guideTab, false);
  renderMinder();
}

function setGuideTab(tab, focus) {
  state.guideTab = tab;
  $$('#guideTabs [role="tab"]').forEach((b) => {
    const on = b.dataset.tab === tab;
    b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1;
    if (on && focus) b.focus();
  });
  $$('.tab-panel').forEach((p) => { p.hidden = p.id !== `tab-${tab}`; });
}

function renderMinder() {
  const mm = state.triage.maintenanceMinder, out = $('#minderOutput');
  const code = $('#minderInput').value.toUpperCase().replace(/[\s\-·.]/g, '');
  const isEv = state.vehicle.safety.isFullEv;
  if (!code) { put(out, h('p', { class: 'minder-msg' }, t('minder.wait')), isEv && h('p', { class: 'minder-msg' }, mm.evNote)); return; }
  if (!mm.main[code[0]]) { put(out, h('p', { class: 'minder-msg', id: 'minderError' }, t('minder.badMain', { ch: code[0] }))); return; }
  const subs = [...new Set(code.slice(1).split(''))];
  const bad = subs.filter((ch) => !mm.sub[ch]);
  const row = (label) => {
    const m = minderItem(label);
    return h('div', { class: `minder-row ${m.na ? 'na' : TIER[mm.tier].cls}`, 'data-code': label },
      h('span', { class: 'minder-code' }, label), h('h3', {}, m.title),
      h('p', {}, m.na ? t('minder.na') : m.detail),
      !m.na && partById(m.partId) && h('button', { type: 'button', class: 'btn btn-small guide-open', onclick: () => openItem(null, m.option, 'guide') }, openLabel()));
  };
  const rows = [row(code[0]), ...subs.filter((ch) => mm.sub[ch]).sort().map(row)];
  if (bad.length) rows.push(h('p', { class: 'minder-msg', id: 'minderError' }, t('minder.ignored', { chars: bad.join('') })));
  rows.push(h('p', { class: 'minder-msg' }, h('span', {}, tierBadge(mm.tier)), ` ${t('minder.reminder')}`));
  if (isEv) rows.push(h('p', { class: 'minder-msg' }, mm.evNote));
  put(out, ...rows);
}

/** Jump straight to page 4 with a sequence loaded and the camera on the part involved. */
function openItem(situationId, option, mode) {
  state.mode = mode; state.situation = situationId; state.option = option; state.sequence = buildSequence(option);
  state.stepIndex = 0; state.outcome = null; state.view = '3d';
  state.exploredPart = null; state.slotId = null; state.blown = false;
  goPage(4);
  if (option.partId && partById(option.partId)) inspectPart(option.partId);
}

// ---------------------------------------------------------------- quick search
let searchTimer = 0, searchReq = 0;
function openSearch() {
  $('#searchScope').textContent = t('search.scope', { vehicle: upper(vehicleName()), gen: state.vehicle.generation.genCode });
  $('#searchInput').value = ''; put($('#searchResults'), h('p', { class: 'sr-empty' }, t('search.hint')));
  $('#searchDialog').showModal(); $('#searchInput').focus();
}

/** Server results (English index) shown in the current language, plus matches on the translated names. */
function mergeSearch(res, q) {
  const slots = new Map(), boxes = new Map();
  for (const box of state.vehicle.fuseBoxes) for (const s of box.slots) { slots.set(s.id, s); boxes.set(s.id, box); }
  const fuseRow = (s) => ({ slotId: s.id, code: s.code, circuitName: s.circuitName, amperage: s.amperage, tier: s.tier, boxType: boxes.get(s.id).boxType, boxTitle: boxes.get(s.id).title });
  const fuses = res.fuses.filter((f) => slots.has(f.slotId)).map((f) => fuseRow(slots.get(f.slotId)));
  const byId = new Map(state.triage.warningLights.map((l) => [l.id, l]));
  const lights = res.warningLights.filter((l) => byId.has(l.id)).map((l) => byId.get(l.id));
  if (currentLang() !== 'en') {
    const tokens = q.toLocaleLowerCase(currentLang()).split(/\s+/).filter(Boolean);
    const hit = (hay) => tokens.length > 0 && tokens.every((tok) => hay.toLocaleLowerCase(currentLang()).includes(tok));
    const seen = new Set(fuses.map((f) => f.slotId));
    for (const s of slots.values()) if (!seen.has(s.id) && fuses.length < 40 && hit(`${s.code} ${s.circuitName} ${s.amperage}a ${boxes.get(s.id).title}`)) fuses.push(fuseRow(s));
    for (const l of byId.values()) if (!lights.includes(l) && hit(`${l.name} ${l.abbr} ${l.meaning} ${l.action}`)) lights.push(l);
  }
  return { fuses, lights };
}

async function runSearch() {
  const q = $('#searchInput').value.trim(), out = $('#searchResults'), req = ++searchReq;
  if (!q) { put(out, h('p', { class: 'sr-empty' }, t('search.hint'))); return; }
  try {
    const res = await api('/api/search', { q, model: state.modelSlug, year: state.year, variantId: state.variantId, driveSide: state.driveSide });
    if (req !== searchReq) return;
    const { fuses, lights } = mergeSearch(res, q);
    if (!fuses.length && !lights.length) { put(out, h('p', { class: 'sr-empty' }, t('search.none', { model: state.vehicle.model.name, q }))); return; }
    const kids = [];
    if (fuses.length) kids.push(h('p', { class: 'sr-group' }, t('search.fuses', { n: fuses.length })), ...fuses.map((f) => h('button', {
      type: 'button', class: `sr-item ${TIER[f.tier].cls}`, 'data-slot': f.slotId, onclick: () => { $('#searchDialog').close(); openFuse(f); },
    }, h('span', { class: 'sr-code' }, `${f.code} · ${fmtAmp(f.amperage)}`), h('span', { class: 'sr-name' }, f.circuitName), tierBadge(f.tier), h('span', { class: 'sr-sub' }, f.boxTitle))));
    if (lights.length) kids.push(h('p', { class: 'sr-group' }, t('search.lights', { n: lights.length })), ...lights.map((l) => h('button', {
      type: 'button', class: `sr-item ${TIER[l.tier].cls}`, 'data-light': l.id, onclick: () => { $('#searchDialog').close(); openItem('warning_light', normalise(l), state.mode); },
    }, h('span', { class: 'sr-code' }, l.abbr), h('span', { class: 'sr-name' }, l.name), tierBadge(l.tier), h('span', { class: 'sr-sub' }, t('lamp.suffix', { lamp: l.lamp })))));
    put(out, ...kids);
  } catch (err) {
    if (req === searchReq) put(out, h('p', { class: 'sr-empty' }, err.message));
  }
}
function openFuse(f) {
  state.boxType = f.boxType; state.slotId = f.slotId; state.blown = false; state.view = '3d';
  goPage(4);
  inspectPart(f.boxType === 'CABIN_MICU' ? 'cabin_fuse' : 'engine_fuse');
  state.slotId = f.slotId; renderFusePanel();
  $('#fusePanel').scrollIntoView({ block: 'nearest' });
}

// ---------------------------------------------------------------- theme
// 'carbon' is Dark mode, 'paper' is Light mode and 'night' is Night vision: green on black (the stored names are kept so a saved choice still works).
// The saved preference can also be 'auto': follow the device's own light / dark setting, live.
const THEME_PREFS = ['carbon', 'paper', 'night', 'auto'];
const THEME_CYCLE = ['carbon', 'night', 'paper'];                                        // order of the one-tap switch on the bar: dark to night vision never passes through a bright white screen
const THEME_NEXT = { carbon: 'theme.toNight', night: 'theme.toLight', paper: 'theme.toDark' }; // what that switch will do next
const THEME_BAR = { carbon: '#09090b', paper: '#f4f4f5', night: '#020a05' };                   // colour of the phone browser's own bar
const deviceLight = matchMedia('(prefers-color-scheme: light)');
const resolveTheme = (pref) => (pref === 'auto' ? (deviceLight.matches ? 'paper' : 'carbon') : pref);
let themePref = 'carbon', themeRun = 0;
let themeAt = 0;                                         // when the current mode was chosen (ms); 0 = never chosen here

// The chosen mode is saved twice. Browsers give a site inside a frame (a preview panel) its own separate localStorage, so a choice
// made there was invisible to a full tab, which opened in Dark mode. A cookie is the one store both can read, so the choice is also
// written there with the time it was made, and the most recent choice wins wherever the site is opened.
const THEME_COOKIE = /(?:^|; )hc_theme=([a-z]+)\.(\d+)/;
function readSavedTheme() {
  let pref = null, at = 0;
  try { pref = localStorage.getItem('hondacare.theme'); at = Number(localStorage.getItem('hondacare.themeAt')) || 0; } catch { /* storage blocked */ }
  if (!THEME_PREFS.includes(pref)) { pref = null; at = 0; }
  else if (!at && pref !== 'carbon') at = 1; // a mode chosen before choices were time-stamped: still a choice, older than any new one
  try { const m = THEME_COOKIE.exec(document.cookie); if (m && THEME_PREFS.includes(m[1]) && Number(m[2]) > at) { pref = m[1]; at = Number(m[2]); } } catch { /* cookies blocked */ }
  return { pref, at };
}
function saveTheme(pref, at) {
  try { localStorage.setItem('hondacare.theme', pref); if (at) localStorage.setItem('hondacare.themeAt', String(at)); } catch { /* storage blocked */ }
  if (!at) return;
  // SameSite=None lets the framed and the full-tab view share it; browsers only accept that on a secure page (https, or this computer).
  try { document.cookie = `hc_theme=${pref}.${at}; Max-Age=31536000; Path=/${window.isSecureContext ? '; SameSite=None; Secure' : '; SameSite=Lax'}`; } catch { /* cookies blocked */ }
}
/** Pick up a newer choice made in another view of the site (called when this view is shown or focused again). */
function adoptNewerTheme() {
  const saved = readSavedTheme();
  if (saved.pref && saved.at > themeAt) setTheme(saved.pref, null, true, saved.at);
  pullTheme();
}

// Many browsers block that cookie inside a frame (Safari, Firefox, Brave, private windows), so there is a second bridge that needs
// nothing shared in the browser: the server keeps the latest choice for ten minutes against a hash of what both views have in common
// (network address, browser, and the device details below), and each view asks for it when it opens or is shown again.
const deviceTag = window.__modeTag || (() => { try { return [screen.width, screen.height, Intl.DateTimeFormat().resolvedOptions().timeZone, navigator.language].join('|'); } catch { return ''; } })();
let pulledAt = 0;
function pushTheme(pref, at) {
  try { fetch('/api/mode', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pref, at, d: deviceTag }), keepalive: true }).catch(() => {}); } catch { /* offline */ }
}
/** instant: the page is still being held back while it opens, so take the mode without any animation. */
function usePulled(got, instant = false) {
  const at = Number(got && got.at) || 0;
  if (got && THEME_PREFS.includes(got.pref) && at > themeAt) setTheme(got.pref, null, !instant, at); // a newer choice from another view
  else if (themeAt >= 1 && at < themeAt) pushTheme(themePref, themeAt);                               // this view holds the newest choice and the server does not have it
}
async function pullTheme() {
  if (Date.now() - pulledAt < 3000) return;
  pulledAt = Date.now();
  try {
    const res = await fetch(`/api/mode?${new URLSearchParams({ d: deviceTag })}`, { cache: 'no-store' });
    if (res.ok) usePulled(await res.json());
  } catch { /* offline, or no such route: the mode simply stays per view */ }
}

function renderThemeControls() {
  // Dark / Light always show the mode you are looking at, whoever chose it; Match device is a separate on / off switch.
  const showing = resolveTheme(themePref);
  $$('[data-theme-set]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.themeSet === 'auto' ? themePref === 'auto' : b.dataset.themeSet === showing)));
  const label = t(THEME_NEXT[showing]);
  const btn = $('#themeToggle'); btn.setAttribute('aria-label', label); btn.title = label;
}

/** origin: the pressed button (the new mode spreads out from it). soft: a change the visitor did not press for (device or another tab), shown as a quiet fade. */
// One animation for every change of mode, however it is triggered (bar button, menu, Match device, the device itself, another view):
// the screen dips to the new mode's background colour and the page fades back in. Only the opacity of one covering layer is animated,
// which the browser does off the main thread, and the heavy work of re-colouring the whole page happens while that layer fully covers
// it, so the stutter of that work cannot be seen. The layer never takes a press, so nothing pressed meanwhile is lost.
const DIP_IN_MS = 130, DIP_OUT_MS = 240;
let themeTarget = null, curtainEl = null;
function curtain() {
  if (!curtainEl) {
    curtainEl = h('div', { id: 'modeCurtain', 'aria-hidden': 'true' });
    if ('popover' in HTMLElement.prototype) curtainEl.setAttribute('popover', 'manual'); // top layer, so it also covers an open menu or dialog
    document.body.append(curtainEl);
  }
  return curtainEl;
}
function endDip() {
  themeRun++;
  const c = curtainEl;
  if (c) {
    c.getAnimations().forEach((a) => a.cancel());
    c.classList.remove('on'); c.style.opacity = '0';
    try { if (c.matches(':popover-open')) c.hidePopover(); } catch { /* no popover support */ }
  }
  document.documentElement.classList.remove('theme-anim');
}
function dipTo(theme, apply) {
  const root = document.documentElement, c = curtain();
  const from = c.classList.contains('on') ? Number(getComputedStyle(c).opacity) || 0 : 0; // a change made mid-animation carries on from where the cover is
  c.getAnimations().forEach((a) => a.cancel());
  const run = ++themeRun;
  c.style.backgroundColor = THEME_BAR[theme];
  c.style.opacity = String(from);
  c.classList.add('on');
  try { if (c.showPopover && !c.matches(':popover-open')) c.showPopover(); } catch { /* stays an ordinary fixed layer */ }
  root.classList.add('theme-anim');
  const fade = (to, ms, easing) => { const a = c.animate({ opacity: [c.style.opacity, String(to)] }, { duration: Math.max(1, ms), easing }); c.style.opacity = String(to); return a.finished; };
  const current = () => { if (run !== themeRun) throw new Error('superseded'); };
  fade(1, DIP_IN_MS * (1 - from), 'ease-out')
    .then(() => { current(); apply(); return new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))); }) // re-colour and paint under the cover
    .then(() => { current(); return fade(0, DIP_OUT_MS, 'ease-in'); })
    .then(() => { current(); endDip(); })
    .catch(() => { /* a newer change took over and finishes the job */ });
}

function setTheme(pref, origin = null, soft = false, at = 0) {
  const root = document.documentElement, theme = resolveTheme(pref);
  if (themeTarget === null) themeTarget = root.getAttribute('data-theme');
  const changing = themeTarget !== theme;
  themeTarget = theme;
  themePref = pref;
  if (origin) themeAt = Date.now(); else if (at) themeAt = at; // only a press by the visitor counts as a new choice
  saveTheme(pref, origin || at ? themeAt : 0);
  if (origin) pushTheme(pref, themeAt);
  root.setAttribute('data-theme-pref', pref);
  renderThemeControls();
  const apply = () => {
    if (root.getAttribute('data-theme') !== theme) root.setAttribute('data-theme', theme); // never rewrite the same mode: that would re-style the whole page for nothing
    const meta = $('meta[name="theme-color"]'); if (meta) meta.content = THEME_BAR[theme];
    for (const v of [viewer, preview, tray]) if (v) { v.setTheme(); try { v.draw(performance.now()); } catch { /* nothing to draw yet */ } } // repaint the canvases in the new colours straight away
  };
  if (!changing) { if (!root.classList.contains('theme-anim')) apply(); return; } // already there, or already on its way there
  if (reducedMotion || document.hidden || (!origin && !soft)) { endDip(); apply(); return; } // no motion wanted, nobody watching, or the page is only just opening
  dipTo(theme, apply);
}

function initTheme() {
  const root = document.documentElement, early = window.__modeAdopted;
  let saved = readSavedTheme();
  if (early && THEME_PREFS.includes(early.pref) && early.at > saved.at) saved = early; // the page's first lines already took a newer mode from the server
  setTheme(saved.pref || 'carbon', null, false, saved.at);
  // The page's first lines already asked the server which mode was chosen last (see index.html) and hold the page back until it answers,
  // 0.7 s at most, so that a new tab opens directly in that mode instead of opening in another one and switching a moment later.
  // If they applied the answer themselves, take it here without animating; if the answer came too late for that, animate like any change.
  const release = () => root.removeAttribute('data-mode-wait');
  const first = window.__modePull;
  if (first && typeof first.then === 'function') { pulledAt = Date.now(); first.then((got) => usePulled(got, Boolean(window.__modeAdopted && got && window.__modeAdopted.at === Number(got.at)))).catch(() => {}).then(release); }
  else { release(); pullTheme(); }
  setInterval(() => { if (!document.hidden && themeAt >= 1) pushTheme(themePref, themeAt); }, 180000); // keep the server's note alive while the site is open
  $$('[data-theme-set]').forEach((b) => b.addEventListener('click', () => setTheme(b.dataset.themeSet === 'auto' && themePref === 'auto' ? resolveTheme('auto') : b.dataset.themeSet, b))); // pressing Match device again switches it off and keeps the current look
  $('#themeToggle').addEventListener('click', (e) => setTheme(THEME_CYCLE[(THEME_CYCLE.indexOf(resolveTheme(themePref)) + 1) % THEME_CYCLE.length], e.currentTarget)); // one-tap switch on the sticky bar: dark, night vision, light
  deviceLight.addEventListener('change', () => { if (themePref === 'auto') setTheme('auto', null, true); });                                // "Match device": follow the device live
  window.addEventListener('storage', (e) => { if (e.key === 'hondacare.theme' && THEME_PREFS.includes(e.newValue) && e.newValue !== themePref) setTheme(e.newValue, null, true, readSavedTheme().at);
    else if (e.key === 'hondacare.themeAt' && Number(e.newValue) > themeAt && readSavedTheme().pref === themePref) themeAt = Number(e.newValue); }); // keep other open tabs in step, and their record of when
  // ...and views that do not share storage (a preview panel and a full tab): look again whenever this one is shown or focused.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) adoptNewerTheme(); else if (themeAt >= 1) pushTheme(themePref, themeAt); }); // leaving this view (often for a new tab): make sure the server has its mode
  window.addEventListener('focus', adoptNewerTheme);
  window.addEventListener('pageshow', adoptNewerTheme);
}

// ---------------------------------------------------------------- staying up to date
// A tab that was opened earlier and left open keeps running the copy of the site it loaded then, so after an update it looked and
// behaved differently from a freshly loaded view (a preview panel, say). Each published copy carries a build code; whenever this view
// is shown again (and every few minutes) it asks the server for the current code, and if that is newer it reloads itself when there is
// nothing to lose, or otherwise offers a Reload button so a triage in progress is never thrown away.
const BUILD = ($('meta[name="build"]') || {}).content || 'local';
let updateFound = false, updateCheckedAt = 0;
async function checkForUpdate() {
  if (BUILD === 'local' || updateFound || document.hidden || Date.now() - updateCheckedAt < 5000) return;
  updateCheckedAt = Date.now();
  try {
    const res = await fetch('version.json', { cache: 'no-store' });
    if (!res.ok) return;
    const latest = (await res.json()).build;
    if (!latest || latest === BUILD) return;
    updateFound = true;
    let triedAlready = false;
    try { triedAlready = sessionStorage.getItem('hondacare.reloadedFor') === latest; sessionStorage.setItem('hondacare.reloadedFor', latest); } catch { triedAlready = true; }
    const nothingToLose = !state.vehicle && !$$('dialog').some((d) => d.open);
    if (nothingToLose && !triedAlready) location.reload();   // at most once per new copy, so a slow-to-update server can never cause a reload loop
    else $('#updateBar').hidden = false;
  } catch { /* offline: try again next time */ }
}
function initUpdateCheck() {
  const stamp = $('#buildStamp');
  if (stamp) { stamp.textContent = `v ${BUILD}`; stamp.hidden = BUILD === 'local'; }
  $('#updateReload').addEventListener('click', () => location.reload());
  document.addEventListener('visibilitychange', checkForUpdate);
  window.addEventListener('focus', checkForUpdate);
  window.addEventListener('pageshow', checkForUpdate);
  setInterval(checkForUpdate, 300000);
  checkForUpdate();
}

// ---------------------------------------------------------------- boot
function init() {
  const years = $('#yearSelect');
  for (let y = YEAR_MAX; y >= YEAR_MIN; y--) years.append(h('option', { value: y }, String(y)));
  years.value = '';
  const langs = $('#langSelect');
  for (const l of LANGS) langs.append(h('option', { value: l.code, lang: l.code }, l.name));
  langs.value = 'en';

  const visibleBand = () => ({ top: $('.rail').getBoundingClientRect().bottom, bottom: window.innerHeight }); // what is not hidden behind the sticky bar
  preview = new Viewer3D($('#previewCanvas'), { interactive: false, autoRotate: true, viewport: visibleBand });
  preview.setCutaway(0.5);
  viewer = new Viewer3D($('#carCanvas'), {
    viewport: visibleBand,
    hud: $('#hud'),
    onPick: (id) => inspectPart(id, { fromCanvas: true }),
    onCamera: (name) => $$('#camPresets button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.cam === name))),
  });
  tray = new FuseTray($('#fuseCanvas'), { hud: $('#fuseHud'), live: $('#fuseLive'), onHover: hoverSlot, onSelect: selectSlot });
  setCutaway(45);
  initTheme();
  setLocked(true);
  setStatus('status.step1');
  applyStatic(); syncEngineStrings(); relocalise();

  api('/api/models').then((d) => { state.catalog = { n: d.models.length, min: d.yearMin, max: d.yearMax }; renderHome(); }).catch(() => {});
  $('#brandHome').addEventListener('click', () => goPage('home'));
  $('#homeStart').addEventListener('click', () => goPage(1));
  years.addEventListener('change', onYearChange);
  langs.addEventListener('change', () => setLanguage(langs.value));
  $('#modelSelect').addEventListener('change', onModelChange);
  $('#variantSelect').addEventListener('change', () => { state.variantId = Number($('#variantSelect').value); loadVehicle(); });
  $$('#driveSideSeg button').forEach((b) => b.addEventListener('click', () => { if (state.driveSide === b.dataset.side) return; state.driveSide = b.dataset.side; loadVehicle({ keepProgress: true }); }));
  $('#lockForm').addEventListener('submit', (e) => e.preventDefault());
  $('#pathFix').addEventListener('click', () => { state.mode = 'fix'; goPage(2); });
  $('#pathGuide').addEventListener('click', () => { state.mode = 'guide'; goPage('guide'); });
  $('#guideBtn').addEventListener('click', () => { state.mode = 'guide'; goPage('guide'); });
  $('#backToGuide').addEventListener('click', () => goPage('guide'));
  $('#handoffBtn').addEventListener('click', openHandoff);
  $('#downloadCopy').addEventListener('click', () => copyText($('#downloadLink').value, $('#downloadLink'), $('#downloadCopyStatus')));
  $('#menuBtn').addEventListener('click', openMenu);
  $('#menuDialog').addEventListener('close', () => $('#menuBtn').setAttribute('aria-expanded', 'false'));
  $('#menuDialog').addEventListener('click', (e) => { const b = e.target instanceof Element && e.target.closest('[data-menu]'); if (b && !b.disabled) menuGo(b); });
  $('#searchBtn').addEventListener('click', openSearch);
  $$('#wizard button').forEach((b) => b.addEventListener('click', () => { if (Number(b.dataset.page) > 1) state.mode = state.mode || 'fix'; goPage(Number(b.dataset.page)); }));
  $$('[data-go]').forEach((b) => b.addEventListener('click', () => goPage(Number(b.dataset.go))));

  $('#soundToggle').addEventListener('click', toggleSound);
  $('#open3d').addEventListener('click', () => openWorkspace('3d'));
  $('#openText').addEventListener('click', () => openWorkspace('text'));

  $('#view3d').addEventListener('click', () => { setView('3d'); renderStep(); });
  $('#viewText').addEventListener('click', () => setView('text'));
  $$('#camPresets button').forEach((b) => b.addEventListener('click', () => { state.exploredPart = null; viewer.clearFocus(); viewer.setPreset(b.dataset.cam); $$('#partBar .chip').forEach((c) => c.setAttribute('aria-pressed', 'false')); }));
  $('#cutaway').addEventListener('input', (e) => setCutaway(Number(e.target.value)));
  $$('#cutPresets button').forEach((b) => b.addEventListener('click', () => setCutaway(Number(b.dataset.cut))));
  $('#zoomIn').addEventListener('click', () => viewer.zoomBy(1.25));
  $('#zoomOut').addEventListener('click', () => viewer.zoomBy(0.8));
  $('#zoomReset').addEventListener('click', () => { state.exploredPart = null; viewer.clearFocus(); viewer.resetView(); });
  $('#rebuildBtn').addEventListener('click', () => { viewer.resetView(); viewer.rebuild(); renderStep(); }); // watch the car being built again, from the overview
  $('#stepPrev').addEventListener('click', () => gotoStep(-1));
  $('#stepNext').addEventListener('click', () => gotoStep(1));
  $('#stepCheck').addEventListener('click', toggleCheck);
  $$('#fuseTabs button').forEach((b) => b.addEventListener('click', () => { state.boxType = b.dataset.box; state.slotId = null; renderFusePanel(); renderTextSteps(); }));
  $('#solvedYes').addEventListener('click', () => { state.outcome = 'solved'; goPage(5); });
  $('#solvedNo').addEventListener('click', () => { state.outcome = 'unsolved'; goPage(5); });

  $('#copyReport').addEventListener('click', () => copyText($('#reportText').value, $('#reportText'), $('#copyStatus')));
  $('#handoffCopy').addEventListener('click', () => copyText($('#handoffText').value, $('#handoffText'), $('#handoffCopyStatus')));
  $('#anotherIssue').addEventListener('click', () => { resetProgress({ keepChecks: true }); state.mode = 'fix'; goPage(2); });
  $('#startOver').addEventListener('click', () => { $('#yearSelect').value = ''; onYearChange(); goPage(1); $('#yearSelect').focus(); });

  $$('#guideTabs [role="tab"]').forEach((b, i, all) => {
    b.addEventListener('click', () => setGuideTab(b.dataset.tab, false));
    b.addEventListener('keydown', (e) => {
      const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!d) return;
      e.preventDefault(); setGuideTab(all[(i + d + all.length) % all.length].dataset.tab, true);
    });
  });
  $('#minderInput').addEventListener('input', renderMinder);
  $$('[data-minder]').forEach((b) => b.addEventListener('click', () => { $('#minderInput').value = b.dataset.minder; renderMinder(); }));

  $('#searchInput').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 160); });
  $$('dialog').forEach((d) => {
    $$('[data-close]', d).forEach((b) => b.addEventListener('click', () => d.close()));
    d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
  });

  document.addEventListener('keydown', (e) => {
    const dialogOpen = $$('dialog').some((d) => d.open);
    if (e.key === 'Escape') {
      if (dialogOpen) { e.preventDefault(); $$('dialog').forEach((d) => d.open && d.close()); }
      else if (state.showing === 4 && state.exploredPart) { state.exploredPart = null; renderStep(); }
      return;
    }
    if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && state.showing === 4 && state.sequence && !dialogOpen) {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.target instanceof Element && e.target.closest('input, select, textarea, [contenteditable], #fuseCanvas, [role="tab"]')) return;
      e.preventDefault(); gotoStep(e.key === 'ArrowRight' ? 1 : -1);
    }
  });

  initUpdateCheck();
  window.__hondacare = { state, nearby, t, currentLang, get viewer() { return viewer; }, get preview() { return preview; }, get tray() { return tray; } };
  const first = initialLang();
  window.__hondacare.langReady = first === 'en' ? Promise.resolve() : setLanguage(first, { save: false });
}

init();
