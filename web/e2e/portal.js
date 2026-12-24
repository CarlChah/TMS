// Click-through of pricing a job for a client and of the customer portal, at desktop and phone width.
// Needs the API on :8000 and the web app on :3000. Run from web/: node e2e/portal.js   (needs Playwright). Screenshots go to /tmp/shots.
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const errs = [];
  const API = 'http://localhost:8000', WEB = 'http://localhost:3000';
  for (const [name, vp] of [['desk', { width: 1366, height: 860 }], ['phone', { width: 390, height: 800 }]]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    p.on('console', m => { if (m.type() === 'error' && !/40[013]/.test(m.text())) errs.push(name + ' console: ' + m.text().slice(0, 200)); });
    p.on('pageerror', e => errs.push(name + ' PAGEERROR ' + String(e).slice(0, 300)));
    p.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
    p.on('dialog', d => d.accept());
    const shot = n => p.screenshot({ path: `/tmp/shots/${name}-${n}.png`, fullPage: true });
    const wide = async n => { const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth); if (w > 1) errs.push(`${name} ${n}: page scrolls sideways by ${w}px`); };
    const step = async (n, fn) => { try { await fn(); console.log('ok   ', name, n); } catch (e) { errs.push(`${name} FAIL ${n}: ${String(e.message).split('\n')[0].slice(0, 200)}`); await shot('fail-' + n.replace(/\W+/g, '_')); } };

    // ---- carrier staff: sign in, price a job for a client, book it, and still be signed in
    await p.goto(WEB + '/signin', { waitUntil: 'networkidle' });
    await p.getByRole('button', { name: 'Try the demo without an account' }).click();
    await p.waitForURL(WEB + '/');
    const token = await p.evaluate(() => localStorage.getItem('tms_token'));
    const api = async (path, body) => (await fetch(API + path, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', Authorization: 'Bearer ' + token }, body: body ? JSON.stringify(body) : undefined })).json();
    await api('/api/sim/step', { minutes: 1900 });
    await step('staff: nothing chosen says what is missing', async () => {
      await p.goto(WEB + '/customers', { waitUntil: 'networkidle' });
      await p.getByRole('link', { name: 'Price a job' }).first().click();
      await p.getByText('Staff view').waitFor();
      await p.getByRole('heading', { name: 'Get a price' }).waitFor();
      await p.waitForTimeout(700);
      const btn = p.getByRole('button', { name: 'Show prices' });
      if (await btn.isDisabled()) throw new Error('Show prices is greyed out');
      await btn.click();
      await p.getByText('To show prices we still need the delivery ZIP code.').waitFor();
      await shot('1-missing'); await wide('missing');
    });
    await step('staff: a ZIP code gives prices, and they book', async () => {
      await p.getByLabel('Delivery ZIP code').fill('60607');
      await p.getByText('Chicago, IL').first().waitFor();
      await p.getByRole('button', { name: 'Show prices' }).click();
      await p.getByText('Lowest price').waitFor();
      await p.waitForTimeout(500); await shot('2-prices'); await wide('prices');
      await p.getByRole('button', { name: 'Print or save this quote' }).click();
      await p.getByText('Prepared for').waitFor(); await shot('3-quote-sheet'); await wide('sheet');
      await p.getByRole('button', { name: 'Close' }).click();
      await p.getByRole('button', { name: 'Book at this price' }).click();
      await p.getByText('It is on your Orders screen too.').waitFor();
      await shot('4-booked');
    });
    await step('staff: still signed in, and the order is on the board', async () => {
      await p.getByRole('link', { name: 'Back to the TMS' }).click();
      await p.getByRole('heading', { name: 'Customers', exact: true, level: 1 }).waitFor();
      if ((await p.evaluate(() => localStorage.getItem('tms_token'))) !== token) throw new Error('the staff sign-in was replaced');
      await p.getByText('Prices customers asked for').waitFor();
      await p.getByText('booked').first().waitFor();
      await shot('5-customers');
      await p.getByRole('link', { name: 'Open portal' }).first().click();
      await p.getByText('Your shipments').waitFor(); await p.waitForTimeout(600); await shot('6-staff-portal'); await wide('staff portal');
    });
    await step('staff: a nearby ZIP offers the shared truck too', async () => {
      await p.getByRole('link', { name: 'Get a price' }).first().click();
      await p.getByRole('heading', { name: 'Get a price' }).waitFor(); await p.waitForTimeout(700);
      await p.locator('label.field select').nth(0).selectOption('new');
      await p.getByLabel('Pickup ZIP code').fill('02134');
      await p.locator('label.field select').nth(1).selectOption('new');
      await p.getByLabel('Delivery ZIP code').fill('06103');
      await p.getByRole('button', { name: 'Show prices' }).click();
      await p.getByText('Shared truck (LTL)').first().waitFor();
      await shot('7-ltl'); await wide('ltl');
      await p.getByLabel('Delivery ZIP code').count();
    });
    await step('staff: a ZIP we cannot serve says why', async () => {
      await p.locator('label.field select').nth(1).selectOption('new');
      await p.getByLabel('Delivery ZIP code').fill('99501');
      await p.getByText('lower 48 states only').first().waitFor();
    });

    // ---- a customer with its own link, in a browser where nobody is signed in
    const custs = (await api('/api/portal-admin/customers')).filter(c => c.active >= 3).sort((x, y) => y.active - x.active);
    const key = (await api('/api/portal-admin/links', { customer_id: custs[0].id })).key;
    const moving = (await api('/api/orders?status=in_transit&limit=5')).orders[0];
    const code = (await api('/api/portal-admin/track-links', { order_id: moving.id })).code;
    const c2 = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    const q = await c2.newPage();
    q.on('pageerror', e => errs.push(name + ' customer PAGEERROR ' + String(e).slice(0, 300)));
    q.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
    q.on('dialog', d => d.accept());
    const step2 = async (n, fn) => { try { await fn(); console.log('ok   ', name, n); } catch (e) { errs.push(`${name} FAIL ${n}: ${String(e.message).split('\n')[0].slice(0, 200)}`); await q.screenshot({ path: `/tmp/shots/${name}-fail-${n.replace(/\W+/g, '_')}.png`, fullPage: true }); } };
    await step2('customer: no link, no portal', async () => {
      await q.goto(WEB + '/portal', { waitUntil: 'networkidle' });
      await q.getByText('Open your access link').waitFor();
    });
    await step2('customer: shipments, tracking and paperwork', async () => {
      await q.goto(WEB + '/portal?key=' + key, { waitUntil: 'networkidle' });
      await q.getByText('Your shipments').waitFor();
      if (q.url().includes('key=')) throw new Error('key left in the address bar');
      if (await q.getByText('Staff view').count()) throw new Error('a customer sees the staff bar');
      await q.locator('a.pcard').first().click();
      await q.getByRole('heading', { name: 'Progress' }).waitFor(); await q.waitForTimeout(2500);
      await q.screenshot({ path: `/tmp/shots/${name}-8-shipment.png`, fullPage: true });
      await q.getByRole('button', { name: 'Bill of lading' }).click();
      await q.getByText('Straight, not negotiable').waitFor();
      await q.getByRole('button', { name: 'Close' }).click();
    });
    await step2('customer: price, book and cancel', async () => {
      await q.getByRole('link', { name: 'Get a price' }).first().click();
      await q.getByRole('heading', { name: 'Get a price' }).waitFor(); await q.waitForTimeout(700);
      await q.locator('label.field select').nth(1).selectOption({ index: 3 });
      await q.getByRole('button', { name: 'Show prices' }).click();
      await q.getByText('Lowest price').waitFor();
      await q.getByRole('button', { name: 'Book at this price' }).click();
      await q.getByText('Booked. Your shipment is').waitFor();
      await q.getByRole('link', { name: 'Follow it here.' }).click();
      await q.getByRole('heading', { name: 'Progress' }).waitFor();
      await q.getByRole('button', { name: 'Cancel shipment' }).click();
      await q.getByText('is cancelled.').waitFor();
      await q.getByRole('link', { name: 'Invoices' }).click();
      await q.getByText('Open balance').waitFor();
    });
    await step2('public tracking shows no price', async () => {
      await q.goto(WEB + '/track/' + code, { waitUntil: 'networkidle' });
      await q.getByRole('heading', { name: 'Progress' }).waitFor(); await q.waitForTimeout(2500);
      await q.screenshot({ path: `/tmp/shots/${name}-9-track.png`, fullPage: true });
      if ((await q.locator('body').innerText()).includes('$')) throw new Error('a price shows on the public tracking page');
      await q.goto(WEB + '/track/nope', { waitUntil: 'networkidle' });
      await q.getByText('This link does not work').waitFor();
    });
    await c2.close();
    await ctx.close();
  }
  console.log(errs.length ? errs.join('\n') : 'no errors');
  await b.close();
  process.exit(errs.length ? 1 : 0);
})().catch(e => { console.log('SCRIPT FAIL', String(e).slice(0, 500)); process.exit(1); });
