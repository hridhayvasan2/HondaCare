import { ELECTRIFIED, endpoint, fuseBoxes, loadContent, resolveVehicle, scopeList } from './_shared.js';

const variantJson = (v) => ({
  id: v.id, name: v.name, powertrain: v.powertrain, bodyStyle: v.body_style,
  hasPushStart: Boolean(v.has_push_start), isHybridOrEv: Boolean(v.is_hybrid_or_ev),
});

export default endpoint(async (params) => {
  const { year, driveSide, model, gen, variants, variant } = await resolveVehicle(params);
  const powertrain = variant.powertrain;
  const [boxes, content] = await Promise.all([
    fuseBoxes(gen.id, powertrain, driveSide),
    loadContent(['parts', 'shells', 'hvGuard']),
  ]);
  const hotspots = scopeList(content.parts, powertrain, Boolean(variant.has_push_start));
  const shown = new Set(hotspots.map((p) => p.id));
  const hvGuard = ELECTRIFIED.includes(powertrain);
  const base = content.shells.classes[variant.body_style] || content.shells.classes.SEDAN;
  const scale = content.shells.modelScale[model.slug] ?? 1;
  const shell = {};
  for (const [k, v] of Object.entries(base)) shell[k] = Math.round(v * scale * 1e4) / 1e4;
  shell.bodyStyle = variant.body_style;

  return {
    year, driveSide, driverSide: driveSide === 'LHD' ? 'left' : 'right',
    model: { slug: model.slug, name: model.name, defaultBodyClass: model.default_body_class },
    generation: { id: gen.id, genCode: gen.gen_code, name: gen.name, yearStart: gen.year_start, yearEnd: gen.year_end, bodyClass: gen.body_class, notes: gen.notes },
    variants: variants.map(variantJson),
    variant: variantJson(variant),
    safety: {
      hvGuard, isFullEv: powertrain === 'EV',
      hvBadge: hvGuard ? content.hvGuard.badge : null,
      hvWarning: hvGuard ? content.hvGuard.text : null,
      hiddenParts: content.parts.filter((p) => !shown.has(p.id)).map((p) => p.id),
      hiddenPartNames: content.parts.filter((p) => !shown.has(p.id)).map((p) => p.name),
    },
    fuseBoxes: boxes,
    shell,
    hotspots,
  };
});
