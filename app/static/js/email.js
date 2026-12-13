/* AutoSignal email dialog: a copy of a report or of the watchlist update, sent through /api/email.
   Opens on the "as:email" event ({kind: 'report' | 'watch', car, name, opener, fallback}); announces "as:emailed" after a send. */
(() => {
'use strict';
const AS = window.AS;
const {$, api, channel, toast} = AS;

const dlg = $('#mail'), form = $('#mailForm'), done = $('#mailDone'), to = $('#mailTo'), err = $('#mailErr'), noteEl = $('#mailNote'), send = $('#mailSend');
AS.emailReady = typeof dlg.showModal === 'function'; // without <dialog> the links stay hidden
if (!AS.emailReady) return;

const lane = channel(), STORE = 'as-mail', VALID = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
let kind = null, car = null, opener = null, fallback = null, token = 0, busy = false;

const saved = () => { try { return localStorage.getItem(STORE) || ''; } catch (e) { return ''; } };
const remember = v => { try { v ? localStorage.setItem(STORE, v) : localStorage.removeItem(STORE); } catch (e) { /* storage may be blocked */ } };
const visible = el => !!el && el.isConnected && el.offsetParent !== null;
function setBusy(on) { busy = on; send.disabled = on; send.textContent = on ? 'Sending' : 'Send'; }
function problem(msg, atField) {
  err.textContent = atField ? msg : ''; noteEl.textContent = atField ? '' : msg; noteEl.hidden = atField;
  if (atField && msg) { to.setAttribute('aria-invalid', 'true'); to.focus(); } else to.removeAttribute('aria-invalid'); // clearing must not take focus
}

function open(d) {
  if (dlg.open) return;
  kind = d.kind === 'watch' ? 'watch' : 'report'; car = d.car || null; opener = d.opener || document.activeElement; fallback = d.fallback || null;
  token++; lane.cancel(); setBusy(false);
  $('#mailH').textContent = kind === 'watch' ? 'Email this update' : 'Email this report';
  $('#mailWhat').textContent = kind === 'watch' ? 'What was added from the 2024 archive for the cars you follow, in one email you can keep.'
    : `A copy of the ${d.name || 'car'} report, so you can check it any time.`;
  const a = saved(); to.value = a; form.remember.checked = true;
  problem('', true); to.removeAttribute('aria-invalid'); noteEl.hidden = true;
  form.hidden = false; done.hidden = true; dlg.setAttribute('aria-labelledby', 'mailH');
  dlg.showModal(); to.focus();
}
document.addEventListener('as:email', e => open(e.detail || {}));

form.addEventListener('submit', async e => {
  e.preventDefault();
  if (busy) return;
  const addr = to.value.trim();
  if (!VALID.test(addr)) { problem('That does not look like an email address.', true); return; }
  problem('', true); to.removeAttribute('aria-invalid'); noteEl.hidden = true;
  const mine = ++token; setBusy(true);
  let failure = null;
  try { await lane('/api/email', {method: 'POST', body: kind === 'watch' ? {kind, email: addr} : {kind, email: addr, make: car.make, family: car.family, year: car.year}}); }
  catch (x) { if (AS.isAbort(x)) return; failure = x; }
  if (mine !== token || !dlg.open) return; // the dialog was closed (or reopened) while we waited
  setBusy(false);
  if (failure) {
    if (failure.status === 422) problem(failure.error, true); else { problem(failure.error, false); send.textContent = 'Try again'; }
    return;
  }
  remember(form.remember.checked ? addr : '');
  $('#mailDoneT').textContent = `Sent to ${addr}. Check your inbox.`;
  form.hidden = true; done.hidden = false; dlg.setAttribute('aria-labelledby', 'mailDoneH');
  $('#mailClose').focus();
  document.dispatchEvent(new CustomEvent('as:emailed', {detail: {kind}}));
});

dlg.addEventListener('close', () => {
  token++; lane.cancel(); busy = false;
  const back = visible(opener) ? opener : fallback;
  opener = null;
  if (back) back.focus({preventScroll: true});
});
$('#mailCancel').addEventListener('click', () => dlg.close());
$('#mailClose').addEventListener('click', () => dlg.close());
AS.closeOutside(dlg);
})();
