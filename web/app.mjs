import * as rank from './rank.mjs';

const REPO = 'https://github.com/psardana/wohnradius';
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const eur = (n) => '€' + Math.round(n).toLocaleString('en-US');
const km = (m) => (m == null ? '–' : m < 1000 ? Math.round(m / 10) * 10 + ' m' : (m / 1000).toFixed(1) + ' km');
const plural = (n, one, many = one + 's') => `${n || 'no'} ${n === 1 ? one : many}`;
const narrow = () => innerWidth <= 820;

const MODES = { transit: 'Public transport', pr: 'Park and ride', drive: 'Drive all the way' };
const TYPES = { city: 'City quarter', urban: 'S-Bahn or U-Bahn place', regional: 'Regional train place', village: 'No station nearby' };
const CRITERIA = { commute: 'Short commute', price: 'Low prices', green: 'Nature and quiet', family: 'Schools and childcare', shops: 'Supermarket close by', historic: 'Old buildings' };
const BANDS = [[25, '--t1'], [30, '--t2'], [35, '--t3'], [40, '--t4'], [Infinity, '--t5']];
const LEG = { BUS: 'Bus', TRAM: 'Tram', FERRY: 'Ferry' };

const S = { layer: 'rent', tab: 'short', sel: null, near: true, far: false, o: { rent: rank.defaults('rent'), buy: rank.defaults('buy') } };
let index, city, work, results = [], top = [], byId = new Map(), map, ready = false;
let pins = [], pinOn = null, message = '', job = null, poll = null;

/* ---------------------------------------------------------------- settings */
const KEY = 'wohnradius-settings-1';
function loadSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    for (const layer of ['rent', 'buy']) {
      const d = S.o[layer];
      for (const k of Object.keys(d)) if (saved[layer]?.[k] !== undefined && k !== 'maxPrice') d[k] = k === 'weights' ? { ...d.weights, ...saved[layer].weights } : saved[layer][k];
    }
  } catch { /* private window or damaged entry: keep the defaults */ }
}
function saveSettings() {
  try { localStorage.setItem(KEY, JSON.stringify(S.o)); } catch { /* not kept, still works */ }
}

/* -------------------------------------------------------------------- data */
const getJson = async (path) => {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
};
async function post(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const d = await r.json();
  if (d.error) throw new Error(d.error);
  return d;
}
const opts = () => S.o[S.layer];

function compute() {
  results = rank.evaluate(city.places, work.places, S.layer, opts());
  byId = new Map(results.map((r) => [r.place.id, r]));
  top = rank.shortlist(results);
  if (S.sel && !byId.has(S.sel)) S.sel = null;
}

const shown = (r) => r.passes && (r.status === 'ok' || (r.status === 'near' && S.near) || (r.status === 'far' && S.far));
const colour = (r) => (r.status === 'near' ? css('--near') : r.status === 'far' ? css('--far') : css(BANDS.find(([t]) => r.trip.t <= t)[1]));

/* --------------------------------------------------------------------- map */
const collection = (features) => ({ type: 'FeatureCollection', features });
const point = (lon, lat, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties });

function placesGeo() {
  const order = new Map(top.map((r, i) => [r.place.id, i + 1]));
  return collection(results.filter((r) => shown(r) || r.place.id === S.sel).map((r) => {
    const p = r.place, n = order.get(p.id) || 0;
    return point(p.lon, p.lat, { id: p.id, name: p.name, t: r.trip.t, c: colour(r), st: r.status, rank: n, sel: S.sel === p.id ? 1 : 0,
      r: n ? 11 : r.status === 'far' ? 4 : r.status === 'near' ? 5.5 : 7 });
  }));
}
const pinsGeo = () => collection(pins.map((p) => {
  const t = p.times?.[work.workplace.slug]?.am?.t;
  return point(p.lon, p.lat, { id: p.id, kind: p.kind, label: (t != null ? t + ' min' : 'no time yet') + (p.price ? ' · ' + eur(p.price) : '') });
}));

async function drawMap() {
  const layers = await getJson('basemap-layers.json');
  const base = new URL('.', location.href).href;
  maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile);
  const [w, s, e, n] = city.bounds;
  map = new maplibregl.Map({
    container: 'map', center: [work.workplace.lon, work.workplace.lat], zoom: 9.6, minZoom: 8, maxZoom: 15, attributionControl: false,
    maxBounds: [[w, s], [e, n]],
    style: { version: 8, glyphs: base + 'fonts/{fontstack}/{range}.pbf', sprite: base + 'sprites/light', layers,
      sources: { protomaps: { type: 'vector', url: `pmtiles://${base}tiles/${city.id}.pmtiles`, attribution: '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a> · Protomaps' } } },
  });
  map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right');
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
  await new Promise((done) => map.on('load', done));
  const at = (a, b) => ['interpolate', ['linear'], ['zoom'], 8, a, 13, b];
  const font = { 'text-font': ['Noto Sans Medium'] };
  const halo = { 'text-halo-color': '#fff', 'text-halo-width': 1.5 };
  const src = (id, data) => map.addSource(id, { type: 'geojson', data });
  src('rail', `data/${city.id}/rail.geojson`);
  src('stations', `data/${city.id}/stations.geojson`);
  src('places', placesGeo());
  src('pins', pinsGeo());
  src('work', point(work.workplace.lon, work.workplace.lat, {}));
  const line = (cls, a, b, dash) => map.addLayer({ id: cls, type: 'line', source: 'rail', filter: ['==', ['get', 'cls'], cls],
    paint: { 'line-color': css('--' + cls), 'line-width': at(a, b), ...(dash && { 'line-dasharray': dash }) } });
  line('regional', 1.2, 3, [4, 1.2]);
  line('ubahn', 1.2, 3);
  line('sbahn', 1.8, 4.2);
  map.addLayer({ id: 'stations', type: 'circle', source: 'stations', minzoom: 9.5, paint: { 'circle-radius': at(2, 4.5), 'circle-color': '#fff', 'circle-stroke-color': ['case', ['get', 'urban'], css('--sbahn'), css('--regional')], 'circle-stroke-width': 1.6 } });
  map.addLayer({ id: 'places-sel', type: 'circle', source: 'places', filter: ['==', ['get', 'sel'], 1], paint: { 'circle-radius': 17, 'circle-color': 'rgba(13,92,99,.18)', 'circle-stroke-color': css('--accent'), 'circle-stroke-width': 2 } });
  map.addLayer({ id: 'places', type: 'circle', source: 'places', layout: { 'circle-sort-key': ['-', ['get', 'rank'], ['*', 100, ['min', 1, ['get', 'rank']]]] }, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', ['get', 'r'], 0.65], 12, ['*', ['get', 'r'], 1.25]], 'circle-color': ['get', 'c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 } });
  map.addLayer({ id: 'place-rank', type: 'symbol', source: 'places', filter: ['>', ['get', 'rank'], 0], layout: { ...font, 'text-field': ['to-string', ['get', 'rank']], 'text-size': 11.5, 'text-allow-overlap': true, 'text-ignore-placement': true }, paint: { 'text-color': '#fff', 'text-halo-color': 'rgba(0,0,0,.5)', 'text-halo-width': 0.9 } });
  map.addLayer({ id: 'place-label', type: 'symbol', source: 'places', minzoom: 10, filter: ['!=', ['get', 'st'], 'far'], layout: { ...font, 'symbol-sort-key': ['case', ['>', ['get', 'rank'], 0], ['get', 'rank'], ['+', 20, ['get', 't']]], 'text-field': ['concat', ['get', 'name'], ' · ', ['to-string', ['get', 't']], ' min'], 'text-size': 12, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true }, paint: { 'text-color': '#1d2a2c', ...halo } });
  map.addLayer({ id: 'work', type: 'circle', source: 'work', paint: { 'circle-radius': 8, 'circle-color': '#111', 'circle-stroke-color': '#ffd23f', 'circle-stroke-width': 3 } });
  map.addLayer({ id: 'work-label', type: 'symbol', source: 'work', layout: { ...font, 'text-field': 'Work', 'text-size': 12.5, 'text-offset': [0, -1.4] }, paint: { 'text-color': '#111', 'text-halo-color': '#ffd23f', 'text-halo-width': 2 } });
  map.addLayer({ id: 'pins', type: 'circle', source: 'pins', paint: { 'circle-radius': 9, 'circle-color': ['case', ['==', ['get', 'kind'], 'buy'], '#b3261e', '#1f4fd1'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } });
  map.addLayer({ id: 'pins-label', type: 'symbol', source: 'pins', layout: { ...font, 'text-field': ['get', 'label'], 'text-size': 12, 'text-offset': [0, -1.5], 'text-allow-overlap': true }, paint: { 'text-color': '#111', ...halo } });
  // one handler, so that a click on overlapping dots opens only the top one
  map.on('click', (ev) => {
    const hit = map.queryRenderedFeatures(ev.point, { layers: ['pins', 'places', 'stations'] })[0];
    if (!hit) return;
    const p = hit.properties;
    if (hit.layer.id === 'places') select(p.id, false);
    else if (hit.layer.id === 'pins') { pinOn = p.id; S.sel = null; S.tab = 'mine'; sheet(''); refresh(); document.getElementById('pin-' + pinOn)?.scrollIntoView({ block: 'center' }); }
    else new maplibregl.Popup({ closeButton: false }).setLngLat(hit.geometry.coordinates).setHTML(`<b>${esc(p.name)}</b><br>${esc(p.lines)}<br>${esc(p.peak)} trains an hour to ${esc(city.name)} at peak${p.lots ? '<br>Park and ride' + (p.spaces ? `: ${esc(p.spaces)} spaces` : '') : ''}`).addTo(map);
  });
  for (const l of ['places', 'pins', 'stations']) {
    map.on('mouseenter', l, () => { map.getCanvas().style.cursor = 'pointer'; });
    map.on('mouseleave', l, () => { map.getCanvas().style.cursor = ''; });
  }
  ready = true;
}
function draw() {
  if (!ready) return;
  map.getSource('places').setData(placesGeo());
  map.getSource('pins').setData(pinsGeo());
}
function flyTo(lon, lat, zoom) {
  if (ready) map.easeTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), zoom), padding: narrow() ? { top: 60, bottom: innerHeight * 0.46, left: 0, right: 0 } : { left: 420, top: 0, right: 0, bottom: 0 } });
}

/* ------------------------------------------------------------------ panels */
const row = (k, v) => (v == null || v === '' ? '' : `<div class="row"><span>${k}</span><span>${v}</span></div>`);
const leg = (l) => (l.m === 'WALK' ? `Walk ${l.min} min` : `${esc([LEG[l.m], l.line].filter(Boolean).join(' '))}: ${esc(l.from)} → ${esc(l.to)} (${l.min} min)`);
const legs = (t) => `<ol class="legs">${t.legs.map((l) => `<li>${leg(l)}</li>`).join('')}</ol>`;
const whereIs = (p) => (p.city ? `${city.name}, ${p.town}` : [p.town !== p.name && p.town, p.district].filter(Boolean).join(', '));
const shopText = (nb) => (nb.supermarket_m != null && nb.supermarket_m <= 1000 ? `supermarket ${km(nb.supermarket_m)} away` : nb.supermarket_drive != null ? `supermarket ${Math.max(1, Math.round(nb.supermarket_drive))} min by car` : 'no supermarket found nearby');

function priceText(p, layer) {
  const x = rank.priceOf(p, layer);
  if (!x) return null;
  if (layer === 'rent') return x.source === 'own' ? `€${x.value.toFixed(2)}/m² (your figure)` : `€${x.value.toFixed(2)}/m² cold, existing tenants 2022`;
  return x.source === 'own' ? `house about ${eur(x.value)} (your figure)` : `house very roughly ${eur(Math.round(x.value / 10000) * 10000)}`;
}
function reasons(r) {
  const { nb, scores } = r.place;
  const out = [MODES[r.trip.mode].toLowerCase(), priceText(r.place, S.layer), shopText(nb)];
  if (nb.forest_pct >= 20) out.push(`${nb.forest_pct}% forest within 2 km`);
  if (nb.lake && nb.lake_m <= 3000) out.push(`${nb.lake} ${km(nb.lake_m)} away`);
  if (scores.family >= 80) out.push('schools and childcare close by');
  if (scores.quiet >= 65) out.push('away from motorway and main line');
  return out.filter(Boolean).join(' · ');
}
const listCard = (r, n) => `<button class="card" data-place="${r.place.id}"><span class="t"><i style="--c:${colour(r)}"></i>${r.trip.t} min</span>${n ? `<span class="n">${n}</span>` : ''}<b>${esc(r.place.name)}</b> <span class="sub">${esc(whereIs(r.place))}</span><div class="why">${esc(reasons(r))}</div></button>`;

function priceNote() {
  const source = rank.priceSource(city.places, S.layer);
  const own = city.places.filter((p) => rank.priceOf(p, S.layer)?.source === 'own').length;
  if (source === 'own') return `The ranking uses your own figures, which cover ${plural(own, 'place')}. Places without one are ranked on everything else, so a dear one can look better than it is.`;
  return openPriceNote(source) + (own ? ` You have ${plural(own, 'figure')} of your own; the ranking uses them from ${rank.MIN_PRICES} on.` : '');
}
function openPriceNote(source) {
  if (S.layer === 'rent') return 'Rents are what existing tenants paid in the 2022 census. New leases cost clearly more, so use them to compare places, not to plan a budget.';
  if (source === 'land') return 'House prices are a rough estimate from official land values. Use them to compare places only.';
  return `${city.state} does not publish its land values as open data, so this ranking has no prices: it uses the commute and the neighbourhood.${index.demo ? '' : ' You can add your own figures in prices.csv.'}`;
}

function shortPanel() {
  const o = opts(), note = priceNote();
  let h = `<h2>${S.layer === 'rent' ? 'Best places to rent' : 'Best places to buy'}</h2>
  <div class="sub">At most ${o.maxT} min door to door, arriving by 9:00 on a school-day Tuesday. One place per town, two per city district.</div>`;
  if (work.workplace.example) h += `<div class="note">These times are to an <b>example workplace</b>: ${esc(work.workplace.label)}. ${index.demo ? `To use your own, <a href="${REPO}#quick-start">run Wohnradius on your computer</a>.` : 'Add your own under Workplace.'}</div>`;
  if (note) h += `<div class="note">${esc(note)}</div>`;
  h += top.length ? top.map((r, i) => listCard(r, i + 1)).join('') : '<p>No place passes these filters. Allow a longer commute or switch on more kinds of places.</p>';
  const near = results.filter((r) => r.passes && r.status === 'near').sort((a, b) => b.score - a.score).slice(0, 5);
  if (near.length) h += `<h3>Just over the limit</h3>${near.map((r) => listCard(r)).join('')}`;
  const ok = results.filter((r) => r.passes && r.status === 'ok').length;
  return h + `<p class="sub">${plural(ok, 'place')} within the limit, of ${city.places.length} compared.</p>`;
}

function placePanel(r) {
  const p = r.place, nb = p.nb, t = work.places[p.id], o = opts(), pr = p.price;
  const st = results.length && city.stationsByName?.get(p.station);
  const badge = { ok: '<span class="badge">within limit</span>', near: '<span class="badge near">near miss</span>', far: '<span class="badge far">too far</span>' }[r.status];
  let h = `<button class="back" data-back>‹ Back</button><h2>${esc(p.name)} ${badge}</h2>
  <div class="sub">${esc(whereIs(p))} · ${TYPES[p.type]}${p.pop ? ` · ${p.pop.toLocaleString('en-US')} people` : ''}</div>
  <h3>Commute to ${esc(work.workplace.label)}</h3>
  ${row('Best option', `<b>${r.trip.t} min</b>, ${MODES[r.trip.mode].toLowerCase()}`)}`;
  if (t.pt) h += row('Public transport', `<b>${t.pt.t} min</b>, ${plural(t.pt.ch, 'change')}<br>leave ${t.pt.dep}, arrive ${t.pt.arr}`) + legs(t.pt);
  if (t.pr) h += row('Park and ride', `<b>${t.pr.t} min</b> via ${esc(t.pr.st)}<br>${t.pr.drive} min drive (${t.pr.km} km), ${city.assume.park_min} min to park, ${t.pr.train} min onward`);
  if (t.car) h += row('By car', `<b>about ${rank.driveMin(t.car, o.rush)} min</b> at rush hour<br>${t.car.free} min on empty roads × ${o.rush}, ${t.car.km} km`);
  h += row('Back after 17:30', t.pm != null ? `${t.pm} min by public transport` : null) + row('Last trip home', t.last ? `leaves at ${t.last}` : null);
  if (!p.city && st) h += `<h3>Nearest station</h3>${row('Station', `${esc(st.name)}, ${km(p.station_m)} from the centre`)}${row('Lines', esc(st.lines))}${row(`Trains to ${esc(city.name)}`, `${st.peak} an hour at peak, ${st.off} off-peak`)}${row('Park and ride', st.lots ? (st.spaces ? `${st.spaces} spaces mapped` : `${plural(st.lots, 'car park')}, size not mapped`) : 'none mapped')}`;
  h += '<h3>Prices</h3>';
  h += row('Your rent figure', pr.own_rent != null ? `€${pr.own_rent.toFixed(2)}/m²` : null) + row('Your house figure', pr.own_house != null ? eur(pr.own_house) : null) + row('Your note', pr.own_note ? esc(pr.own_note) : null);
  h += row('Rent in the 2022 census', pr.rent != null ? `€${pr.rent.toFixed(2)}/m² cold, average of ${pr.rent_flats.toLocaleString('en-US')} rented flats within ${km(pr.rent_radius)}; new leases cost more` : 'too few rented flats nearby');
  if (pr.land != null) h += row('Official land value', `€${pr.land.toLocaleString('en-US')}/m² (1 Jan ${pr.land_year}, residential)`) + row('Detached house', `very roughly ${eur(Math.round((pr.land * rank.HOUSE.plot + rank.HOUSE.build * rank.HOUSE.floor) / 10000) * 10000)}<br>${rank.HOUSE.plot} m² plot and ${rank.HOUSE.floor} m² house at ${eur(rank.HOUSE.build)}/m²`);
  else if (!city.has_land) h += row('Land value', `not open data in ${esc(city.state)}`);
  const bars = [['Supermarket close by', 'shops'], ['Nature', 'nature'], ['Quiet', 'quiet'], ['Schools and childcare', 'family'], ['Old buildings', 'historic']];
  h += `<h3>Neighbourhood</h3><div class="bars">${bars.map(([k, f]) => `<span>${k}</span><div class="bar"><i style="width:${p.scores[f]}%"></i></div><b>${p.scores[f]}</b>`).join('')}</div>
  ${row('Shops', `${plural(nb.supermarket, 'supermarket')}, ${plural(nb.bakery, 'bakery', 'bakeries')}, ${plural(nb.pharmacy, 'pharmacy', 'pharmacies')}; ${shopText(nb)}`)}
  ${row('Going out', `${plural(nb.cafe, 'cafe')}, ${plural(nb.restaurant, 'restaurant')}`)}
  ${row('Doctors', nb.doctor)}
  ${row('Childcare', `${nb.kita} within a walk, ${nb.kita_2km} within 2 km; ${plural(nb.playground, 'playground')}`)}
  ${row('Schools', `primary ${km(nb.primary_m)}, secondary ${km(nb.secondary_m)}`)}
  ${row('Nature', `${nb.forest_pct}% forest, ${nb.protected_pct}% protected within 2 km${nb.lake ? `; ${esc(nb.lake)} ${km(nb.lake_m)}` : ''}`)}
  ${row('Noise', `motorway ${esc(nb.motorway || '')} ${km(nb.motorway_m)}, railway ${km(nb.rail_m)}, airport ${nb.airport_km} km`)}
  <p class="src">Counts are within about 900 m of the centre, from OpenStreetMap, which can miss things. Distances are straight lines.</p>`;
  return h;
}

const slider = (id, label, value, text, min, max, step, hint = '') => `<label class="sl">${label} <output>${text}</output><input type="range" data-slide="${id}" min="${min}" max="${max}" step="${step}" value="${value}"></label>${hint && `<div class="sub">${hint}</div>`}`;
const WEIGHT = ['off', 'a little', 'normal', 'a lot'];
const sliders = {
  maxT: { set: (o, v) => { o.maxT = v; }, text: (v) => `${v} min` },
  maxShop: { set: (o, v) => { o.maxShop = v; }, text: (v) => `${v} min` },
  rush: { set: (o, v) => { S.o.rent.rush = S.o.buy.rush = v; }, text: (v) => `× ${v.toFixed(1)}` },
  maxPrice: { set: (o, v) => { const s = rank.priceScale(city.places, S.layer); o.maxPrice = v >= priceRange(s).max ? null : v; }, text: (v) => priceLabel(v) },
};
const priceRange = (s) => (S.layer === 'rent' ? { min: Math.floor(s.lo), max: Math.ceil(s.max), step: 0.5 } : { min: Math.floor(s.lo / 50000) * 50000, max: Math.ceil(s.max / 50000) * 50000, step: 50000 });
const priceLabel = (v) => { const s = rank.priceScale(city.places, S.layer); return v >= priceRange(s).max ? 'any' : S.layer === 'rent' ? `€${v.toFixed(2)}/m²` : eur(v); };

function filtersPanel() {
  const o = opts(), scale = rank.priceScale(city.places, S.layer);
  const chip = (group, k, label, on) => `<button class="chip" data-group="${group}" data-k="${k}" aria-pressed="${on}">${label}</button>`;
  const range = scale && priceRange(scale), price = scale && (o.maxPrice ?? range.max);
  return `<h2>Filters</h2>
  ${slider('maxT', 'Door to door, at most', o.maxT, `${o.maxT} min`, 20, 70, 5)}
  ${scale ? slider('maxPrice', S.layer === 'rent' ? (scale.source === 'own' ? 'Rent per m²' : 'Rent in the 2022 census') : 'Detached house', price, priceLabel(price), range.min, range.max, range.step) : ''}
  ${slider('maxShop', 'Nearest supermarket by car', o.maxShop, `${o.maxShop} min`, 2, 20, 1, 'One within a 1 km walk always passes.')}
  <h3>How you travel</h3><div class="chips">${Object.entries(MODES).map(([k, v]) => chip('modes', k, v, o.modes.includes(k))).join('')}${chip('flag', 'noBus', 'Not starting with a bus', o.noBus)}</div>
  ${slider('rush', 'Rush hour, against empty roads', o.rush, `× ${o.rush.toFixed(1)}`, 1, 2.5, 0.1, 'An assumption: there is no open traffic data. Check one drive you know and adjust it.')}
  <h3>Kind of place</h3><div class="chips">${Object.entries(TYPES).map(([k, v]) => chip('types', k, v, o.types.includes(k))).join('')}</div>
  <h3>What matters to you</h3>
  ${Object.entries(CRITERIA).filter(([k]) => k !== 'price' || scale).map(([k, v]) => slider('w-' + k, v, o.weights[k], WEIGHT[o.weights[k]], 0, 3, 1)).join('')}
  <h3>Also on the map</h3><div class="chips">${chip('show', 'near', 'Near misses, up to 10 min over', S.near)}${chip('show', 'far', 'Everything further out', S.far)}</div>
  <p><button class="chip" data-reset>Reset these filters</button></p>`;
}

const jobHtml = () => (!job ? '' : job.running ? `<div class="note"><b>Computing…</b> ${esc(job.step)}<br>You can keep using the map.</div>` : job.message ? `<div class="note ${job.ok ? '' : 'bad'}">${esc(job.message)}</div>` : '');
const messageHtml = () => (message ? `<div class="note bad" role="alert">${esc(message)}</div>` : '');

function workPanel() {
  let h = '<h2>Workplace</h2><div class="sub">Every time on the map is the trip to one workplace. Saved ones switch at once, at the top of the page.</div>';
  for (const c of index.cities) {
    h += `<h3>${esc(c.name)}</h3>`;
    for (const w of c.workplaces) {
      const on = c.id === city.id && w.slug === work.workplace.slug;
      h += `<div class="card${on ? ' on' : ''}"><b>${esc(w.label)}</b>${w.example ? ' <span class="sub">example</span>' : ''}<div class="chips" style="margin-top:6px">${on ? '<span class="sub">shown now</span>' : `<button class="chip" data-open="${c.id}/${w.slug}">Show</button><button class="chip" data-remove-work="${c.id}/${w.slug}">Remove</button>`}</div></div>`;
    }
  }
  return h + `<h3>Add a workplace</h3><form class="form" data-form="work">
  <select name="city" aria-label="City">${index.cities.map((c) => `<option value="${c.id}"${c.id === city.id ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select>
  <input name="address" aria-label="Address" placeholder="Street, number and town" required autocomplete="off">
  <input name="label" aria-label="Name" placeholder="Name for it (optional)" autocomplete="off">
  <button class="btn"${job?.running ? ' disabled' : ''}>Add and compute</button></form>${messageHtml()}${jobHtml()}
  <p class="src">Your computer works out every trip itself, which takes a minute or a few. The address stays on this computer.</p>`;
}

function minePanel() {
  let h = `<h2>My listings</h2><div class="sub">Add a flat or house you found and see its own door-to-door time. Saved on this computer only.</div>
  <form class="form" data-form="pin"><input name="address" aria-label="Address" placeholder="Street, number and town" required autocomplete="off">
  <input name="link" aria-label="Link" placeholder="Link to the listing (optional)" inputmode="url" autocomplete="off">
  <div class="two"><input name="name" aria-label="Short name" placeholder="Short name (optional)" autocomplete="off"><input name="price" aria-label="Price in euros" placeholder="Price in €" inputmode="numeric" autocomplete="off"></div>
  <div class="two"><select name="kind" aria-label="Rent or buy"><option value="rent">To rent</option><option value="buy"${S.layer === 'buy' ? ' selected' : ''}>To buy</option></select><button class="btn">Add</button></div></form>${messageHtml()}`;
  const slug = work.workplace.slug;
  if (pins.some((p) => !p.times?.[slug])) h += '<p><button class="chip" data-time-pins>Work out missing times to this workplace</button></p>';
  if (!pins.length) h += '<p class="sub">Nothing added yet.</p>';
  for (const p of [...pins].reverse()) {
    const t = p.times?.[slug];
    h += `<div class="card${pinOn === p.id ? ' on' : ''}" id="pin-${p.id}"><b>${esc(p.name)}</b><div class="sub">${esc(p.address)} · ${p.kind === 'buy' ? 'to buy' : 'to rent'}${p.price ? ` · ${eur(p.price)}` : ''}</div>
    ${t?.am ? row('Door to door', `<b>${t.am.t} min</b>, ${plural(t.am.ch, 'change')}<br>leave ${t.am.dep}, arrive ${t.am.arr}`) + legs(t.am) + row('Back after 17:30', t.pm != null ? `${t.pm} min` : null) : `<p class="sub">${t ? 'No trip found that arrives by 9:00.' : 'No time to this workplace yet.'}</p>`}
    <div class="chips">${/^https?:\/\//.test(p.link) ? `<a class="chip" href="${esc(p.link)}" target="_blank" rel="noopener noreferrer">Open listing</a>` : ''}<button class="chip" data-show-pin="${p.id}">Show on map</button><button class="chip" data-remove-pin="${p.id}">Remove</button></div></div>`;
  }
  return h;
}

function aboutPanel() {
  const dot = (c, t) => `<span class="dot" style="--c:${c}"></span><span>${t}</span>`, ln = (c, t) => `<span class="ln" style="--c:${c}"></span><span>${t}</span>`;
  const day = new Date(work.day + 'T12:00').toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const link = (u, t) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`;
  return `<h2>Legend</h2><div class="legend">${dot(css('--t1'), 'up to 25 min')}${dot(css('--t2'), '26–30 min')}${dot(css('--t3'), '31–35 min')}${dot(css('--t4'), '36–40 min')}${dot(css('--t5'), 'over 40 min, within your limit')}${dot(css('--near'), 'near miss, up to 10 min over')}${dot(css('--far'), 'further out')}${ln(css('--sbahn'), 'S-Bahn')}${ln(css('--ubahn'), 'U-Bahn')}${ln(css('--regional'), 'Regional trains')}</div>
  <h3>How the times are worked out</h3>
  <p>For ${esc(day)}: the fastest trip from the centre of each place that arrives between 8:00 and 9:00, with walking, waiting and ${city.assume.margin_min} spare minutes at every change. It uses the published timetable without ICE, IC and other long-distance trains, so it knows nothing about delays or building works. Check a trip in your local transport app before you decide anything.</p>
  <p>Park and ride is the drive to the station (empty roads × ${city.assume.local_factor}), ${city.assume.park_min} minutes to park and reach the platform, and the train. Driving all the way is the time on empty roads times the rush-hour factor you set under Filters.</p>
  <h3>Prices</h3><p>${esc(priceNote())}</p>
  <h3>Data</h3><p class="src">
  Map, places, shops, schools, roads: © ${link('https://www.openstreetmap.org/copyright', 'OpenStreetMap contributors')}, ODbL.<br>
  Timetable: DELFI e.V. through ${link('https://gtfs.de', 'gtfs.de')}, ${link('https://creativecommons.org/licenses/by/4.0/', 'CC BY 4.0')}, cut to this region.<br>
  Rents: Ergebnisse des Zensus 2022, Statistische Ämter des Bundes und der Länder, ${link('https://www.govdata.de/dl-de/by-2-0', 'dl-de/by-2-0')}, averaged around each place.<br>
  ${city.has_land ? `Land values: Geoportal Berlin, ${link('https://www.govdata.de/dl-de/zero-2-0', 'dl-de/zero-2-0')}; © GeoBasis-DE/LGB, ${link('https://www.govdata.de/dl-de/by-2-0', 'dl-de/by-2-0')}, middle value around each place.<br>` : ''}
  Routing: ${link('https://github.com/motis-project/motis', 'MOTIS')} and ${link('https://github.com/valhalla/valhalla', 'Valhalla')}. Base map: ${link('https://protomaps.com', 'Protomaps')}.<br>
  Place data built ${esc(city.built)}.</p>
  <p>${link(REPO, 'Source code and method')} · MIT licence</p>`;
}

const PANELS = { short: ['Shortlist', shortPanel], filters: ['Filters', filtersPanel], mine: ['My listings', minePanel], work: ['Workplace', workPanel], about: ['About', aboutPanel] };
const tabs = () => Object.keys(PANELS).filter((k) => !index.demo || (k !== 'mine' && k !== 'work'));

function render() {
  $('#tabs').innerHTML = tabs().map((k) => `<button role="tab" data-tab="${k}" aria-selected="${!S.sel && S.tab === k}">${PANELS[k][0]}</button>`).join('');
  document.querySelectorAll('[data-layer]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.layer === S.layer));
  $('#body').innerHTML = S.sel ? placePanel(byId.get(S.sel)) : PANELS[S.tab][1]();
}
function refresh() {
  compute();
  render();
  draw();
  const parts = [city.id, work.workplace.slug, S.layer];
  if (S.sel) parts.push(S.sel);
  history.replaceState(null, '', '#' + parts.join('/'));
}
function sheet(size) {
  $('#sheet').className = 'sheet ' + size;
}
function select(id, fly = true) {
  S.sel = id;
  const p = byId.get(id)?.place;
  if (!p) return;
  sheet('');
  if (fly || narrow()) flyTo(p.lon, p.lat, 11);
  refresh();
  $('#body').scrollTop = 0;
  $('#body').focus({ preventScroll: true });
}

/* ------------------------------------------------------------------ events */
function toggle(list, k) {
  return list.includes(k) ? list.filter((x) => x !== k) : [...list, k];
}
async function act(run) {
  message = '';
  try { await run(); } catch (e) { message = e.message; }
  render();
}
async function loadPins() {
  pins = index.demo ? [] : await getJson('api/pins?city=' + city.id).catch(() => []);
}
async function watchJob() {
  const before = job?.running;
  job = await getJson('api/status').catch(() => null);
  if (job?.running && !poll) poll = setInterval(watchJob, 3000);
  if (!job?.running && poll) { clearInterval(poll); poll = null; }
  if (before && !job?.running) { index = await getJson('data/index.json'); fillSelect(); }
  if (S.tab === 'work' && !S.sel && !document.activeElement?.closest('form')) render();
}
function openWork(path) {
  location.hash = `#${path}/${S.layer}`;
}

document.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset, o = city && opts();
  if (b.id === 'grab') return sheet($('#sheet').classList.contains('min') ? '' : $('#sheet').classList.contains('max') ? 'min' : 'max');
  if (d.layer) { S.layer = d.layer; refresh(); }
  else if (d.tab) { S.tab = d.tab; S.sel = null; message = ''; if ($('#sheet').classList.contains('min')) sheet(''); refresh(); $('#body').scrollTop = 0; }
  else if (d.place) select(+d.place);
  else if ('back' in d) { S.sel = null; refresh(); }
  else if (d.group) {
    if (d.group === 'show') S[d.k] = !S[d.k];
    else if (d.group === 'flag') o[d.k] = !o[d.k];
    else o[d.group] = toggle(o[d.group], d.k);
    saveSettings(); refresh();
    document.querySelector(`[data-group="${d.group}"][data-k="${d.k}"]`)?.focus();
  }
  else if ('reset' in d) { S.o[S.layer] = rank.defaults(S.layer); saveSettings(); refresh(); }
  else if (d.open) openWork(d.open);
  else if (d.removeWork) {
    const [c, slug] = d.removeWork.split('/');
    if (confirm('Remove this workplace and its computed times?')) act(async () => { await post('api/workplaces/remove', { city: c, slug }); index = await getJson('data/index.json'); fillSelect(); });
  }
  else if (d.removePin) { if (confirm('Remove this listing?')) act(async () => { await post('api/pins/remove', { city: city.id, id: +d.removePin }); await loadPins(); draw(); }); }
  else if (d.showPin) { const p = pins.find((x) => x.id === +d.showPin); pinOn = p.id; if (narrow()) sheet('min'); flyTo(p.lon, p.lat, 13); render(); }
  else if ('timePins' in d) { b.disabled = true; b.textContent = 'Working it out…'; act(async () => { pins = await post('api/pins/times', { city: city.id, workplace: work.workplace.slug }); draw(); }); }
});
document.addEventListener('submit', (e) => {
  e.preventDefault();
  const f = e.target, data = Object.fromEntries(new FormData(f)), b = f.querySelector('.btn');
  b.disabled = true;
  b.textContent = 'Looking up the address…';
  if (f.dataset.form === 'work') act(async () => { await post('api/workplaces', data); job = { running: true, step: 'starting' }; watchJob(); });
  else act(async () => { const p = await post('api/pins', { ...data, city: city.id, workplace: work.workplace.slug }); pinOn = p.id; await loadPins(); draw(); flyTo(p.lon, p.lat, 12); });
});
document.addEventListener('input', (e) => {
  const id = e.target.dataset?.slide;
  if (!id) return;
  const v = +e.target.value, out = e.target.closest('label').querySelector('output');
  if (id.startsWith('w-')) { opts().weights[id.slice(2)] = v; out.textContent = WEIGHT[v]; }
  else { sliders[id].set(opts(), v); out.textContent = sliders[id].text(v); }
  saveSettings();
  compute();
  draw();
});
// a link to another city or workplace, typed or clicked while the page is open
addEventListener('hashchange', () => {
  const [c, w] = location.hash.slice(1).split('/');
  if (city && (c !== city.id || w !== work.workplace.slug)) location.reload();
});
$('#where').addEventListener('change', (e) => openWork(e.target.value));

/* ------------------------------------------------------------------- start */
function fillSelect() {
  const now = city && `${city.id}/${work.workplace.slug}`;
  $('#where').innerHTML = index.cities.filter((c) => c.workplaces.length).map((c) => `<optgroup label="${esc(c.name)}">${c.workplaces.map((w) => `<option value="${c.id}/${w.slug}"${now === `${c.id}/${w.slug}` ? ' selected' : ''}>${esc(w.label)}</option>`).join('')}</optgroup>`).join('');
}
async function start() {
  index = await getJson('data/index.json').catch(() => null);
  const offered = index?.cities.filter((c) => c.workplaces.length) || [];
  if (!offered.length) {
    $('#body').innerHTML = `<h2>No workplace yet</h2><p>Set up a city and add a workplace first:</p><p><code>wohnradius prepare munich</code><br><code>wohnradius add munich "Street 1, Town"</code></p>`;
    return;
  }
  const [cid, slug, layer, place] = location.hash.slice(1).split('/');
  const c = offered.find((x) => x.id === cid) || offered[0];
  const w = c.workplaces.find((x) => x.slug === slug) || c.workplaces.find((x) => !x.example) || c.workplaces[0];
  if (layer === 'buy') S.layer = 'buy';
  loadSettings();
  let stations;
  [city, work, stations] = await Promise.all([getJson(`data/${c.id}/city.json`), getJson(`data/${c.id}/work-${w.slug}.json`), getJson(`data/${c.id}/stations.geojson`)]);
  city.stationsByName = new Map(stations.features.map((f) => [f.properties.name, f.properties]));
  fillSelect();
  await loadPins();
  if (place) S.sel = +place;
  refresh();
  if (!index.demo) watchJob();
  await drawMap();
  const sel = S.sel && byId.get(S.sel);
  if (sel) flyTo(sel.place.lon, sel.place.lat, 11);
  else map.jumpTo({ padding: narrow() ? { top: 60, bottom: innerHeight * 0.46, left: 0, right: 0 } : { left: 420, top: 0, right: 0, bottom: 0 } });
  draw();
}
start().catch((e) => { $('#body').innerHTML = `<h2>Something went wrong</h2><p>${esc(e.message)}</p>`; });
