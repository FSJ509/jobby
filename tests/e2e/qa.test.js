// Automatic QA: clicks through Jobby in a real browser the way a person would, on a fresh install,
// with fake job boards (see fake_boards.py) so results are the same every run and nothing touches the internet.
//
// Run:  node --test tests/e2e/qa.test.js        (needs Python 3 and Playwright: npm install playwright && npx playwright install chromium)
// Screenshots of every step, and of any failure, are saved in tests/e2e/output/.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path'), net = require('node:net');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..', '..');
const OUT = path.join(__dirname, 'output');
const PY = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
let home, fake, fakeUrl, app, browser, page, base, problems = [], shotN = 0;

const freePort = () => new Promise(r => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)) }) });
const wait = ms => new Promise(r => setTimeout(r, ms));
const shot = async name => { await page.screenshot({ path: path.join(OUT, `${String(++shotN).padStart(2, '0')}-${name}.png`) }).catch(() => {}) };
const key = () => JSON.parse(fs.readFileSync(path.join(home, '.jobby_key'), 'utf8')).key;
const api = async (p, body) => (await fetch(base + p, { headers: { 'X-Jobby-Key': key() }, ...(body ? { method: 'POST', body: JSON.stringify(body) } : {}) })).json();
const rows = () => page.locator('#main .row[data-id]');
const rowTitles = async () => page.$$eval('#main .row[data-id] .ti', a => a.map(x => x.textContent.trim()));
const closeAll = () => page.evaluate(() => { for (const id of ['pfov', 'mv']) document.getElementById(id).classList.remove('on'); try { closeD() } catch (e) {} });
const nav = async v => { await closeAll(); await page.click(`aside [data-v="${v}"]`); await wait(400) };
const until = async (fn, ms = 60000, what = 'condition') => { const t = Date.now(); while (Date.now() - t < ms) { if (await fn()) return; await wait(500) } throw new Error('timed out waiting for ' + what) };

// Each journey saves a screenshot at the end, or a "FAILED" one if it breaks.
const journey = (name, fn) => test(name, async () => {
  try { await fn(); await shot(name.replace(/\W+/g, '-').toLowerCase()) }
  catch (e) { await shot('FAILED-' + name.replace(/\W+/g, '-').toLowerCase()); throw e }
});

before(async () => {
  fs.rmSync(OUT, { recursive: true, force: true }); fs.mkdirSync(OUT, { recursive: true });
  // A fresh install: only the files in the repository, in a new folder.
  home = fs.mkdtempSync(path.join(os.tmpdir(), 'jobby-qa-'));
  for (const f of execFileSync('git', ['ls-files'], { cwd: ROOT, encoding: 'utf8' }).split('\n').filter(Boolean)) {
    if (f.startsWith('tests/')) continue;
    fs.mkdirSync(path.join(home, path.dirname(f)), { recursive: true }); fs.copyFileSync(path.join(ROOT, f), path.join(home, f));
  }
  // The companies the test sweep checks (instead of the real starter list).
  fs.writeFileSync(path.join(home, 'sourcer-search', 'companies.txt'), 'testco leverco ashco\n');
  fs.writeFileSync(path.join(home, 'sourcer-search', '.starter_added'), 'qa');
  fs.mkdirSync(path.join(home, 'data'), { recursive: true });
  fs.writeFileSync(path.join(home, 'data', 'workday_sites.txt'), 'fakewd|wd1|External|Fake Workday Inc\nblockedwd|wd5|Careers|Blocked Corp\n');

  const fport = await freePort();
  fake = spawn(PY, [path.join(__dirname, 'fake_boards.py'), String(fport)], { stdio: 'ignore' });
  fakeUrl = `http://127.0.0.1:${fport}`;
  const env = { ...process.env, JOBBY_FAKE_NET: `http://127.0.0.1:${fport}`, PYTHONPATH: path.join(__dirname, 'fakenet'),
    PYTHONUNBUFFERED: '1', JOBBY_NO_KEYCHAIN: '1', NO_PROXY: '127.0.0.1,localhost', no_proxy: '127.0.0.1,localhost', HTTP_PROXY: '', HTTPS_PROXY: '', http_proxy: '', https_proxy: '' };
  app = spawn(PY, ['app.py', '--no-browser'], { cwd: home, env, stdio: ['ignore', 'pipe', 'pipe'] });
  base = await new Promise((res, rej) => {
    let out = ''; const t = setTimeout(() => rej(new Error('Jobby did not start:\n' + out)), 30000);
    const on = d => { out += d; const m = out.match(/running at (http:\/\/localhost:\d+)/); if (m) { clearTimeout(t); res(m[1].replace('localhost', '127.0.0.1')) } };
    app.stdout.on('data', on); app.stderr.on('data', on);
  });

  browser = await chromium.launch();
  page = await browser.newPage({ viewport: { width: 1400, height: 950 } });
  page.on('pageerror', e => problems.push('Page error: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') problems.push('Console error: ' + m.text()) });
  page.on('response', r => { if (r.status() >= 500) problems.push(`Server error ${r.status()} on ${r.url()}`) });
  page.on('dialog', d => d.accept(d.type() === 'prompt' ? (d.defaultValue() || 'ok') : undefined).catch(() => {}));
  await page.goto(`${base}/?ticket=${(await api('/api/ticket', {})).ticket}`); await wait(1500);
  assert.equal(page.url(), base + '/', 'the one-time ticket should not stay in the address');
});

after(async () => {
  if (browser) await browser.close();
  if (app && app.exitCode === null) { await api('/api/quit', {}).catch(() => {}); await wait(800); try { app.kill() } catch (e) {} }
  if (fake) fake.kill();
  if (home) fs.rmSync(home, { recursive: true, force: true });
});

journey('first run: choose no AI for now', async () => {
  await page.waitForSelector('[data-m=manual]', { timeout: 30000 });
  await page.click('[data-m=manual]'); await page.click('#su_save');
  await until(async () => /manual/i.test(await page.textContent('#aichip')), 15000, 'the AI button to say manual');
});

journey('search settings: pick recruiting jobs', async () => {
  await page.click('#srchbtn'); await wait(500);
  await page.locator('#pfov button', { hasText: 'Recruiting' }).first().click(); await wait(200);
  await page.click('#ss_s'); await wait(600);
  const s = await api('/api/search/setup');
  assert.ok(s.prefs && s.prefs.include.some(w => /recruit/.test(w)), 'search words were not saved');
});

journey('find new jobs: sweep reads every kind of job site', async () => {
  await closeAll(); await page.click('#sweep');
  await until(async () => !(await api('/api/sweep/status')).running, 120000, 'the sweep to finish');
  await page.reload(); await wait(1200); await nav('all');
  const t = await rowTitles();
  for (const want of ['Senior Technical Recruiter', 'Talent Sourcer', 'Recruiter, Go-To-Market', 'University Recruiter', 'Recruiter, AWS'])
    assert.ok(t.includes(want), `"${want}" is missing. Found: ${t.join(' / ')}`);
  for (const nope of ['Staff Software Engineer', 'Payroll Analyst', 'Recruiting Coordinator']) assert.ok(!t.includes(nope), `"${nope}" should have been left out by the search words`);
});

journey('companies page: shows which sites could not be read', async () => {
  await nav('companies'); await wait(800);
  const w = await api('/api/companies/watch');
  const blocked = JSON.stringify(w).includes('Blocked Corp');
  assert.ok(blocked, 'the blocked Workday company is not listed');
  const txt = await page.innerText('#main');
  assert.match(txt, /can't read/i, 'no "can\'t read" label shown');
});

journey('filters and search narrow the list', async () => {
  await nav('all');
  const all = await rows().count();
  await page.fill('#q', 'sourcer'); await wait(300);
  assert.deepEqual(await rowTitles(), ['Talent Sourcer']);
  await page.fill('#q', ''); await wait(300);
  assert.equal(await rows().count(), all);
});

journey('job details: move a job to Applied and see it in the pipeline', async () => {
  await nav('all');
  await rows().filter({ hasText: 'Senior Technical Recruiter' }).first().locator('.ti').click(); await wait(500);
  assert.match(await page.innerText('#drawer'), /posted/i);
  await page.selectOption('#ds', 'applied'); await wait(700);
  await nav('pipeline');
  assert.match(await page.innerText('#main'), /Senior Technical Recruiter/);
});

journey('archive a job and restore it', async () => {
  await nav('all');
  const before = await rows().count();
  const row = rows().filter({ hasText: 'Remote Recruiter' }).first();
  await row.locator('[data-arch]').click(); await wait(800);
  assert.equal(await rows().count(), before - 1, 'archived job still in the list');
  await nav('archived');
  assert.deepEqual(await rowTitles(), ['Remote Recruiter']);
  await rows().first().locator('[data-arch]').click(); await wait(800);
  await nav('all'); assert.equal(await rows().count(), before);
});

journey('my interview steps: add, rename and use a step', async () => {
  await nav('all'); await page.click('#f_steps'); await wait(400);
  await page.fill('#st_new', 'Take-home task'); await page.click('#st_add');
  await page.fill('[data-sl="0"]', 'Saved for later');
  await page.click('#st_save'); await wait(1000); await closeAll();
  const opts = await page.$$eval('#f_step option', o => o.map(x => x.textContent));
  assert.ok(opts.some(o => /Take-home task/.test(o)), 'new step is not in the step filter: ' + opts.join(' / '));
  assert.ok(opts.some(o => /Saved for later/.test(o)), 'renamed step is not in the step filter');
});

journey('add a job from a pasted link', async () => {
  await closeAll(); await page.click('#addbtn'); await wait(300);
  await page.fill('#a_in', 'https://careers.widgetcorp.example/jobs/123');
  await page.click('#a_read');
  await until(async () => (await page.$$eval('#a_prev input', a => a.map(x => x.value))).includes('WidgetCorp'), 20000, 'the link preview to show the company');
  await page.click('#a_save'); await wait(1000); await closeAll(); await nav('all');
  assert.ok((await rowTitles()).includes('Senior Technical Sourcer'), 'pasted job was not added');
});

journey('add a job by hand', async () => {
  await closeAll(); await page.click('#addbtn'); await wait(300); await page.click('#a_hand'); await wait(300);
  await page.fill('#a_prev input[placeholder="Job title"]', 'Head of Talent');
  await page.fill('#a_prev input[placeholder="Company"]', 'Handmade Inc');
  await page.click('#a_save'); await wait(1000); await closeAll(); await nav('all');
  assert.ok((await rowTitles()).includes('Head of Talent'));
});

journey('score button explains what is needed when no AI is connected', async () => {
  await nav('all');
  await page.evaluate(() => { const t = document.getElementById('toast'); t.textContent = ''; t.classList.remove('on') });
  const b = page.locator('#main [data-rate]').first(); await b.click();
  await until(async () => /AI/.test(await page.textContent('#toast')), 10000, 'the message about connecting an AI');
  assert.equal(await b.textContent(), 'Score');
});

const aiReady = async () => { await until(async () => !/Loading models|Checking your key/.test(await page.innerText('#pfov')), 15000, 'the model list') };
journey('connect Claude with a pasted key and pick from the live model list', async () => {
  await closeAll(); await page.click('#aichip'); await page.waitForSelector('[data-m=cloud]');
  await page.click('[data-m=cloud]'); await aiReady();
  await page.fill('#su_key', 'sk-ant-wrong-key-000'); await page.click('#su_conn');
  await until(async () => /did not accept the key/.test(await page.innerText('#pfov')), 15000, 'the wrong-key message');
  await page.fill('#su_key', 'sk-ant-qa-0123456789'); await page.click('#su_conn');
  await page.waitForSelector('#su_pick', { timeout: 15000 });
  assert.equal(await page.inputValue('#su_pick'), 'claude-opus-9');
  assert.deepEqual(await page.$$eval('#su_pick optgroup', a => a.map(x => x.label)), ['Claude Opus', 'Claude Sonnet', 'Claude Haiku']);
  await page.click('#su_test'); await until(async () => /Works\./.test(await page.innerText('#pfov')), 20000, 'the connection test to pass');
  await shot('claude-connected');
  await page.click('#su_save'); await until(async () => /claude-opus-9/.test(await page.textContent('#aichip')), 15000, 'the AI button to show the model');
});

journey('score a job with Claude', async () => {
  await closeAll(); await nav('all'); await page.locator('#main [data-rate]').first().click();
  await until(async () => await page.locator('#main .ring').count() > 0, 30000, 'the score ring');
  assert.match(await page.locator('#main .ring').first().textContent(), /83/);
});

journey('hide a model, and a discontinued model leaves the menu', async () => {
  await page.click('#aichip'); await page.waitForSelector('#su_pick'); await aiReady();
  await page.click('#su_mng'); await page.uncheck('[data-mid="claude-haiku-9"]'); await wait(300);
  await fetch(fakeUrl + '/control/claude-opus-9'); await page.click('#su_ref'); await wait(300); await aiReady();
  const ids = await page.$$eval('#su_pick optgroup option', a => a.map(x => x.value));
  assert.deepEqual(ids, ['claude-opus-8', 'claude-sonnet-9'].sort((a, b) => ids.indexOf(a) - ids.indexOf(b)));
  assert.match(await page.innerText('#pfov'), /no longer offers claude-opus-9/);
  await shot('model-discontinued');
  await page.click('#su_best'); await page.click('#su_save');
  await until(async () => /claude-(sonnet-9|opus-8)/.test(await page.textContent('#aichip')), 15000, 'the replacement model');
});

journey('pasting a ChatGPT key switches the service by itself', async () => {
  await page.click('#aichip'); await page.waitForSelector('#su_newkey'); await aiReady(); await page.click('#su_newkey');
  await page.fill('#su_key', 'sk-proj-qa-0123456789'); await until(async () => await page.inputValue('#su_prov') === 'openai', 5000, 'the service to switch');
  await aiReady(); await page.click('#su_conn'); await page.waitForSelector('#su_pick', { timeout: 15000 });
  const ids = await page.$$eval('#su_pick optgroup option', a => a.map(x => x.value));
  assert.deepEqual(ids, ['gpt-9', 'gpt-9-mini', 'gpt-8', 'gpt-8-2026-01-01']);
  await shot('chatgpt-connected'); await page.click('#su_x'); await wait(300);
  assert.match(await page.textContent('#aichip'), /claude/, 'closing without saving must not change the AI');
});

journey('knowledge: import a resume by pasting it', async () => {
  await nav('kb');
  await page.fill('#ipaste', 'Acme Corp — Senior Recruiter, 2020–2024\n- Hired 45 engineers in 2023\nGlobex — Recruiter, 2017–2020\n- Ran campus recruiting\nSkills: Boolean search, Greenhouse');
  await page.click('#igo'); await wait(1000); await page.click('#impgo'); await wait(1000);
  assert.match(await page.innerText('#main'), /Hired 45 engineers/);
});

journey('match view highlights the posting', async () => {
  await nav('all');
  await rows().filter({ hasText: 'Senior Technical Sourcer' }).first().locator('.ti').click(); await wait(500);
  await page.click('#dmv'); await wait(1200);
  assert.match(await page.innerText('.mvbox'), /source engineers/i);
});

journey('email setup opens and explains itself', async () => {
  await nav('mail'); await page.click('#msetup'); await wait(500);
  assert.match(await page.innerText('#pfov'), /read-only/);
  await closeAll();
});

journey('stats page draws', async () => {
  await nav('stats');
  assert.match(await page.innerText('#main'), /Applied/);
});

journey('profiles: a second profile has its own empty job list', async () => {
  await closeAll(); await page.click('#profbtn'); await wait(400);
  await page.fill('#pf_n', 'QA Friend'); await page.click('#pf_c'); await wait(800);
  await page.locator('#pfov button', { hasText: /Switch|Use/ }).first().click();
  // A new profile starts fresh, so it shows the first-run AI screen too.
  await page.waitForSelector('[data-m=manual]', { timeout: 30000 });
  await page.click('[data-m=manual]'); await page.click('#su_save');
  await until(async () => /manual/i.test(await page.textContent('#aichip')), 15000, 'the new profile to finish setup');
  await closeAll(); await nav('all');
  assert.equal(await rows().count(), 0, 'new profile should start with no jobs');
  await page.click('#profbtn'); await wait(400);
  await page.locator('#pfov .pfrow', { hasText: 'Main profile' }).locator('button', { hasText: /Switch|Use/ }).first().click(); await wait(1200);
  await closeAll(); await nav('all');
  assert.ok(await rows().count() > 5, 'main profile lost its jobs');
});

journey('dark mode', async () => {
  await closeAll(); await page.click('#theme'); await wait(300);
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'dark');
  await shot('dark-mode');
  await page.click('#theme');
});

// Every page and window, at real phone and tablet sizes: nothing may stick out past the edge of the screen.
const SIZES = { 'small phone': [320, 568], phone: [390, 844], 'phone on its side': [844, 390], tablet: [768, 1024], 'tablet on its side': [1024, 768] };
for (const [name, [width, height]] of Object.entries(SIZES)) journey(`${name}: every page and window fits the screen`, async () => {
  await closeAll(); await page.setViewportSize({ width, height });
  try {
    const wide = [];
    const check = async what => { await wait(350);
      const o = await page.evaluate(() => { const W = document.documentElement.clientWidth, on = [...document.querySelectorAll('.pfov.on,.mv.on,.drawer.on')].pop();
        const top = on || document.querySelector('.wrap'), out = [];
        for (const e of top.querySelectorAll('*')) { const r = e.getBoundingClientRect(); if (r.width && r.height && !e.closest('.board,.stats') && (r.right > W + 1 || r.left < -1)) out.push(e.id || e.className || e.tagName) }
        return document.documentElement.scrollWidth > W + 1 ? ['the page itself', ...out] : out });
      if (o.length) wide.push(`${what}: ${o.slice(0, 4).join(', ')}`) };
    for (const v of ['all', 'pipeline', 'companies', 'kb', 'stats', 'mail']) { await page.evaluate(v => { view = v; render() }, v); await check(v + ' page') }
    await page.evaluate(() => { view = 'all'; render(); showDrawer(D.roles[0].id) }); await check('job details'); await shot(name + ' job details'); await closeAll();
    await page.evaluate(() => openMV(D.roles.find(r => /Senior Technical Sourcer/.test(r.title)).id)); await check('match view'); await closeAll();
    for (const [w, f] of [['add a job', 'openAdd()'], ['search settings', 'searchOpen(false)'], ['connect an AI', 'aiOpen(false)'], ['interview steps', 'stepsOpen()'], ['profiles', 'profOpen(false)'], ['email setup', 'emailOpen()']]) {
      await page.evaluate(f => { eval(f) }, f); await check(w); await closeAll() }
    assert.deepEqual(wide, [], 'Sticks out past the edge of the screen:\n' + wide.join('\n'));
  } finally { await closeAll(); await page.setViewportSize({ width: 1400, height: 950 }) }
});

journey('phone: tabs, menu, filters and moving a job without dragging', async () => {
  await closeAll(); await page.setViewportSize({ width: 390, height: 844 });
  try {
    await page.click('#tabbar [data-v=pipeline]'); await wait(300); assert.equal(await page.textContent('#vt'), 'Pipeline');
    const card = page.locator('.kc', { hasText: 'Senior Technical Recruiter' });
    await card.locator('select').selectOption('phone_screen'); await wait(800);
    assert.equal(await page.locator('.col[data-s=phone_screen] .kc', { hasText: 'Senior Technical Recruiter' }).count(), 1, 'the job did not move to Phone screen');
    await page.click('#tabbar [data-menu]'); await wait(400); await page.click('aside [data-v=companies]'); await wait(400);
    assert.equal(await page.textContent('#vt'), 'Companies'); assert.equal(await page.isVisible('aside'), false, 'the menu stayed open');
    await page.click('#tabbar [data-menu]'); await wait(400); assert.ok(await page.isVisible('#theme') && await page.isVisible('#quitbtn'), 'dark mode and quit are missing from the menu');
    await page.keyboard.press('Escape'); await wait(400);
    await page.click('#tabbar [data-v=all]'); await wait(300); assert.equal(await page.isVisible('#fbar'), false);
    await page.click('#filtbtn'); await page.click('[data-c=remote]'); await wait(300);
    assert.match(await page.textContent('#filtbtn'), /Filters \(1\)/); await shot('phone filters open');
    await page.click('[data-c=remote]'); await page.click('#filtbtn'); await wait(200); assert.equal(await page.isVisible('#fbar'), false);
  } finally { await page.setViewportSize({ width: 1400, height: 950 }) }
});

journey('the data survives a restart of the page', async () => {
  await page.reload(); await wait(1200); await nav('pipeline');
  assert.match(await page.innerText('#main'), /Senior Technical Recruiter/);
});

journey('no errors anywhere along the way', async () => {
  assert.deepEqual(problems, [], 'Problems seen while clicking through:\n' + problems.join('\n'));
});
