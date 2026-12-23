import { endpoint, listModels, parseYear, YEAR_MAX, YEAR_MIN } from './_shared.js';

export default endpoint(async (params) => {
  const year = parseYear(params.year, false);
  const { models, gens } = await listModels(year);
  if (year === null) {
    return {
      year: null, yearMin: YEAR_MIN, yearMax: YEAR_MAX,
      models: models.filter((m) => gens.some((g) => g.model_id === m.id)).map((m) => {
        const mine = gens.filter((g) => g.model_id === m.id);
        return { slug: m.slug, name: m.name, defaultBodyClass: m.default_body_class,
          yearStart: Math.min(...mine.map((g) => g.year_start)), yearEnd: Math.max(...mine.map((g) => g.year_end)) };
      }),
    };
  }
  const rows = [];
  for (const m of models) {
    for (const g of gens.filter((x) => x.model_id === m.id)) {
      rows.push({ slug: m.slug, name: m.name, defaultBodyClass: m.default_body_class,
        generation: { genCode: g.gen_code, name: g.name, yearStart: g.year_start, yearEnd: g.year_end, bodyClass: g.body_class } });
    }
  }
  return { year, yearMin: YEAR_MIN, yearMax: YEAR_MAX, models: rows };
});
