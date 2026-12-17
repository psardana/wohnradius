// Pure functions behind the page: which trip counts, which places pass, and in what order.

export const HOUSE = { floor: 140, plot: 450, build: 2600 }; // m², m², € per m² of floor area
export const NEAR_MIN = 10; // up to this many minutes over the limit is a near miss
export const EXTRAS = 3.6; // € per m² and month for heating and service charges, an assumption
const HOUSE_CALIBRATION = 1.09; // typical detached houses in five Munich districts against the estimate below
const STRETCH = { rent: 1.1, buy: 1.23 }; // this far over the budget still counts as a stretch
const STRETCH_PENALTY = 8; // points off the score, so that places within the budget come first unless they are clearly worse
const TRANSFER_TAX = { 'Baden-Württemberg': 5, Bayern: 3.5, Berlin: 6, Brandenburg: 6.5, Bremen: 5.5, Hamburg: 5.5, Hessen: 6, 'Mecklenburg-Vorpommern': 6, Niedersachsen: 5, 'Nordrhein-Westfalen': 6.5, 'Rheinland-Pfalz': 5, Saarland: 6.5, Sachsen: 5.5, 'Sachsen-Anhalt': 5, 'Schleswig-Holstein': 6.5, Thüringen: 5 };
const NOTARY = 2; // % for the notary and the land register
const AGENT = 3.57; // % for the buyer's half of the agent's fee
const PARK_RIDE_PENALTY = 3; // a trip without a car wins if it is at most this much slower
const DRIVE_PENALTY = 5;
const SHORTLIST = 10;

export const defaults = (layer) => ({
  maxT: layer === 'rent' ? 40 : 45,
  modes: layer === 'rent' ? ['transit', 'pr'] : ['transit', 'pr', 'drive'],
  types: layer === 'rent' ? ['city', 'urban', 'regional', 'village'] : ['urban', 'regional', 'village'],
  noBus: false,
  rush: 1.5,
  maxPrice: null,
  budget: null,
  size: layer === 'rent' ? 75 : HOUSE.floor,
  maxShop: 15,
  minOut: 0,
  weights: layer === 'rent'
    ? { commute: 3, price: 2, green: 2, family: 1, shops: 1, historic: 0 }
    : { commute: 2, price: 2, green: 2, family: 2, shops: 1, historic: 1 },
});

const clamp = (x) => Math.max(0, Math.min(1, x));

export const driveMin = (car, rush) => (car ? Math.round(car.free * rush) : null);

const startsWithBus = (trip) => trip.legs.find((l) => l.m !== 'WALK')?.m === 'BUS';

/** The trip that counts for a place: {t, mode}, or null when no chosen way of travelling works. */
export function best(times, o) {
  if (!times) return null;
  const options = [];
  if (o.modes.includes('transit') && times.pt && !(o.noBus && startsWithBus(times.pt))) options.push([times.pt.t, 'transit', 0]);
  if (o.modes.includes('pr') && times.pr) options.push([times.pr.t, 'pr', PARK_RIDE_PENALTY]);
  if (o.modes.includes('drive') && times.car) options.push([driveMin(times.car, o.rush), 'drive', DRIVE_PENALTY]);
  if (!options.length) return null;
  options.sort((a, b) => a[0] + a[2] - b[0] - b[2]);
  return { t: options[0][0], mode: options[0][1] };
}

export const status = (trip, maxT) => (!trip ? 'none' : trip.t <= maxT ? 'ok' : trip.t <= maxT + NEAR_MIN ? 'near' : 'far');

/** Fewer prices than this say nothing about what is cheap or dear. */
export const MIN_PRICES = 5;

/** A detached house with this much floor area: the average of two estimates, one from house prices per m² and one
 *  from the land price plus the building. {value, parts}, or null without either figure. */
export function house(p, size = HOUSE.floor) {
  const land = p.ask_land ?? p.land;
  const parts = [p.ask_house != null && p.ask_house * size, land != null && land * HOUSE.plot + HOUSE.build * size].filter(Boolean);
  if (!parts.length) return null;
  const asked = p.ask_house != null || p.ask_land != null;
  const mean = parts.reduce((x, y) => x + y, 0) / parts.length;
  return { value: asked ? HOUSE_CALIBRATION * mean : mean, source: asked ? 'asking' : 'land' };
}

/** The price of a place: {value, source, wide}. Rents are € per m² without heating, houses a total.
 *  Sources: 'own' (your figures), 'asking' (today's adverts, your own figure first), and the open data, which is
 *  'census' for rents and 'land' for houses. Without a source, the first that exists. `wide` marks an average for a
 *  whole district. */
export function priceOf(place, layer, source = null, size = HOUSE.floor) {
  const p = place.price || {};
  const own = layer === 'rent' ? p.own_rent : p.own_house;
  if (own != null && (!source || source === 'own' || source === 'asking')) return { value: own, source: 'own', wide: false };
  if (source === 'own') return null;
  if (layer === 'rent') {
    if (p.ask_rent != null && (!source || source === 'asking')) return { value: p.ask_rent, source: 'asking', wide: !!p.ask_rent_wide };
    return p.rent != null && source !== 'asking' ? { value: p.rent, source: 'census', wide: false } : null;
  }
  const h = house(source === 'land' ? { land: p.land } : p, size);
  if (!h || (source && h.source !== source)) return null;
  return { ...h, wide: h.source === 'asking' && p.ask_land_wide !== false };
}

/** Asking prices and census rents measure different things, so one ranking uses only one kind: today's asking prices,
 *  else your own figures once there are enough to compare, else the open data. */
export function priceSource(places, layer) {
  const enough = (source) => places.filter((p) => priceOf(p, layer, source)?.source === source).length >= MIN_PRICES;
  return ['asking', 'own', layer === 'rent' ? 'census' : 'land'].find(enough) || null;
}

/** What a place costs you: a month's rent with heating, or the price of the house. Census rents are years old and
 *  well below what a new lease costs, so they give no such figure. */
export function cost(price, layer, size) {
  if (!price || price.source === 'census') return null;
  return layer === 'rent' ? (price.value + EXTRAS) * size : price.value;
}

/** 'fits', 'stretch' or 'over'; null without a budget or a price. */
export function verdict(total, budget, layer) {
  if (total == null || !budget) return null;
  return total <= budget ? 'fits' : total <= budget * STRETCH[layer] ? 'stretch' : 'over';
}

/** Taxes and fees on top of a house: {tax, notary, agent, percent, total}. */
export function purchaseCosts(value, state) {
  const tax = TRANSFER_TAX[state];
  if (tax == null) return null;
  const percent = tax + NOTARY + AGENT;
  return { tax, notary: NOTARY, agent: AGENT, percent, total: (value * percent) / 100 };
}

/** Cheap and dear ends of the price mark: the 10th and 90th percentile. */
export function priceScale(places, layer, size) {
  const source = priceSource(places, layer);
  if (!source) return null;
  const v = places.map((p) => priceOf(p, layer, source, size)).filter(Boolean).map((x) => x.value).sort((a, b) => a - b);
  const at = (q) => v[Math.round(q * (v.length - 1))];
  const [lo, hi] = [at(0.1), at(0.9)];
  return { source, lo, hi: Math.max(hi, lo * 1.05), min: v[0], max: v[v.length - 1] };
}

export function marks(place, trip, layer, o, scale) {
  const s = place.scores;
  const price = scale && priceOf(place, layer, scale.source, o.size);
  return {
    commute: clamp((o.maxT + 5 - trip.t) / Math.max(10, o.maxT - 15)),
    price: price ? clamp((scale.hi - price.value) / (scale.hi - scale.lo)) : null,
    green: (s.nature + s.quiet) / 200,
    family: s.family / 100,
    shops: s.shops / 100,
    historic: s.historic / 100,
  };
}

/** Weighted average of the marks, 0-100. A criterion without data is left out instead of counting as bad. */
export function score(m, weights) {
  let sum = 0;
  let total = 0;
  for (const [k, w] of Object.entries(weights)) {
    if (!w || m[k] == null) continue;
    sum += w * m[k];
    total += w;
  }
  return total ? Math.round((1000 * sum) / total) / 10 : 0;
}

export function shopOk(nb, maxMin) {
  if (nb.supermarket_m != null && nb.supermarket_m <= 1000) return true;
  return nb.supermarket_drive != null && nb.supermarket_drive <= maxMin;
}

/** Every filter except the time limit. The price limit looks at the same kind of price as the ranking. */
export function passes(place, layer, o, source = null) {
  if (!o.types.includes(place.type)) return false;
  if (!shopOk(place.nb, o.maxShop)) return false;
  if ((place.nb.cafe || 0) + (place.nb.restaurant || 0) < (o.minOut || 0)) return false;
  const price = priceOf(place, layer, source, o.size);
  if (verdict(cost(price, layer, o.size), o.budget, layer) === 'over') return false;
  return !(o.maxPrice != null && price && price.value > o.maxPrice);
}

/** Places with their trip, status and score. */
export function evaluate(places, times, layer, o) {
  const scale = priceScale(places, layer, o.size);
  const out = [];
  for (const place of places) {
    const trip = best(times[place.id], o);
    if (!trip) continue;
    const m = marks(place, trip, layer, o, scale);
    const price = scale && priceOf(place, layer, scale.source, o.size);
    const stretch = verdict(cost(price, layer, o.size), o.budget, layer) === 'stretch';
    out.push({ place, trip, marks: m, score: score(m, o.weights) - (stretch ? STRETCH_PENALTY : 0), status: status(trip, o.maxT), passes: passes(place, layer, o, scale?.source) });
  }
  return out;
}

/** The best places, at most one per town and a few per city, so the list shows real alternatives. */
export function shortlist(results, n = SHORTLIST) {
  const seen = new Map();
  const out = [];
  const eligible = results.filter((r) => r.passes && r.status === 'ok' && (r.place.city || r.place.kind !== 'suburb'));
  for (const r of eligible.sort((a, b) => b.score - a.score || a.trip.t - b.trip.t)) {
    const key = `${r.place.district}/${r.place.town}`;
    const used = seen.get(key) || 0;
    const most = !r.place.city ? 1 : r.place.town === r.place.city_name ? 4 : 2; // some cities have no districts on the map
    if (used >= most) continue;
    seen.set(key, used + 1);
    out.push(r);
    if (out.length === n) break;
  }
  return out;
}

/** A trip as pieces of time, in order: [{kind, min, line}]. Waiting is whatever the legs leave over; it is put before
 *  the first change, or before boarding if there is none. */
export function pieces(times, mode, rush = 1) {
  if (mode === 'drive') return [{ kind: 'car', min: driveMin(times.car, rush) }];
  if (mode === 'pr') {
    const { t, drive, train } = times.pr;
    return [{ kind: 'car', min: drive }, { kind: 'wait', min: Math.max(0, t - drive - train) }, { kind: 'rail', min: train }];
  }
  const kinds = { WALK: 'walk', BUS: 'bus', COACH: 'bus', TRAM: 'tram', SUBWAY: 'ubahn' };
  const out = times.pt.legs.map((l) => ({ kind: kinds[l.m] || (/^S\s?\d/.test(l.line || '') ? 'sbahn' : 'rail'), min: l.min, line: l.line }));
  const wait = times.pt.t - out.reduce((n, x) => n + x.min, 0);
  if (wait > 0) {
    const rides = out.flatMap((x, i) => (x.kind === 'walk' ? [] : [i]));
    out.splice(rides[1] ?? rides[0] ?? 0, 0, { kind: 'wait', min: wait });
  }
  return out.filter((x) => x.min > 0);
}
