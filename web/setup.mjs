// The screens that add a workplace: address, what will be downloaded, and how far it has got.
import { esc, getJson, post } from './util.mjs';

const box = document.querySelector('#setup');
let state = null, timer = null;

const WEIGHT = { map: 45, timetable: 12, read: 8, basemap: 4, roads: 5, router: 10, places: 4, prices: 6, trips: 5, tools: 1 };
const overall = (steps = []) => {
  const all = steps.reduce((n, s) => n + WEIGHT[s.id], 0) || 1;
  return steps.reduce((n, s) => n + WEIGHT[s.id] * (s.state === 'done' ? 1 : s.state === 'now' ? s.part || 0 : 0), 0) / all;
};

/** A line map around the workplace. Its stops fill up, from the outside in, as the set-up gets on. */
function network(part, label) {
  const lines = [
    ['--sbahn', [[-330, -250], [-210, -130], [-90, -130], [0, -40], [0, 0]]],
    ['--ubahn', [[300, -330], [300, -190], [150, -40], [0, 0]]],
    ['--rail', [[380, 120], [230, 120], [120, 10], [0, 0]]],
    ['--bus', [[140, 360], [140, 220], [20, 100], [0, 0]]],
    ['--tram', [[-360, 190], [-230, 190], [-110, 70], [0, 0]]],
  ];
  const stops = [];
  const drawn = lines.map(([c, pts], n) => {
    const lengths = pts.slice(1).map((p, i) => Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]));
    const total = lengths.reduce((a, b) => a + b, 0);
    for (let k = 0; k < 6; k++) {
      let d = (total * k) / 6.6, i = 0;
      while (d > lengths[i]) d -= lengths[i++];
      const f = d / lengths[i];
      stops.push([pts[i][0] + f * (pts[i + 1][0] - pts[i][0]), pts[i][1] + f * (pts[i + 1][1] - pts[i][1]), c, k * 5 + n]);
    }
    return `<polyline points="${pts.map((p) => p.join()).join(' ')}" style="stroke:var(${c})"/>`;
  });
  const lit = Math.round(part * 30);
  return `<svg viewBox="-420 -420 840 840" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <g fill="none" stroke="#c9d3db" stroke-width="1.5">${[130, 250, 370, 490].map((r) => `<circle r="${r}"/>`).join('')}</g>
    <g fill="#55636f" font-size="13" text-anchor="middle">${[[130, 15], [250, 30], [370, 45]].map(([r, t]) => `<text y="${r + 17}">${t} min</text>`).join('')}</g>
    <g fill="none" stroke-width="7" stroke-linejoin="round">${drawn.join('')}</g>
    ${stops.map(([x, y, c, k]) => `<circle cx="${x}" cy="${y}" r="7.5" stroke-width="3.5" style="stroke:var(${c});fill:${k < lit ? `var(${c})` : '#fff'}"/>`).join('')}
    <circle r="21" fill="#ffd200" stroke="#14202e" stroke-width="5"/>
    ${label ? `<text y="-34" text-anchor="middle" font-size="19" font-weight="600" fill="#14202e" stroke="#edf1f4" stroke-width="5" paint-order="stroke">${esc(label)}</text>` : ''}
  </svg>`;
}

const problem = () => (state.error ? `<div class="note bad" role="alert">${esc(state.error)}</div>` : '');
const size = (mb) => (mb == null ? 'a few hundred MB' : mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${mb} MB`);

const SCREENS = {
  missing: () => `<h1>Two small programs are missing</h1><p class="lead">Wohnradius uses ${esc(state.missing.tools.join(' and '))} to prepare the map. Install ${state.missing.tools.length > 1 ? 'them' : 'it'} once, in a terminal:</p>
    ${state.missing.command ? `<code>${esc(state.missing.command)}</code>` : '<p>See the <a href="https://github.com/psardana/wohnradius#quick-start" target="_blank" rel="noopener">installation notes</a> for your system.</p>'}
    <div class="acts"><button class="btn" data-setup="again">Check again</button></div>${problem()}`,
  address: () => `<h1>Where do you work?</h1><p class="lead">Wohnradius works out the door-to-door trip to your workplace from every town and city quarter within 55 km, and shows which of them suit you and your budget.</p>
    <form data-setup-form="find"><label class="field"><span>Address of the workplace</span><input class="big-input" name="address" required autocomplete="off" placeholder="Street, number and town" value="${esc(state.address || '')}"></label>
    <button class="btn">Find address</button></form>${problem()}
    <p class="src" style="max-width:52ch;margin-top:22px">The address is looked up once at OpenStreetMap. After that, all the work happens on this computer and your workplace stays here. Works anywhere in Germany.</p>`,
  pick: () => `<h1>${state.hits.length > 1 ? 'Which one is it?' : 'Is this the place?'}</h1>
    <form data-setup-form="pick"><div class="options">${state.hits.map((h, i) => `<label><input type="radio" name="id" value="${h.id}"${i ? '' : ' checked'}><span><b>${esc(h.name)}</b><small>${esc(h.detail)}${h.exact ? '' : '. Only the street was found, not the house number; times can be a minute or two off.'}</small></span></label>`).join('')}</div>
    <div class="acts"><button class="btn">Use this address</button><button type="button" class="quiet" data-setup="address">Search again</button></div></form>${problem()}`,
  ready: () => {
    const o = state.outlook, h = state.hit;
    return `<h1>${o.ready ? `${esc(o.name)} is already set up` : `Set up the area around ${esc(h.town)}`}</h1>
    <p class="lead">${o.ready ? 'Only the trips to this workplace are missing. That takes a minute or two.' : `${o.download_mb === 0 ? 'The map and timetables are already on this computer, which now has to prepare them for this area.' : `The first time, your computer downloads the map and timetables (${size(o.download_mb)}) and prepares them. Allow about an hour if the map server is busy.`} Another workplace in the same area then takes a minute or two.`}</p>
    <form data-setup-form="start"><label class="field"><span>Name for this workplace</span><input class="big-input" name="label" maxlength="60" autocomplete="off" value="${esc(h.name)}, ${esc(h.town)}"></label>
    ${o.ready ? '' : `<label class="check"><input type="checkbox" name="asking" checked><span><b>Also read current rents and house prices</b><small>From public pages of miet-check.de, aktuelle-grundstueckspreise.de and ohne-makler.net, one page per district, for your own use. Without them you see rents from the 2022 census.</small></span></label>`}
    <div class="acts"><button class="btn">${o.ready ? 'Work out the trips' : o.download_mb === 0 ? 'Set up the area' : 'Download and set up'}</button><button type="button" class="quiet" data-setup="address">Change address</button></div></form>${problem()}`;
  },
  progress: () => {
    const j = state.job, now = j?.steps?.find((s) => s.state === 'now');
    if (j?.ok === false) {
      return `<h1>The set-up stopped</h1><p class="lead">${now ? `It stopped at “${esc(now.label)}”. ` : ''}Everything finished so far is kept.</p>
      <div class="note bad" role="alert" style="max-width:520px">${esc(j.error || 'The program ended unexpectedly. Details are in data/job.log.')}</div>
      <div class="acts"><button class="btn" data-setup="continue">Continue set-up</button><button class="quiet" data-setup="drop">Use another address</button></div>${problem()}`;
    }
    const steps = j?.steps || [];
    return `<h1>Setting up ${esc(j?.label || '')}</h1><p class="lead">You can close this page and come back. Keep Wohnradius running and the computer awake.</p>
    <ol class="stops">${steps.map((s) => `<li class="${s.state}"${s.state === 'now' ? ' aria-current="step"' : ''}>${esc(s.label)}${s.state === 'now' && s.detail ? `<small>${esc(s.detail)}</small>` : ''}${s.state === 'now' && s.part != null ? `<div class="meter"><i style="width:${Math.round(s.part * 100)}%"></i></div>` : ''}</li>`).join('')}</ol>`;
  },
};

function render() {
  const part = state.screen === 'progress' ? overall(state.job?.steps) : 0;
  const old = box.querySelector('.ask')?.dataset.screen, focus = document.activeElement?.dataset?.setup;
  behind(true);
  box.hidden = false;
  box.innerHTML = `<section class="ask" data-screen="${state.screen}" aria-live="${state.screen === 'progress' ? 'off' : 'polite'}"><p class="name">Wohnradius${state.close ? '<button class="quiet" data-setup="close">Back to the map</button>' : ''}</p>${SCREENS[state.screen]()}</section><div class="net">${network(part, state.hit?.town)}</div>`;
  if (old !== state.screen) box.querySelector('input:not([type=checkbox]):not([type=radio]), .btn')?.focus();
  else if (focus) box.querySelector(`[data-setup=${focus}]`)?.focus();
}
/** The map underneath cannot be reached while these screens are open. */
function behind(on) {
  for (const id of ['#sheet', '#map']) document.querySelector(id).inert = on;
}

async function go(run, button) {
  state.error = '';
  if (button) button.disabled = true;
  try { await run(); } catch (e) { state.error = e.message; }
  if (state) render();
}

function watch() {
  state.screen = 'progress';
  clearInterval(timer);
  const look = async () => {
    const s = await getJson('api/status').catch(() => null);
    if (!state || !s) return;
    if (s.job?.steps || s.job?.ok != null) state.job = s.job;
    if (s.job?.ok != null) clearInterval(timer);
    if (s.job?.ok) { const done = state.done; close(); return done(`${s.job.city}/${s.job.slug}`); }
    render();
  };
  timer = setInterval(look, 1500);
  return look();
}

function close() {
  const { closed } = state;
  clearInterval(timer);
  state = null;
  behind(false);
  closed?.();
  box.hidden = true;
  box.innerHTML = '';
}

/** Open the screens. `close` offers a way back to the map, `done` gets "city/workplace" when it is ready to show. */
export function open({ status, canClose, done, closed }) {
  state = { close: canClose, done, closed, missing: status.missing, job: status.job };
  const left = status.unfinished[0];
  if (status.running) return watch();
  if (left && !canClose) {
    state.job = status.job?.ok === false ? status.job : { ...left, ok: false, error: 'The last set-up was not finished.' };
    state.screen = 'progress';
  } else state.screen = status.missing ? 'missing' : 'address';
  render();
}

box.addEventListener('click', (e) => {
  const what = e.target.closest('[data-setup]')?.dataset.setup;
  if (!what) return;
  if (what === 'close') close();
  else if (what === 'address') { state.screen = 'address'; state.error = ''; state.hit = null; render(); }
  else if (what === 'drop') go(async () => { const { city, slug } = state.job; await post('api/workplaces/remove', { city, slug }); Object.assign(state, { job: null, hit: null, screen: 'address' }); }, e.target);
  else if (what === 'again') go(async () => { state.missing = (await getJson('api/status')).missing; state.screen = state.missing ? 'missing' : 'address'; if (state.missing) throw new Error('Still not found. A new terminal window may be needed after installing.'); }, e.target);
  else if (what === 'continue') go(async () => { const { city, slug } = state.job; await post('api/workplaces/resume', { city, slug }); state.job = { ...state.job, ok: null, steps: [] }; await watch(); }, e.target);
});

addEventListener('keydown', (e) => { if (e.key === 'Escape' && state?.close) close(); });

box.addEventListener('submit', (e) => {
  e.preventDefault();
  e.stopPropagation();
  const f = e.target, d = Object.fromEntries(new FormData(f)), b = f.querySelector('.btn');
  if (f.dataset.setupForm === 'find') {
    b.textContent = 'Searching…';
    state.address = d.address;
    go(async () => { state.hits = (await post('api/find', d)).hits; state.screen = 'pick'; }, b);
  } else if (f.dataset.setupForm === 'pick') {
    b.textContent = 'Checking what is needed…';
    go(async () => { state.outlook = await post('api/outlook', d); state.hit = state.hits.find((h) => h.id === d.id); state.screen = 'ready'; }, b);
  } else {
    go(async () => {
      await post('api/workplaces', { id: state.hit.id, label: d.label, ...(state.outlook.ready ? {} : { asking: !!d.asking }) });
      state.job = { label: d.label, steps: [] };
      await watch();
    }, b);
  }
});
