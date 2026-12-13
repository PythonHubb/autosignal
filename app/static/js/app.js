/* AutoSignal page shell: helpers, router, theme, search, top bar badges, toast, status poller.
   The views (report.js, studio.js, watchlist.js) build on window.AS and listen for "as:route". */
(() => {
'use strict';

const rm = matchMedia('(prefers-reduced-motion: reduce)');
const reduced = () => rm.matches;
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const fmt = n => n == null ? '–' : n.toLocaleString('en-US');
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const enc = encodeURIComponent;
const isAbort = e => !!e && e.name === 'AbortError';
const root = document.documentElement;

/* Retrigger a CSS animation class on an element. */
function replay(el, cls) { el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); }

/* Fetch JSON. Resolves with the parsed body; rejects with {status, error, code}; an aborted request rejects with its AbortError. */
async function api(path, opts = {}) {
  const init = {method: opts.method || 'GET', headers: {Accept: 'application/json'}, signal: opts.signal};
  if (opts.body !== undefined) { init.method = opts.method || 'POST'; init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
  let r;
  try { r = await fetch(path, init); }
  catch (e) {
    if (isAbort(e)) throw e;
    throw {status: 0, error: 'AutoSignal did not answer. Check that it is still running, then try again.', code: 'network'};
  }
  let data = null;
  try { data = await r.json(); }
  catch (e) {
    if (isAbort(e)) throw e;
    if (r.ok) throw {status: r.status, error: 'AutoSignal sent an answer the page could not read. Try again.', code: 'bad_response'};
  }
  if (!r.ok) throw {status: r.status, error: (data && data.error) || 'Something went wrong. Try again in a moment.', code: (data && data.code) || 'server_error'};
  return data;
}

/* One request lane: a new call aborts the previous one, so a stale answer never lands. */
function channel() {
  let ctl = null;
  const run = (path, opts = {}) => { if (ctl) ctl.abort(); ctl = new AbortController(); return api(path, {...opts, signal: ctl.signal}); };
  run.cancel = () => { if (ctl) ctl.abort(); ctl = null; };
  return run;
}

/* Count an element's number from what it shows now to `to` (rAF, ease-out quart, 600 ms). A new value starts from the current one. */
function tween(el, to) {
  cancelAnimationFrame(el._raf);
  if (reduced() || to == null || el._cur == null) { el._cur = to; el.textContent = fmt(to); return; }
  const from = el._cur, t0 = performance.now();
  const step = t => {
    const p = Math.min(1, (t - t0) / 600);
    el._cur = from + (to - from) * (1 - Math.pow(1 - p, 4));
    el.textContent = fmt(Math.round(el._cur));
    if (p < 1) el._raf = requestAnimationFrame(step); else el._cur = to;
  };
  el._raf = requestAnimationFrame(step);
}

/* Slide a clip-path highlight (nav pill, gear knob) under button `b` inside `box`. `instant` skips the slide. */
function clipTo(el, box, b, instant) {
  const pad = 4, l = b.offsetLeft - pad, r = box.clientWidth - 2 * pad - l - b.offsetWidth;
  if (instant) el.style.transition = 'none';
  el.style.setProperty('--l', l + 'px'); el.style.setProperty('--r', r + 'px');
  if (instant) { void el.offsetWidth; el.style.transition = ''; }
}

/* ---- car silhouettes (viewBox 0 0 800 300): wheels [x, y, r] and part anchors, copied from the approved mockup ---- */
const CARS = {
  Sedan: {doors:[474], body:'M50,226 C46,206 54,190 80,184 L180,168 C230,160 270,156 300,152 C336,120 378,100 428,96 L540,96 C585,98 620,118 652,146 L730,154 C758,158 770,172 772,196 L772,222 C772,234 764,240 752,240 L668,240 A58,58 0 0 0 552,240 L248,240 A58,58 0 0 0 132,240 L72,240 C58,240 52,236 50,226 Z', glass:'M316,150 C346,124 380,108 424,104 L470,104 L470,150 Z M482,104 L536,104 C574,106 604,124 630,148 L482,150 Z', wheels:[[190,240,48],[610,240,48]],
    a:{front:[58,212],head:[80,194],hood:[218,166],wind:[372,124],dash:[330,172],steer:[400,160],cabin:[440,138],seats:[548,160],roof:[486,98],wF:[190,240],wR:[610,240],under:[400,236],fuel:[684,196],rear:[766,212]}},
  SUV: {doors:[474,564], body:'M48,222 C44,196 52,176 78,168 L190,150 C230,144 262,140 286,136 C318,100 350,78 400,74 L640,72 C680,72 706,86 720,110 L752,150 C764,164 768,180 768,200 L768,222 C768,232 760,236 750,236 L672,236 A62,62 0 0 0 548,236 L252,236 A62,62 0 0 0 128,236 L66,236 C54,236 50,232 48,222 Z', glass:'M302,134 C330,104 356,86 398,82 L470,82 L470,134 Z M482,82 L560,82 L560,134 L482,134 Z M572,82 L636,82 C668,82 690,94 702,114 L716,134 L572,134 Z', wheels:[[190,236,52],[610,236,52]],
    a:{front:[56,206],head:[80,180],hood:[212,152],wind:[336,110],dash:[320,160],steer:[384,150],cabin:[430,118],seats:[566,150],roof:[520,76],wF:[190,236],wR:[610,236],under:[400,232],fuel:[692,180],rear:[762,200]}},
  Hatchback: {doors:[484], body:'M70,226 C66,206 74,190 100,184 L190,170 C236,162 272,156 302,150 C336,118 376,98 426,94 L560,94 C600,96 626,110 650,134 L692,170 C702,182 706,196 706,212 L706,226 C706,236 700,240 690,240 L638,240 A58,58 0 0 0 522,240 L258,240 A58,58 0 0 0 142,240 L88,240 C76,240 72,236 70,226 Z', glass:'M318,148 C348,122 384,104 424,102 L480,102 L480,148 Z M492,102 L556,102 C590,104 612,116 632,136 L644,148 L492,148 Z', wheels:[[200,240,48],[580,240,48]],
    a:{front:[78,212],head:[100,194],hood:[232,166],wind:[364,124],dash:[340,172],steer:[400,160],cabin:[446,138],seats:[548,160],roof:[494,96],wF:[200,240],wR:[580,240],under:[390,236],fuel:[652,196],rear:[702,208]}},
  Pickup: {doors:[414,496], body:'M44,222 C40,196 48,176 74,168 L180,150 C214,144 240,140 262,136 C290,102 318,82 364,78 L470,76 C486,76 494,84 496,96 L500,138 L766,138 C772,138 776,142 776,148 L776,224 C776,232 770,236 762,236 L684,236 A64,64 0 0 0 556,236 L244,236 A64,64 0 0 0 116,236 L60,236 C50,236 46,232 44,222 Z', glass:'M278,134 C304,106 328,88 362,86 L410,86 L410,134 Z M422,86 L470,86 C478,86 482,90 484,98 L488,134 L422,134 Z', wheels:[[180,236,54],[620,236,54]],
    a:{front:[52,206],head:[76,180],hood:[200,150],wind:[310,110],dash:[300,160],steer:[352,150],cabin:[402,118],seats:[452,150],roof:[420,80],wF:[180,236],wR:[620,236],under:[400,232],fuel:[566,180],rear:[770,190]}},
  Minivan: {doors:[434,564], body:'M50,224 C46,200 54,182 80,174 L170,158 C200,150 222,144 240,136 C278,96 320,70 380,66 L680,64 C716,64 736,80 744,108 L760,170 C764,184 766,198 766,214 L766,226 C766,234 758,238 748,238 L660,238 A60,60 0 0 0 540,238 L240,238 A60,60 0 0 0 120,238 L66,238 C56,238 52,234 50,224 Z', glass:'M256,134 C288,100 322,80 372,76 L430,76 L430,134 Z M442,76 L560,76 L560,134 L442,134 Z M572,76 L676,76 C706,76 722,90 728,112 L734,134 L572,134 Z', wheels:[[180,238,50],[600,238,50]],
    a:{front:[58,210],head:[82,186],hood:[190,158],wind:[300,108],dash:[292,160],steer:[344,150],cabin:[404,118],seats:[604,150],roof:[540,68],wF:[180,238],wR:[600,238],under:[390,234],fuel:[684,190],rear:[760,200]}},
  Coupe: {doors:[502], body:'M44,230 C40,212 48,198 74,192 L200,176 C260,168 300,164 340,158 C376,130 412,114 456,110 L520,110 C568,112 610,130 660,160 L740,172 C762,176 772,188 774,206 L774,228 C774,238 766,244 754,244 L656,244 A56,56 0 0 0 544,244 L256,244 A56,56 0 0 0 144,244 L62,244 C50,244 46,240 44,230 Z', glass:'M354,156 C384,132 414,120 452,118 L498,118 L498,156 Z M510,118 L520,118 C558,120 590,134 624,156 L510,156 Z', wheels:[[200,244,46],[600,244,46]],
    a:{front:[52,218],head:[76,202],hood:[244,174],wind:[404,140],dash:[382,184],steer:[432,176],cabin:[462,156],seats:[544,176],roof:[490,112],wF:[200,244],wR:[600,244],under:[400,240],fuel:[692,206],rear:[770,214]}}
};

function carSVG(type, cls) {
  const c = CARS[type];
  const wheels = c.wheels.map(([x, y, r]) => `<g class="wheel"><circle cx="${x}" cy="${y}" r="${r}" class="tyre"/><circle cx="${x}" cy="${y}" r="${r * .62}" class="rim"/>${[0,72,144,216,288].map(a => `<line x1="${x}" y1="${y}" x2="${x + Math.cos(a * Math.PI / 180) * r * .58}" y2="${y + Math.sin(a * Math.PI / 180) * r * .58}" class="spoke"/>`).join('')}<circle cx="${x}" cy="${y}" r="${r * .14}" class="hub"/></g>`).join('');
  const [hx, hy] = c.a.head, [rx, ry] = c.a.rear, sill = c.wheels[0][1] - 8, top = c.a.roof[1] + 10;
  const details = `<path d="M${hx + 40},${hy + 6} Q${(hx + rx) / 2},${hy - 4} ${rx - 14},${ry - 26}" class="crease"/>${c.doors.map(x => `<path d="M${x},${top} L${x + 4},${sill}" class="seam"/>`).join('')}<ellipse cx="${hx + 6}" cy="${hy}" rx="16" ry="6" class="lamp"/><rect x="${rx - 16}" y="${ry - 34}" width="14" height="12" rx="3" class="tail"/>`;
  return `<svg class="${cls}" viewBox="0 0 800 300" aria-hidden="true"><defs><linearGradient id="g-${cls}-${type}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="body-top"/><stop offset=".55" class="body-mid"/><stop offset="1" class="body-low"/></linearGradient></defs><ellipse cx="410" cy="${c.wheels[0][1] + c.wheels[0][2] - 2}" rx="380" ry="16" class="shadow"/><path d="${c.body}" fill="url(#g-${cls}-${type})" class="body"/><path d="${c.glass}" class="pane"/>${details}${wheels}</svg>`;
}


/* ---- toast with Undo: auto-hides after 5 s, paused while hovered or focused ---- */
const toastEl = $('#toast'), undoBtn = $('#undo');
let toastTimer, undoFn = null;
function armToast() { clearTimeout(toastTimer); toastTimer = setTimeout(hideToast, 5000); }
function hideToast() { clearTimeout(toastTimer); toastEl.classList.remove('in'); undoFn = null; }
function toast(msg, undo) {
  $('#toastMsg').textContent = msg; undoFn = undo || null; undoBtn.hidden = !undo;
  toastEl.classList.add('in'); armToast();
}
undoBtn.addEventListener('click', () => { const f = undoFn; hideToast(); if (f) f(); });
for (const [on, off] of [['pointerenter', 'pointerleave'], ['focusin', 'focusout']]) {
  toastEl.addEventListener(on, () => clearTimeout(toastTimer));
  toastEl.addEventListener(off, () => { if (toastEl.classList.contains('in')) armToast(); });
}

/* A click on the backdrop closes a dialog; the dialog's own padding is part of the dialog, so test the pointer position. */
function closeOutside(dlg) {
  let downOut = false;
  const outside = e => { const r = dlg.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  dlg.addEventListener('pointerdown', e => { downOut = e.target === dlg && outside(e); });
  dlg.addEventListener('click', e => { if (downOut && e.target === dlg && outside(e)) dlg.close(); downOut = false; });
}

/* ---- router: #report/<make>/<family>/<year>, #studio, #watchlist ---- */
const main = $('#main'), pill = $('.seg__pill'), seg = $('.seg');
const FEAT = {make: main.dataset.featuredMake, family: main.dataset.featuredFamily, year: +main.dataset.featuredYear};
const carHash = c => `#report/${enc(c.make)}/${enc(c.family)}/${c.year}`;
const carPath = c => `${enc(c.make)}/${enc(c.family)}/${c.year}`; // the same encoding for API urls
const sameCar = (a, b) => !!a && !!b && a.make === b.make && a.family === b.family && a.year === b.year;
let route = {view: null, car: FEAT};

/* Returns {view, car}; car is a car, "last" (plain #report keeps the car being viewed) or "featured" (anything unreadable). */
function parseHash(h) {
  const parts = h.replace(/^#/, '').split('/'), view = parts[0];
  if (view === 'studio' || view === 'watchlist') return {view};
  if (!view || (view === 'report' && parts.length === 1)) return {view: 'report', car: 'last'};
  if (view === 'report' && parts.length === 4) {
    try {
      const car = {make: decodeURIComponent(parts[1]), family: decodeURIComponent(parts[2]), year: +parts[3]};
      if (car.make && car.family && Number.isInteger(car.year) && car.year >= 1900 && car.year <= 2100) return {view: 'report', car};
    } catch (e) { /* a broken % sequence falls through */ }
  }
  return {view: 'report', car: 'featured'};
}

function movePill(instant) { const a = $('.seg a[aria-current="page"]'); if (a) clipTo(pill, seg, a, instant); }

function applyRoute(first) {
  let id = ''; try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { /* not an id */ }
  if (id && document.getElementById(id) && !first) return; // an in-page anchor such as the skip link
  const r = parseHash(location.hash);
  let car = r.car;
  if (car === undefined || car === 'last') car = route.car;
  else if (car === 'featured') car = FEAT;
  const changedView = r.view !== route.view, changedCar = r.view === 'report' && !sameCar(car, route.car);
  const swap = () => {
    route = {view: r.view, car};
    root.dataset.view = r.view;
    $$('.view').forEach(v => { v.hidden = v.dataset.view !== r.view; });
    $$('.seg a').forEach(a => a.dataset.view === r.view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
    movePill(first);
    const want = r.view === 'report' ? carHash(car) : '#' + r.view;
    if (location.hash !== want) history.replaceState(null, '', want);
    if (changedView && !first) window.scrollTo(0, 0);
    document.dispatchEvent(new CustomEvent('as:route', {detail: {view: r.view, car, changedView, changedCar, first}}));
  };
  if (changedView && !first && document.startViewTransition && !reduced()) transition(swap); else swap();
}
let running = null, reveal = null; // the view transition on screen and the theme's circle, if any
function transition(update) {
  reveal?.cancel(); // Chrome freezes when a new transition starts over a reveal that still runs
  const t = running = document.startViewTransition(update);
  t.ready.catch(() => {}); // rejects when it is skipped
  t.finished.catch(() => {}).then(() => { if (running === t) running = null; });
  return t;
}
/* The browser gives every click during a view transition to <html>: end the transition and pass the click on. */
addEventListener('click', async e => {
  if (!running || e.target !== root || !e.isTrusted) return;
  e.stopPropagation();
  const t = running;
  t.skipTransition();
  await t.finished.catch(() => {});
  await new Promise(done => requestAnimationFrame(() => setTimeout(done))); // the snapshots leave the screen with the next frame
  const el = document.elementFromPoint(e.clientX, e.clientY);
  if (!el || el === root || el.closest(':disabled')) return; // a scripted click would work on a disabled button
  el.closest('a, button, input, [tabindex]')?.focus({preventScroll: true});
  el.dispatchEvent(new MouseEvent('click', e));
}, true);
const openCar = car => { location.hash = carHash(car); };
addEventListener('hashchange', () => applyRoute(false));

/* ---- theme: circular reveal from the button; the choice is kept in localStorage ---- */
const themeBtn = $('#themeBtn');
function setTheme(theme) {
  root.dataset.theme = theme;
  themeBtn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
  try { localStorage.setItem('as-theme', theme); } catch (e) { /* storage may be blocked */ }
}
themeBtn.addEventListener('click', e => {
  const next = root.dataset.theme === 'dark' ? 'light' : 'dark', flip = () => setTheme(next);
  if (!document.startViewTransition || reduced()) return flip();
  const r = themeBtn.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const R = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  transition(flip).ready.then(() => { reveal = root.animate(
    {clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${R}px at ${x}px ${y}px)`]},
    {duration: 520, easing: 'cubic-bezier(.16,1,.3,1)', pseudoElement: '::view-transition-new(root)'}
  ); }).catch(() => {}); // a newer transition skips this one
});

/* ---- follow requests: chained per car so a quick follow, unfollow and undo reach the server in order ---- */
const followChains = new Map();
function putFollow(c, on) {
  const k = `${c.make}\u0000${c.family}\u0000${c.year}`;
  const run = (followChains.get(k) || Promise.resolve()).then(() => api('/api/follows', {method: 'PUT', body: {make: c.make, family: c.family, year: c.year, following: on}}));
  const tail = run.catch(() => {});
  followChains.set(k, tail);
  tail.then(() => { if (followChains.get(k) === tail) followChains.delete(k); });
  return run;
}

/* ---- top bar badges: followed cars and unread notifications ---- */
let bellN = null;
function setWatchCount(n) {
  const el = $('#watchN'), had = el.textContent !== '';
  if (el.textContent === String(n)) return;
  el.textContent = n; movePill(!had);
  if (had) replay(el, 'bump');
}
function setBell(n) {
  const b = $('#bell'), badge = $('#bellN'), rose = bellN != null && n > bellN;
  bellN = n; badge.hidden = !n; badge.textContent = n;
  b.setAttribute('aria-label', n ? `Notifications, ${n} new` : 'Notifications, none new');
  if (rose) replay(b, 'ring');
}
const followsLane = channel(), notesLane = channel();
function refreshBadges() {
  return Promise.all([
    followsLane('/api/follows').then(d => setWatchCount(d.items.length)).catch(e => { if (!isAbort(e)) console.warn('follows', e.error); }),
    notesLane('/api/notifications').then(d => setBell(d.unread)).catch(e => { if (!isAbort(e)) console.warn('notifications', e.error); }),
  ]);
}
$('#bell').addEventListener('click', () => { location.hash = '#watchlist'; });

/* ---- search: an accessible combobox over /api/vehicles ---- */
function initSearch() {
  const q = $('#q'), list = $('#sugg'), wrap = q.closest('.search-wrap'), lane = channel();
  let items = [], active = -1, timer = null, seq = 0, inflight = false, pickWhenReady = false;
  const close = () => { list.hidden = true; q.setAttribute('aria-expanded', 'false'); q.removeAttribute('aria-activedescendant'); active = -1; };
  const open = () => { list.hidden = false; q.setAttribute('aria-expanded', 'true'); };
  // drop the pending debounce, the request in flight and any queued Enter, then close
  function reset() { clearTimeout(timer); timer = null; seq++; inflight = false; pickWhenReady = false; lane.cancel(); close(); }
  function setActive(i) {
    active = i;
    $$('[role="option"]', list).forEach(li => li.setAttribute('aria-selected', String(+li.dataset.i === i)));
    if (i < 0) { q.removeAttribute('aria-activedescendant'); return; }
    q.setAttribute('aria-activedescendant', 'sg' + i);
    document.getElementById('sg' + i).scrollIntoView({block: 'nearest'});
  }
  function line(text) { // a message row: no match, or the error
    items = []; list.innerHTML = `<li role="option" aria-disabled="true" aria-selected="false" class="sugg__none">${esc(text)}</li>`; active = -1; q.removeAttribute('aria-activedescendant'); open();
  }
  function show(cars) {
    items = cars;
    list.innerHTML = cars.map((c, i) => `<li role="option" id="sg${i}" data-i="${i}" aria-selected="false"><span>${esc(c.make_name)} <b>${esc(c.family)}</b></span><span class="sugg__m">${esc(c.body || 'Body type not recorded')} · ${fmt(c.complaints)} complaints</span></li>`).join('');
    setActive(-1); open();
  }
  function pick(i) {
    const c = items[i]; if (!c) return;
    reset(); q.value = ''; items = [];
    openCar({make: c.make, family: c.family, year: c.open_year});
    window.scrollTo(0, 0);
  }
  async function search(text) {
    const mine = ++seq; inflight = true;
    let cars = null, err = null;
    try { cars = await lane('/api/vehicles?q=' + enc(text)); } catch (e) { if (isAbort(e)) return; err = e; }
    if (mine !== seq || q.value.trim() !== text) return; // a newer search, a reset or other text: this answer is stale
    inflight = false;
    if (err) { line(err.error); pickWhenReady = false; return; }
    if (cars.length) { show(cars); if (pickWhenReady) { pickWhenReady = false; pick(0); } }
    else { line(`No car matches "${text}". Try a make or a model.`); pickWhenReady = false; }
  }
  q.addEventListener('input', () => {
    clearTimeout(timer); timer = null; pickWhenReady = false; const text = q.value.trim();
    if (!text) { reset(); return; }
    timer = setTimeout(() => { timer = null; search(text); }, 180);
  });
  q.addEventListener('keydown', e => {
    const n = items.length, text = q.value.trim();
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && n && !timer && !inflight) {
      e.preventDefault(); if (list.hidden) open();
      setActive(e.key === 'ArrowDown' ? (active + 1) % n : (active < 0 ? n - 1 : (active - 1 + n) % n));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (timer || inflight) { pickWhenReady = true; if (timer) { clearTimeout(timer); timer = null; search(text); } } // wait for the answer to this text
      else if (!list.hidden && n) pick(active >= 0 ? active : 0);
    } else if (e.key === 'Escape') { if (!list.hidden || timer || inflight) { e.preventDefault(); reset(); } else if (q.value) q.value = ''; }
  });
  list.addEventListener('pointerdown', e => e.preventDefault()); // keep focus in the input
  list.addEventListener('click', e => { const li = e.target.closest('[data-i]'); if (li) pick(+li.dataset.i); });
  list.addEventListener('pointermove', e => { const li = e.target.closest('[data-i]'); if (li && +li.dataset.i !== active) setActive(+li.dataset.i); });
  document.addEventListener('pointerdown', e => { if (!wrap.contains(e.target)) reset(); });
  wrap.addEventListener('focusout', e => { if (!wrap.contains(e.relatedTarget)) reset(); });
}

/* ---- one shared status poller (a run or an import): a 400 ms timeout chain, paused while the tab is hidden ---- */
const poll = (() => {
  const subs = new Set(), lane = channel();
  let timer = null, last = null, busy = false;
  const notify = s => subs.forEach(f => { try { f(s); } catch (e) { console.error(e); } });
  async function tick() {
    timer = null; if (document.hidden) return; busy = true;
    try { last = await lane('/api/pipeline/status'); }
    catch (e) {
      busy = false; if (isAbort(e)) return;
      const retry = !!last && last.state === 'running' && !document.hidden; // a run was going: keep trying
      notify({state: 'unreachable', error: e.error, retrying: retry});
      if (retry) timer = setTimeout(tick, 2000);
      return;
    }
    busy = false; notify(last);
    if (last.state === 'running' && !document.hidden) timer = setTimeout(tick, 400);
  }
  const kick = () => { if (!busy && timer == null) tick(); };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) kick(); }); // a run that ended while the tab was hidden is picked up here
  return {kick, subscribe(f) { subs.add(f); if (last) f(last); return () => subs.delete(f); }, get last() { return last; }};
})();

/* ---- start ---- */
initSearch();
addEventListener('resize', () => movePill(true));
document.addEventListener('DOMContentLoaded', () => {
  // views register their "as:route" listeners in their own deferred scripts, which run before this event
  applyRoute(true);
  refreshBadges(); poll.kick();
  requestAnimationFrame(() => root.classList.remove('no-anim'));
  if (document.fonts) document.fonts.ready.then(() => movePill(true));
});

window.AS = {$, $$, esc, fmt, enc, api, channel, tween, clipTo, replay, toast, closeOutside, reduced, isAbort, CARS, carSVG,
  carHash, carPath, openCar, refreshBadges, setWatchCount, setBell, putFollow, poll, get route() { return route; }};
})();
