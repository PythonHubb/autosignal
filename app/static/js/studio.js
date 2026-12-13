/* AutoSignal Cleaning Studio: funnel, run button, a real row repaired, the twelve steps, tables, checked by hand.
   Every text and figure comes from /api/pipeline/log, /api/pipeline/demo-rows and /api/pipeline/status. */
(() => {
'use strict';
const AS = window.AS;
const {$, $$, esc, fmt, api, channel, tween, replay, toast, reduced, isAbort} = AS;

const view = $('#view-studio'), runBtn = $('#runBtn'), funnel = $('#funnel'), stepList = $('#steplist'), stepView = $('#stepview');
const logLane = channel(), rowsLane = channel();
const LABELS = ['Rows, 2020 to 2023', 'Vehicles only', 'One per complaint', 'Repeats removed'];
const TABLE_TEXT = {complaints: 'One row per complaint, cleaned', complaint_parts: 'Which parts each complaint names', symptom_tags: 'Signs read from the text', cleaning_log: 'Every step, its counts and when it ran'};
const RAW_TEXT = 'Raw, as NHTSA ships it.';

let log = null, logErr = null, logVer = 0, logSeq = 0;   // the cleaning log on show, or why it did not load
let rows = null, rowsErr = null, rowIdx = 0, playTimers = [], played = false;
let st = null;                    // the last status
let sel = 0, following = false;  // selected step; the panel follows the running step until the user picks one
let postBusy = false, pending = null, started = null, handled = null, unreach = false, retrying = false; // our POST is in flight; the run id we started (pending until status shows it); the last run finished here; the server stopped answering
let curRun = null;                // the base run this tab has seen running
let panelView = null, panelVer = -1, refocus = false;

const say = t => { $('#sStatus').textContent = t; };
const running = () => !!st && st.state === 'running';
const baseRun = () => running() && st.kind === 'base';
const hasRun = () => !!log && log.has_run;
const full = () => hasRun() && log.funnel.length >= 4; // the four funnel numbers are all there
const total = () => log ? log.steps.length : 12;
const dateText = iso => { const d = new Date((iso || '').slice(0, 10)); return isNaN(d) ? '' : d.toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC'}); };
const setText = (el, t) => { if (el.textContent !== t) el.textContent = t; };
const stepName = n => { const s = log && log.steps[n - 1]; return s ? s.name : ''; };
/* A number counts from what it shows now; the first count starts at 0. A missing value shows a dash. */
function num(el, v) {
  if (v == null) { cancelAnimationFrame(el._raf); el._cur = null; el.textContent = '–'; return; }
  if (el._cur == null) el._cur = 0;
  tween(el, v);
}

/* ---- funnel: the numbers of the last finished run. Built once, then updated in place. ---- */
funnel.innerHTML = LABELS.map((k, i) => `<div class="funnel__row" data-f="${i}" hidden><span class="funnel__k">${esc(k)}</span><span class="funnel__bar"><span style="--w:0"></span></span><span class="funnel__n num">–</span></div>`).join('')
  + '<div class="funnel__sum" hidden><span>Values repaired in place</span><span class="num" id="repaired">–</span></div>'
  + '<p class="funnel__hint">Run the pipeline to see how many rows are left after each step.</p>';

function paintFunnel() {
  $('.funnel__hint', funnel).hidden = hasRun();
  $$('.funnel__row, .funnel__sum', funnel).forEach(r => { r.hidden = !hasRun(); });
  if (!hasRun()) return;
  const n = log.funnel.map(f => f.n);
  $$('.funnel__row', funnel).forEach((row, i) => {
    $('.funnel__bar span', row).style.setProperty('--w', n[0] && n[i] ? n[i] / n[0] : 0);
    num($('.funnel__n', row), n[i]);
  });
  num($('#repaired'), log.repaired);
}

/* ---- the run bar: how far the run is, judged by how long each step took last time ---- */
const bar = $('#runbar'), barFill = $('#runbarFill'), barText = $('#runbarT');
let barRun = null, barX = 0, barRaf = 0, stAt = 0; // the run on show; how full (0 to 1); when the last status came
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
function paintBar() {
  cancelAnimationFrame(barRaf);
  const on = baseRun(); bar.hidden = !on;
  if (!on) { barRun = null; return; }
  const took = log && log.durations, w = took ? took.map(s => Math.max(s, 0.01)) : Array(total()).fill(1); // first run: every step counts the same
  const sum = a => a.reduce((x, y) => x + y, 0), all = sum(w), done = sum(w.slice(0, st.step - 1)), cur = w[st.step - 1];
  const since = (performance.now() - stAt) / 1000, spent = st.step_elapsed + since;
  const part = reduced() ? 0 : took ? Math.min(spent, cur) : 1 - Math.exp(-spent / 8); // no times yet: slower and slower, never full
  const to = (done + part) / all;
  if (barRun !== st.run_id) { barRun = st.run_id; barX = to; }
  else barX = Math.max(barX, reduced() ? to : barX + (to - barX) * 0.15); // a finished step is caught up in a few frames
  barFill.style.transform = `scaleX(${barX})`;
  bar.setAttribute('aria-valuenow', Math.round(barX * 100));
  const left = took && Math.ceil(all - done - Math.min(spent, cur)), s = log && log.steps[st.step - 1];
  setText(barText, `Step ${st.step} of ${total()} · ${s ? s.plain_name : st.step_name} · ${clock(st.elapsed + since)}${took ? ` · ${left < 2 ? 'almost done' : `about ${clock(left)} left`}` : ''}`);
  if (!view.hidden && !document.hidden) barRaf = requestAnimationFrame(paintBar);
}

/* ---- hero: lead, run button, notes ---- */
function paintHero() {
  const lead = $('#sLead');
  if (baseRun()) lead.textContent = hasRun() ? 'The pipeline is running. Until it ends, this page shows the last run.' : 'The pipeline is running for the first time. When it ends, this page fills in.';
  else if (full()) lead.innerHTML = `The NHTSA file holds <span class="num">${fmt(log.raw_rows_in_file)}</span> rows. The <span class="num">${fmt(log.funnel[0].n)}</span> received 2020 to 2023 became <span class="num">${fmt(log.funnel[3].n)}</span> clean complaints: <span class="num">${fmt(log.fixes)}</span> fixes in ${total()} steps.`;
  else lead.textContent = 'Twelve steps turn the raw NHTSA file into clean complaints. Run the pipeline once and every number on this page fills in.';
  const busy = postBusy || running() || !!pending;
  runBtn.disabled = busy;
  setText($('#runLbl'), baseRun() || postBusy ? 'Running' : hasRun() ? 'Run it again' : 'Run the pipeline');
  if (!busy && refocus) { refocus = false; if (document.activeElement === document.body) runBtn.focus({preventScroll: true}); }
  const line = $('#sLine'), imp = log && log.last_import;
  const text = unreach && (retrying || pending) ? 'AutoSignal did not answer. Trying again.'
    : running() && st.kind === 'import' ? 'An import is running on the Watchlist. You can run the pipeline when it is done.'
    : imp ? `Last import${dateText(imp.at) ? ' on ' + dateText(imp.at) : ''}: ${fmt(imp.added)} complaints added, received up to ${dateText(imp.received_to)}.` : '';
  setText(line, text); line.hidden = !text;
}

/* ---- the twelve steps ---- */
function buildList() {
  if (!log || stepList.children.length === log.steps.length) return;
  stepList.innerHTML = log.steps.map((s, i) => `<li><button type="button" data-i="${i}" id="st${i}" aria-pressed="false"><span class="steplist__i num">${s.number}</span><span class="steplist__t">${esc(s.name)}</span><span class="steplist__n num"></span></button></li>`).join('');
}
function paintList() {
  if (!log) return;
  buildList();
  const fin = new Map(baseRun() ? st.steps.map(s => [s.number, s]) : []);
  [...stepList.children].forEach((li, i) => {
    const n = i + 1, b = li.firstElementChild, now = baseRun() && st.step === n && !fin.has(n), s = log.steps[i];
    li.classList.toggle('ran', baseRun() ? fin.has(n) : hasRun());
    li.classList.toggle('now', now);
    b.setAttribute('aria-pressed', String(i === sel));
    if (now) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current');
    setText(b.lastElementChild, baseRun() ? (fin.has(n) ? fmt(fin.get(n).rows_out) : '') : s.n == null ? '' : fmt(s.n));
  });
}
function chartHtml(c) {
  if (!c) return '';
  const img = (cls, src) => `<img class="${cls}" src="${esc(src)}" width="${+c.width}" height="${+c.height}" alt="${esc(c.alt)}" loading="lazy" decoding="async">`;
  return `<figure class="mpl">${img('mpl--dark', c.dark)}${img('mpl--light', c.light)}<figcaption>Why this chart: ${esc(c.why)}</figcaption></figure>`;
}
function panelHtml(i) {
  const s = log.steps[i], total = log.steps.length;
  const found = s.found ? esc(s.found) : 'Not run yet. Run the pipeline and the counts for this step appear here.';
  const ba = s.examples.length ? `<h3>Before and after</h3><ul class="ba">${s.examples.map(([a, b]) => `<li><code class="ba__a">${esc(a)}</code><span class="ba__arrow" aria-hidden="true"></span><span class="ba__b">${esc(b)}</span></li>`).join('')}</ul>` : '';
  return `<p class="stepview__k">Step ${s.number} of ${total}</p><h2>${esc(s.name)}</h2>
    ${s.n == null ? '' : `<p class="stepview__big"><span class="num">${fmt(s.n)}</span> ${esc(s.unit)}</p>`}
    <div class="stepview__cols"><div><h3>What we found</h3><p>${found}</p></div><div><h3>Why it matters</h3><p>${esc(s.why)}</p></div></div>
    ${ba}${chartHtml(s.chart)}
    <details class="code"><summary>The code</summary><pre><code></code></pre></details>
    <div class="stepview__nav"><button type="button" class="btn btn--small" data-step="${i - 1}" ${i === 0 ? 'disabled' : ''}>Previous</button><button type="button" class="btn btn--small" data-step="${i + 1}" ${i === total - 1 ? 'disabled' : ''}>Next step</button></div>`;
}
function paintPanel(announce) {
  const live = baseRun() && following, key = live ? 'live' + st.step : String(sel);
  if (!log) {
    if (logErr && panelView !== 'err') { panelView = 'err'; stepView.innerHTML = `<h2>The cleaning log did not load</h2><p class="stepview__big">${esc(logErr)}</p><button type="button" class="btn btn--small" data-act="log-retry">Try again</button>`; }
    return;
  }
  if (key === panelView && logVer === panelVer) return;
  const animate = panelView != null && key !== panelView, focus = stepView.contains(document.activeElement) ? document.activeElement.dataset.step : null;
  panelView = key; panelVer = logVer;
  if (live) {
    stepView.innerHTML = `<p class="stepview__k">Step ${st.step} of ${log.steps.length}</p><h2>${esc(st.step_name)}</h2><p class="stepview__big">Running now. Finished steps show how many rows are left.</p>`;
  } else {
    stepView.innerHTML = panelHtml(sel);
    $('.code code', stepView).textContent = log.steps[sel].code;
    if (focus != null) { const b = $(`[data-step="${focus}"]:not(:disabled)`, stepView) || $('[data-step]:not(:disabled)', stepView); if (b) b.focus({preventScroll: true}); }
  }
  if (animate) replay(stepView, 'swap');
  if (announce) say(live ? `Step ${st.step} of ${log.steps.length}: ${st.step_name}.` : `Step ${log.steps[sel].number} of ${log.steps.length}: ${log.steps[sel].name}.`);
}
function pick(i, scroll) {
  if (!log || i < 0 || i >= log.steps.length) return;
  sel = i; following = false; paintList(); paintPanel(true);
  if (scroll && matchMedia('(max-width: 60rem)').matches) stepView.scrollIntoView({behavior: reduced() ? 'auto' : 'smooth', block: 'start'});
}
stepList.addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) pick(+b.dataset.i, true); });
stepList.addEventListener('keydown', e => {
  const d = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0, j = sel + d;
  if (!d || !log || j < 0 || j >= log.steps.length) return;
  e.preventDefault(); pick(j, false); $(`#st${j}`).focus();
});
stepView.addEventListener('click', e => {
  const b = e.target.closest('[data-step]'); if (b && !b.disabled) pick(+b.dataset.step, false);
  if (e.target.closest('[data-act="log-retry"]')) loadLog();
});

/* ---- the messy file, the database, checked by hand ---- */
function paintMessy() {
  setText($('#messyRows'), ((log && log.raw_lines) || []).map(l => l.replaceAll('\t', '\u21e5')).join('\n'));
}
function paintTables() {
  const box = $('#tables'), t = log ? Object.entries(log.tables) : [];
  if (box.children.length !== t.length) box.innerHTML = t.map(([name]) => `<li><code>${esc(name)}</code><span>${esc(TABLE_TEXT[name] || '')}</span><span class="num">–</span><span class="tables__cols">${esc((log.columns[name] || []).join(', '))}</span></li>`).join('');
  t.forEach(([, n], i) => num($('.num', box.children[i]), hasRun() ? n : null));
  const cols = log ? log.columns.complaints : [], rows = hasRun() ? log.sample : [], cell = v => v == null ? '<span class="db__null">null</span>' : esc(String(v));
  const html = rows.length ? `<thead><tr>${cols.map(c => `<th scope="col">${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${cols.map(c => `<td>${cell(r[c])}</td>`).join('')}</tr>`).join('')}</tbody>` : '';
  const tbl = $('#dbRows');
  if (tbl._html !== html) { tbl._html = html; tbl.innerHTML = html; }
  tbl.parentElement.hidden = !html; $('.db__h').hidden = !html;
}
function paintChecked() {
  const c = (log && log.checked) || {}, has = v => v != null, codes = c.bad_state_codes || [];
  const list = a => a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1];
  const items = [
    ['AE, AA and AP are not bad state codes.', `They are military post addresses. We kept them${has(c.bad_states) ? `; only <span class="num">${fmt(c.bad_states)}</span> codes${codes.length ? ' like ' + esc(list(codes)) : ''} were removed` : '; only codes that are not places are removed'}.`],
    ['A mileage under 100 is often written in thousands.', has(c.miles_under_100) ? `We flag the <span class="num">${fmt(c.miles_under_100)}</span> rows instead of guessing.` : 'We flag those rows instead of guessing.'],
    ['The first mileage in a text is not always the failure.', `"Since about 10,000 miles, now 48,000" reads wrong. ${has(c.miles_ambiguous) ? `The <span class="num">${fmt(c.miles_ambiguous)}</span> texts that name several mileages are` : 'Texts that name several mileages are'} flagged and left out of the typical mileage.`],
    [has(c.max_parts) ? `One complaint can name ${fmt(c.max_parts)} parts.` : 'One complaint can name many parts.', `Counting rows would count the same owner once for every part they named.`]];
  const html = items.map(([h, p]) => `<li><strong>${esc(h)}</strong> ${p}</li>`).join('');
  if ($('#checks')._html !== html) { $('#checks')._html = html; $('#checks').innerHTML = html; }
}

/* ---- a real row, repaired ---- */
const rawLine = $('#rawline'), fieldsEl = $('#fields'), tabs = $('#repairTabs'), playBtn = $('#playRow'), stepNote = $('#repairStep');
function drawRow() {
  playTimers.forEach(clearTimeout); playTimers = []; played = false;
  const r = rows && rows[rowIdx];
  if (!r) { rawLine.textContent = ''; fieldsEl.replaceChildren(); setText(stepNote, rowsErr || ''); playBtn.hidden = !!rowsErr || !rows; return; }
  playBtn.hidden = false;
  rawLine.textContent = r.raw_line;
  fieldsEl.innerHTML = r.fields.map((f, i) => `<div class="field" data-i="${i}"><span class="field__k">${esc(f.label)}</span><span class="field__v"><s class="field__raw">${esc(f.raw)}</s><span class="field__new"></span></span></div>`).join('');
  setText(stepNote, RAW_TEXT); setText(playBtn, 'Repair this row');
}
function paintRows() {
  if (rowsErr && !rows) { tabs.replaceChildren(); drawRow(); stepNote.innerHTML = `${esc(rowsErr)} <button type="button" class="linkbtn" data-act="rows-retry">Try again</button>`; return; }
  tabs.innerHTML = rows.map((r, i) => `<button type="button" data-row="${i}" aria-pressed="${i === rowIdx}">${esc(r.title)}</button>`).join('');
  drawRow();
}
function play() {
  drawRow(); const r = rows[rowIdx];
  const todo = r.fields.map((f, i) => [f, i]).filter(([f]) => f.fixed != null);
  const fix = ([f, i]) => { const el = $(`.field[data-i="${i}"]`, fieldsEl); el.classList.remove('bad'); el.classList.add('fixed'); $('.field__new', el).textContent = f.fixed; return el; };
  const end = () => { setText(stepNote, r.verdict); setText(playBtn, 'Play it again'); played = true; say(r.verdict); };
  if (reduced()) { todo.forEach(fix); end(); return; }
  // red 420 ms, then teal 380 ms; the next field starts 250 ms after this one
  const at = (ms, fn) => playTimers.push(setTimeout(fn, ms));
  todo.forEach((t, k) => {
    at(k * 250, () => { $(`.field[data-i="${t[1]}"]`, fieldsEl).classList.add('bad'); setText(stepNote, `Step ${t[0].step}: ${stepName(t[0].step).toLowerCase()}`); });
    at(k * 250 + 420, () => fix(t));
  });
  at(Math.max(0, todo.length - 1) * 250 + 800, end);
}
playBtn.addEventListener('click', play);
tabs.addEventListener('click', e => {
  const b = e.target.closest('[data-row]'); if (!b || +b.dataset.row === rowIdx) return;
  rowIdx = +b.dataset.row; $$('[data-row]', tabs).forEach(x => x.setAttribute('aria-pressed', String(x === b))); drawRow();
});
stepNote.addEventListener('click', e => { if (e.target.closest('[data-act="rows-retry"]')) loadRows(); });

/* ---- the cleaning timeline: the twelve steps, one after another. The fill of the current segment is the clock. ---- */
const tl = $('#tl'), tlStep = $('#tlStep'), tlProg = $('#tlProg'), tlPlay = $('#tlPlay');
const TL_MS = 3800;
let ti = 0, tlOn = false, tlHover = false, tlFocus = false; // step on show; playing; held by the mouse or the keyboard
let tlFill = null, tlVer = null;                           // the running fill; the log version on show

const tlLast = () => ti === log.steps.length - 1;
function tlSync() { // run or hold the clock, and name the play button
  if (!log) return;
  setText(tlPlay, tlOn ? 'Pause' : tlLast() ? 'Play again' : 'Play');
  if (!tlFill) return;
  if (!tlOn || tlHover || tlFocus || document.hidden || view.hidden) tlFill.pause(); else tlFill.play();
}
function tlArm() { // a fresh clock for the step on show; under reduced motion it runs unseen
  tlFill?.cancel(); tlFill = null;
  if (tlOn) {
    tlFill = tlProg.children[ti].firstElementChild.firstElementChild.animate(reduced() ? {opacity: [1, 1]} : {transform: ['scaleX(0)', 'scaleX(1)']}, TL_MS);
    tlFill.onfinish = () => { tlFill = null; if (tlLast()) { tlOn = false; tlSync(); } else tlGo(ti + 1); };
  }
  tlSync();
}
function tlDraw() {
  const s = log.steps[ti], ex = s.example;
  const ba = ex ? `<div class="tl__ba"><p class="tl__val tl__val--old"><small>${esc(ex[0])}</small><s>${esc(ex[1])}</s></p><svg class="tl__arrow" viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d="M3 10h13M11 5l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg><p class="tl__val tl__val--new"><small>${esc(ex[2])}</small><span>${esc(ex[3])}</span></p></div>`
    : `<p class="tl__none">${hasRun() ? 'This step found nothing to change.' : 'Run the pipeline to see a real example here.'}</p>`;
  const html = `<div class="tl__in"><h3 class="tl__name">${esc(s.plain_name)}</h3><p class="tl__plain">${esc(s.plain)}</p>${ba}</div>`;
  if (tlStep._html !== html) { tlStep._html = html; tlStep.innerHTML = html; }
  $('#tlNum').textContent = `Step ${s.number} of ${log.steps.length}`;
  [...tlProg.children].forEach((b, j) => { b.classList.toggle('on', j <= ti); b.classList.toggle('cur', j === ti); if (j === ti) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current'); });
}
function tlGo(k) { const n = log.steps.length; ti = (k + n) % n; tlDraw(); num($('#tlRows'), log.steps[ti].rows_left); tlArm(); }
function tlStart() { // the Studio opened
  tlHover = tlFocus = false; tlOn = !reduced();
  tlGo(0);
}
function paintTimeline() {
  tl.hidden = !log && !!logErr;
  if (!log) return;
  if (!tlProg.children.length) tlProg.innerHTML = log.steps.map((s, i) => `<button type="button" data-i="${i}" aria-label="Step ${s.number}: ${esc(s.plain_name)}"><span class="tl__seg"><span></span></span></button>`).join('');
  if (tlVer === null) { tlVer = logVer; tlStart(); }
  else if (tlVer !== logVer) { tlVer = logVer; tlDraw(); tlSync(); }
  num($('#tlRows'), log.steps[ti].rows_left);
}
tlProg.addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) tlGo(+b.dataset.i); });
$('#tlPrev').addEventListener('click', () => log && tlGo(ti - 1));
$('#tlNext').addEventListener('click', () => log && tlGo(ti + 1));
tlPlay.addEventListener('click', () => {
  if (!log) return;
  tlOn = !tlOn;
  if (tlOn) tlHover = tlFocus = false; // pressing Play means play, even with the mouse still on the card
  if (tlOn && tlLast() && !tlFill) tlGo(0); else if (tlOn && !tlFill) tlArm(); else tlSync();
});
// a moving mouse: one that merely rests where the run dialog's button was must not hold the timeline
tl.addEventListener('pointermove', e => { if (e.pointerType === 'mouse' && (e.movementX || e.movementY) && !tlHover) { tlHover = true; tlSync(); } });
tl.addEventListener('pointerleave', () => { tlHover = false; tlSync(); });
tl.addEventListener('focusin', e => { tlFocus = e.target.matches(':focus-visible'); tlSync(); });
tl.addEventListener('focusout', e => { if (!tl.contains(e.relatedTarget)) { tlFocus = false; tlSync(); } });
tl.addEventListener('keydown', e => {
  const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
  if (!d || !log || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
  e.preventDefault(); tlGo(ti + d);
});
document.addEventListener('visibilitychange', tlSync);

/* ---- the error card ---- */
const errBox = $('#pipeErr');
function showError(s) {
  const msg = (s.error || '').replace(/^The pipeline stopped at step \d+: /, '').replace(/\s*Nothing in the database was changed\.?/i, '').trim();
  $('#pipeErrT').textContent = s.step ? `The pipeline stopped at step ${s.step}` : 'The pipeline stopped';
  $('#pipeErrP').textContent = `${msg} Nothing in the database was changed.`.trim();
  errBox.hidden = false;
}

/* ---- paint everything ---- */
function paint() { if (baseRun() && following) sel = st.step - 1; $('#runDot').hidden = !baseRun(); paintBar(); paintHero(); paintFunnel(); paintTimeline(); paintList(); paintPanel(false); paintMessy(); paintTables(); paintChecked(); view.classList.toggle('is-running', baseRun()); }

/* ---- data ---- */
async function loadLog() {
  const my = ++logSeq;
  try { const l = await logLane('/api/pipeline/log'); if (my !== logSeq) return; log = l; logErr = null; logVer++; if (sel >= log.steps.length) sel = 0; }
  catch (e) { if (isAbort(e) || my !== logSeq) return; if (!log) logErr = e.error; }
  paint();
}
async function loadRows() {
  try { rows = await rowsLane('/api/pipeline/demo-rows'); rowsErr = null; if (rowIdx >= rows.length) rowIdx = 0; }
  catch (e) { if (isAbort(e)) return; rowsErr = e.error; }
  paintRows();
}

/* ---- run ---- */
async function start() {
  if (postBusy || running()) return;
  postBusy = true; refocus = document.activeElement === runBtn || errBox.contains(document.activeElement); errBox.hidden = true; paintHero();
  try {
    const id = started = pending = (await api('/api/pipeline/run', {method: 'POST'})).run_id;
    setTimeout(() => { if (pending === id) { pending = null; paintHero(); } }, 5000); // never keep Run disabled for an answer that does not come
  } catch (e) { toast(e.error); }
  postBusy = false; paintHero();
  AS.poll.kick();
}
/* ---- ask first: a run takes a while and clears the import ---- */
const ask = $('#runAsk');
function confirmRun() {
  if (postBusy || running() || pending) return;
  if (!ask.showModal) { start(); return; }
  const took = log && log.durations, n = took && Math.max(1, Math.round(took.reduce((x, y) => x + y, 0) / 60));
  $('#runAskT').textContent = `This takes ${n ? `about ${n} ${n === 1 ? 'minute' : 'minutes'}` : 'a minute or two'} and clears the 2024 import. Your followed cars stay. Run now?`;
  ask.showModal();
}
runBtn.addEventListener('click', confirmRun);
$('#pipeRetry').addEventListener('click', confirmRun);
$('#runAskNo').addEventListener('click', () => ask.close());
$('#runAskYes').addEventListener('click', () => { ask.close(); tlHover = false; tlSync(); start(); }); // closing gives the focus back to the button that asked
AS.closeOutside(ask);

async function finish(s) {
  curRun = null;
  if (s.state === 'error') { showError(s); toast(`The cleaning stopped${s.step ? ' at step ' + s.step : ''}. Nothing in the database was changed.`); say(`The pipeline stopped${s.step ? ' at step ' + s.step : ''}.`); }
  if (s.state === 'done') { following = false; sel = 0; }
  await loadLog();
  if (s.state === 'done') {
    const n = full() ? log.funnel[3].n : null;
    toast(`Cleaning finished in ${clock(s.elapsed)}${n == null ? '' : ` · ${fmt(n)} complaints`}`);
    say(n == null ? 'The pipeline is done.' : `The pipeline is done: ${fmt(n)} complaints saved.`);
  }
  AS.refreshBadges();
}

function onStatus(s) {
  unreach = s.state === 'unreachable' && (!!curRun || !!pending); retrying = !!s.retrying;
  if (s.state === 'unreachable') { paintHero(); if (pending) setTimeout(AS.poll.kick, 2000); return; }
  if (pending && s.run_id !== pending) { setTimeout(AS.poll.kick, 400); return; } // the answer is older than the run we just started
  if (pending && s.run_id === pending) pending = null;
  const prev = st; st = s; stAt = performance.now();
  // a run we started is ours even if it ended before the poller saw it running; a run found going on load is ours too
  if (s.kind === 'base' && s.run_id && curRun !== s.run_id && s.run_id !== handled && (s.run_id === started || s.state === 'running')) { curRun = s.run_id; following = true; errBox.hidden = true; panelView = null; }
  if (s.state === 'running') {
    if (s.kind === 'base' && prev && prev.step !== s.step) say(`Step ${s.step} of ${total()}: ${s.step_name}.`);
    paint();
    return;
  }
  if (curRun && s.kind === 'base' && s.run_id === curRun) { handled = curRun; paint(); finish(s); return; }
  if (prev && prev.state === 'running' && s.kind === 'import') { loadLog(); AS.refreshBadges(); return; }
  paint();
}
AS.poll.subscribe(onStatus);
document.addEventListener('visibilitychange', () => { if (!document.hidden && pending) AS.poll.kick(); }); // the poller only resumes by itself for a run it has seen

/* ---- route ---- */
document.addEventListener('as:route', e => {
  if (e.detail.view !== 'studio') { tlSync(); return; }
  paintBar();
  if (!(e.detail.first || e.detail.changedView)) return;
  if (log) tlStart();
  loadLog(); if (!rows) loadRows();
});
})();
