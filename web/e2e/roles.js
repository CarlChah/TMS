// One browser, three people: the office, a customer and a driver. Opening a customer link or a driver's phone link in the
// browser the office uses must not sign the office out, and each must see only their own screens.
// Run from web/: node e2e/roles.js   (API on :8000, web on :3000, needs Playwright). Screenshots go to /tmp/shots.
const { chromium } = require('playwright');
(async () => {
  const base = 'http://localhost:8000', web = 'http://localhost:3000';
  const b = await chromium.launch();
  const errs = [], log = (...a) => console.log(...a);
  const token = (await (await fetch(base + '/api/auth/guest', { method: 'POST' })).json()).token;
  const api = async (path, body) => (await fetch(base + path, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', authorization: 'Bearer ' + token }, body: body ? JSON.stringify(body) : undefined })).json();
  await api('/api/sim/control', { running: false });
  for (let i = 0; i < 4; i++) await api('/api/sim/step', { minutes: 360 });
  const cust = (await api('/api/portal-admin/customers')).sort((x, y) => y.active - x.active)[0];
  const key = (await api('/api/portal-admin/links', { customer_id: cust.id })).key;
  const trip = (await api('/api/trips?status=in_progress&limit=200')).find(t => t.kind === 'ftl');
  const pin = await api(`/api/fleet/drivers/${trip.driver_id}/phone-access`, {});  // a new PIN ends the driver's other sign-ins, so it comes first
  const view = await api('/api/team/preview', { role: 'driver', driver_id: trip.driver_id });
  const ctx = await b.newContext({ viewport: { width: 1366, height: 860 } });
  await ctx.addInitScript(t => { if (!localStorage.getItem('tms_token')) localStorage.setItem('tms_token', t); }, token);
  const watch = p => { p.on('pageerror', e => errs.push('PAGEERROR ' + String(e).slice(0, 300))); p.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); }); p.on('dialog', d => d.accept()); return p; };
  const step = async (name, fn) => { try { await fn(); log('ok   ', name); } catch (e) { errs.push(name); log('FAIL ', name, '::', String(e.message).split('\n')[0].slice(0, 220)); } };
  const office = watch(await ctx.newPage());
  const stillOffice = async () => { await office.goto(web + '/dispatch', { waitUntil: 'networkidle' }); await office.getByRole('heading', { name: 'Dispatch board' }).waitFor({ timeout: 10000 }); };
  await step('the office is signed in', stillOffice);
  const c = watch(await ctx.newPage());
  await step('a customer link opens the customer portal', async () => {
    await c.goto(web + '/portal?key=' + key, { waitUntil: 'networkidle' });
    await c.getByText('Your shipments').waitFor({ timeout: 10000 });
    await c.getByText(cust.name).first().waitFor({ timeout: 5000 });
    await c.screenshot({ path: '/tmp/shots/roles-portal.png' });
  });
  await step('the office is still signed in after the customer link', stillOffice);
  const d = watch(await ctx.newPage());
  await step('a view-as link opens the driver phone view', async () => {
    await d.setViewportSize({ width: 390, height: 800 });
    await d.goto(web + view.path, { waitUntil: 'networkidle' });
    await d.waitForURL(/\/driver/, { timeout: 10000 }); await d.waitForTimeout(2500);
    await d.screenshot({ path: '/tmp/shots/roles-driver.png' });
    await d.getByText(trip.driver.split(' ')[0]).first().waitFor({ timeout: 10000 });
    if (await d.getByText('PIN').count()) throw new Error('the phone view asks for a PIN');
    await d.screenshot({ path: '/tmp/shots/roles-driver.png' });
  });
  await step('the office is still signed in after the driver link', stillOffice);
  await step('the customer portal is still the customer', async () => { await c.reload({ waitUntil: 'networkidle' }); await c.getByText('Your shipments').waitFor({ timeout: 10000 }); });
  await step('a driver PIN link signs the phone in', async () => {
    const p2 = watch(await (await b.newContext({ viewport: { width: 390, height: 800 } })).newPage());
    await p2.goto(`${web}/driver?c=${pin.company}&code=${pin.code}#pin=${pin.pin}`, { waitUntil: 'networkidle' });
    await p2.waitForTimeout(1500);
    const go = p2.getByRole('button', { name: /sign in/i });
    if (await go.count()) await go.first().click();
    await p2.getByText(trip.driver.split(' ')[0]).first().waitFor({ timeout: 10000 });
    await p2.screenshot({ path: '/tmp/shots/roles-driver-pin.png' });
  });
  await step('the customer cannot open an office screen', async () => {
    const solo = watch(await (await b.newContext()).newPage());
    await solo.goto(web + '/portal?key=' + key, { waitUntil: 'networkidle' });
    await solo.getByText('Your shipments').waitFor({ timeout: 10000 });
    await solo.goto(web + '/finance', { waitUntil: 'networkidle' });
    await solo.waitForTimeout(1500);
    if (await solo.getByRole('heading', { name: /Finance/ }).count()) throw new Error('a customer reached the finance screen');
  });
  console.log(errs.length ? 'PROBLEMS\n' + errs.join('\n') : 'no errors');
  await b.close();
})().catch(e => { console.log('SCRIPT FAIL', e); process.exit(1); });
