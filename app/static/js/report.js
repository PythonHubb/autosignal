/* AutoSignal Report view: hero (silhouette, hotspots, gear, follow), stat cards, charts, signs, owner reports, explore by body.
   Builds on window.AS (app.js) and listens for "as:route". Every figure and name on the page comes from the API. */
(() => {
'use strict';
const AS = window.AS;
const {$, $$, esc, fmt, enc, api, channel, tween, clipTo, replay, toast, reduced, isAbort, CARS, carSVG} = AS;

const hero = $('.hero'), stateful = $('#stateful'), view = $('#view-report'), statusEl = $('#rStatus');
const reportLane = channel(), listLane = channel(), exploreLane = channel(), teaserLane = channel(), followLane = channel(), openLane = channel();
const BODIES = Object.keys(CARS);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

let fam = null;        // the car family on show in the hero: {make, family, make_name, body, years}
let d = null;          // the report on show (null while loading, after an error, or in a new car's first moments)
let car = null;        // the car last asked for
let loadSeq = 0, repSeq = 0, exSeq = 0, teaserSeq = 0, openSeq = 0;
let part = null, sign = null;           // owner-report filters: hotspot anchor, sign name
let shown = 0, total = 0;               // owner reports on the page, and how many match
let carType = null, gearSig = null, lastJson = null, ownTitle = false;
let body = 'Sedan', exFor = null;       // Explore by body: the selected body and the body whose list is on screen
let followed = new Set();
const inflight = new Map(); // follow requests running (count), per car

const key = c => `${c.make}\u0000${c.family}\u0000${c.year}`;
const sameCar = (a, b) => !!a && !!b && a.make === b.make && a.family === b.family && a.year === b.year;
const plural = (n, w) => `${fmt(n)} ${n === 1 ? w : w + 's'}`;
const lc = s => s.toLowerCase();
const dateText = iso => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(iso || ''); return m ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : ''; };
const range = r => { const a = (r.received_from || '').slice(0, 4), b = (r.received_to || '').slice(0, 4); return !a ? '' : a === b ? `in ${a}` : `${a} to ${b}`; };
const setText = (el, t) => { if (el.textContent !== t) el.textContent = t; };
const say = t => { statusEl.textContent = t; };
const smooth = () => reduced() ? 'auto' : 'smooth';
/* A number counts from what it shows now; the first count starts at 0. */
function num(el, v) { if (el._cur == null && v != null) el._cur = 0; tween(el, v); }
/* Bars grow from nothing by transform when they first appear. */
function grow(root) {
  const bars = $$('[data-w]', root);
  bars.forEach(b => b.style.setProperty('--w', 0)); void root.offsetWidth;
  bars.forEach(b => b.style.setProperty('--w', b.dataset.w));
}

/* ---- state of the lower part of the page ---- */
function setState(s) {
  const had = stateful.contains(document.activeElement) && document.activeElement !== stateful;
  stateful.dataset.state = s;
  view.classList.remove('is-busy'); view.removeAttribute('aria-busy'); setFollowBusy(false);
  if (s === 'loading') view.setAttribute('aria-busy', 'true');
  hero.hidden = !fam && s !== 'loading';
  if (had) { const a = document.activeElement; if (a && a !== document.body && a.offsetParent === null) stateful.focus({preventScroll: true}); }
}
function setFollowBusy(on) { $('#follow').disabled = on; $('[data-act="follow"]').disabled = on; } // the figures on screen are not the year being loaded
function setBusy() { view.classList.add('is-busy'); view.setAttribute('aria-busy', 'true'); setFollowBusy(true); }

/* ---- hero ---- */
function clearHero() {
  fam = null; d = null; carType = null; gearSig = null; part = sign = null;
  $('#kind').textContent = ''; $('#carTitle').textContent = ''; $('#heroSub').hidden = true;
  $('#gear').replaceChildren(); $('#car').replaceChildren(); $('#spots').replaceChildren(); $('#detail').replaceChildren();
  $('#follow').hidden = true; $('[data-email="report"]').hidden = true; $('.stage__hint').hidden = true;
}
function softClear() { // the same car, but this model year has no data on screen
  d = null; part = sign = null;
  $('#heroSub').hidden = true; $('#spots').replaceChildren(); $('#detail').replaceChildren(); $('.stage__hint').hidden = true;
  $('#follow').hidden = true; $('[data-email="report"]').hidden = true;
}
function moveKnob(instant) {
  const g = $('#gear'), b = $('[aria-checked="true"]', g);
  if (b && g.offsetWidth) clipTo($('.gear__knob', g), g, b, instant);
}
function slideGear(year) {
  $$('#gear [data-y]').forEach(b => { const on = +b.dataset.y === year; b.setAttribute('aria-checked', String(on)); b.tabIndex = on ? 0 : -1; });
  moveKnob(false);
}
function buildGear(r) {
  const g = $('#gear'), sig = r.years.join(',');
  if (gearSig !== sig) {
    const focus = g.contains(document.activeElement) ? document.activeElement.dataset.y : null;
    gearSig = sig;
    g.innerHTML = r.years.map(y => `<button type="button" role="radio" aria-checked="${y === r.year}" tabindex="${y === r.year ? 0 : -1}" data-y="${y}" aria-label="${y}" class="num"><span aria-hidden="true">${String(y).slice(2)}</span></button>`).join('') + '<span class="gear__knob" aria-hidden="true"></span>';
    moveKnob(true);
    if (focus) { const b = $(`[data-y="${focus}"]`, g); if (b) b.focus(); }
  } else slideGear(r.year);
}
function renderHero(r) {
  const t = CARS[r.body] ? r.body : 'Sedan', name = `${r.make_name} ${r.family}`;
  fam = {make: r.make, family: r.family};
  setText($('#kind'), r.body || 'Body type not recorded');
  setText($('#carTitle'), name);
  if (AS.route.view === 'report') { document.title = `${r.year} ${name} · AutoSignal`; ownTitle = true; }
  $('#heroSub').hidden = false; setText($('#hYear'), String(r.year));
  num($('#hCount'), r.complaints); setText($('#hNoun'), r.complaints === 1 ? 'complaint' : 'complaints');
  buildGear(r);
  if (carType !== t) { $('#car').innerHTML = carSVG(t, 'hero-car'); carType = t; }
  $('#car').firstElementChild.classList.toggle('hero-car--faint', !CARS[r.body]);
  $('#follow').hidden = false;
  $('[data-email="report"]').hidden = !AS.emailReady;
  renderSpots(r, t);
  syncFollow();
}

/* hotspots: one button per part, size from the complaint count (square-root scale) and the car's rendered width */
const spotBox = $('#spots');
function spotSize(n, max) { const k = Math.max(Math.min(1, spotBox.clientWidth / 640), 0.55); return ((10 + 30 * Math.sqrt(n / max)) * k).toFixed(1) + 'px'; }
function renderSpots(r, t) {
  const at = CARS[t].a, parts = r.parts.filter(p => at[p.anchor]), max = Math.max(1, ...parts.map(p => p.n));
  const old = new Map([...spotBox.children].map(b => [b.dataset.k, b]));
  const want = new Set(parts.map(p => p.anchor));
  old.forEach((b, k) => { if (!want.has(k)) b.remove(); });
  parts.forEach((p, i) => {
    let b = old.get(p.anchor);
    if (!b) { b = Object.assign(document.createElement('button'), {type: 'button', className: 'spot'}); b.innerHTML = '<span class="spot__core"></span>'; b.dataset.k = p.anchor; }
    b.dataset.n = p.n; spotBox._max = max;
    b.style.setProperty('--x', at[p.anchor][0] / 8 + '%'); b.style.setProperty('--y', at[p.anchor][1] / 3 + '%'); b.style.setProperty('--i', i); b.style.zIndex = i + 1; // smaller dots sit above bigger ones
    b.style.setProperty('--s', spotSize(p.n, max));
    b.classList.toggle('spot--top', i === 0);
    b.setAttribute('aria-label', `${p.label}: ${plural(p.n, 'complaint')}`); b.setAttribute('aria-pressed', String(p.anchor === part));
    if (spotBox.children[i] !== b) spotBox.insertBefore(b, spotBox.children[i] || null);
  });
  $('.stage__hint').hidden = !parts.length;
  showDetail(parts.find(p => p.anchor === part) || parts[0] || null);
}
function showDetail(p) {
  const el = $('#detail');
  if (!p) { el.replaceChildren(); el.removeAttribute('data-k'); return; }
  el.dataset.k = p.anchor;
  const had = el.contains(document.activeElement), pct = d && d.complaints ? p.n / d.complaints * 100 : 0;
  replay(el, 'swap');
  el.innerHTML = `<p class="detail__k">${part ? 'Selected part' : 'Most reported'}</p>
    <h2>${esc(p.label)}</h2>
    <p class="detail__big"><span class="num">${fmt(p.n)}</span> ${p.n === 1 ? 'complaint' : 'complaints'} <span class="detail__share num">${pct > 0 && pct < 1 ? '<1' : Math.round(pct)}%</span></p>
    <ul class="detail__list">${p.groups.map(g => `<li><span>${esc(g.label)}</span><span class="num">${fmt(g.n)}</span></li>`).join('')}</ul>
    <button type="button" class="btn btn--small" data-filter="${esc(p.anchor)}">${part === p.anchor ? 'Show every part' : 'Read these reports'}</button>`;
  if (had) $('button', el).focus({preventScroll: true});
}
const partOf = a => d && d.parts.find(p => p.anchor === a);
function setPart(a) {
  part = part === a ? null : a;
  $$('.spot', spotBox).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.k === part)));
  showDetail(partOf(part) || (d && d.parts[0]) || null);
  applyFilter();
}
/* Hit areas of near dots overlap: a click inside a dot's visible circle is that dot's, otherwise the nearest dot within 22 px. */
function spotAt(x, y) {
  let best = null, bd = 1e9, inside = false;
  for (const b of $$('.spot', spotBox)) {
    const r = b.getBoundingClientRect(), dist = Math.hypot(x - r.left - r.width / 2, y - r.top - r.height / 2), within = dist <= r.width / 2;
    if ((within && (!inside || dist < bd)) || (!inside && !within && dist <= 22 && dist < bd)) { best = b; bd = dist; inside = within; }
  }
  return best;
}
spotBox.addEventListener('click', e => { const b = (e.detail ? spotAt(e.clientX, e.clientY) : null) || e.target.closest('.spot'); if (b) setPart(b.dataset.k); });
for (const ev of ['pointerover', 'focusin']) spotBox.addEventListener(ev, e => { const b = e.target.closest('.spot'); if (b && !part && d && partOf(b.dataset.k)) if ($('#detail').dataset.k !== b.dataset.k) showDetail(partOf(b.dataset.k)); });
$('#detail').addEventListener('click', e => {
  const b = e.target.closest('[data-filter]'); if (!b) return;
  const open = part !== b.dataset.filter; setPart(b.dataset.filter);
  if (open) $('#reports').closest('.card').scrollIntoView({behavior: smooth(), block: 'start'});
});
new ResizeObserver(() => { // one observer: hotspots keep their size relative to the car
  $$('.spot', spotBox).forEach(b => b.style.setProperty('--s', spotSize(+b.dataset.n, spotBox._max || 1)));
}).observe($('#stage'));

/* gear */
const gearEl = $('#gear');
gearEl.addEventListener('click', e => { const b = e.target.closest('[data-y]'); if (b && fam) AS.openCar({...fam, year: +b.dataset.y}); });
gearEl.addEventListener('keydown', e => {
  const bs = $$('[data-y]', gearEl), i = bs.findIndex(b => b.getAttribute('aria-checked') === 'true');
  const j = {ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: bs.length - 1}[e.key];
  if (j == null || j < 0 || j >= bs.length || !fam) return;
  e.preventDefault(); bs[j].focus(); if (j !== i) AS.openCar({...fam, year: +bs[j].dataset.y});
});
addEventListener('resize', () => moveKnob(true));

/* ---- follow ---- */
function syncFollow() {
  const on = !!d && followed.has(key(d));
  const b = $('#follow'); b.setAttribute('aria-pressed', String(on)); $('.follow__label', b).textContent = on ? 'Following' : 'Follow this car';
  const e = $('[data-act="follow"]'); e.setAttribute('aria-pressed', String(on)); e.textContent = on ? 'Following' : 'Follow this car';
}
function setFollow(c, on, name, withUndo) {
  const k = key(c);
  followed[on ? 'add' : 'delete'](k); if (d && key(d) === k) syncFollow();
  if (name) toast(`${name} ${on ? 'added to' : 'removed from'} your watchlist.`, withUndo ? () => setFollow(c, !on, null, false) : null);
  inflight.set(k, (inflight.get(k) || 0) + 1);
  AS.putFollow(c, on).then(res => AS.setWatchCount(res.count), e => {
    if (followed.has(k) === on) { followed[on ? 'delete' : 'add'](k); if (d && key(d) === k) syncFollow(); } // nothing newer was asked: put it back
    toast(e.error || 'The watchlist did not change. Try again.');
  }).then(() => { inflight.set(k, inflight.get(k) - 1); if (!inflight.get(k)) inflight.delete(k); });
}
const followClick = () => { if (!d) return; const c = {make: d.make, family: d.family, year: d.year}; setFollow(c, !followed.has(key(c)), `${d.year} ${d.make_name} ${d.family}`, true); };
$('#follow').addEventListener('click', followClick);
$('[data-act="follow"]').addEventListener('click', followClick);
async function refreshFollows() {
  try {
    const r = await followLane('/api/follows'), next = new Set(r.items.map(i => key({make: i.make, family: i.family, year: i.year})));
    inflight.forEach((n, k) => { if (followed.has(k)) next.add(k); else next.delete(k); }); // a request still running decides
    followed = next; syncFollow();
  } catch (e) { /* keep what is known; the PUT is idempotent */ }
}
$('[data-email="report"]').addEventListener('click', () => { if (d) document.dispatchEvent(new CustomEvent('as:email', {detail: {kind: 'report', car: {make: d.make, family: d.family, year: d.year}, name: `${d.year} ${d.make_name} ${d.family}`}})); });

/* ---- stat cards, charts, signs ---- */
function renderStats(r) {
  const y = range(r);
  num($('[data-key="complaints"]'), r.complaints); setText($('#complaintsFoot'), y ? `Received ${y}` : '');
  num($('[data-key="crash"]'), r.crash); num($('[data-key="injured"]'), r.injured); setText($('#injNoun'), r.injured === 1 ? 'person' : 'people');
  num($('[data-key="fire"]'), r.fire);
  const m = $('[data-key="medianMiles"]'); num(m, r.median_miles); m.nextElementSibling.hidden = r.median_miles == null;
  setText($('#milesFoot'), r.miles_n ? `From ${plural(r.miles_n, 'report')} that gave one` : 'No report gave a mileage');
}
function renderLolly(r) {
  const box = $('#lolly'), n = y => r.by_year[y] || 0, sig = r.make + r.family + r.years.map(y => `${y}:${n(y)}`).join();
  setText($('#yearsNote'), `${range(r) ? `Complaints received ${range(r)}. ` : ''}Older cars have been on the road longer.`);
  if (box._sig !== sig) {
    box._sig = sig; const max = Math.max(1, ...r.years.map(n));
    box.innerHTML = r.years.map(y => `<button type="button" class="lolly__b" data-y="${y}" aria-pressed="false" aria-label="${y}: ${plural(n(y), 'complaint')}"><span class="lolly__v num">${fmt(n(y))}</span><span class="lolly__stem"><span class="lolly__fill" style="--h:${Math.max(n(y) / max, 0.001)}"></span></span><span class="lolly__y num">${y}</span></button>`).join('');
  }
  $$('.lolly__b', box).forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.y === r.year)));
}
$('#lolly').addEventListener('click', e => { const b = e.target.closest('[data-y]'); if (b && fam) AS.openCar({...fam, year: +b.dataset.y}); });

/* quarter line, drawn at real pixel size (one observer, created once) */
const trendSvg = $('#trendSvg'), peakPill = $('#peakPill');
trendSvg.setAttribute('aria-describedby', 'peakTxt');
function drawTrend(replayLine) {
  const q = d ? d.quarters : null, W = trendSvg.clientWidth, H = trendSvg.clientHeight;
  if (!q || !W || !H) return;
  trendSvg._w = W; trendSvg._h = H;
  trendSvg.classList.remove('draw');
  if (q.length < 2) { trendSvg.replaceChildren(); peakPill.hidden = true; return; }
  const max = Math.max(...q), top = max * 1.18 || 1, X = i => 8 + i / (q.length - 1) * (W - 16), Y = v => H - 6 - v / top * (H - 30);
  let p = `M${X(0)},${Y(q[0])}`;
  for (let i = 1; i < q.length; i++) { const mx = (X(i - 1) + X(i)) / 2; p += ` C${mx},${Y(q[i - 1])} ${mx},${Y(q[i])} ${X(i)},${Y(q[i])}`; }
  const pi = q.indexOf(max), hasPeak = max > 0;
  trendSvg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  trendSvg.innerHTML = `<defs><linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="fade-a"/><stop offset="1" class="fade-b"/></linearGradient></defs>${[0.33, 0.66].map(f => `<line x1="0" x2="${W}" y1="${H * f}" y2="${H * f}" class="tgrid"/>`).join('')}<path d="${p} L${X(q.length - 1)},${H} L${X(0)},${H} Z" fill="url(#fade)" class="tarea"/><path d="${p}" class="tline"/>${hasPeak ? `<line x1="${X(pi)}" x2="${X(pi)}" y1="${Y(q[pi])}" y2="${H}" class="tpeak"/><circle cx="${X(pi)}" cy="${Y(q[pi])}" r="5" class="tdot"/>` : ''}`;
  peakPill.hidden = !hasPeak;
  if (hasPeak) {
    peakPill.textContent = fmt(q[pi]);
    const w = peakPill.offsetWidth, x = Math.min(Math.max(X(pi) - w / 2, 0), W - w);
    peakPill.style.transition = 'none'; peakPill.style.transform = `translate(${x}px, ${Math.max(Y(q[pi]) - 34, 0)}px)`; void peakPill.offsetWidth; peakPill.style.transition = '';
  }
  if (replayLine && !reduced()) { void trendSvg.getBoundingClientRect(); trendSvg.classList.add('draw'); }
}
new ResizeObserver(() => { if (trendSvg.clientWidth !== trendSvg._w || trendSvg.clientHeight !== trendSvg._h) drawTrend(false); }).observe(trendSvg);
function renderTrend(r) {
  const max = Math.max(0, ...r.quarters), pi = r.quarters.indexOf(max);
  setText($('#peakTxt'), max > 0 && r.quarter_labels[pi] ? `Busiest: ${r.quarter_labels[pi]}.` : '');
  const a = +(r.received_from || '').slice(0, 4), b = +(r.received_to || '').slice(0, 4), x = $('#trendX');
  x.replaceChildren(); x.style.gridTemplateColumns = '';
  if (a && b && b >= a) { for (let y = a; y <= b; y++) x.append(Object.assign(document.createElement('span'), {textContent: String(y)})); x.style.gridTemplateColumns = `repeat(${b - a + 1}, 1fr)`; }
  drawTrend(true);
}
function renderSigns(r) {
  const box = $('#signs'), max = Math.max(1, ...r.signs.map(s => s.n));
  box.innerHTML = r.signs.length ? r.signs.map(s => `<li><button type="button" class="sign" aria-pressed="false" data-s="${esc(s.sign)}"><span class="sign__k">${esc(s.sign)}</span><span class="sign__bar"><span data-w="${s.n / max}" style="--w:${s.n / max}"></span></span><span class="num">${fmt(s.n)}</span></button></li>`).join('')
    : '<li class="signs__none">No signs found in the owners\' words for this model year.</li>';
  grow(box);
}
$('#signs').addEventListener('click', e => {
  const b = e.target.closest('.sign'); if (!b) return;
  sign = sign === b.dataset.s ? null : b.dataset.s;
  $$('.sign', e.currentTarget).forEach(x => x.setAttribute('aria-pressed', String(x.dataset.s === sign)));
  applyFilter();
});

/* ---- studio teaser ---- */
function fixesFrom(steps) {
  const ex = n => ((steps.find(s => s.number === n) || {}).examples || []).map(e => e[0] || '');
  const out = []; let m;
  for (const t of ex(6)) if ((m = /MILES (\d+)/.exec(t))) { out.push(['Mileage', fmt(+m[1]), 'Marked impossible']); break; }
  for (const t of ex(7)) { m = /^ODINO \d+: (\d{4}) .*failed (\d{4}-\d\d-\d\d)/.exec(t); if (m && +m[2].slice(0, 4) < +m[1] - 1) { out.push(['Failure date', m[2], 'Before the car existed']); break; } }
  for (const t of ex(5)) if (/YEARTXT 9999/.test(t)) { out.push(['Model year', '9999', 'Unknown']); break; }
  return out;
}
async function loadTeaser() {
  const my = ++teaserSeq; let log = null;
  try { log = await teaserLane('/api/pipeline/log'); } catch (e) { if (isAbort(e)) return; }
  if (my !== teaserSeq) return;
  const h = $('#clH'), box = $('#fixes'), f = log && log.has_run ? log.funnel : [];
  if (!f.length) { h.textContent = 'See how the raw file is cleaned'; box.replaceChildren(); box.hidden = true; return; }
  h.textContent = `${fmt(f[0].n)} raw rows in. ${fmt(f[f.length - 1].n)} complaints out.`;
  const fixes = fixesFrom(log.steps);
  box.hidden = !fixes.length;
  box.innerHTML = fixes.map(([k, v, to]) => `<li><span class="fixes__f">${esc(k)}</span><s class="num">${esc(v)}</s><span class="fixes__to">${esc(to)}</span></li>`).join('');
}

/* ---- owner reports ---- */
const repEl = $('#reports'), moreBtn = $('#more');
function markup(text, marks) { // marks are [start, end] code-point offsets
  if (!marks || !marks.length) return esc(text);
  const cp = Array.from(text); let out = '', pos = 0;
  for (const [a, b] of marks) { const s = Math.max(a, pos), e = Math.min(b, cp.length); if (e <= s) continue; out += esc(cp.slice(pos, s).join('')) + '<mark>' + esc(cp.slice(s, e).join('')) + '</mark>'; pos = e; }
  return out + esc(cp.slice(pos).join(''));
}
function reportItem(r, i) {
  const miles = `<div><dt>Mileage</dt><dd>${r.miles == null ? 'Not given' : fmt(r.miles) + ' mi' + (r.miles_from_text ? ' <span class="tag">read from the text</span>' : '')}</dd></div>`;
  const date = dateText(r.received), st = r.state ? `<div><dt>State</dt><dd>${esc(r.state)}</dd></div>` : '';
  return `<li class="report" tabindex="-1" style="--i:${i}"><p class="report__text">${markup(r.text || '', r.marks)}</p><button type="button" class="linkbtn report__more" aria-expanded="false" hidden>Read all</button><dl class="report__meta"><div><dt>Part</dt><dd>${esc(r.part || 'Not recorded')}</dd></div>${date ? `<div><dt>Received</dt><dd>${esc(date)}</dd></div>` : ''}${miles}${st}<div><dt>Complaint</dt><dd class="num">${esc(r.odino)}</dd></div></dl></li>`;
}
/* Long texts stop at 6 lines with a Read all button, shown only when the text really overflows. A cut-off mark opens its report. */
function fit(li, initial) {
  const t = $('.report__text', li), btn = $('.report__more', li); if (!t) return;
  let open = t.classList.contains('open'); t.classList.remove('open');
  const over = t.scrollHeight > t.clientHeight + 1, m = $('mark', t);
  if (initial && over && m && m.offsetTop + m.offsetHeight > t.clientHeight + 1) open = true;
  open = open && over; t.classList.toggle('open', open);
  btn.hidden = !over; btn.textContent = open ? 'Show less' : 'Read all'; btn.setAttribute('aria-expanded', String(open));
}
const fitAll = (from, initial) => { if (!view.hidden) [...repEl.children].slice(from).forEach(li => fit(li, initial)); }; // a hidden view has no layout: measuring would collapse the open texts
addEventListener('resize', () => fitAll(0, false));
if (document.fonts) document.fonts.ready.then(() => fitAll(0, false));
repEl.addEventListener('click', e => {
  const b = e.target.closest('.report__more'); if (!b) return;
  const t = $('.report__text', b.parentElement), open = !t.classList.contains('open');
  t.classList.toggle('open', open); b.textContent = open ? 'Show less' : 'Read all'; b.setAttribute('aria-expanded', String(open));
});
function filterText(n) {
  const lbl = part && partOf(part) ? lc(partOf(part).label) : null;
  let t = !lbl && !sign ? 'Showing every part' : sign ? `Showing ${lbl ? lbl + ' ' : ''}reports that mention ${lc(sign)}` : `Showing ${lbl} only`;
  if ((part || sign) && n != null) t += ` (${plural(n, 'report')})`;
  return t;
}
function renderReports(items, n, append) {
  const first = append ? shown : 0;
  if (!append) { repEl.replaceChildren(); shown = 0; }
  total = n;
  if (!n && !append) repEl.innerHTML = `<li class="report report--none"><p>${part || sign ? 'No reports match this filter in this model year. Pick another point on the car or another sign.' : 'No reports for this model year yet.'}</p></li>`;
  else repEl.insertAdjacentHTML('beforeend', items.map((r, i) => reportItem(r, i)).join(''));
  fitAll(first, true);
  shown += items.length;
  setText($('#rFilter'), filterText(n));
  moreBtn.hidden = !items.length || shown >= total; moreBtn.disabled = false; repEl.removeAttribute('aria-busy');
  if (append && items.length) repEl.children[first].focus();
}
async function loadReports(append) {
  const my = ++repSeq, c = d; if (!c) return;
  const q = new URLSearchParams(); if (part) q.set('part', part); if (sign) q.set('sign', sign); q.set('offset', append ? shown : 0);
  repEl.setAttribute('aria-busy', 'true'); if (append) moreBtn.disabled = true; else moreBtn.hidden = true;
  let r;
  try { r = await listLane(`/api/report/${AS.carPath(c)}/reports?${q}`); }
  catch (e) {
    if (isAbort(e) || my !== repSeq) return;
    repEl.removeAttribute('aria-busy'); moreBtn.disabled = false;
    if (append) { toast(e.error); return; }
    repEl.innerHTML = `<li class="report report--none report__err"><p>${esc(e.error)}</p><button type="button" class="btn btn--small" data-act="reports-retry">Try again</button></li>`; moreBtn.hidden = true;
    return;
  }
  if (my !== repSeq || d !== c) return;
  renderReports(r.reports, r.total, append);
}
function applyFilter() {
  setText($('#rFilter'), filterText(null));
  if (!part && !sign) { ++repSeq; listLane.cancel(); renderReports(d.reports, d.total_reports, false); } else loadReports(false);
}
moreBtn.addEventListener('click', () => loadReports(true));
repEl.addEventListener('click', e => { if (e.target.closest('[data-act="reports-retry"]')) loadReports(false); });

/* ---- explore by body ---- */
const bodiesEl = $('#bodies'), modelsEl = $('#models'), exCar = $('#exCar');
function renderBodies() {
  bodiesEl.innerHTML = BODIES.map(b => `<button type="button" role="tab" aria-selected="${b === body}" tabindex="${b === body ? 0 : -1}" aria-controls="exPanel" data-b="${esc(b)}"><span class="bodies__ico">${carSVG(b, 'mini')}</span><span>${esc(b)}</span></button>`).join('');
}
function pickBody(b, focus) {
  body = b;
  $$('#bodies [data-b]').forEach(x => { const on = x.dataset.b === b; x.setAttribute('aria-selected', String(on)); x.tabIndex = on ? 0 : -1; if (on && focus) x.focus(); });
  exCar.innerHTML = carSVG(b, 'ex-car'); replay(exCar, 'in');
  loadExplore(true);
}
bodiesEl.addEventListener('click', e => { const b = e.target.closest('[data-b]'); if (b && b.dataset.b !== body) pickBody(b.dataset.b, false); });
bodiesEl.addEventListener('keydown', e => {
  const i = BODIES.indexOf(body), j = {ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: BODIES.length - 1}[e.key];
  if (j == null || j < 0 || j >= BODIES.length) return;
  e.preventDefault(); if (j !== i) pickBody(BODIES[j], true);
});
function markCurrent() {
  $$('.model', modelsEl).forEach(m => { const cur = !!fam && m.dataset.make === fam.make && m.dataset.family === fam.family; m.classList.toggle('model--cur', cur); if (cur) m.setAttribute('aria-current', 'true'); else m.removeAttribute('aria-current'); });
}
function modelsMessage(text, retry) {
  modelsEl.innerHTML = `<li class="models__msg">${esc(text)}${retry ? ' <button type="button" class="linkbtn" data-act="explore-retry">Try again</button>' : ''}</li>`;
}
async function loadExplore(announce) {
  const my = ++exSeq, b = body; exFor = b; modelsEl.setAttribute('aria-busy', 'true');
  let rows;
  try { rows = await exploreLane('/api/explore/' + enc(b)); }
  catch (e) { if (isAbort(e) || my !== exSeq) return; exFor = null; modelsEl.removeAttribute('aria-busy'); modelsMessage(e.status === 404 ? 'No cars found for this body type.' : e.error, e.status !== 404); return; }
  if (my !== exSeq) return;
  modelsEl.removeAttribute('aria-busy');
  if (!rows.length) { exFor = null; modelsMessage('No cars found for this body type.'); return; }
  const max = Math.max(1, ...rows.map(r => r.complaints));
  modelsEl.innerHTML = rows.map(r => `<li><button type="button" class="model" data-make="${esc(r.make)}" data-family="${esc(r.family)}" aria-label="${esc(r.make_name)} ${esc(r.family)}, ${plural(r.complaints, 'complaint')}"><span class="model__n">${esc(r.make_name)} ${esc(r.family)}</span><span class="model__bar" aria-hidden="true"><span data-w="${r.complaints / max}" style="--w:${r.complaints / max}"></span></span><span class="num" aria-hidden="true">${fmt(r.complaints)}</span></button></li>`).join('');
  markCurrent(); grow(modelsEl);
  if (announce) say(`${b}: ${rows[0].make_name} ${rows[0].family} is the most reported of ${rows.length} listed.`);
}
modelsEl.addEventListener('click', async e => {
  if (e.target.closest('[data-act="explore-retry"]')) { loadExplore(); return; }
  const m = e.target.closest('.model'); if (!m) return;
  if (m.classList.contains('model--cur')) { $('#main').scrollIntoView({behavior: smooth()}); return; }
  const my = ++openSeq, make = m.dataset.make, family = m.dataset.family; // the API gives the year to open
  try {
    const hit = (await openLane('/api/vehicles?q=' + enc(make + ' ' + family))).find(c => c.make === make && c.family === family);
    if (my !== openSeq) return;
    if (!hit) { toast('That car could not be opened. Try the search.'); return; }
    AS.openCar({make, family, year: hit.latest_year}); window.scrollTo(0, 0);
  } catch (err) { if (!isAbort(err)) toast(err.error); }
});

/* ---- load a car ---- */
function fail(e, quiet) {
  if (quiet) return;
  softClear(); // nothing of another year stays on screen
  const code = e.code === 'first_run' ? 'nodb' : e.status === 404 || e.code === 'not_found' ? 'unknown' : 'error';
  if (code === 'unknown') { $('#unkNote').textContent = `${e.error} Check the address, or search for a car.`; }
  if (code === 'error') $('#errNote').textContent = e.error;
  if (code !== 'error') clearHero();
  setState(code); say(code === 'nodb' ? 'No cleaned data yet.' : e.error);
}
function render(r) {
  d = r; part = sign = null;
  renderHero(r);
  if (!r.complaints) {
    $('#emptyNote').textContent = `${r.year} ${r.make_name} ${r.family} has no complaints in the data we hold${range(r) ? ' (received ' + range(r) + ')' : ''}. Pick another model year, or follow this car to hear when reports arrive.`;
    setState('empty'); say(`${r.year} ${r.make_name} ${r.family}: no complaints for this model year.`);
    return;
  }
  setState('full'); say(`${r.year} ${r.make_name} ${r.family}: ${plural(r.complaints, 'complaint')}.`);
  renderStats(r); renderLolly(r); renderTrend(r); renderSigns(r);
  ++repSeq; listLane.cancel(); renderReports(r.reports, r.total_reports, false);
  if (exFor !== body) loadExplore(); else markCurrent();
}
async function load(c, quiet) {
  const my = ++loadSeq, sameFamily = !!fam && fam.make === c.make && fam.family === c.family;
  car = c; ++repSeq; listLane.cancel(); moreBtn.disabled = false; repEl.removeAttribute('aria-busy');
  if (!quiet) {
    if (!sameFamily) {
      clearHero(); exFor = null;
      setState('loading');
    } else {
      slideGear(c.year);
      if (stateful.dataset.state === 'full' && d) setBusy(); else { softClear(); setState('loading'); }
    }
    say('Loading the report.');
  }
  let r;
  try {
    [r] = await Promise.all([reportLane(`/api/report/${AS.carPath(c)}`), refreshFollows()]);
  } catch (e) { if (isAbort(e) || my !== loadSeq) return; fail(e, quiet); return; }
  if (my !== loadSeq) return;
  if (quiet && d && JSON.stringify(r) === lastJson) { view.classList.remove('is-busy'); view.removeAttribute('aria-busy'); setFollowBusy(false); return; } // nothing changed: the list stays as it is
  lastJson = JSON.stringify(r);
  if (quiet) exFor = null; // the report changed (an import): the Explore counts are stale too
  if (!sameFamily) { body = CARS[r.body] ? r.body : 'Sedan'; renderBodies(); exCar.innerHTML = carSVG(body, 'ex-car'); replay(exCar, 'in'); exFor = null; }
  render(r);
}

document.addEventListener('click', e => {
  const a = e.target.closest('[data-act]'); if (!a) return;
  if (a.dataset.act === 'retry' && car) load(car);
  if (a.dataset.act === 'search') $('#q').focus();
});
document.addEventListener('as:imported', () => { exFor = null; if (AS.route.view === 'report' && car) load(car, true); }); // an import finished while this view was on show
document.addEventListener('as:route', e => {
  const {view: v, car: c, changedView, changedCar, first} = e.detail;
  if (v !== 'report') { if (ownTitle) { document.title = 'AutoSignal'; ownTitle = false; } return; }
  if (fam) { moveKnob(true); requestAnimationFrame(() => fitAll(0, false)); }
  if (first || changedCar || !d || !sameCar(car, c)) load(c);
  else if (changedView) load(c, true);
  if (first || changedView) loadTeaser();
  if (d && ownTitle === false) { document.title = `${d.year} ${d.make_name} ${d.family} · AutoSignal`; ownTitle = true; }
});
})();
