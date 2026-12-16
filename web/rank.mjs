// Pure functions behind the page: which trip counts, which places pass, and in what order.

export const HOUSE = { floor: 140, plot: 450, build: 2600 }; // m², m², € per m² of floor area
export const NEAR_MIN = 10; // up to this many minutes over the limit is a near miss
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
  maxShop: 15,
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

/** The price of a place: {value, source}, your own figure first, or only from one source if that is given.
 *  Rents are € per m², houses a rough total. */
export function priceOf(place, layer, source = null) {
  const p = place.price || {};
  const own = layer === 'rent' ? p.own_rent : p.own_house;
  if (own != null && (!source || source === 'own')) return { value: own, source: 'own' };
  if (source === 'own') return null;
  if (layer === 'rent') return p.rent != null ? { value: p.rent, source: 'census' } : null;
  return p.land != null ? { value: p.land * HOUSE.plot + HOUSE.build * HOUSE.floor, source: 'land' } : null;
}

/** Your own figures and the open ones measure different things, so one ranking uses only one kind:
 *  yours once there are enough of them to compare, the open ones until then. */
export function priceSource(places, layer) {
  const enough = (source) => places.filter((p) => priceOf(p, layer, source)?.source === source).length >= MIN_PRICES;
  return ['own', layer === 'rent' ? 'census' : 'land'].find(enough) || null;
}

/** Cheap and dear ends of the price mark: the 10th and 90th percentile. */
export function priceScale(places, layer) {
  const source = priceSource(places, layer);
  if (!source) return null;
  const v = places.map((p) => priceOf(p, layer, source)).filter(Boolean).map((x) => x.value).sort((a, b) => a - b);
  const at = (q) => v[Math.round(q * (v.length - 1))];
  const [lo, hi] = [at(0.1), at(0.9)];
  return { source, lo, hi: Math.max(hi, lo * 1.05), min: v[0], max: v[v.length - 1] };
}

export function marks(place, trip, layer, o, scale) {
  const s = place.scores;
  const price = scale && priceOf(place, layer, scale.source);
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
  const price = priceOf(place, layer, source);
  return !(o.maxPrice != null && price && price.value > o.maxPrice);
}

/** Places with their trip, status and score. */
export function evaluate(places, times, layer, o) {
  const scale = priceScale(places, layer);
  const out = [];
  for (const place of places) {
    const trip = best(times[place.id], o);
    if (!trip) continue;
    const m = marks(place, trip, layer, o, scale);
    out.push({ place, trip, marks: m, score: score(m, o.weights), status: status(trip, o.maxT), passes: passes(place, layer, o, scale?.source) });
  }
  return out;
}

/** The best places, at most one per town and two per city district, so the list shows real alternatives. */
export function shortlist(results, n = SHORTLIST) {
  const seen = new Map();
  const out = [];
  const eligible = results.filter((r) => r.passes && r.status === 'ok' && (r.place.city || r.place.kind !== 'suburb'));
  for (const r of eligible.sort((a, b) => b.score - a.score || a.trip.t - b.trip.t)) {
    const key = `${r.place.district}/${r.place.town}`;
    const used = seen.get(key) || 0;
    if (used >= (r.place.city ? 2 : 1)) continue;
    seen.set(key, used + 1);
    out.push(r);
    if (out.length === n) break;
  }
  return out;
}
