import { ApiError, endpoint, loadContent, POWERTRAINS, scopeItem, scopeList } from './_shared.js';

export default endpoint(async (params) => {
  const powertrain = String(params.powertrain || '').trim().toUpperCase() || null;
  if (powertrain && !POWERTRAINS.includes(powertrain)) throw new ApiError(400, 'powertrain must be one of GAS, HYBRID, PHEV, EV');
  const rawPush = params.pushStart;
  const push = rawPush == null || rawPush === '' ? null : ['1', 'true', 'True'].includes(String(rawPush));
  const c = await loadContent(['tiers', 'fuseSwapWarning', 'hvGuard', 'situations', 'warningLights', 'stopCauses',
    'underHoodChecks', 'stoppedWorking', 'startMatcher', 'maintenanceMinder', 'solveSequences']);
  const sequences = {};
  for (const [id, seq] of Object.entries(c.solveSequences)) {
    const scoped = scopeItem(seq, powertrain, push);
    if (!scoped) continue;
    scoped.id = id;
    scoped.steps = scopeList(seq.steps, powertrain, push);
    sequences[id] = scoped;
  }
  return {
    powertrain, pushStart: push,
    tiers: c.tiers, fuseSwapWarning: c.fuseSwapWarning, hvGuard: c.hvGuard,
    situations: c.situations,
    warningLights: scopeList(c.warningLights, powertrain, push),
    stopCauses: scopeList(c.stopCauses, powertrain, push),
    underHoodChecks: scopeList(c.underHoodChecks, powertrain, push),
    stoppedWorking: scopeList(c.stoppedWorking, powertrain, push),
    startMatcher: { ...c.startMatcher, options: scopeList(c.startMatcher.options, powertrain, push) },
    maintenanceMinder: c.maintenanceMinder,
    solveSequences: sequences,
  };
});
