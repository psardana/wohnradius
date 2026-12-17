import * as rank from './rank.mjs';
import { open as setup } from './setup.mjs';
import { esc, getJson, post } from './util.mjs';

const REPO = 'https://github.com/psardana/wohnradius';
const $ = (s) => document.querySelector(s);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const eur = (n) => '€' + Math.round(n).toLocaleString('en-US');
const km = (m) => (m == null ? '–' : m < 1000 ? Math.round(m / 10) * 10 + ' m' : (m / 1000).toFixed(1) + ' km');
const plural = (n, one, many = one + 's') => `${n || 'no'} ${n === 1 ? one : many}`;
const narrow = () => innerWidth <= 860;

const MODES = { transit: 'Public transport', pr: 'Park and ride', drive: 'Drive all the way' };
const TYPES = { city: 'City quarter', urban: 'S-Bahn or U-Bahn nearby', regional: 'Regional train nearby', village: 'No station nearby' };
const CRITERIA = { commute: 'Short commute', price: 'Low prices', green: 'Nature and quiet', family: 'Schools and childcare', shops: 'Supermarket close by', historic: 'Old buildings' };
const VERDICT = { fits: 'within budget', stretch: 'a stretch', over: 'over budget' };
const LINE = { sbahn: '--sbahn', ubahn: '--ubahn', rail: '--rail', tram: '--tram', bus: '--bus', car: '--car', walk: '--walk', wait: '--walk' };
const BANDS = [[25, '--t1'], [30, '--t2'], [35, '--t3'], [40, '--t4'], [Infinity, '--t5']];
const LEG = { BUS: 'Bus', TRAM: 'Tram', FERRY: 'Ferry' };

const S = { layer: 'rent', tab: 'places', sel: null, near: true, far: false, o: { rent: rank.defaults('rent'), buy: rank.defaults('buy') } };
let index, city, work, results = [], top = [], byId = new Map(), map, ready = false;
let phone = null, way = null, pins = [], pinOn = null, message = '', status = null, poll = null;

/* ---------------------------------------------------------------- settings */
const KEY = 'wohnradius-settings-2';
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
const opts = () => S.o[S.layer];

function compute() {
  results = rank.evaluate(city.places, work.places, S.layer, opts());
  byId = new Map(results.map((r) => [r.place.id, r]));
  top = rank.shortlist(results);
  if (S.sel && !byId.has(S.sel)) S.sel = null;
}

const shown = (r) => r.passes && (r.status === 'ok' || (r.status === 'near' && S.near) || (r.status === 'far' && S.far));
const colour = (r) => (r.status === 'far' ? css('--far') : r.status === 'near' ? css('--near') : css(BANDS.find(([t]) => r.trip.t <= t)[1]));

/* --------------------------------------------------------------------- map */
const collection = (features) => ({ type: 'FeatureCollection', features });
const point = (lon, lat, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties });

function placesGeo() {
  const order = new Map(top.map((r, i) => [r.place.id, i + 1]));
  return collection(results.filter((r) => shown(r) || r.place.id === S.sel).map((r) => {
    const p = r.place, n = order.get(p.id) || 0;
    return point(p.lon, p.lat, { id: p.id, name: p.name, t: r.trip.t, c: colour(r), st: r.status, rank: n, sel: S.sel === p.id ? 1 : 0,
      r: n ? 11 : r.status === 'far' ? 3.5 : r.status === 'near' ? 4 : 7 });
  }));
}
const pinsGeo = () => collection(pins.map((p) => {
  const t = p.times?.[work.workplace.slug]?.am?.t;
  return point(p.lon, p.lat, { id: p.id, kind: p.kind, label: (t != null ? t + ' min' : 'no time yet') + (p.price ? '\n' + eur(p.price) : '') });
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
  src('roads', `data/${city.id}/roads.geojson`);
  src('route', collection([]));
  src('places', placesGeo());
  src('pins', pinsGeo());
  src('work', point(work.workplace.lon, work.workplace.lat, {}));
  // motorways and fast main roads: only while a way of travelling by car is switched on
  map.addLayer({ id: 'roads', type: 'line', source: 'roads', layout: { 'line-join': 'round' }, paint: { 'line-color': css('--road'), 'line-width': at(1.6, 5) } });
  map.addLayer({ id: 'roads-label', type: 'symbol', source: 'roads', filter: ['!=', ['get', 'ref'], ''], layout: { ...font, 'symbol-placement': 'line', 'symbol-spacing': 320, 'text-field': ['get', 'ref'], 'text-size': 11.5 }, paint: { 'text-color': css('--car'), 'text-halo-color': '#fff', 'text-halo-width': 2.5 } });
  const line = (cls, a, b, dash) => map.addLayer({ id: cls, type: 'line', source: 'rail', filter: ['==', ['get', 'cls'], cls],
    paint: { 'line-color': css('--' + cls), 'line-width': at(a, b), ...(dash && { 'line-dasharray': dash }) } });
  line('regional', 1.2, 3, [4, 1.2]);
  line('ubahn', 1.2, 3);
  line('sbahn', 1.8, 4.2);
  map.addLayer({ id: 'route-edge', type: 'line', source: 'route', layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': css('--ink'), 'line-width': at(6, 9) } });
  map.addLayer({ id: 'route', type: 'line', source: 'route', layout: { 'line-join': 'round', 'line-cap': 'round' }, paint: { 'line-color': css('--poster'), 'line-width': at(3.5, 6) } });
  map.addLayer({ id: 'stations', type: 'circle', source: 'stations', minzoom: 9.5, paint: { 'circle-radius': at(2, 4.5), 'circle-color': '#fff', 'circle-stroke-color': ['case', ['get', 'urban'], css('--sbahn'), css('--regional')], 'circle-stroke-width': 1.6 } });
  map.addLayer({ id: 'places-sel', type: 'circle', source: 'places', filter: ['==', ['get', 'sel'], 1], paint: { 'circle-radius': 17, 'circle-color': css('--poster'), 'circle-stroke-color': css('--ink'), 'circle-stroke-width': 2 } });
  map.addLayer({ id: 'places', type: 'circle', source: 'places', layout: { 'circle-sort-key': ['-', ['get', 'rank'], ['*', 100, ['min', 1, ['get', 'rank']]]] }, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, ['*', ['get', 'r'], 0.65], 12, ['*', ['get', 'r'], 1.25]], 'circle-color': ['case', ['==', ['get', 'st'], 'near'], '#fff', ['get', 'c']], 'circle-stroke-color': ['case', ['==', ['get', 'st'], 'near'], ['get', 'c'], '#fff'], 'circle-stroke-width': ['case', ['==', ['get', 'st'], 'near'], 1.8, 1.5] } });
  map.addLayer({ id: 'place-rank', type: 'symbol', source: 'places', filter: ['>', ['get', 'rank'], 0], layout: { ...font, 'text-field': ['to-string', ['get', 'rank']], 'text-size': 11.5, 'text-allow-overlap': true, 'text-ignore-placement': true }, paint: { 'text-color': '#fff', 'text-halo-color': 'rgba(0,0,0,.5)', 'text-halo-width': 0.9 } });
  map.addLayer({ id: 'place-label', type: 'symbol', source: 'places', minzoom: 10, filter: ['!=', ['get', 'st'], 'far'], layout: { ...font, 'symbol-sort-key': ['case', ['>', ['get', 'rank'], 0], ['get', 'rank'], ['+', 20, ['get', 't']]], 'text-field': ['concat', ['get', 'name'], '\n', ['to-string', ['get', 't']], ' min'], 'text-size': 12, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true }, paint: { 'text-color': css('--ink'), ...halo } });
  map.addLayer({ id: 'work', type: 'circle', source: 'work', paint: { 'circle-radius': 9, 'circle-color': css('--poster'), 'circle-stroke-color': css('--ink'), 'circle-stroke-width': 4 } });
  map.addLayer({ id: 'work-label', type: 'symbol', source: 'work', layout: { ...font, 'text-field': 'Work', 'text-size': 12.5, 'text-offset': [0, -1.4] }, paint: { 'text-color': css('--ink'), 'text-halo-color': css('--poster'), 'text-halo-width': 2.5 } });
  map.addLayer({ id: 'pins', type: 'circle', source: 'pins', paint: { 'circle-radius': 9, 'circle-color': ['case', ['==', ['get', 'kind'], 'buy'], css('--rail'), css('--sign')], 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } });
  map.addLayer({ id: 'pins-label', type: 'symbol', source: 'pins', layout: { ...font, 'text-field': ['get', 'label'], 'text-size': 12, 'text-offset': [0, -1.5], 'text-allow-overlap': true }, paint: { 'text-color': '#111', ...halo } });
  // one handler, so that a click on overlapping dots opens only the top one
  map.on('click', (ev) => {
    const hit = map.queryRenderedFeatures(ev.point, { layers: ['pins', 'places', 'stations'] })[0];
    if (!hit) return;
    const p = hit.properties;
    if (hit.layer.id === 'places') select(p.id, false);
    else if (hit.layer.id === 'pins') { pinOn = p.id; S.sel = null; S.tab = 'mine'; sheet(''); refresh(); document.getElementById('pin-' + pinOn)?.scrollIntoView({ block: 'center' }); }
    else new maplibregl.Popup({ closeButton: false }).setLngLat(hit.geometry.coordinates).setHTML(`<b>${esc(p.name)}</b><br>${esc(p.lines)}<br>About ${Math.round(p.peak)} trains an hour${city.hub ? ` to ${esc(city.name)}` : ''} at peak${p.lots ? '<br>Park and ride' + (p.spaces ? `, ${esc(p.spaces)} spaces` : '') : ''}${p.lots && p.charging ? '<br>Charging points nearby' : ''}`).addTo(map);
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
  const byCar = opts().modes.some((m) => m !== 'transit');
  for (const l of ['roads', 'roads-label']) map.setLayoutProperty(l, 'visibility', byCar ? 'visible' : 'none');
  drawRoute();
}
/** The drive of the open place, to work or to the station where the car is left. */
let routeOn = '';
async function drawRoute() {
  const r = S.sel && byId.get(S.sel), car = r && !index.demo && r.trip.mode !== 'transit';
  const station = car && r.trip.mode === 'pr' ? work.places[S.sel].pr.st : undefined;
  const key = car ? `${S.sel}/${station || ''}` : '';
  if (key !== routeOn) {
    routeOn = key;
    map.getSource('route').setData(collection([]));
    way = null;
    if (car) {
      const found = await post('api/route', { city: city.id, workplace: work.workplace.slug, place: S.sel, station }).catch(() => null);
      if (key !== routeOn || !found) return;
      way = found;
      map.getSource('route').setData({ type: 'Feature', geometry: { type: 'LineString', coordinates: way.line }, properties: {} });
      const x = way.line.map((p) => p[0]), y = way.line.map((p) => p[1]), b = pad().bottom;
      map.stop(); // the move to the place may still be under way
      map.setPadding(pad());
      map.fitBounds([[Math.min(...x), Math.min(...y)], [Math.max(...x), Math.max(...y)]], { padding: { top: 50, left: 50, right: 50, bottom: b ? 30 : 50 }, maxZoom: 13 });
    }
  }
  if ($('#way')) $('#way').textContent = wayText();
}
const wayText = () => (way?.roads.length ? `Fastest by ${way.roads.map(([name, n]) => `${name} (${n} km)`).join(', ')}` : '');
const pad = () => ({ top: 0, left: 0, right: 0, bottom: narrow() ? innerHeight * 0.56 : 0 });
function flyTo(lon, lat, zoom) {
  if (ready) map.easeTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), zoom), padding: pad() });
}

/* ------------------------------------------------------------------ panels */
const row = (k, v) => (v == null || v === '' ? '' : `<div class="row"><span>${k}</span><span>${v}</span></div>`);
const whereIs = (p) => (p.city ? [...new Set([p.city_name || city.name, p.town])].join(', ') : [p.town !== p.name && p.town, p.district].filter(Boolean).join(', '));
const shopText = (nb) => (nb.supermarket_m != null && nb.supermarket_m <= 1000 ? `Supermarket ${km(nb.supermarket_m)} away` : nb.supermarket_drive != null ? `Supermarket ${Math.max(1, Math.round(nb.supermarket_drive))} min by car` : 'No supermarket found nearby');
const kindOf = () => rank.priceSource(city.places, S.layer);
const near100 = (v) => eur(Math.round(v / 10) * 10);
const near10k = (v) => eur(Math.round(v / 10000) * 10000);
const perM2 = (v) => `€${v.toFixed(2)}/m²`;

/** The trip as a bar, where the same width is the same time in every bar. */
function strip(t, mode, full, text = false) {
  const parts = rank.pieces(t, mode, opts().rush);
  const total = parts.reduce((n, x) => n + x.min, 0);
  const words = parts.map((x) => `${x.kind === 'walk' ? 'walk' : x.kind === 'wait' ? 'wait' : x.line || (x.kind === 'car' ? 'car' : 'train')} ${x.min} min`).join(', ');
  return `<div class="strip" role="img" aria-label="${esc(words)}" title="${esc(words)}" style="width:${Math.min(100, (100 * total) / full).toFixed(1)}%">${parts.map((x) => {
    const ride = x.kind !== 'walk' && x.kind !== 'wait';
    const name = x.line || (x.kind === 'car' ? 'Car' : x.kind === 'rail' ? 'Train' : '');
    const fits = ride && (x.min / full) * (text ? 400 : 370) > name.length * 7 + 4;
    return `<i class="${x.kind}${ride ? ' ride' : ''}" style="--c:var(${LINE[x.kind]});flex:${x.min} 0 0">${fits ? esc(name) : ''}</i>`;
  }).join('')}</div>`;
}

/** What a place costs, short enough for the list. */
function priceFacts(p) {
  const o = opts(), x = rank.priceOf(p, S.layer, kindOf(), o.size);
  if (!x) return city.places.some((q) => rank.priceOf(q, S.layer, kindOf(), o.size)) ? ['<span class="sub">no price known</span>'] : [];
  const total = rank.cost(x, S.layer, o.size), v = rank.verdict(total, o.budget, S.layer);
  const tag = v ? `<span class="tag ${v}">${VERDICT[v]}</span>` : '';
  if (S.layer === 'buy') return [`<span>house ${x.source === 'own' ? '' : 'about '}${near10k(x.value)}</span>`, tag];
  if (x.source === 'census') return [`<span>${perM2(x.value)} in 2022</span>`];
  return [`<span>${near100(total)} a month</span>`, `<span class="sub">${perM2(x.value)}</span>`, tag];
}
function facts(r) {
  const { nb, scores } = r.place, out = [];
  if (nb.forest_pct >= 25) out.push(`${nb.forest_pct}% forest around`);
  if (nb.lake && nb.lake_m <= 3000) out.push(`${esc(nb.lake)} ${km(nb.lake_m)}`);
  if (scores.family >= 85) out.push('schools close by');
  if (nb.supermarket_m == null || nb.supermarket_m > 1000) out.push(shopText(nb).toLowerCase());
  return out.slice(0, 2).map((x) => `<span class="sub">${x}</span>`);
}
const scaleMax = () => Math.max(45, opts().maxT + rank.NEAR_MIN);
const listRow = (r, n) => `<button class="place${n ? '' : ' plain'}" data-place="${r.place.id}">${n ? `<span class="n num">${n}</span>` : ''}<div><b>${esc(r.place.name)}</b><div class="sub">${esc(whereIs(r.place))}</div></div>
  <span class="min num"><i class="dot${r.status === 'near' ? ' ring' : ''}" style="--c:${colour(r)}"></i><span>${r.trip.t}<small> min</small></span></span>
  <div class="more">${strip(work.places[r.place.id], r.trip.mode, scaleMax())}<div class="facts">${[...priceFacts(r.place), ...facts(r)].join('')}</div></div></button>`;

function priceNote() {
  const source = kindOf();
  if (source === 'asking') return S.layer === 'rent' ? `A month is the average asking rent plus €${rank.EXTRAS.toFixed(2)}/m² for heating and service charges, an assumption. Single adverts differ a lot from the average.` : `House prices are estimates for a detached house of ${opts().size} m² on ${rank.HOUSE.plot} m² of land, from asking prices per m². Single houses differ a lot.`;
  if (source === 'own') return 'The ranking uses the figures from your prices.csv. Places without one are ranked on everything else.';
  if (source === 'census') return 'Rents are what existing tenants paid in the 2022 census. New leases cost clearly more, so use them to compare places, not to plan a budget.';
  if (source === 'land') return 'House prices are a rough estimate from official land values. Use them to compare places only.';
  return `There are no prices for this area${S.layer === 'buy' ? `: ${city.state} does not publish its land values as open data` : ''}, so the ranking uses the commute and the neighbourhood.`;
}

const unit = (id, label, value, before, after, hint) => `<label class="field"><span>${label}</span><span class="unit">${before ? `<i>${before}</i>` : ''}<input data-number="${id}" inputmode="numeric" autocomplete="off" value="${value == null ? '' : value.toLocaleString('en-US')}" placeholder="${hint}">${after ? `<i>${after}</i>` : ''}</span></label>`;

function limits() {
  const o = opts(), source = kindOf();
  const money = source && source !== 'census';
  return `<div class="limits"><div class="seg" role="group" aria-label="Rent or buy"><button data-layer="rent" aria-pressed="${S.layer === 'rent'}">Rent a flat</button><button data-layer="buy" aria-pressed="${S.layer === 'buy'}">Buy a house</button></div>
  ${slider('maxT', 'Door to door, at most', o.maxT, `${o.maxT} min`, 20, 70, 5)}
  ${money ? `<div class="pair">${unit('budget', S.layer === 'rent' ? 'Rent with heating, at most' : 'House price, at most', o.budget, '€', S.layer === 'rent' ? 'a month' : '', 'any')}${unit('size', S.layer === 'rent' ? 'Flat size' : 'House size', o.size, '', 'm²', '')}</div>` : ''}</div>`;
}

function placesList() {
  const o = opts(), source = kindOf(), within = results.filter((r) => r.passes && r.status === 'ok');
  const stretch = within.filter((r) => rank.verdict(rank.cost(rank.priceOf(r.place, S.layer, source, o.size), S.layer, o.size), o.budget, S.layer) === 'stretch').length;
  const ok = within.length - stretch;
  let h = `<h2>${top.length ? `${ok} ${ok === 1 ? 'place fits' : 'places fit'}${stretch ? `, ${stretch} ${stretch === 1 ? 'is' : 'are'} a stretch` : ''}` : 'Nothing fits these limits'}</h2><p class="sub">${top.length ? `The best ${top.length === 1 ? 'one' : top.length}, at most one per town and a few per city. Arrival by 9:00 on a school-day Tuesday.` : 'Allow a longer commute or a higher budget, or switch on more kinds of places under Filters.'}</p>`;
  if (work.workplace.example) h += `<div class="note">This is an example workplace. ${index.demo ? `To use your own, <a href="${REPO}#quick-start">run Wohnradius on your computer</a>.` : 'Add your own under Workplaces.'}</div>`;
  h += top.map((r, i) => listRow(r, i + 1)).join('');
  const near = results.filter((r) => r.passes && r.status === 'near').sort((a, b) => b.score - a.score).slice(0, 5);
  if (near.length) h += `<h3>Up to ${rank.NEAR_MIN} minutes over the limit</h3>${near.map((r) => listRow(r)).join('')}`;
  const old = oldCentres();
  if (old.length) h += `<h3>Old town centres just over the limit</h3>${old.map((r) => listRow(r)).join('')}`;
  return `${h}<p class="src">${esc(priceNote())}</p><p class="src">${city.places.length.toLocaleString('en-US')} places compared.</p>`;
}
/** Places with many old buildings that miss the time limit by a little: worth knowing before ruling them out. */
function oldCentres() {
  const listed = new Set(results.filter((r) => r.passes && r.status === 'near').sort((a, b) => b.score - a.score).slice(0, 5));
  return results.filter((r) => r.passes && r.status !== 'ok' && r.trip.t <= opts().maxT + 20 && r.place.scores.historic >= 60 && !r.place.city && !listed.has(r)).sort((a, b) => b.place.scores.historic - a.place.scores.historic || a.trip.t - b.trip.t).slice(0, 3);
}
const placesPanel = () => `${limits()}<div id="list">${placesList()}</div>`;

function legList(t) {
  const name = { walk: 'Walk', bus: 'Bus', tram: 'Tram' };
  return `<ol class="legs">${t.legs.map((l) => {
    const kind = rank.pieces({ pt: { t: 0, legs: [{ ...l, min: 1 }] } }, 'transit')[0].kind;
    return kind === 'walk' ? `<li><span class="line walk">Walk</span><span></span><span>${l.min} min</span></li>` : `<li><span class="line" style="--c:var(${LINE[kind]})">${esc(l.line || name[kind] || 'Train')}</span><span>${esc(l.from)} to ${esc(l.to)}</span><span>${l.min} min</span></li>`;
  }).join('')}</ol>`;
}

const origin = (url, where, wide) => `<small>${wide ? 'Average for all of ' : 'Average for '}${esc(where)}${/^https:/.test(url || '') ? `, from <a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(new URL(url).hostname.replace('www.', ''))}</a>` : ''}</small>`;

function rentRows(p) {
  const pr = p.price, o = S.o.rent, x = rank.priceOf(p, 'rent', rank.priceSource(city.places, 'rent'));
  const total = rank.cost(x, 'rent', o.size), v = rank.verdict(total, o.budget, 'rent');
  return row('Your rent figure', pr.own_rent != null ? perM2(pr.own_rent) : null)
    + (total ? row(`A flat of ${o.size} m²`, `<b>about ${near100(total)} a month</b>${v ? `, <span class="tag ${v}">${VERDICT[v]}</span>` : ''}<small>with heating and service charges, assumed at €${rank.EXTRAS.toFixed(2)}/m²</small>`) : '')
    + row('Asking rent today', pr.ask_rent != null ? `${perM2(pr.ask_rent)} without heating${origin(pr.ask_rent_url, pr.ask_rent_for, pr.ask_rent_wide)}` : null)
    + row('Census 2022', pr.rent != null ? `${perM2(pr.rent)} without heating<small>What ${pr.rent_flats.toLocaleString('en-US')} existing tenants within ${km(pr.rent_radius)} paid; new leases cost more</small>` : 'Too few rented flats nearby');
}
function buyRows(p) {
  const pr = p.price, o = S.o.buy, x = rank.priceOf(p, 'buy', null, o.size);
  if (!x) return row('House prices', `Not known here<small>${city.state === 'Berlin' || city.has_land ? '' : `${esc(p.state)} does not publish its land values as open data`}</small>`);
  const v = rank.verdict(x.value, o.budget, 'buy'), extra = rank.purchaseCosts(x.value, p.state);
  return row(x.source === 'own' ? 'Your house figure' : `Detached, ${o.size} m²`, `<b>${x.source === 'own' ? eur(x.value) : `roughly ${near10k(x.value)}`}</b>${v ? `, <span class="tag ${v}">${VERDICT[v]}</span>` : ''}${x.source === 'own' ? '' : `<small>An estimate for an older house on ${rank.HOUSE.plot} m² of land</small>`}`)
    + (extra ? row('Taxes and fees', `about ${near10k(extra.total)}<small>${extra.percent.toFixed(2)}%: transfer tax ${extra.tax}%, notary and land register ${extra.notary}%, agent ${extra.agent}%</small>`) + row('Altogether', `<b>roughly ${near10k(x.value + extra.total)}</b>`) : '')
    + row('House asking price', pr.ask_house != null ? `€${pr.ask_house.toLocaleString('en-US')}/m² of floor${origin(pr.ask_house_url, pr.ask_house_for, pr.ask_house_wide)}` : null)
    + row('Land asking price', pr.ask_land != null ? `€${pr.ask_land.toLocaleString('en-US')}/m²${origin(pr.ask_land_url, pr.ask_land_for, pr.ask_land_wide)}` : null)
    + row('Official land value', pr.land != null ? `€${pr.land.toLocaleString('en-US')}/m²<small>Residential, 1 January ${pr.land_year}</small>` : null);
}

/** Searches on a listings site, opened by the person. Nothing is read from there. */
function searchLinks(p) {
  const o = opts(), km2 = S.layer === 'rent' ? (p.city ? 2 : 3) : p.city ? 3 : 5;
  const price = o.budget ? `&price=-${o.budget}.0` : '';
  const [kind, query, title, sub] = S.layer === 'rent'
    ? ['wohnung-mieten', `livingspace=${Math.round(o.size * 0.9)}.0-${Math.round(o.size * 1.2)}.0${price}&pricetype=calculatedtotalrent&equipment=builtinkitchen`, 'Flats to rent on ImmoScout24', `${Math.round(o.size * 0.9)} to ${Math.round(o.size * 1.2)} m² with a fitted kitchen${o.budget ? `, up to ${eur(o.budget)} a month` : ''}, within ${km2} km`]
    : ['haus-kaufen', `buildingtypes=singlefamilyhouse${price}`, 'Houses for sale on ImmoScout24', `Detached${o.budget ? `, up to ${eur(o.budget)}` : ''}, within ${km2} km`];
  return `<div class="links"><a href="https://www.immobilienscout24.de/Suche/radius/${kind}?centerofsearchaddress=${encodeURIComponent(p.name)};;;;;&${query}&geocoordinates=${p.lat};${p.lon};${km2}.0" target="_blank" rel="noopener noreferrer">${title}<small>${sub}</small></a></div>`;
}

function placePanel(r) {
  const p = r.place, nb = p.nb, t = work.places[p.id], o = opts();
  const st = city.stationsByName.get(p.station);
  const over = r.trip.t - o.maxT, full = Math.max(scaleMax(), r.trip.t);
  let h = `<button class="back" data-back>‹ All places</button><h2>${esc(p.name)}</h2>
  <div class="sub">${esc(whereIs(p))}${p.pop ? `, ${p.pop.toLocaleString('en-US')} people` : ''}</div>
  <section class="trip"><div class="big num">${r.trip.t}<small> min</small></div>
  <div>${MODES[r.trip.mode]} to ${esc(work.workplace.label)}${over > 0 ? `, <b>${over} min over your limit</b>` : ''}</div>
  ${strip(t, r.trip.mode, full, true)}
  ${r.trip.mode === 'transit' ? `${legList(t.pt)}<div>Leave ${t.pt.dep}, arrive ${t.pt.arr}, ${plural(t.pt.ch, 'change')}</div>` : r.trip.mode === 'pr' ? `<div style="margin-top:10px">Drive ${t.pr.drive} min to ${esc(t.pr.st)} (${t.pr.km} km), ${city.assume.park_min} min to park, then ${t.pr.train} min by train</div>` : `<div style="margin-top:10px">${t.car.km} km, ${t.car.free} min on empty roads × ${o.rush} for rush hour</div>`}${r.trip.mode === 'transit' ? '' : `<div id="way">${esc(wayText())}</div>`}</section>`;
  if (t.pt && r.trip.mode !== 'transit') h += `<details><summary>Public transport, ${t.pt.t} min</summary>${strip(t.pt ? t : {}, 'transit', Math.max(full, t.pt.t), true)}${legList(t.pt)}<p class="sub">Leave ${t.pt.dep}, arrive ${t.pt.arr}</p></details>`;
  if (t.pr && r.trip.mode !== 'pr') h += row('Park and ride', `${t.pr.t} min via ${esc(t.pr.st)}<small>${t.pr.drive} min drive, ${city.assume.park_min} min to park, ${t.pr.train} min onward</small>`);
  if (t.car && r.trip.mode !== 'drive') h += row('By car', `about ${rank.driveMin(t.car, o.rush)} min at rush hour<small>${t.car.km} km, ${t.car.free} min on empty roads × ${o.rush}</small>`);
  h += row('Back after 17:30', t.pm != null ? `${t.pm} min by public transport` : null) + row('Last trip home', t.last ? `leaves at ${t.last}` : null);
  const other = S.layer === 'rent' ? ['Buying a house here', buyRows(p)] : ['Renting a flat here', rentRows(p)];
  h += `<h3>${S.layer === 'rent' ? 'Rent' : 'House prices'}</h3>${S.layer === 'rent' ? rentRows(p) : buyRows(p)}${row('Your note', p.price.own_note ? esc(p.price.own_note) : null)}<details><summary>${other[0]}</summary>${other[1]}</details>${searchLinks(p)}`;
  if (!p.city && st) h += `<h3>Nearest station</h3>${row('Station', `${esc(st.name)}<small>${km(p.station_m)} from the centre</small>`)}${row('Lines', esc(st.lines))}${row(city.hub ? `Trains to ${esc(city.name)}` : 'Trains', `about ${Math.round(st.peak)} an hour at peak, ${Math.round(st.off)} off-peak`)}${row('Park and ride', st.lots ? `${st.spaces ? `${st.spaces} spaces` : `${plural(st.lots, 'car park')}, size unknown`}<small>${st.charging ? `${plural(st.charging, 'charging station')} within 450 m` : 'No charging station mapped nearby'}</small>` : 'None mapped')}`;
  const bars = [['Supermarket close by', 'shops'], ['Nature', 'nature'], ['Quiet', 'quiet'], ['Schools and childcare', 'family'], ['Old buildings', 'historic']];
  h += `<h3>Neighbourhood</h3><div class="bars">${bars.map(([k, f]) => `<span>${k}</span><div class="bar"><i style="width:${p.scores[f]}%"></i></div><b class="num">${p.scores[f]}</b>`).join('')}</div>
  ${row('Shops', `${shopText(nb)}<small>${plural(nb.supermarket, 'supermarket')}, ${plural(nb.bakery, 'bakery', 'bakeries')}, ${plural(nb.pharmacy, 'pharmacy', 'pharmacies')}</small>`)}
  ${row('Going out', `${plural(nb.cafe, 'café')}, ${plural(nb.restaurant, 'restaurant')}`)}
  ${row('Doctors', nb.doctor)}
  ${row('Childcare', `${nb.kita} within a walk, ${nb.kita_2km} within 2 km<small>${plural(nb.playground, 'playground')}</small>`)}
  ${row('Schools', `Primary ${km(nb.primary_m)}, secondary ${km(nb.secondary_m)}`)}
  ${row('Nature', `${nb.forest_pct}% forest, ${nb.protected_pct}% protected within 2 km${nb.lake ? `<small>${esc(nb.lake)}, ${km(nb.lake_m)}</small>` : ''}`)}
  ${row('Noise', `Motorway ${esc(nb.motorway || '')} ${km(nb.motorway_m)}, railway ${km(nb.rail_m)}<small>${nb.airport_km} km to the nearest large airport</small>`)}
  <p class="src">Counts are within about 900 m of the centre, from OpenStreetMap, which can miss things. Distances are straight lines.</p>`;
  return h;
}

const slider = (id, label, value, text, min, max, step, hint = '') => `<label class="sl">${label} <output>${text}</output><input type="range" data-slide="${id}" min="${min}" max="${max}" step="${step}" value="${value}"></label>${hint && `<div class="sub">${hint}</div>`}`;
const WEIGHT = ['off', 'a little', 'normal', 'a lot'];
const sliders = {
  maxT: { set: (o, v) => { o.maxT = v; }, text: (v) => `${v} min` },
  maxShop: { set: (o, v) => { o.maxShop = v; }, text: (v) => `${v} min` },
  rush: { set: (o, v) => { S.o.rent.rush = S.o.buy.rush = v; }, text: (v) => `× ${v.toFixed(1)}` },
  minOut: { set: (o, v) => { o.minOut = v; }, text: (v) => (v ? `at least ${v}` : 'any') },
  maxPrice: { set: (o, v) => { const s = rank.priceScale(city.places, S.layer); o.maxPrice = v >= priceRange(s).max ? null : v; }, text: (v) => priceLabel(v) },
};
const priceRange = (s) => ({ min: Math.floor(s.lo), max: Math.ceil(s.max), step: 0.5 });
const priceLabel = (v) => (v >= priceRange(rank.priceScale(city.places, 'rent')).max ? 'any' : perM2(v));

function filtersPanel() {
  const o = opts(), scale = rank.priceScale(city.places, S.layer);
  const chip = (group, k, label, on) => `<button class="chip" data-group="${group}" data-k="${k}" aria-pressed="${on}">${label}</button>`;
  const range = scale?.source === 'census' && priceRange(scale), price = range && (o.maxPrice ?? range.max);
  return `<h2>Filters for ${S.layer === 'rent' ? 'renting' : 'buying'}</h2>
  <h3>How you travel</h3><div class="chips">${Object.entries(MODES).map(([k, v]) => chip('modes', k, v, o.modes.includes(k))).join('')}${chip('flag', 'noBus', 'Not starting with a bus', o.noBus)}</div>
  ${slider('rush', 'Rush hour against empty roads', o.rush, `× ${o.rush.toFixed(1)}`, 1, 2.5, 0.1, 'An assumption, because there is no open traffic data. Check one drive you know and adjust it.')}
  <h3>Kind of place</h3><div class="chips">${Object.entries(TYPES).map(([k, v]) => chip('types', k, v, o.types.includes(k))).join('')}</div>
  <h3>Around the corner</h3>
  ${slider('maxShop', 'Nearest supermarket by car', o.maxShop, `${o.maxShop} min`, 2, 20, 1, 'One within a 1 km walk always passes.')}
  ${slider('minOut', 'Cafés and restaurants nearby', o.minOut, sliders.minOut.text(o.minOut), 0, 20, 1)}
  ${range ? slider('maxPrice', 'Rent in the 2022 census', price, priceLabel(price), range.min, range.max, range.step) : ''}
  <h3>What matters to you</h3>
  ${Object.entries(CRITERIA).filter(([k]) => k !== 'price' || scale).map(([k, v]) => slider('w-' + k, v, o.weights[k], WEIGHT[o.weights[k]], 0, 3, 1)).join('')}
  <h3>Also on the map</h3><div class="chips">${chip('show', 'near', 'Up to 10 min over the limit', S.near)}${chip('show', 'far', 'Everything further out', S.far)}</div>
  <p style="margin-top:20px"><button class="quiet" data-reset>Reset these filters</button></p>`;
}

const messageHtml = () => (message ? `<div class="note bad" role="alert">${esc(message)}</div>` : '');
function jobHtml() {
  const j = status?.job;
  if (!j) return '';
  const now = j.steps?.find((s) => s.state === 'now');
  if (status.running) return `<div class="note"><b>Setting up ${esc(j.label || '')}</b><br>${esc(now ? [now.label, now.detail].filter(Boolean).join(': ') : 'Starting')}${now?.part != null ? `<div class="meter"><i style="width:${Math.round(now.part * 100)}%"></i></div>` : ''}</div>`;
  if (j.ok) return `<div class="note">${esc(j.label)} is ready.</div>`;
  return `<div class="note bad" role="alert"><b>${esc(j.label || 'The set-up')} was not finished.</b> ${esc(j.error || 'Details are in data/job.log.')}</div>`;
}

function workPanel() {
  const busy = status?.running, fixed = status?.phone; // a phone looks, the computer sets up
  let h = `<h2>Workplaces</h2><p class="sub">Every time on the map is the trip to one workplace.</p><div id="job">${jobHtml()}</div>`;
  for (const c of index.cities) for (const w of c.workplaces) {
    const on = c.id === city.id && w.slug === work.workplace.slug;
    h += `<div class="item${on ? ' on' : ''}"><b>${esc(w.label)}</b><div class="sub">${esc(c.name)} area${w.example ? ', example' : ''}${on ? ', on the map now' : ''}</div>${on ? '' : `<div class="chips"><button class="chip" data-open="${c.id}/${w.slug}">Show</button>${fixed ? '' : `<button class="chip" data-remove-work="${c.id}/${w.slug}"${busy ? ' disabled' : ''}>Remove</button>`}</div>`}</div>`;
  }
  for (const w of busy ? [] : status?.unfinished || []) h += `<div class="item"><b>${esc(w.label)}</b><div class="sub">Not finished</div><div class="chips"><button class="chip" data-resume="${w.city}/${w.slug}">Continue set-up</button><button class="chip" data-remove-work="${w.city}/${w.slug}">Remove</button></div></div>`;
  const day = new Date(work.day + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' });
  if (fixed) return `${h}<p class="sub">To add a workplace or update the timetable, use Wohnradius on the computer.</p>`;
  return `${h}${messageHtml()}<p style="margin-top:18px"><button class="btn" data-add${busy ? ' disabled' : ''}>Add a workplace</button></p>
  <h3>Keep it up to date</h3><p class="sub">Times use the timetable of ${day}, place data is from ${esc(city.built)}. Updating fetches the current timetable and prices for this workplace.</p>
  <p><button class="chip" data-refresh${busy ? ' disabled' : ''}>Update timetable and prices</button></p>
  <h3>On your phone</h3>${phoneHtml()}`;
}
function phoneHtml() {
  if (!phone?.on) return '<p class="sub">See this map on a phone in the same Wi-Fi. Only phones that scan the code get in.</p><p><button class="chip" data-phone="on">Open on my phone</button></p>';
  return `<div class="qr">${phone.svg}</div><p class="sub">Scan this with the phone's camera. The phone has to be in the same Wi-Fi, and this computer has to stay on. Anyone who scans the code can see your workplaces and listings.</p>
  <p><button class="chip" data-phone="off">Close it for all phones</button></p>`;
}

function minePanel() {
  let h = `<h2>My listings</h2><p class="sub">Add a flat or house you found and see its own door-to-door time. Saved on this computer only.</p>
  <form class="form" data-form="pin"><input name="address" aria-label="Address" placeholder="Street, number and town" required autocomplete="off">
  <input name="link" aria-label="Link" placeholder="Link to the listing (optional)" inputmode="url" autocomplete="off">
  <div class="two"><input name="name" aria-label="Short name" placeholder="Short name (optional)" autocomplete="off"><input name="price" aria-label="Price in euros" placeholder="Price in €" inputmode="numeric" autocomplete="off"></div>
  <div class="two"><select name="kind" aria-label="Rent or buy"><option value="rent">To rent</option><option value="buy"${S.layer === 'buy' ? ' selected' : ''}>To buy</option></select><button class="btn">Add listing</button></div></form>${messageHtml()}`;
  const slug = work.workplace.slug;
  if (pins.some((p) => !p.times?.[slug])) h += '<p><button class="chip" data-time-pins>Work out missing times to this workplace</button></p>';
  if (!pins.length) h += '<p class="sub">Nothing added yet.</p>';
  for (const p of [...pins].reverse()) {
    const t = p.times?.[slug];
    h += `<div class="item${pinOn === p.id ? ' on' : ''}" id="pin-${p.id}"><b>${esc(p.name)}</b><div class="sub">${esc(p.address)}, ${p.kind === 'buy' ? 'to buy' : 'to rent'}${p.price ? ` for ${eur(p.price)}` : ''}</div>
    ${t?.am ? `<div class="num" style="font-size:24px;margin-top:6px">${t.am.t} min</div>${strip({ pt: t.am }, 'transit', Math.max(scaleMax(), t.am.t))}${legList(t.am)}<div class="sub">Leave ${t.am.dep}, arrive ${t.am.arr}${t.pm != null ? `; back after 17:30 in ${t.pm} min` : ''}</div>` : `<p class="sub">${t ? 'No trip found that arrives by 9:00.' : 'No time to this workplace yet.'}</p>`}
    <div class="chips">${/^https?:\/\//.test(p.link) ? `<a class="chip" href="${esc(p.link)}" target="_blank" rel="noopener noreferrer">Open listing</a>` : ''}<button class="chip" data-show-pin="${p.id}">Show on map</button><button class="chip" data-remove-pin="${p.id}">Remove</button></div></div>`;
  }
  return h;
}

function aboutPanel() {
  const dot = (c, t) => `<span class="dot" style="--c:${c}"></span><span>${t}</span>`, ln = (c, t) => `<span class="ln" style="--c:${c}"></span><span>${t}</span>`;
  const day = new Date(work.day + 'T12:00').toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  const link = (u, t) => `<a href="${u}" target="_blank" rel="noopener">${t}</a>`;
  return `<h2>About this map</h2><h3>Legend</h3><div class="legend">${dot(css('--t1'), 'up to 25 min')}${dot(css('--t2'), '26–30 min')}${dot(css('--t3'), '31–35 min')}${dot(css('--t4'), '36–40 min')}${dot(css('--t5'), 'over 40 min')}${dot(css('--poster'), 'your workplace')}<span class="dot ring" style="--c:var(--near)"></span><span>up to 10 min over your limit</span>${dot(css('--far'), 'further out')}${ln(css('--sbahn'), 'S-Bahn')}${ln(css('--ubahn'), 'U-Bahn')}${ln(css('--regional'), 'Regional trains')}${ln(css('--road'), 'Motorways and fast main roads, while a car is part of the trip')}${index.demo ? '' : ln(css('--poster'), 'the drive from the place you opened')}</div>
  <h3>How the times are worked out</h3>
  <p>For ${esc(day)}: the fastest trip from the centre of each place that arrives between 8:00 and 9:00, with walking, waiting and ${city.assume.margin_min} spare minutes at every change. It uses the published timetable without ICE, IC and other long-distance trains, so it knows nothing about delays or building works. Check a trip in your local transport app before you decide anything.</p>
  <p>Park and ride is the drive to the station (empty roads × ${city.assume.local_factor}), ${city.assume.park_min} minutes to park and reach the platform, and the train. Driving uses the fastest way, motorways included. Driving all the way is the time on empty roads times the rush-hour factor you set under Filters.</p>
  <h3>Prices</h3><p>${esc(priceNote())}</p>${kindOf() === 'asking' ? '<p class="src">Current asking prices were read from miet-check.de, aktuelle-grundstueckspreise.de and ohne-makler.net for your own use. Please do not publish them.</p>' : ''}
  <h3>Data</h3><p class="src">
  Map, places, shops, schools, roads: © ${link('https://www.openstreetmap.org/copyright', 'OpenStreetMap contributors')}, ODbL.<br>
  Timetable: DELFI e.V. through ${link('https://gtfs.de', 'gtfs.de')}, ${link('https://creativecommons.org/licenses/by/4.0/', 'CC BY 4.0')}, cut to this region.<br>
  Rents: Ergebnisse des Zensus 2022, Statistische Ämter des Bundes und der Länder, ${link('https://www.govdata.de/dl-de/by-2-0', 'dl-de/by-2-0')}, averaged around each place.<br>
  ${city.has_land ? `Land values: Geoportal Berlin, ${link('https://www.govdata.de/dl-de/zero-2-0', 'dl-de/zero-2-0')}; © GeoBasis-DE/LGB, ${link('https://www.govdata.de/dl-de/by-2-0', 'dl-de/by-2-0')}, middle value around each place.<br>` : ''}
  Routing: ${link('https://github.com/motis-project/motis', 'MOTIS')} and ${link('https://github.com/valhalla/valhalla', 'Valhalla')}. Base map: ${link('https://protomaps.com', 'Protomaps')}.<br>
  Place data built ${esc(city.built)}.</p>
  <p>${link(REPO, 'Source code and method')}, MIT licence</p>`;
}

const PANELS = { places: ['Places', placesPanel], filters: ['Filters', filtersPanel], mine: ['Listings', minePanel], work: ['Workplaces', workPanel], about: ['About', aboutPanel] };
const tabs = () => Object.keys(PANELS).filter((k) => !index.demo || (k !== 'mine' && k !== 'work'));

function render() {
  const { tab, layer } = document.activeElement?.dataset || {};
  $('#tabs').innerHTML = tabs().map((k) => `<button data-tab="${k}" aria-current="${S.tab === k}">${PANELS[k][0]}</button>`).join('');
  $('#body').innerHTML = S.sel ? placePanel(byId.get(S.sel)) : PANELS[S.tab][1]();
  if (tab || layer) document.querySelector(tab ? `[data-tab=${tab}]` : `[data-layer=${layer}]`)?.focus();
}
function refresh() {
  compute();
  render();
  draw();
  const parts = [city.id, work.workplace.slug, S.layer];
  if (S.sel) parts.push(S.sel);
  history.replaceState(null, '', '#' + parts.join('/'));
}
/** After a limit changed: the list and the map follow, the control in use stays. */
function redraw() {
  compute();
  if ($('#list')) $('#list').innerHTML = placesList();
  draw();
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
  const before = status?.running;
  status = await getJson('api/status').catch(() => status);
  if (status?.running && !poll) poll = setInterval(watchJob, 3000);
  if (!status?.running && poll) { clearInterval(poll); poll = null; }
  if (before && !status.running) {
    index = await getJson('data/index.json');
    if (status.job?.ok && status.job.city === city.id && status.job.slug === work.workplace.slug) return location.reload();
    fillSelect();
    if (S.tab === 'work' && !S.sel) render();
  } else if ($('#job')) $('#job').innerHTML = jobHtml();
}
async function addWorkplace() {
  await watchJob();
  setup({ status, canClose: true, closed: watchJob, done: (path) => { openWork(path); location.reload(); } });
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
  else if ('back' in d) { const id = S.sel; S.sel = null; refresh(); document.querySelector(`[data-place="${id}"]`)?.focus(); }
  else if (d.group) {
    if (d.group === 'show') S[d.k] = !S[d.k];
    else if (d.group === 'flag') o[d.k] = !o[d.k];
    else o[d.group] = toggle(o[d.group], d.k);
    saveSettings(); refresh();
    document.querySelector(`[data-group="${d.group}"][data-k="${d.k}"]`)?.focus();
  }
  else if ('reset' in d) { S.o[S.layer] = rank.defaults(S.layer); saveSettings(); refresh(); $('[data-reset]').focus(); }
  else if (d.open) openWork(d.open);
  else if ('add' in d) addWorkplace();
  else if (d.resume) { const [c, slug] = d.resume.split('/'); act(async () => { await post('api/workplaces/resume', { city: c, slug }); await watchJob(); }); }
  else if (d.phone) act(async () => { phone = await post('api/phone', { on: d.phone === 'on' }); }).then(() => $('.qr')?.scrollIntoView({ block: 'center' }));
  else if ('refresh' in d) act(async () => { await post('api/workplaces/refresh', { city: city.id, slug: work.workplace.slug }); await watchJob(); });
  else if (d.removeWork) {
    const [c, slug] = d.removeWork.split('/');
    if (confirm('Remove this workplace and its trips?')) act(async () => { await post('api/workplaces/remove', { city: c, slug }); index = await getJson('data/index.json'); status = await getJson('api/status'); fillSelect(); });
  }
  else if (d.removePin) { if (confirm('Remove this listing?')) act(async () => { await post('api/pins/remove', { city: city.id, id: +d.removePin }); await loadPins(); draw(); }); }
  else if (d.showPin) { const p = pins.find((x) => x.id === +d.showPin); pinOn = p.id; if (narrow()) sheet('min'); flyTo(p.lon, p.lat, 13); render(); }
  else if ('timePins' in d) { b.disabled = true; b.textContent = 'Working it out…'; act(async () => { pins = await post('api/pins/times', { city: city.id, workplace: work.workplace.slug }); draw(); }); }
});
document.addEventListener('submit', (e) => {
  if (!e.target.dataset.form) return;
  e.preventDefault();
  const f = e.target, data = Object.fromEntries(new FormData(f)), b = f.querySelector('.btn');
  b.disabled = true;
  b.textContent = 'Looking up the address…';
  act(async () => { const p = await post('api/pins', { ...data, city: city.id, workplace: work.workplace.slug }); pinOn = p.id; await loadPins(); draw(); flyTo(p.lon, p.lat, 12); });
});
document.addEventListener('input', (e) => {
  const number = e.target.dataset?.number;
  if (number) {
    const v = parseInt(e.target.value.replace(/[.,]\d{1,2}$/, '').replace(/\D/g, ''), 10) || null;
    if (number === 'size' && !(v >= 15 && v <= 500)) return;
    opts()[number] = v;
    saveSettings();
    return redraw();
  }
  const id = e.target.dataset?.slide;
  if (!id) return;
  const v = +e.target.value, out = e.target.closest('label').querySelector('output');
  if (id.startsWith('w-')) { opts().weights[id.slice(2)] = v; out.textContent = WEIGHT[v]; }
  else { sliders[id].set(opts(), v); out.textContent = sliders[id].text(v); }
  saveSettings();
  redraw();
});
// leaving a number field shows what is really used
document.addEventListener('focusout', (e) => {
  const number = e.target.dataset?.number;
  if (number) e.target.value = opts()[number]?.toLocaleString('en-US') ?? '';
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
  if (!index?.demo) status = await getJson('api/status').catch(() => null);
  const offered = index?.cities.filter((c) => c.workplaces.length) || [];
  if (!offered.length && status?.phone) throw new Error('No workplace is set up yet. Add one on the computer, then reload this page.');
  if (!offered.length) return setup({ status: status || { unfinished: [] }, canClose: false, done: (path) => { location.hash = `#${path}/rent`; location.reload(); } });
  document.body.className = '';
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
  if (status && !status.phone) getJson('api/phone').then((x) => { phone = x; if (S.tab === 'work' && !S.sel) render(); }).catch(() => {});
  await drawMap();
  const sel = S.sel && byId.get(S.sel);
  if (sel) flyTo(sel.place.lon, sel.place.lat, 11);
  else map.jumpTo({ padding: pad() });
  draw();
}
start().catch((e) => { document.body.className = ''; $('#body').innerHTML = `<h2>Something went wrong</h2><p>${esc(e.message)}</p>`; });
