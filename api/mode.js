// Hands the chosen display mode from one view of the site to another on the same device.
// A site shown inside a frame (a preview panel) and the same site in a full tab get separate storage from the browser, and many
// browsers block the cookie that could bridge them, so a mode chosen in one never reached the other. The two views are matched by
// what they do share: network address, browser, and the basic device details the page sends. Only a one-way hash of those is stored,
// with the mode and the time it was chosen, and it is ignored after ten minutes.
import { createHash } from 'node:crypto';
import supabase from './db-client.js';

const PREFS = ['carbon', 'paper', 'night', 'auto'];
const TTL_MS = 10 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

function keyOf(req, device) {
  const ip = String(req.headers['x-forwarded-for'] || req.headers['x-real-ip'] || '').split(',')[0].trim();
  return createHash('sha256').update([ip, req.headers['user-agent'] || '', String(device || '').slice(0, 200)].join('|')).digest('hex').slice(0, 40);
}

export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  res.setHeader('Cache-Control', 'no-store');
  if (req.method === 'OPTIONS') return res.status(204).end();
  const now = Date.now();
  try {
    if (req.method === 'GET') {
      const { data, error } = await supabase.from('mode_handoff').select('pref, at, seen').eq('key', keyOf(req, req.query.d)).limit(1);
      if (error) throw error;
      const row = data && data[0];
      const live = row && PREFS.includes(row.pref) && now - Number(row.seen) <= TTL_MS;
      return res.status(200).json(live ? { pref: row.pref, at: Number(row.at) } : { pref: null, at: 0 });
    }
    if (req.method === 'POST') {
      const body = typeof req.body === 'string' ? JSON.parse(req.body || '{}') : (req.body || {});
      const at = Number(body.at);
      if (!PREFS.includes(body.pref)) return res.status(400).json({ error: 'pref must be one of carbon, paper, night, auto' });
      if (!Number.isSafeInteger(at) || at <= 0 || at > now + DAY_MS) return res.status(400).json({ error: 'at must be a time in milliseconds' });
      const key = keyOf(req, body.d);
      const { data: had, error: readError } = await supabase.from('mode_handoff').select('pref, at, seen').eq('key', key).limit(1);
      if (readError) throw readError;
      const prev = had && had[0];
      // The newest choice is the one that counts: a view repeating an older choice only keeps the note alive, it never replaces a newer one.
      const keep = prev && now - Number(prev.seen) <= TTL_MS && Number(prev.at) > at;
      const { error } = await supabase.from('mode_handoff').upsert(keep ? { key, pref: prev.pref, at: Number(prev.at), seen: now } : { key, pref: body.pref, at, seen: now });
      if (error) throw error;
      await supabase.from('mode_handoff').delete().lt('seen', now - DAY_MS); // nothing is kept beyond a day
      return res.status(200).json({ ok: true });
    }
    return res.status(405).json({ error: 'Method not allowed' });
  } catch (err) {
    console.error('API error:', err);
    return res.status(500).json({ error: `Server error: ${err.message || 'unknown'}` });
  }
}
