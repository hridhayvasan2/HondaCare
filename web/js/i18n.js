// HondaCare 3D — languages. English lives in the markup and in EN below;
// other languages are JSON packs under web/i18n/<code>/ that are fetched on demand.

export const LANGS = [
  { code: 'en', name: 'English' },
  { code: 'hi', name: 'हिन्दी' },
  { code: 'de', name: 'Deutsch' },
  { code: 'fr', name: 'Français' },
  { code: 'ja', name: '日本語' },
];
const STORE_KEY = 'hondacare.lang';

/** English text for everything the scripts write (static markup carries its own English). */
export const EN = {
  'tier.DIY_NOW.short': 'SAFE', 'tier.DIY_NOW.label': 'Safe to do now',
  'tier.TEMP_GET_HOME.short': 'CAUTION', 'tier.TEMP_GET_HOME.label': 'Caution: temporary, get home',
  'tier.MECHANIC_ONLY.short': 'STOP', 'tier.MECHANIC_ONLY.label': 'Stop: mechanic only',
  'power.GAS': 'Gas', 'power.HYBRID': 'Hybrid', 'power.PHEV': 'Plug-in hybrid', 'power.EV': 'EV',
  'body.SEDAN': 'Sedan', 'body.HATCHBACK': 'Hatchback', 'body.SUV': 'SUV', 'body.MINIVAN': 'Minivan', 'body.TRUCK': 'Pickup truck',
  'side.left': 'left', 'side.right': 'right',
  'err.network': 'Could not reach the HondaCare server. Check that it is still running, then try again.',
  'err.server': 'The server answered with an error ({status}).',
  'err.lang': 'Could not load that language. Showing English instead.',
  'badge.none': 'Not selected yet',
  'theme.toLight': 'Switch to light mode', 'theme.toDark': 'Switch to dark mode', 'theme.toNight': 'Switch to night vision',
  'menu.change': 'Change vehicle', 'menu.pick': 'Select my Honda →',
  'home.stat': '{n} model lines · {min}–{max} · {langs} languages',
  'opt.model': '-- Select Model --',
  'preview.capEmpty': 'Wireframe loads after you pick a model.',
  'preview.cap': '{vehicle} · {body} shell · {length} m · {side}',
  'status.step1': 'Step 1 of 2 · choose a model year to see which Hondas were built.',
  'status.loadingModels': 'Loading {year} models…',
  'status.step2': 'Step 2 of 2 · {count} Honda models were built for {year}. Choose yours.',
  'status.chooseModel': 'Step 2 of 2 · choose your model.',
  'status.loadingVehicle': 'Loading vehicle…',
  'status.locked': 'Locked · {vehicle} · {gen}. Everything below is for this car only.',
  'start.push': 'push-button start', 'start.key': 'keyed ignition',
  'gen.driver.left': 'driver sits on the left', 'gen.driver.right': 'driver sits on the right',
  'gen.hidden': 'Hidden on this EV: {list}',
  'path.question': 'What would you like to do with your {vehicle}?',
  'p2.flag': 'STUCK RIGHT NOW? START HERE',
  'p3.title': 'Specific details',
  'p3.lede': 'Choose the closest match to get a safety verdict.',
  'p3.none': 'No situation selected yet.',
  'p3.ledeFor': '{prompt} Options are filtered for your {vehicle}.',
  'lamp.suffix': '{lamp} lamp',
  'verdict.kicker': 'SAFETY VERDICT',
  'verdict.pending': 'Pick an option to see whether this is safe to handle yourself, a get-home fix, or a job for a mechanic.',
  'row.driveLimit': 'Drive limit', 'row.stopIf': 'Stop if', 'row.fuseRule': 'Fuse rule',
  'cad.pick': 'PICK A SOUND TO SEE ITS RHYTHM', 'cad.none': 'NO SOUND AT ALL',
  'cad.pulse1': '1 PULSE PER {s} S', 'cad.pulses': '{n} PULSES PER {s} S',
  'sound.on': 'Sound preview: On', 'sound.off': 'Sound preview: Off',
  'p4.free': 'Free explore: {vehicle}',
  'free.kicker': 'FREE EXPLORE',
  'free.text': 'No symptom loaded. Tap any part or fuse to see what it is and how risky it is to touch.',
  'solved.q': 'Did these steps solve it?',
  'solved.qStop': 'Did these steps solve it? (A mechanic is still required.)',
  'step.counter': 'Step {i}/{n}',
  'step.noneTitle': 'No guided steps loaded',
  'step.noneText': 'Explore the car freely, or go back to page 2 and pick a situation to get numbered steps.',
  'step.done': 'Step done · added to handoff', 'step.mark': 'Mark step done',
  'motion.pull': 'pull lever', 'motion.clicks': '3 clicks', 'motion.swap': 'swap fuse', 'motion.press': 'press firmly',
  'motion.touch': 'touch here', 'motion.slide': 'slide catch', 'motion.look': 'look only', 'motion.pour': 'top up',
  'ts.noneText': 'Pick a situation on page 2 to get step-by-step text here.',
  'ts.done': '✓ DONE',
  'box.where': '{title}: where it is', 'box.how': 'How to open it',
  'explore.count': '{n} PARTS ON THIS {power} MODEL',
  'part.back': 'Back to current step',
  'part.hv': 'orange means high voltage. Never touch.',
  'cmp.condition': 'Fuse condition', 'cmp.intact': 'Intact', 'cmp.blown': 'Blown',
  'cmp.capBlown': 'Blown: the U-shaped wire has melted through. Look for a gap, two blobbed ends or a dark smear inside the plastic.',
  'cmp.capIntact': 'Intact: one unbroken U-shaped wire runs from blade to blade. If yours looks like this, the fuse is not the problem.',
  'cmp.slotTakes': 'This slot takes {amp}: match the number printed on top, never higher.',
  'cmp.lookOnly': 'Look only. This circuit is not a roadside swap.',
  'fuse.svg.blown': 'Blown {amps} amp fuse: the wire bridge is melted through',
  'fuse.svg.intact': 'Intact {amps} amp fuse: one unbroken U-shaped wire',
  'fill.fuseAmp': 'the amps printed on the old fuse',
  'fill.fuse': 'the one named on your lid diagram',
  'out.kicker': 'OUTCOME', 'out.row.symptom': 'Symptom', 'out.row.checks': 'Checks done',
  'out.row.checksVal': '{n} recorded for the mechanic',
  'out.none.title': 'No check completed yet',
  'out.none.text': 'Pick a situation and work through the steps. Anything you tick off appears in the report.',
  'out.none.status': 'In progress. No symptom selected.',
  'out.stop.title': 'Do not drive. Get a mechanic.',
  'out.stop.textSolved': 'Even if the warning cleared, this fault needs a professional diagnosis before the car is driven again.',
  'out.stop.text': 'Leave the car where it is safe, keep hazard lights on, and arrange a tow or roadside assistance.',
  'out.stop.statusSolved': 'Symptom cleared for now, but tier is MECHANIC ONLY. Diagnosis required before driving.',
  'out.stop.statusUnsolved': 'NOT SOLVED. Vehicle should not be driven. Tow or roadside assistance needed.',
  'out.stop.statusPending': 'In progress. Vehicle should not be driven.',
  'out.diy.title': 'Sorted. Safe to carry on.',
  'out.diy.text': 'That was a zero-risk fix. If the same thing keeps happening, mention it at your next service.',
  'out.diy.status': 'SOLVED at the roadside with a safe driver action.',
  'out.temp.title': 'Temporary fix. Get it checked.',
  'out.temp.text': 'This gets you home, not fixed for good. {limit}',
  'out.temp.status': 'TEMPORARILY SOLVED. Follow the drive limit and have the cause diagnosed.',
  'out.unsolved.title': 'Not solved. Stop here.',
  'out.unsolved.text': 'You have done everything that is safe to do at the roadside. Do not repeat a fuse swap or try anything further. Hand this report to a mechanic.',
  'out.unsolved.status': 'NOT SOLVED after safe roadside steps. Needs professional diagnosis.',
  'out.pending.title': 'Still in progress',
  'out.pending.text': 'Go back to the steps and answer “Did these steps solve it?” to finish.',
  'out.pending.status': 'In progress.',
  'rep.title': 'HONDACARE 3D · MECHANIC HANDOFF REPORT',
  'rep.generated': 'Generated', 'rep.local': '(local time)',
  'rep.vehicle': 'VEHICLE', 'rep.yearModel': 'Year / Model', 'rep.generation': 'Generation', 'rep.powertrain': 'Powertrain',
  'rep.side': 'LHD / RHD', 'rep.hv': 'High voltage',
  'rep.hvYes': 'YES · HIGH-VOLTAGE GUARD applies, do not touch orange cables', 'rep.no': 'No',
  'rep.symptom': 'SYMPTOM', 'rep.situation': 'Situation', 'rep.detail': 'Detail',
  'rep.guide': 'Looked up in Car Safety Guide', 'rep.notSelected': 'Not selected',
  'rep.boundary': 'SAFETY BOUNDARY', 'rep.tier': 'Tier', 'rep.verdict': 'Verdict', 'rep.driveLimit': 'Drive limit', 'rep.stopIf': 'Stop if',
  'rep.fuseChecked': 'Fuse checked', 'rep.fuseNote': 'guide layout, confirm on lid', 'rep.na': 'n/a',
  'rep.checks': 'COMPLETED CHECKS ({n} total)', 'rep.stepsDone': '{title}: {done} of {total} steps done',
  'rep.earlier': 'Earlier this session:', 'rep.noneYet': 'None yet.', 'rep.status': 'STATUS',
  'rep.foot': "Unofficial reference, not affiliated with Honda. Fuse numbers follow a representative layout: confirm against the fuse box lid and owner's manual.",
  'copy.ok': 'COPIED ✓', 'copy.fail': 'Select the text and copy it manually.',
  'guide.open': 'Show on my {model} →',
  'guide.lede': 'Everything here is filtered to your {vehicle}. Each entry opens the 3D guide on the part involved.',
  'minder.wait': 'Waiting for a code. The letter is the main service, the numbers are extra items.',
  'minder.badMain': '“{ch}” is not a Maintenance Minder main code. Codes start with A or B, for example B12.',
  'minder.title': 'Maintenance Minder {label}: {title}',
  'minder.na': 'Does not apply to a full EV: there is no engine oil or spark plugs.',
  'minder.ignored': 'Ignored “{chars}”: sub-items are the numbers 1 to 7.',
  'minder.reminder': 'Service reminders are not breakdowns. Fine to drive; book the work before oil life reaches 0%.',
  'search.scope': 'SCOPE · {vehicle} · {gen} · FUSES + WARNING LIGHTS',
  'search.hint': 'Type a circuit, fuse code, amperage or warning light.',
  'search.none': 'Nothing on this {model} matches “{q}”. Try a simpler word such as “wiper” or “brake”.',
  'search.fuses': 'FUSES · {n}', 'search.lights': 'WARNING LIGHTS · {n}',
  'nb.title': 'Get help near you',
  'nb.emergency': 'In danger, or stopped in a live lane? Call your local emergency number first.',
  'nb.intro': 'Share your location to see Honda service places near you and to give a tow driver your exact position.',
  'nb.locate': 'Use my current location', 'nb.locating': 'Finding your location…', 'nb.relocate': 'Update my location',
  'nb.privacy': "Nothing is shared until you press the button. Your exact position stays on this device unless you copy it or open a map link. A position rounded to about 1 km is sent to OpenStreetMap's public search to find places.",
  'nb.pos.kicker': 'YOUR POSITION', 'nb.pos.label': 'Your position (latitude, longitude)',
  'nb.pos.acc': 'Accurate to about {m} m · {time}',
  'nb.pos.say': 'Read these numbers to the tow driver or roadside assistance.',
  'nb.pos.low': 'Low accuracy. Check the map before giving this position to anyone.',
  'nb.pos.copy': 'Copy position', 'nb.pos.map': 'Open in Google Maps →',
  'nb.err.denied': 'Location permission was refused. Allow location for this site in your browser settings, or use the map search links below. If this page is shown inside a preview frame, open it in its own tab.',
  'nb.err.unavailable': 'Your device could not work out its position. Move to open sky or check that location services are on, then try again.',
  'nb.err.timeout': 'Finding your location took too long. Try again, or use the map search links below.',
  'nb.err.unsupported': 'This browser cannot share a location here. Location needs an https page (or localhost). Use the map search links below.',
  'nb.searching': 'Searching OpenStreetMap for Honda service within about {km} km…',
  'nb.results': 'NEAREST HONDA SERVICE · {n}',
  'nb.found': 'Found {n} Honda service places within about {km} km.',
  'nb.empty': 'No Honda service place is listed on OpenStreetMap within about {km} km. Use the map search links below.',
  'nb.failed': 'Could not reach the map search. Your position is shown above; use the map search links below or try again.',
  'nb.retry': 'Search again',
  'nb.kind.car': 'DEALER', 'nb.kind.car_repair': 'REPAIR SHOP',
  'nb.call': 'Call {phone}', 'nb.nophone': 'No phone number listed on the map.', 'nb.findphone': 'Look up the number on Google Maps →',
  'nb.directions': 'Directions →', 'nb.hours': 'Hours as listed: {hours}',
  'nb.link.honda': 'Search Google Maps: Honda service near me →', 'nb.link.tow': 'Search Google Maps: tow truck near me →',
  'nb.source': '© OpenStreetMap contributors. Listings can be incomplete or out of date and are not an official Honda list. Phone before you travel.',
  'nb.frame.note': 'This page is showing inside a preview frame. Preview frames often block Google Maps: a link here can open an error tab or do nothing. If that happens, open this site in its own browser tab, or copy the link below and paste it into a new tab.',
  'nb.frame.label': 'LINK TO COPY', 'nb.frame.copy': 'Copy link',
  'rep.location': 'LOCATION', 'rep.position': 'Position', 'rep.map': 'Map',
  'hud.click': 'Click to inspect',
  'hud.tier.DIY_NOW': 'Safe', 'hud.tier.TEMP_GET_HOME': 'Caution', 'hud.tier.MECHANIC_ONLY': 'Stop: mechanic',
  'view.front': 'FRONT',
  'tray.live.safe': 'Caution: one exact-amp swap allowed.', 'tray.live.stop': 'Mechanic only: look, do not pull.',
  'tray.footer': '{box} · {n} FUSES · ╲ = LOOK ONLY',
  'tray.box.ENGINE_BAY': 'ENGINE BAY', 'tray.box.CABIN_MICU': 'CABIN MICU',
};

let lang = 'en';
let pack = null; // { ui, content, vehicles }
const cache = new Map();
const originals = new WeakMap();

export const currentLang = () => lang;

export function t(key, vars) {
  let s = (pack && pack.ui[key]) ?? EN[key] ?? key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return s;
}

/** Saved choice first, then the browser's own language, then English. */
export function initialLang() {
  const known = (c) => LANGS.some((l) => l.code === c);
  try { const saved = localStorage.getItem(STORE_KEY); if (known(saved)) return saved; } catch { /* storage blocked */ }
  for (const tag of navigator.languages || [navigator.language || 'en']) {
    const code = String(tag).slice(0, 2).toLowerCase();
    if (known(code)) return code;
  }
  return 'en';
}

export function saveLang(code) { try { localStorage.setItem(STORE_KEY, code); } catch { /* storage blocked */ } }

export async function loadLang(code) {
  if (code === 'en' || !LANGS.some((l) => l.code === code)) { lang = 'en'; pack = null; return; }
  if (!cache.has(code)) {
    const [ui, content, steps, vehicles] = await Promise.all(['ui', 'content', 'steps', 'vehicles'].map(async (name) => {
      const res = await fetch(`i18n/${code}/${name}.json`);
      if (!res.ok) throw new Error(`language pack ${code}/${name}: ${res.status}`);
      return res.json();
    }));
    content.solveSequences = steps;
    cache.set(code, { ui, content, vehicles });
  }
  lang = code; pack = cache.get(code);
}

/** Translate every [data-i18n] text and [data-i18n-attr="attr:key;attr:key"] attribute in the page. */
export function applyStatic(root = document) {
  document.documentElement.lang = lang;
  const memo = (el) => { if (!originals.has(el)) originals.set(el, { text: el.textContent, attrs: {} }); return originals.get(el); };
  for (const el of root.querySelectorAll('[data-i18n]')) {
    const o = memo(el);
    el.textContent = (pack && pack.ui[el.dataset.i18n]) ?? o.text;
  }
  for (const el of root.querySelectorAll('[data-i18n-list]')) { // bullet lists: one translated string, one bullet per line
    if (!originals.has(el)) originals.set(el, { items: [...el.children].map((li) => li.textContent) });
    const text = pack && pack.ui[el.dataset.i18nList];
    el.replaceChildren(...(text ? text.split('\n') : originals.get(el).items).map((line) => { const li = document.createElement('li'); li.textContent = line; return li; }));
  }
  for (const el of root.querySelectorAll('[data-i18n-attr]')) {
    const o = memo(el);
    for (const pair of el.dataset.i18nAttr.split(';')) {
      const [attr, key] = pair.split(':').map((x) => x.trim());
      if (!(attr in o.attrs)) o.attrs[attr] = el.getAttribute(attr);
      el.setAttribute(attr, (pack && pack.ui[key]) ?? o.attrs[attr]);
    }
  }
}

// ---------------------------------------------------------------- data localisation

function swapWords(text, dict) {
  if (!dict) return text;
  const keys = Object.keys(dict).sort((a, b) => b.length - a.length);
  let out = text;
  keys.forEach((k, i) => { out = out.split(k).join(`\u0000${i}\u0000`); });
  return out.replace(/\u0000(\d+)\u0000/g, (m, i) => dict[keys[Number(i)]]);
}

function genName(name, V) {
  const m = /^(\d+)(?:st|nd|rd|th) generation( \(North America\))?$/.exec(name);
  return m ? V.gen.replace('{n}', m[1]) + (m[2] ? V.genNA : '') : name;
}

function slotNote(slot, V) {
  const base = V.slotNotes[slot.category] || V.slotNotes.DEFAULT;
  const m = /Fitted on: (.+)\.$/.exec(slot.notes || '');
  if (!m) return base;
  const list = m[1].split(', ').map((b) => t(`body.${b.toUpperCase()}`)).join(', ');
  return `${base} ${V.fittedOn.replace('{list}', list)}`;
}

/** Returns a translated copy of an /api/vehicle response (the original is never changed). */
export function localiseVehicle(v) {
  if (!pack) return v;
  const V = pack.vehicles, C = pack.content, out = structuredClone(v);
  out.generation.name = genName(v.generation.name, V);
  out.generation.notes = V.notes[`${v.model.slug}|${v.generation.genCode}`] || v.generation.notes;
  for (const x of [...out.variants, out.variant]) x.name = swapWords(x.name, V.variantWords);
  if (out.safety.hvGuard) { out.safety.hvBadge = C.hvGuard.badge; out.safety.hvWarning = C.hvGuard.text; }
  const partNames = Object.fromEntries(v.hotspots.map((p) => [p.id, p.name]));
  out.safety.hiddenPartNames = v.safety.hiddenParts.map((id, i) => (C.parts[id] ? C.parts[id][0] : v.safety.hiddenPartNames[i] || partNames[id] || id));
  for (const p of out.hotspots) { const x = C.parts[p.id]; if (x) { p.name = x[0]; p.blurb = x[1]; } }
  const side = v.driveSide === 'LHD' ? 0 : 1;
  for (const b of out.fuseBoxes) {
    b.title = V.boxTitles[b.title] || b.title;
    b.locationLhd = V.boxLocation[b.boxType][0]; b.locationRhd = V.boxLocation[b.boxType][1];
    b.location = V.boxLocation[b.boxType][side];
    b.accessSteps = V.boxAccess[b.boxType];
    for (const s of b.slots) {
      s.circuitNameEn = s.circuitName;
      s.notes = slotNote(s, V);
      s.circuitName = V.circuits[s.circuitName] || s.circuitName;
    }
  }
  return out;
}

/** Returns a translated copy of a scoped /api/triage response. `base` is the unscoped response (for step order). */
export function localiseTriage(tr, base) {
  if (!pack || !base) return tr;
  const C = pack.content, out = structuredClone(tr);
  const ev = tr.powertrain === 'EV', noPush = tr.pushStart === false;
  const apply = (items, section, fields) => {
    for (const it of items) {
      const x = C[section][it.id];
      if (!x) continue;
      fields.forEach((f, i) => { if (x[i] != null && it[f] != null) it[f] = x[i]; });
      const o = C.overrides;
      if (ev && o[`${section}.${it.id}.EV`]) it.detail = o[`${section}.${it.id}.EV`];
      if (noPush && o[`${section}.${it.id}.NO_PUSH`]) it.detail = o[`${section}.${it.id}.NO_PUSH`];
    }
  };
  out.fuseSwapWarning = C.fuseSwapWarning;
  out.hvGuard = { ...C.hvGuard };
  apply(out.situations, 'situations', ['title', 'blurb', 'prompt']);
  apply(out.stopCauses, 'stopCauses', ['title', 'detail']);
  apply(out.stoppedWorking, 'stoppedWorking', ['title', 'detail', 'driveLimit']);
  apply(out.warningLights, 'warningLights', ['name', 'lamp', 'meaning', 'action', 'driveLimit']);
  apply(out.underHoodChecks, 'underHoodChecks', ['title', 'detail']);
  out.startMatcher.intro = C.startMatcher.intro;
  apply(out.startMatcher.options, 'startMatcher', ['title', 'detail']);
  const mm = out.maintenanceMinder, M = C.maintenanceMinder;
  mm.intro = M.intro; mm.evNote = M.evNote;
  for (const group of ['main', 'sub']) {
    for (const [code, item] of Object.entries(mm[group])) {
      const x = M[group][code];
      if (!x) continue;
      item.title = x[0]; item.detail = x[1];
      if (item.evTitle && x[2]) item.evTitle = x[2];
    }
  }
  for (const [id, seq] of Object.entries(out.solveSequences)) {
    const x = C.solveSequences[id], full = base.solveSequences[id];
    if (!x || !full) continue;
    seq.title = x.t; seq.verdict = x.v;
    if (seq.driveLimit && x.dl) seq.driveLimit = x.dl;
    if (seq.stopIf && x.si) seq.stopIf = x.si;
    let j = 0;
    for (const st of seq.steps) { // scoped steps are a subsequence of the full list
      while (j < full.steps.length && (full.steps[j].t !== st.t || full.steps[j].d !== st.d)) j++;
      if (j < full.steps.length && x.s[j]) { st.t = x.s[j][0]; st.d = x.s[j][1]; }
      j++;
    }
  }
  return out;
}
