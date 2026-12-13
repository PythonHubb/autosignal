// Screenshots of every view in every state at three widths.
// Usage: node tools/screenshots.mjs <url> <out-dir> [studio|watch|rest]   (studio: only the Cleaning Studio; watch: only the Watchlist and the email dialog; rest: the Report)
// Puppeteer is the globally installed one (spec Decision 51): nothing is installed in the repository.
import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const [url = 'http://127.0.0.1:8000', outDir = 'screenshots', only] = process.argv.slice(2);
const globalRoot = execSync('npm root -g').toString().trim();
const puppeteer = createRequire(path.join(globalRoot, 'noop.js'))('puppeteer');

const VIEWS = ['report'];
const WIDTHS = [[1280, 800], [768, 1024], [390, 844]];
const STATES = ['normal', 'loading', 'error', 'empty', 'firstrun'];
const STUDIO_WIDTHS = [...WIDTHS, [360, 740]];
const json = (status, body) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });

/* Decide what an /api request gets in each simulated state. */
async function answer(state, req) {
  const u = new URL(req.url());
  if (state === 'normal') return null;
  if (state === 'error') return json(500, { error: 'Something went wrong on our side.', code: 'server_error' });
  if (state === 'firstrun') {
    const needsBase = /^\/api\/(vehicles|report|explore)/.test(u.pathname) || (u.pathname === '/api/follows' && req.method() === 'PUT');
    return needsBase ? json(409, { error: 'No cleaned data yet. Run the pipeline in the Cleaning studio.', code: 'first_run' }) : null;
  }
  if (state === 'empty') {
    if (u.pathname === '/api/follows' && req.method() === 'GET') return json(200, { items: [], last_import: null, received_to: null });
    if (u.pathname === '/api/notifications' && req.method() === 'GET') return json(200, { items: [], unread: 0 });
    if (u.pathname === '/api/vehicles') return json(200, []);
    if (/^\/api\/report\/.*\/\d+$/.test(u.pathname)) { // a real report with no complaints in the year
      const r = await (await fetch(req.url())).json();
      return json(200, { ...r, complaints: 0, crash: 0, injured: 0, fire: 0, median_miles: null, miles_n: 0, quarters: r.quarters.map(() => 0), parts: [], signs: [], reports: [], total_reports: 0 });
    }
  }
  return null;
}

let made = 0;
/* The Cleaning Studio: idle (dark, light), an open chart step, loading, first run, running, done and error.
   The run states answer /api/pipeline/run and /status with figures taken from the real log, so the database is never touched. */
async function studioShots(browser) {
  const log = await (await fetch(`${url}/api/pipeline/log`)).json();
  const f = log.funnel.map(x => x.n), KEYS = ['raw_rows', 'vehicle_rows', 'complaints', 'after_dedupe'];
  const blank = { ...log, has_run: false, funnel: [], raw_rows_in_file: null, repaired: 0, last_import: null,
    tables: Object.fromEntries(Object.keys(log.tables).map(k => [k, 0])), checked: { bad_states: null, bad_state_codes: [], miles_under_100: null, miles_ambiguous: null, max_parts: null },
    steps: log.steps.map(x => ({ ...x, n: null, unit: null, found: '', examples: [], chart: null })) };
  const status = (done, state, extra = {}) => ({ kind: 'base', state, step: Math.min(done + 1, 12), step_name: log.steps[Math.min(done, 11)].name,
    counts: { ...Object.fromEntries(KEYS.slice(0, Math.min(done, 4)).map((k, i) => [k, f[i]])), ...(done >= 8 ? { repaired: log.repaired } : {}) },
    steps: log.steps.slice(0, done).map((x, i) => ({ number: i + 1, name: x.name, rows_in: f[Math.max(i - 1, 0)], rows_out: f[Math.min(i, 3)], values_changed: 0 })),
    error: null, finished_at: null, added: null, run_id: 'shot0001', elapsed: 20, step_elapsed: 2, ...extra });
  const SCENES = {
    idle: {}, 'idle-light': { theme: 'light' }, 'step-chart': { click: '#st2' }, loading: { slow: true }, firstrun: { log: blank },
    running: { run: status(5, 'running') },
    done: { run: status(12, 'done', { finished_at: '2026-01-01T00:00:00' }) },
    error: { run: status(0, 'error', { step: 1, error: 'The pipeline stopped at step 1: data/raw/COMPLAINTS_RECEIVED_2020-2024.zip was not found.', finished_at: '2026-01-01T00:00:00' }) },
  };
  for (const [name, sc] of Object.entries(SCENES)) for (const [w, h] of STUDIO_WIDTHS) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h });
    await page.evaluateOnNewDocument(t => localStorage.setItem('as-theme', t), sc.theme || 'dark'); // the profile is shared: every scene sets its own theme
    let posted = false;
    await page.setRequestInterception(true);
    page.on('request', async req => {
      try {
        const u = new URL(req.url());
        if (!u.pathname.startsWith('/api/')) return req.continue();
        if (sc.slow) { await new Promise(r => setTimeout(r, 3000)); return req.continue(); }
        if (sc.log && u.pathname === '/api/pipeline/log') return req.respond(json(200, sc.log));
        if (sc.run && u.pathname === '/api/pipeline/run') { posted = true; return req.respond(json(202, { run_id: 'shot0001' })); }
        if (sc.run && posted && u.pathname === '/api/pipeline/status') return req.respond(json(200, sc.run));
        return req.continue();
      } catch (e) { try { req.continue(); } catch (_) { /* page already closed */ } }
    });
    await page.goto(`${url}/#studio`, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, sc.slow ? 800 : 1800));
    if (sc.click) { await page.click(sc.click); await new Promise(r => setTimeout(r, 1200)); }
    if (sc.run) { await page.click('#runBtn'); await page.click('#runAskYes'); await new Promise(r => setTimeout(r, 2200)); } // the panel swap and the counting have finished
    fs.mkdirSync(outDir, { recursive: true });
    await page.screenshot({ path: path.join(outDir, `studio-${name}-${w}.png`), fullPage: true });
    made++;
    await page.close();
  }
}

/* The Watchlist and the email dialog. Cars, names and report text come from the real data; the watchlist, the import and the mail
   answers are faked, so the database is never written and no email is sent. The figures of the "after import" scene are invented for the picture. */
async function watchShots(browser) {
  const get = async p => (await fetch(`${url}${p}`)).json();
  const picks = [];
  for (const body of ['Sedan', 'SUV', 'Pickup', 'Minivan']) {
    const top = (await get(`/api/explore/${body}`))[0];
    if (top) picks.push(top);
  }
  const base = [];
  for (const t of picks) {
    const v = (await get(`/api/vehicles?q=${encodeURIComponent(t.family)}`)).find(x => x.make === t.make && x.family === t.family);
    if (!v) continue;
    const r = await get(`/api/report/${encodeURIComponent(t.make)}/${encodeURIComponent(t.family)}/${v.latest_year}`);
    base.push({ r, body: v.body });
  }
  const mk = (b, i, after) => {
    const r = b.r, nw = after ? [0, 18, 7, 2][i % 4] || 3 : 0, curve = [0.5, 1.2, 0.8, 1.6, 1.1, 0.9, 1.4, 0.6, 1.0, 1.8, 1.3, 0.7];
    const k = curve.reduce((a, c) => a + c, 0), monthly = curve.map(c => Math.round(c / k * nw));
    return { make: r.make, make_name: r.make_name, family: r.family, year: r.year, body: b.body, complaints: r.complaints + nw, new: nw,
      top_new: nw && r.parts[0] ? { label: r.parts[0].label, n: Math.min(nw, r.parts[0].n) } : null,
      latest: nw && r.reports[0] ? { odino: 1, received: '2024-12-19', text: r.reports[0].text } : null, monthly_new: nw ? monthly : null };
  };
  const received = base[0].r.received_to;
  const payload = (n, after) => ({ items: base.slice(0, n).map((b, i) => mk(b, i, after)), received_to: after ? '2024-12-31' : received,
    last_import: after ? { received_to: '2024-12-31', added: base.slice(0, n).reduce((a, b, i) => a + mk(b, i, true).new, 0), at: '2026-12-11T10:00:00' } : null });
  const notes = n => { const it = payload(n, true).items.filter(i => i.new); return { unread: it.length, items: it.map((i, k) => ({ id: k + 1, make: i.make, make_name: i.make_name, family: i.family, year: i.year, new_count: i.new, top_part: i.top_new && i.top_new.label, created_at: '2026-12-11T10:00:00', read: false })) }; };
  const st = (state, extra = {}) => ({ kind: 'import', state, step: 5, step_name: 'Missing values in disguise', counts: {}, steps: [], error: null, finished_at: state === 'running' ? null : '2026-12-11T10:00:00', added: null, run_id: 'shot0002', ...extra });
  const total = payload(4, true).last_import.added;
  const SCENES = {
    empty: { n: 0 }, 'empty-light': { n: 0, theme: 'light' }, before: { n: 4 }, 'before-light': { n: 4, theme: 'light' }, running: { n: 4, click: '#importBtn', run: st('running') },
    after: { n: 4, click: '#importBtn', run: st('done', { added: total }), after: true }, 'after-light': { n: 4, theme: 'light', click: '#importBtn', run: st('done', { added: total }), after: true },
    error: { n: 4, click: '#importBtn', run: st('error', { step: 7, error: 'The pipeline stopped at step 7: data/raw/COMPLAINTS_RECEIVED_2020-2024.zip is incomplete. Nothing in the database was changed.' }) },
    nobase: { n: 4, click: '#importBtn', post: [409, { error: 'Run the pipeline first.', code: 'no_base' }] },
  };
  for (const [name, sc] of Object.entries(SCENES)) for (const [w, h] of WIDTHS) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h });
    await page.evaluateOnNewDocument(t => localStorage.setItem('as-theme', t), sc.theme || 'dark');
    let posted = false;
    await page.setRequestInterception(true);
    page.on('request', req => {
      try {
        const u = new URL(req.url());
        if (u.pathname === '/api/follows' && req.method() === 'GET') return req.respond(json(200, payload(sc.n, sc.after && posted)));
        if (u.pathname === '/api/notifications' && req.method() === 'GET') return req.respond(json(200, sc.after && posted ? notes(sc.n) : { items: [], unread: 0 }));
        if (u.pathname === '/api/import') { posted = true; return req.respond(sc.post ? json(...sc.post) : json(202, { run_id: 'shot0002' })); }
        if (u.pathname === '/api/pipeline/status' && sc.run) return req.respond(json(200, posted ? sc.run : { ...sc.run, state: 'idle', kind: null, run_id: null }));
        return req.continue();
      } catch (e) { try { req.continue(); } catch (_) { /* page already closed */ } }
    });
    await page.goto(`${url}/#watchlist`, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, 1800));
    if (sc.click) { await page.click(sc.click); await new Promise(r => setTimeout(r, 2200)); }
    fs.mkdirSync(outDir, { recursive: true });
    await page.screenshot({ path: path.join(outDir, `watchlist-${name}-${w}.png`), fullPage: true });
    made++;
    await page.close();
  }
  const MAIL = {
    form: {}, 'form-light': { theme: 'light' }, invalid: { type: 'nope' }, sending: { type: 'me@example.com', hang: true },
    sent: { type: 'me@example.com', answer: [200, { ok: true }] },
    notset: { type: 'me@example.com', answer: [503, { error: 'Email is not set up on this computer. Add the SMTP settings to .env (see README), then try again.', code: 'not_configured' }] },
    failed: { type: 'me@example.com', answer: [502, { error: 'The mail server did not answer. Nothing was sent; try again in a moment.', code: 'send_failed' }] },
  };
  for (const [name, sc] of Object.entries(MAIL)) for (const [w, h] of WIDTHS) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h });
    await page.evaluateOnNewDocument(t => localStorage.setItem('as-theme', t), sc.theme || 'dark');
    await page.setRequestInterception(true);
    page.on('request', req => {
      try {
        if (new URL(req.url()).pathname === '/api/email') return sc.hang ? undefined : req.respond(json(...sc.answer));
        return req.continue();
      } catch (e) { try { req.continue(); } catch (_) { /* page already closed */ } }
    });
    await page.goto(`${url}/#report`, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, 2200));
    await page.click('[data-email="report"]');
    await new Promise(r => setTimeout(r, 600));
    if (sc.type) { await page.type('#mailTo', sc.type); await page.click('#mailSend'); await new Promise(r => setTimeout(r, sc.answer && sc.answer[0] === 200 ? 1400 : 700)); }
    await page.screenshot({ path: path.join(outDir, `email-${name}-${w}.png`) });
    made++;
    await page.close();
  }
}

const browser = await puppeteer.launch({ headless: true });
try {
  if (only !== 'studio' && only !== 'watch') for (const view of VIEWS) for (const [w, h] of WIDTHS) for (const state of STATES) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h });
    await page.setRequestInterception(true);
    page.on('request', async req => {
      try {
        if (!new URL(req.url()).pathname.startsWith('/api/')) return req.continue();
        if (state === 'loading') { await new Promise(r => setTimeout(r, 3000)); return req.continue(); }
        const r = await answer(state, req);
        return r ? req.respond(r) : req.continue();
      } catch (e) { try { req.continue(); } catch (_) { /* page already closed */ } }
    });
    await page.goto(`${url}/#${view}`, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, state === 'loading' ? 800 : 1600));
    fs.mkdirSync(outDir, { recursive: true });
    await page.screenshot({ path: path.join(outDir, `${view}-${state}-${w}.png`), fullPage: true });
    made++;
    await page.close();
  }
  if (!only || only === 'studio') await studioShots(browser);
  if (!only || only === 'watch') await watchShots(browser);
  // a car with one complaint, and one whose body type is not recorded (real cars from the cleaned data)
  for (const [name, hash] of only === 'studio' || only === 'watch' ? [] : [['tiny', 'report/ACURA/NSX/2021'], ['nobody', 'report/HYUNDAI/Venue/2022']]) for (const [w, h] of WIDTHS) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: h });
    await page.goto(`${url}/#${hash}`, { waitUntil: 'domcontentloaded' });
    await new Promise(r => setTimeout(r, 2200));
    await page.screenshot({ path: path.join(outDir, `report-${name}-${w}.png`), fullPage: true });
    made++;
    await page.close();
  }
} finally { await browser.close(); }
console.log(`${made} screenshots in ${outDir}`);
