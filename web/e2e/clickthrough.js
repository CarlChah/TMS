// Click-through of the main flows against a running stack (API on :8000, web on :3000).
// Run from web/: node e2e/clickthrough.js   (needs Playwright: npm i -D playwright && npx playwright install chromium)
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = [], log = (...a) => console.log(...a);
  p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text().slice(0, 200)); });
  p.on('pageerror', e => errs.push('PAGEERROR ' + String(e).slice(0, 300)));
  p.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
  p.on('dialog', d => d.accept());
  const go = async u => { await p.goto('http://localhost:3000' + u, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200); };
  const step = async (name, fn) => { try { await fn(); log('ok   ', name); } catch (e) { log('FAIL ', name, '::', String(e.message).split('\n')[0].slice(0, 220)); await p.screenshot({ path: '/tmp/fail-' + name.replace(/\W+/g, '_') + '.png' }); } };

  await step('enter as a guest', async () => {
    await p.goto('http://localhost:3000/signin', { waitUntil: 'networkidle' });
    await p.getByRole('button', { name: 'Try the demo without an account' }).click();
    await p.waitForURL('http://localhost:3000/');
    await p.waitForTimeout(1500);
  });
  await step('book an FTL order', async () => {
    await go('/orders');
    await p.getByRole('button', { name: 'New order' }).click();
    const sel = p.locator('label.field select');
    await sel.nth(2).selectOption({ index: 3 });
    await sel.nth(3).selectOption({ index: 5 });
    await p.waitForTimeout(1500);
    const btn = p.getByRole('button', { name: 'Book the order' });
    await btn.waitFor({ state: 'visible' });
    if (await btn.isDisabled()) throw new Error('no quote appeared');
    await btn.click();
    await p.waitForTimeout(1500);
  });
  await step('open an order and hand it to a partner', async () => {
    await go('/orders');
    await p.locator('button.pill', { hasText: 'Booked' }).first().click();
    await p.getByRole('button', { name: 'FTL', exact: true }).click();
    await p.waitForTimeout(800);
    await p.locator('tr.click', { hasNotText: 'SPOT' }).first().click();
    await p.getByRole('button', { name: 'Hand to a partner carrier' }).click({ timeout: 5000 });
    await p.waitForTimeout(1500);
    await p.getByText('With a partner carrier').first().waitFor({ timeout: 5000 });
  });
  await step('solve and commit a plan', async () => {
    await go('/planning');
    await p.getByRole('button', { name: 'Eco' }).click();
    await p.getByRole('button', { name: 'Solve', exact: true }).click();
    await p.getByText('Routes on the map').waitFor({ timeout: 40000 });
    const c = p.getByRole('button', { name: /commit/i }).first();
    await c.click({ timeout: 5000 });
    await p.waitForTimeout(2000);
  });
  await step('trade-off curve', async () => {
    await go('/planning'); await p.getByText('Trade-offs', { exact: true }).click({ timeout: 5000 }); await p.getByRole('button', { name: 'Trace the curve' }).click(); await p.getByRole('button', { name: 'Trace the curve' }).waitFor({ timeout: 90000 }); await p.screenshot({ path: '/tmp/frontier.png' });
  });
  await step('dispatch board opens a trip', async () => {
    await go('/dispatch');
    const bar = p.locator('[class*=bar], [class*=trip]').first();
    await bar.click({ timeout: 5000 });
    await p.waitForTimeout(800);
  });
  await step('LTL plan routes and linehaul preview', async () => {
    await go('/ltl');
    await p.getByRole('button', { name: 'Plan city routes now' }).click();
    await p.waitForTimeout(4000);
    await p.getByRole('button', { name: "Preview tonight's linehaul" }).click();
    await p.waitForTimeout(3000);
  });
  await step('run the clock live for 8 seconds at 600x', async () => {
    await go('/');
    const t0 = await p.locator('header, .simbar, body').first().innerText();
    await p.getByRole('button', { name: '600×' }).click();
    const run = p.getByRole('button', { name: 'Run', exact: true });
    if (await run.count()) await run.click(); // a new company's clock is already running
    await p.waitForTimeout(8000);
    const clock = async () => (await p.evaluate(() => fetch('http://localhost:8000/api/sim', { headers: { Authorization: 'Bearer ' + localStorage.getItem('tms_token') } }).then(r => r.json()))).now;
    const a = await clock(); await p.waitForTimeout(3000); const c2 = await clock();
    if (a === c2) throw new Error('clock did not move: ' + a);
    await p.getByRole('button', { name: /pause|stop/i }).first().click();
    await p.screenshot({ path: '/tmp/live.png' });
  });
  await step('inject a scenario and act on an alert', async () => {
    await go('/tower');
    const sc = p.getByRole('button', { name: /storm|snow|accident|scenario|closure/i }).first();
    if (await sc.count()) { await sc.click(); await p.waitForTimeout(1500); }
    await p.getByRole('button', { name: '+6 h' }).click(); await p.waitForTimeout(6000);
    const act = p.locator('.alert button, [class*=alert] button').first();
    if (await act.count()) { await act.click(); await p.waitForTimeout(1500); } else log('     (no alert open to act on)');
  });
  for (const u of ['/fleet', '/service', '/finance', '/learn']) await step('open ' + u, async () => { await go(u); const tabs = p.locator('.tabs button, [role=tab]'); for (let i = 0; i < await tabs.count(); i++) { await tabs.nth(i).click(); await p.waitForTimeout(700); } });
  await step('phone width has no sideways scroll', async () => {
    await p.setViewportSize({ width: 390, height: 800 });
    for (const u of ['/', '/tower', '/orders', '/planning', '/ltl', '/finance']) { await go(u); const w = await p.evaluate(() => document.documentElement.scrollWidth); if (w > 392) throw new Error(u + ' is ' + w + 'px wide'); }
  });
  log(errs.length ? [...new Set(errs)].join('\n') : 'no console or server errors');
  await b.close();
})();
