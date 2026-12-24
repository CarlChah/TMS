// Click-through of the customer portal at desktop and phone width (API on :8000, web on :3000).
// Run from web/: node e2e/portal.js   (needs Playwright). Screenshots go to /tmp/shots.
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const errs = [];
  const base = 'http://localhost:8000';
  const token = (await (await fetch(base + '/api/auth/guest', { method: 'POST' })).json()).token;  // a private copy of the sample carrier
  const api = async (path, body) => (await fetch(base + path, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', authorization: 'Bearer ' + token }, body: body ? JSON.stringify(body) : undefined })).json();
  await api('/api/sim/control', { running: false });
  for (let i = 0; i < 6; i++) await api('/api/sim/step', { minutes: 480 });  // two days in, so there are deliveries and invoices to look at
  const custs = (await api('/api/portal-admin/customers')).filter(c => c.active >= 3).sort((a, b) => b.active - a.active);
  const key = (await api('/api/portal-admin/links', { customer_id: custs[0].id })).key;
  for (const [name, vp] of [['desk', { width: 1366, height: 860 }], ['phone', { width: 390, height: 800 }]]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    p.on('console', m => { if (m.type() === 'error' && !m.text().includes('401')) errs.push(name + ' console: ' + m.text().slice(0, 200)); });  // the signed-out portal is refused on purpose
    p.on('pageerror', e => errs.push(name + ' PAGEERROR ' + String(e).slice(0, 300)));
    p.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
    p.on('dialog', d => d.accept());
    const shot = n => p.screenshot({ path: `/tmp/shots/${name}-${n}.png`, fullPage: true });
    const wide = async n => { const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth); if (w > 1) errs.push(`${name} ${n}: page scrolls sideways by ${w}px`); };
    await p.goto('http://localhost:3000/portal', { waitUntil: 'networkidle' });
    await p.getByText('Open your access link').waitFor();
    await shot('0-denied');
    await p.goto('http://localhost:3000/portal?key=' + key, { waitUntil: 'networkidle' });
    await p.getByText('Your shipments').waitFor();
    if (p.url().includes('key=')) errs.push('key left in the address bar');
    await p.waitForTimeout(800); await shot('1-home'); await wide('home');
    await p.locator('a.pcard').first().click();
    await p.getByRole('heading', { name: 'Progress' }).waitFor();
    await p.waitForTimeout(3500); await shot('2-shipment'); await wide('shipment');
    await p.getByRole('button', { name: 'Bill of lading' }).click();
    await p.getByText('Straight, not negotiable').waitFor(); await shot('3-bol'); await wide('bol');
    await p.getByRole('button', { name: 'Close' }).click();
    await p.getByRole('link', { name: 'Get a price' }).first().click();
    await p.getByText('Tell us what is moving').waitFor();
    await p.waitForTimeout(800);
    const sel = p.locator('label.field select');
    await sel.nth(1).selectOption({ index: 2 });
    await p.getByRole('button', { name: 'Show prices' }).click();
    await p.getByText('Lowest price').waitFor();
    await p.waitForTimeout(600); await shot('4-quote'); await wide('quote');
    await p.getByRole('button', { name: 'Book at this price' }).click();
    await p.getByText('Booked. Your shipment is').waitFor();
    await shot('5-booked');
    await p.getByRole('link', { name: 'Follow it here.' }).click();
    await p.getByRole('heading', { name: 'Progress' }).waitFor(); await p.waitForTimeout(1500); await shot('6-new-shipment');
    await p.getByRole('button', { name: 'Cancel shipment' }).click();
    await p.getByText('is cancelled.').waitFor();
    await p.getByRole('link', { name: 'Invoices' }).click();
    await p.getByText('Open balance').waitFor(); await p.waitForTimeout(600); await shot('7-invoices'); await wide('invoices');
    if (await p.locator('tr.click').count()) { await p.locator('tr.click').first().click(); await p.getByText('Bill to').waitFor(); await shot('8-invoice'); }
    // public tracking
    const moving = (await api('/api/orders?status=in_transit&limit=5')).orders[0];
    const code = (await api('/api/portal-admin/track-links', { order_id: moving.id })).code;
    const q = await ctx.newPage();
    await q.goto('http://localhost:3000/track/' + code, { waitUntil: 'networkidle' });
    await q.getByRole('heading', { name: 'Progress' }).waitFor(); await q.waitForTimeout(3500);
    await q.screenshot({ path: `/tmp/shots/${name}-9-track.png`, fullPage: true });
    if ((await q.locator('body').innerText()).includes('$')) errs.push('a price shows on the public tracking page');
    await q.goto('http://localhost:3000/track/nope', { waitUntil: 'networkidle' });
    await q.getByText('This link does not work').waitFor();
    if (name === 'desk') {
      await ctx.addInitScript(t => localStorage.setItem('tms_token', t), token);  // the office signs in beside the customer, in the same browser
      const s = await ctx.newPage();
      await s.goto('http://localhost:3000/customers', { waitUntil: 'networkidle' });
      await s.getByText('Prices customers asked for').waitFor(); await s.waitForTimeout(800);
      await s.screenshot({ path: '/tmp/shots/desk-10-customers.png' });
      await s.goto('http://localhost:3000/', { waitUntil: 'networkidle' }); await s.waitForTimeout(1500);
      await s.screenshot({ path: '/tmp/shots/desk-11-tower.png' });
    }
    await ctx.close();
  }
  console.log(errs.length ? errs.join('\n') : 'no errors');
  await b.close();
})().catch(e => { console.log('SCRIPT FAIL', String(e).slice(0, 500)); process.exit(1); });
