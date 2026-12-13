/* AutoSignal Watchlist view: followed-car cards, import with a four-stage progress bar, notifications, the email offer.
   Every figure and text comes from /api/follows, /api/notifications and /api/pipeline/status. Builds on window.AS (app.js). */
(() => {
'use strict';
const AS = window.AS;
const {$, esc, fmt, api, channel, tween, toast, reduced, isAbort, CARS, carSVG} = AS;

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const ul = $('#wcards'), grid = $('#wGrid'), empty = $('#wEmpty'), inbox = $('#inbox'), inboxNone = $('#inboxNone'), inboxCard = $('#inboxCard');
const markBtn = $('#markRead'), offer = $('#offer'), importBtn = $('#importBtn'), prog = $('#wProg'), fill = $('#wProgFill'), progT = $('#wProgT');
const errBox = $('#wErr'), errT = $('#wErrT'), note = $('#wNote'), lead = $('#wLead');
const followsLane = channel(), notesLane = channel();

let fl = null, flErr = null, nt = null;   // follows and notifications as last read
const want = new Map();                   // car key -> {on, n}: follow requests still running here
const cards = new Map(), noteEls = new Map();
let st = null;                            // the last status
let postBusy = false, pending = null, started = null, handled = null, curRun = null, unreach = false, retrying = false;
let matching = false, result = null, offerOn = false, readBusy = false, focusEmpty = false;

const keyOf = c => `${c.make}\u0000${c.family}\u0000${c.year}`;
const plural = (n, w) => `${fmt(n)} ${n === 1 ? w : w + 's'}`;
const lc = s => s.toLowerCase();
const running = () => !!st && st.state === 'running';
const importRunning = () => running() && st.kind === 'import';
const baseRunning = () => running() && st.kind === 'base';
const setText = (el, t) => { if (el.textContent !== t) el.textContent = t; };
const dateText = iso => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(iso || ''); return m ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : ''; };
function whenText(iso) {
  const d = new Date(iso || ''); if (isNaN(d)) return '';
  const now = new Date(), time = d.toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit'});
  return d.toDateString() === now.toDateString() ? `Today, ${time}` : `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${time}`;
}

/* Keep a list of keyed <li> in step with the data: new items are created, known ones patched, gone ones removed.
   A card that is leaving stays until its own timer removes it, so a re-render never duplicates or cuts it short. */
function sync(list, map, items, keyFn, make, patch) {
  const keep = new Set(), order = [];
  items.forEach((it, i) => {
    const k = keyFn(it); keep.add(k);
    let li = map.get(k);
    if (!li) { li = make(it, i); map.set(k, li); } else patch(li, it, i);
    order.push(li);
  });
  for (const [k, li] of map) if (!keep.has(k) && !li.classList.contains('leaving')) { li.remove(); map.delete(k); }
  let ref = list.firstElementChild;
  for (const li of order) {
    while (ref && ref !== li && ref.classList.contains('leaving')) ref = ref.nextElementSibling;
    if (ref === li) ref = ref.nextElementSibling; else list.insertBefore(li, ref);
  }
}

/* ---- cards ---- */
function spark(m) {
  if (!Array.isArray(m) || m.length !== 12) return '';
  const max = Math.max(...m, 1), W = 120, H = 32, pts = m.map((v, i) => `${(i / 11 * W).toFixed(1)},${(H - 2 - v / max * (H - 6)).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Reports added from the 2024 archive, by month: ${esc(m.join(', '))}"><polyline points="${pts}"/></svg>`;
}
function cardHtml(it) {
  const imp = fl.last_import, fresh = !!imp && it.new > 0, known = !!CARS[it.body];
  const year = imp ? imp.received_to.slice(0, 4) : '';
  const fresher = fresh ? `<div class="wcard__new"><div><p class="wcard__k">By month of ${esc(year)}</p>${spark(it.monthly_new)}</div>${it.top_new ? `<p class="wcard__top"><span class="num">${fmt(it.top_new.n)}</span> about ${esc(lc(it.top_new.label))}</p>` : ''}</div>${it.latest ? `<blockquote class="wcard__q">${esc(it.latest.text)}</blockquote>` : ''}`
    : `<p class="wcard__k">${imp ? 'Nothing added from the 2024 archive.' : 'The 2024 archive is not imported yet.'}</p>`;
  return `<div class="wcard__car${known ? '' : ' wcard__car--faint'}">${carSVG(known ? it.body : 'Sedan', 'w-car')}</div>
    <div class="wcard__head"><div><p class="wcard__y num">${it.year}</p><h2>${esc(it.make_name)} ${esc(it.family)}</h2></div>${fresh ? `<span class="wcard__badge num">+${fmt(it.new)} added from the 2024 archive</span>` : ''}</div>
    <p class="wcard__big"><span class="num" data-n>${fmt(it.complaints)}</span> ${it.complaints === 1 ? 'complaint' : 'complaints'}</p>
    ${fresher}
    <div class="wcard__acts"><a class="btn btn--small" href="${esc(AS.carHash(it))}" data-a="open">Open report</a><button type="button" class="linkbtn" data-a="unfollow">Unfollow</button></div>`;
}
function fillCard(li, it) {
  const old = li._n, a = li.contains(document.activeElement) ? document.activeElement.dataset.a : null;
  li._sig = JSON.stringify([it, !!fl.last_import]); li._it = it; li._n = it.complaints;
  li.innerHTML = cardHtml(it);
  const n = li.querySelector('[data-n]');
  if (old != null && old !== it.complaints) { n._cur = old; n.textContent = fmt(old); tween(n, it.complaints); } // the total counts up to the new figure
  if (a) { const b = li.querySelector(`[data-a="${a}"]`); if (b) b.focus({preventScroll: true}); }
}
function makeCard(it, i) {
  const li = document.createElement('li');
  li.className = 'card wcard'; li.dataset.key = keyOf(it); li.style.setProperty('--i', i);
  fillCard(li, it);
  return li;
}
function patchCard(li, it, i) {
  li.style.setProperty('--i', i);
  if (li.classList.contains('leaving')) { li.classList.remove('leaving'); clearTimeout(li._t); } // it came back (Undo) before it was gone
  if (li._sig !== JSON.stringify([it, !!fl.last_import])) fillCard(li, it);
}

/* ---- notifications ---- */
function makeNote(n) {
  const li = document.createElement('li'); li.dataset.id = n.id; patchNote(li, n);
  li.innerHTML = `<span class="note__dot" aria-hidden="true"></span><div><p><strong>${plural(n.new_count, 'report')}</strong> added from the 2024 archive for your ${n.year} ${esc(n.make_name)} ${esc(n.family)}.${n.top_part ? ` Reported most: ${esc(n.top_part)}.` : ''}</p><p class="note__t">${esc(whenText(n.created_at))}</p></div>`;
  return li;
}
function patchNote(li, n) { li.className = 'note' + (n.read ? '' : ' note--unread'); }

/* ---- paint ---- */
function paintCards() {
  const items = fl ? fl.items : [];
  if (fl) sync(ul, cards, items, keyOf, makeCard, patchCard);
  const leaving = !!ul.querySelector('.leaving'), none = !!fl && !items.length && !leaving, notes = nt ? nt.items : [];
  empty.hidden = !none; ul.hidden = none;
  inboxCard.hidden = none && !notes.length;
  grid.classList.toggle('w-grid--solo', inboxCard.hidden);
  if (none && !$('#wEmptyCar').firstChild) $('#wEmptyCar').innerHTML = carSVG('Hatchback', 'ex-car');
  if (none && focusEmpty) { focusEmpty = false; $('button', empty).focus({preventScroll: true}); }
  if (flErr && !fl) lead.innerHTML = `${esc(flErr)} <button type="button" class="linkbtn" data-a="retry">Try again</button>`;
  else if (fl) setText(lead, items.length ? `${plural(items.length, 'car')}. ${fl.last_import ? 'Reports added from the 2024 archive are marked below.' : 'The 2024 archive can add more complaints about them.'}` : 'Nothing followed yet.');
}
function paintNotes() {
  const items = nt ? nt.items : [];
  sync(inbox, noteEls, items, n => n.id, makeNote, patchNote);
  inboxNone.hidden = !!items.length || !nt;
  markBtn.hidden = !items.some(n => !n.read); markBtn.disabled = readBusy;
  offer.hidden = !(offerOn && fl && fl.items.some(i => i.new > 0));
}
function stage() {
  if (matching) return {t: 'Matching your cars', f: 1};
  if (result) return {t: result, f: 1};
  if (!importRunning()) return null;
  const n = st.step || 1;
  if (n <= 1) return {t: 'Reading the 2024 archive', f: 0.2};
  if (n >= 12) return {t: 'Saving to autosignal.db', f: 0.8};
  return {t: 'Running the twelve cleaning steps', f: 0.2 + 0.35 * (n - 2) / 9};
}
function resetBar() { fill.style.transition = 'none'; fill.style.transform = 'scaleX(0)'; void fill.offsetWidth; fill.style.transition = ''; }
function paintImport() {
  const busy = postBusy || matching || running() || !!pending, s = stage();
  importBtn.disabled = busy;
  setText(importBtn, postBusy || importRunning() || matching ? 'Importing' : 'Import 2024 archive');
  prog.hidden = !s;
  if (s) { setText(progT, s.t); fill.style.transform = `scaleX(${s.f})`; }
  const imp = fl && fl.last_import;
  setText(note, baseRunning() ? 'The pipeline is running in the Cleaning studio. You can import when it is done.'
    : unreach && (retrying || pending) ? 'AutoSignal did not answer. Trying again.'
    : imp ? `Last import${dateText(imp.at) ? ' on ' + dateText(imp.at) : ''}: ${plural(imp.added, 'complaint')} added from the 2024 archive, received up to ${dateText(imp.received_to)}.`
    : fl && fl.received_to ? `Complaints received up to ${dateText(fl.received_to)} so far. The 2024 archive adds the next year.`
    : fl ? 'No cleaned data yet. Run the pipeline in the Cleaning studio first.' : '');
}
const paintAll = () => { paintCards(); paintNotes(); paintImport(); };

/* ---- data ---- */
async function loadFollows() {
  try {
    const r = await followsLane('/api/follows'), cur = new Map((fl ? fl.items : []).map(i => [keyOf(i), i]));
    const items = r.items.filter(i => !(want.has(keyOf(i)) && !want.get(keyOf(i)).on));            // a request still running decides
    for (const [k, w] of want) if (w.on && cur.has(k) && !items.some(i => keyOf(i) === k)) items.push(cur.get(k));
    fl = {...r, items}; flErr = null; AS.setWatchCount(items.length);
  } catch (e) { if (isAbort(e)) return; if (!fl) flErr = e.error; }
  paintCards(); paintNotes(); paintImport();
}
async function loadNotes() {
  try { nt = await notesLane('/api/notifications'); AS.setBell(nt.unread); }
  catch (e) { if (isAbort(e)) return; }
  paintNotes(); paintCards();
}
const loadAll = () => Promise.all([loadFollows(), loadNotes()]);

/* ---- unfollow and Undo: the card leaves at once and the request goes out at once; requests for one car are chained ---- */
function follow(it, on, at) {
  const k = keyOf(it), w = want.get(k) || {on, n: 0};
  w.on = on; w.n++; want.set(k, w);
  followsLane.cancel(); // a list read that started before this change must not land after it and bring the card back
  AS.putFollow(it, on).then(res => AS.setWatchCount(res.count), e => {
    if (w.on === on) { // nothing newer was asked: put it back
      w.on = !on;
      if (on) fl.items = fl.items.filter(i => keyOf(i) !== k); else if (!fl.items.some(i => keyOf(i) === k)) fl.items.splice(Math.min(at, fl.items.length), 0, it);
      paintCards(); AS.setWatchCount(fl.items.length);
    }
    toast(e.error || 'The watchlist did not change. Try again.');
  }).then(() => { if (!--w.n) want.delete(k); });
}
function unfollow(li) {
  if (!fl || li.classList.contains('leaving')) return;
  const it = {...li._it}, k = keyOf(it), at = fl.items.findIndex(i => keyOf(i) === k);
  if (at < 0) return;
  fl.items.splice(at, 1);
  const near = [li.nextElementSibling, li.previousElementSibling].find(x => x && !x.classList.contains('leaving'));
  if (li.contains(document.activeElement)) { if (near) $('[data-a="unfollow"]', near).focus({preventScroll: true}); else focusEmpty = true; }
  li.classList.add('leaving');
  li._t = setTimeout(() => { if (li.classList.contains('leaving')) { li.remove(); cards.delete(k); } paintCards(); }, reduced() ? 0 : 260);
  paintCards(); AS.setWatchCount(fl.items.length);
  follow(it, false, at);
  toast(`${it.year} ${it.make_name} ${it.family} removed from your watchlist.`, () => {
    if (!fl.items.some(i => keyOf(i) === k)) fl.items.splice(Math.min(at, fl.items.length), 0, it);
    paintCards(); AS.setWatchCount(fl.items.length);
    follow(it, true, at);
  });
}
ul.addEventListener('click', e => { const b = e.target.closest('[data-a="unfollow"]'); if (b) unfollow(b.closest('.wcard')); });
lead.addEventListener('click', e => { if (e.target.closest('[data-a="retry"]')) loadFollows(); });

/* ---- notifications: mark all read, the email offer ---- */
markBtn.addEventListener('click', async () => {
  if (readBusy) return; readBusy = true; paintNotes();
  try { await api('/api/notifications/read', {method: 'POST'}); if (nt) { nt.items.forEach(n => { n.read = true; }); nt.unread = 0; } AS.setBell(0); }
  catch (e) { toast(e.error); }
  readBusy = false; paintNotes();
  if (!markBtn.hidden || document.activeElement === document.body) $('#nH').focus({preventScroll: true});
});
$('#offerNo').addEventListener('click', () => { offerOn = false; paintNotes(); $('#nH').focus({preventScroll: true}); });
offer.addEventListener('click', e => {
  const b = e.target.closest('[data-email="watch"]');
  if (b) document.dispatchEvent(new CustomEvent('as:email', {detail: {kind: 'watch', opener: b, fallback: $('#nH')}}));
});
document.addEventListener('as:emailed', e => { if (e.detail.kind === 'watch') { offerOn = false; paintNotes(); } });

/* ---- import ---- */
function showError(msg, link) {
  errT.replaceChildren(document.createTextNode(`${msg} `));
  if (link) { const a = document.createElement('a'); a.href = '#studio'; a.textContent = 'Open the Cleaning studio'; errT.append(a); }
  $('#importRetry').hidden = !!link; errBox.hidden = false;
}
function showRunError(s) {
  const msg = (s.error || 'The import stopped.').replace(/^The pipeline stopped at step \d+: /, '').replace(/\s*Nothing in the database was changed\.?/i, '').trim();
  showError(`${msg} Nothing was changed.`);
}
async function start() {
  if (postBusy || running()) return;
  postBusy = true; errBox.hidden = true; result = null; resetBar(); paintImport();
  try {
    const id = started = pending = (await api('/api/import', {method: 'POST'})).run_id;
    setTimeout(() => { if (pending === id) { pending = null; paintImport(); } }, 5000); // never keep Import disabled for an answer that does not come
  } catch (e) {
    if (e.code === 'no_base') showError('There is no cleaned data to add to yet. Run the pipeline in the Cleaning studio first.', true);
    else if (e.code === 'busy') toast(e.error);
    else showError(`${e.error} Nothing was changed.`);
  }
  postBusy = false; paintImport();
  AS.poll.kick();
}
importBtn.addEventListener('click', start);
$('#importRetry').addEventListener('click', start);

async function finish(s) {
  curRun = null;
  if (s.state === 'error') { showRunError(s); paintImport(); return; }
  matching = true; paintImport();
  await loadAll();
  matching = false;
  const added = s.added || 0, k = fl ? fl.items.filter(i => i.new > 0).length : 0;
  result = !added ? 'Nothing to add. Everything in the 2024 archive is already in AutoSignal.'
    : `Done. ${plural(added, 'complaint')} added from the 2024 archive${!fl || !fl.items.length ? '.' : k ? `. ${plural(k, 'car')} you follow ${k === 1 ? 'has' : 'have'} some of them.` : '. None of them are about the cars you follow.'}`;
  offerOn = added > 0 && k > 0;
  paintAll();
  if (s.warning) showError(s.warning); // saved, but the Parquet copy is behind: Try again runs the import again
  document.dispatchEvent(new CustomEvent('as:imported'));
}

function onStatus(s) {
  unreach = s.state === 'unreachable' && (!!curRun || !!pending); retrying = !!s.retrying;
  if (s.state === 'unreachable') { paintImport(); if (pending) setTimeout(AS.poll.kick, 2000); return; }
  if (pending && s.run_id !== pending) { setTimeout(AS.poll.kick, 400); return; } // the answer is older than the import we just started
  if (pending && s.run_id === pending) pending = null;
  const prev = st; st = s;
  // an import we started is ours even if it ended before the poller saw it running; one found going on load is ours too
  if (s.kind === 'import' && s.run_id && curRun !== s.run_id && s.run_id !== handled && (s.run_id === started || s.state === 'running')) { curRun = s.run_id; errBox.hidden = true; result = null; resetBar(); }
  if (s.state === 'running') { paintImport(); return; }
  if (curRun && s.kind === 'import' && s.run_id === curRun) { handled = curRun; finish(s); return; }
  if (prev && prev.state === 'running' && prev.kind === 'base') { offerOn = false; result = null; loadAll(); } // a rebuild clears the imports and the notifications
  paintImport();
}
AS.poll.subscribe(onStatus);

document.addEventListener('as:route', e => { if (e.detail.view === 'watchlist' && (e.detail.first || e.detail.changedView)) loadAll(); });
})();
