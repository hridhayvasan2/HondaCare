import { endpoint, fuseBoxes, loadContent, resolveVehicle, scopeList } from './_shared.js';

export default endpoint(async (params) => {
  const q = String(params.q || '').trim();
  const { year, driveSide, model, gen, variant } = await resolveVehicle(params);
  const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
  let fuses = [];
  const lights = [];
  if (tokens.length) {
    const [boxes, content] = await Promise.all([fuseBoxes(gen.id, variant.powertrain, driveSide), loadContent(['warningLights'])]);
    for (const box of boxes) {
      for (const s of box.slots) {
        const hay = [s.code, s.circuitName, s.category, `${s.amperage}a`, s.notes, box.title].join(' ').toLowerCase();
        if (tokens.every((t) => hay.includes(t))) {
          fuses.push({ slotId: s.id, code: s.code, circuitName: s.circuitName, amperage: s.amperage, category: s.category,
            diySafe: s.diySafe, tier: s.tier, boxType: box.boxType, boxTitle: box.title });
        }
      }
    }
    for (const light of scopeList(content.warningLights, variant.powertrain, Boolean(variant.has_push_start))) {
      const hay = [light.name, light.abbr, light.meaning, light.action, light.keywords || ''].join(' ').toLowerCase();
      if (tokens.every((t) => hay.includes(t))) {
        lights.push({ id: light.id, abbr: light.abbr, name: light.name, lamp: light.lamp, tier: light.tier, meaning: light.meaning });
      }
    }
  }
  fuses = fuses.slice(0, 40);
  return { q, model: model.slug, year, generation: { genCode: gen.gen_code, name: gen.name },
    fuses, warningLights: lights, total: fuses.length + lights.length };
});
