// Hosted-preview mirror of server.py. Same four endpoints, same response shapes,
// reading the same five tables (plus a `triage_content` JSON table) from Postgres.
import supabase from './db-client.js';

export const YEAR_MIN = 1996;
export const YEAR_MAX = 2026;
export const POWERTRAINS = ['GAS', 'HYBRID', 'PHEV', 'EV'];
export const ELECTRIFIED = ['HYBRID', 'PHEV', 'EV'];
const HIDDEN_FUSE_CATEGORIES = { GAS: ['HV', 'CHARGING'], HYBRID: ['CHARGING'], PHEV: [], EV: ['ENGINE'] };

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const one = (v) => (Array.isArray(v) ? v[0] : v);
const must = ({ data, error }) => { if (error) throw error; return data; };

/** Wrap a pure `(params) => body` function as a GET-only JSON endpoint. */
export function endpoint(fn) {
  return async function handler(req, res) {
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
    res.setHeader('Cache-Control', 'no-store');
    if (req.method === 'OPTIONS') return res.status(204).end();
    if (req.method !== 'GET') return res.status(405).json({ error: 'Method not allowed' });
    try {
      const params = {};
      for (const [k, v] of Object.entries(req.query || {})) params[k] = one(v);
      return res.status(200).json(await fn(params));
    } catch (err) {
      if (err instanceof ApiError) return res.status(err.status).json({ error: err.message });
      console.error('API error:', err);
      return res.status(500).json({ error: `Server error: ${err.message || 'unknown'}` });
    }
  };
}

export function parseYear(raw, required = true) {
  if (raw == null || raw === '') {
    if (required) throw new ApiError(400, `year is required (${YEAR_MIN}-${YEAR_MAX})`);
    return null;
  }
  if (!/^[+-]?\d+$/.test(String(raw).trim())) throw new ApiError(400, 'year must be a whole number');
  const year = Number(raw);
  if (year < YEAR_MIN || year > YEAR_MAX) throw new ApiError(400, `year must be between ${YEAR_MIN} and ${YEAR_MAX}`);
  return year;
}

export function scopeItem(item, powertrain = null, pushStart = null) {
  if (powertrain && item.scope && !item.scope.includes(powertrain)) return null;
  if (pushStart !== null && 'pushStart' in item && Boolean(item.pushStart) !== Boolean(pushStart)) return null;
  const { overrides = {}, ...out } = item;
  if (ELECTRIFIED.includes(powertrain) && overrides.HV) Object.assign(out, overrides.HV);
  if (powertrain === 'EV' && overrides.EV) Object.assign(out, overrides.EV);
  if (pushStart !== null && !pushStart && overrides.NO_PUSH) Object.assign(out, overrides.NO_PUSH);
  return out;
}
export const scopeList = (items, powertrain = null, pushStart = null) => items.map((i) => scopeItem(i, powertrain, pushStart)).filter(Boolean);

export async function loadContent(sections) {
  const rows = must(await supabase.from('triage_content').select('section, payload').in('section', sections));
  const out = {};
  for (const row of rows) out[row.section] = row.payload;
  for (const s of sections) if (!(s in out)) throw new Error(`Missing content section ${s}`);
  return out;
}

export async function listModels(year) {
  const models = must(await supabase.from('models').select('*').order('sort_order', { ascending: true }));
  let query = supabase.from('generations').select('*').order('year_start', { ascending: true });
  if (year !== null) query = query.lte('year_start', year).gte('year_end', year);
  const gens = must(await query);
  return { models, gens };
}

export async function resolveVehicle(params) {
  const slug = String(params.model || '').trim().toLowerCase();
  if (!slug) throw new ApiError(400, 'model is required');
  const year = parseYear(params.year);
  const driveSide = String(params.driveSide || 'LHD').trim().toUpperCase();
  if (!['LHD', 'RHD'].includes(driveSide)) throw new ApiError(400, 'driveSide must be LHD or RHD');
  const model = must(await supabase.from('models').select('*').eq('slug', slug).maybeSingle());
  if (!model) throw new ApiError(404, `Unknown model '${slug}'`);
  const gens = must(await supabase.from('generations').select('*').eq('model_id', model.id)
    .lte('year_start', year).gte('year_end', year).order('year_start', { ascending: true }).limit(1));
  const gen = gens[0];
  if (!gen) throw new ApiError(404, `No ${model.name} was built for model year ${year}`);
  const allVariants = must(await supabase.from('variants').select('*').eq('generation_id', gen.id).order('id', { ascending: true }));
  const variants = allVariants.filter((v) => (v.year_start == null || v.year_start <= year) && (v.year_end == null || v.year_end >= year));
  let variant = variants[0];
  const rawVariant = params.variantId;
  if (rawVariant != null && rawVariant !== '') {
    if (!/^\d+$/.test(String(rawVariant))) throw new ApiError(400, 'variantId must be a number');
    variant = variants.find((v) => v.id === Number(rawVariant));
    if (!variant) throw new ApiError(400, `variantId ${Number(rawVariant)} is not offered for this ${year} ${model.name}`);
  }
  return { year, driveSide, model, gen, variants, variant };
}

export const fmtAmp = (v) => Number(v);

export async function fuseBoxes(genId, powertrain, driveSide) {
  const hidden = HIDDEN_FUSE_CATEGORIES[powertrain];
  const boxes = must(await supabase.from('fuse_boxes').select('*').eq('generation_id', genId).order('box_type', { ascending: false }));
  const slots = must(await supabase.from('fuse_slots').select('*').in('fuse_box_id', boxes.map((b) => b.id))
    .order('grid_row', { ascending: true }).order('grid_col', { ascending: true }));
  return boxes.map((box) => {
    const all = slots.filter((s) => s.fuse_box_id === box.id);
    return {
      id: box.id, boxType: box.box_type, title: box.title,
      location: driveSide === 'LHD' ? box.location_lhd : box.location_rhd,
      locationLhd: box.location_lhd, locationRhd: box.location_rhd,
      accessSteps: box.access_steps.split('\n'),
      rows: Math.max(0, ...all.map((s) => s.grid_row)) + 1,
      cols: Math.max(0, ...all.map((s) => s.grid_col)) + 1,
      slots: all.filter((s) => !hidden.includes(s.category)).map((s) => ({
        id: s.id, code: s.code, circuitName: s.circuit_name, amperage: fmtAmp(s.amperage), category: s.category,
        gridRow: s.grid_row, gridCol: s.grid_col, diySafe: Boolean(s.diy_safe),
        tier: s.diy_safe ? 'TEMP_GET_HOME' : 'MECHANIC_ONLY', zone: s.zone, notes: s.notes,
      })),
    };
  });
}
