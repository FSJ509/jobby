// Which free way of syncing works on this phone? Each test swaps made-up jobs with sync_test.py on the computer.
const $ = id => document.getElementById(id);
const get = (k, d) => { try { return JSON.parse(localStorage.getItem('synctest.' + k)) ?? d } catch (e) { return d } };
const put = (k, v) => localStorage.setItem('synctest.' + k, JSON.stringify(v));
const HERE = location.origin + location.pathname;
const standalone = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
const NAMES = { r1: 'Quiet sync', r2: 'Hop over and back (5 jobs)', r2b: 'Hop over and back (1,000 jobs)', r3: 'Second window', r4: 'Works offline' };

function record(k, ok, text) {
  const R = get('results', {}); R[k + (standalone ? '.home' : '.safari')] = { ok, text }; put('results', R); draw();
}
function draw() {
  const R = get('results', {}), mode = standalone ? '.home' : '.safari';
  for (const id of ['r1', 'r2', 'r2b', 'r3', 'r4']) {
    const x = R[id + mode]; $(id).textContent = x ? x.text : ''; $(id).className = 'r ' + (x ? (x.ok ? 'ok' : 'bad') : '');
  }
  const ios = (navigator.userAgent.match(/(?:iPhone )?OS [\d_]+|Android [\d.]+/) || [''])[0].replace(/_/g, '.'), ver = (navigator.userAgent.match(/Version\/[\d.]+/) || [''])[0];
  $('sum').textContent = `Opened from: ${standalone ? 'Home Screen' : 'browser'}\nPhone: ${ios} ${ver}\n` +
    Object.entries(R).map(([k, x]) => { const [t, m] = k.split('.'); return `${x.ok ? 'WORKED' : 'FAILED'}  ${NAMES[t]} (${m === 'home' ? 'Home Screen' : 'browser'}): ${x.text}` }).join('\n');
}

// n made-up jobs, about the size of real ones, as if they had been edited on the phone.
const sample = n => Array.from({ length: n }, (_, i) => ({ id: 'phone-' + i, title: 'Test Recruiter ' + i, company: 'Phone Co', status: 'applied', updated: new Date().toISOString(), notes: 'Note written on the phone. '.repeat(8) }));
// Good only if the phone's jobs arrived AND the computer's own jobs came back.
function check(sent, reply) {
  const jobs = reply && reply.jobs || [];
  return reply && reply.received === sent && jobs.some(j => j.id.startsWith('computer-')) && jobs.filter(j => j.id.startsWith('phone-')).length === sent;
}
function target() {
  const a = $('addr').value.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, ''), code = $('code').value.trim();
  // Home-network addresses only, so a typing mistake can't send anything to the internet.
  if (!/^(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|127\.0\.0\.1):\d+$/.test(a) || !/^\d{6}$/.test(code)) { alert('Fill in the address and the 6-number code first, exactly as the computer shows them.'); return null }
  put('addr', a); put('code', code); return { base: 'http://' + a, code };
}

$('t1').onclick = async () => {
  const t = target(); if (!t) return; $('r1').className = 'r'; $('r1').textContent = 'Trying…';
  const jobs = sample(5), started = Date.now(); let why = '';
  for (const extra of [{ targetAddressSpace: 'local' }, {}]) {
    const c = new AbortController(), timer = setTimeout(() => c.abort(), 30000);
    try {
      const r = await fetch(t.base + '/quiet', { method: 'POST', body: JSON.stringify({ code: t.code, jobs }), signal: c.signal, ...extra });
      const d = await r.json(); if (!r.ok) throw new Error(d.error || 'refused');
      if (!check(jobs.length, d)) throw new Error('jobs went missing on the way');
      return record('r1', true, `swapped ${jobs.length} jobs in ${Date.now() - started} ms`);
    } catch (e) { why = e.name === 'AbortError' ? 'no answer' : e.message } finally { clearTimeout(timer) }
  }
  record('r1', false, why);
};

function hop(n, key) {
  const t = target(); if (!t) return;
  put('pending', { key, n, at: Date.now() });
  const f = document.createElement('form'); f.method = 'POST'; f.action = t.base + '/hop'; f.acceptCharset = 'utf-8';
  for (const [k, v] of [['code', t.code], ['back', HERE], ['jobs', JSON.stringify(sample(n))]]) { const i = document.createElement('input'); i.type = 'hidden'; i.name = k; i.value = v; f.append(i) }
  document.body.append(f); f.submit(); f.remove();
}
$('t2').onclick = () => hop(5, 'r2'); $('t2b').onclick = () => hop(1000, 'r2b');

// Back from the hop: the computer's answer is in the part of the address after "#", which is never sent to any website.
function landed() {
  const m = location.hash.match(/^#(jobs|error)=(.*)$/s); if (!m) return;
  history.replaceState(null, '', HERE); const p = get('pending', null); put('pending', null); if (!p) return;
  if (m[1] === 'error') return record(p.key, false, decodeURIComponent(m[2]));
  try {
    const bin = atob(m[2].replace(/-/g, '+').replace(/_/g, '/')), d = JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, c => c.charCodeAt(0))));
    const ok = check(p.n, d); record(p.key, ok, ok ? `swapped ${p.n} jobs (${Math.round(m[2].length / 1024)} KB back) in ${Date.now() - p.at} ms` : 'jobs went missing on the way');
  } catch (e) { record(p.key, false, 'the answer arrived damaged') }
}

$('t3').onclick = () => {
  const t = target(); if (!t) return; const jobs = sample(5), started = Date.now(); $('r3').className = 'r'; $('r3').textContent = 'Trying…';
  const w = window.open(t.base + '/window', '_blank'); if (!w) return record('r3', false, 'the phone would not open a second window');
  const done = (ok, text) => { clearTimeout(timer); removeEventListener('message', on); try { w.close() } catch (e) {} record('r3', ok, text) };
  const on = e => {
    if (e.origin !== t.base || e.source !== w) return;
    if (e.data.ready) w.postMessage({ code: t.code, jobs }, t.base);
    else if (e.data.error) done(false, e.data.error);
    else { const ok = check(jobs.length, e.data); done(ok, ok ? `swapped ${jobs.length} jobs in ${Date.now() - started} ms` : 'jobs went missing on the way') }
  };
  const timer = setTimeout(() => done(false, 'the two windows could not talk to each other'), 20000);
  addEventListener('message', on);
};

$('reset').onclick = () => { put('results', {}); draw() };
$('addr').value = get('addr', ''); $('code').value = get('code', '');
addEventListener('hashchange', landed);
addEventListener('storage', draw); document.addEventListener('visibilitychange', draw);   // an answer that landed in another window shows here too
landed();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
// "Works offline" is only claimed when the page really was opened with no connection.
fetch('ping.txt?' + Date.now(), { cache: 'no-store' }).then(r => { if (!r.ok) throw 0; draw() }).catch(() => { if (performance.getEntriesByType('navigation')[0] && navigator.serviceWorker && navigator.serviceWorker.controller) record('r4', true, 'opened with no connection'); else draw() });
