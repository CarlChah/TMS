// Click-through of paperwork, extra charges and stored files, as a dispatcher and then as a customer
// (API on :8000, web on :3000). Run from web/: node e2e/paperwork.js   (needs Playwright). Screenshots go to /tmp/shots.
const { chromium } = require('playwright');
const fs = require('fs');
const API = 'http://localhost:8000';
(async () => {
  const b = await chromium.launch();
  const errs = [];
  const guest = await (await fetch(API + '/api/auth/guest', { method: 'POST' })).json();
  const call = async (path, body, method) => {
    const r = await fetch(API + path, { method: method || (body ? 'POST' : 'GET'), headers: { authorization: 'Bearer ' + guest.token, 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    return r.json();
  };
  await call('/api/sim/control', { running: false });
  await call('/api/sim/step', { minutes: 60 * 34 });
  const order = (await call('/api/orders?status=delivered&limit=5')).orders[0];
  const pdf = '/tmp/e2e/signed-delivery-receipt.pdf', png = '/tmp/e2e/crushed-pallet.png', sheet = '/tmp/e2e/paperwork-and-charges.xlsx';
  fs.mkdirSync('/tmp/e2e', { recursive: true });
  fs.writeFileSync(pdf, '%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n');
  fs.writeFileSync(png, Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64'));
  fs.writeFileSync(sheet, Buffer.from(await (await fetch(API + '/api/paperwork/template.xlsx', { headers: { authorization: 'Bearer ' + guest.token } })).arrayBuffer()));
  fs.writeFileSync('/tmp/e2e/page.html', '<script>alert(1)</script>');

  for (const [name, vp] of [['desk', { width: 1366, height: 900 }], ['phone', { width: 390, height: 800 }]]) {
    const ctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    await ctx.addInitScript((t) => window.localStorage.setItem('tms_token', t), guest.token);
    const p = await ctx.newPage();
    p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|415|413/.test(m.text())) errs.push(name + ' console: ' + m.text().slice(0, 200)); });
    p.on('pageerror', e => errs.push(name + ' PAGEERROR ' + String(e).slice(0, 300)));
    p.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
    p.on('dialog', d => d.accept(d.type() === 'prompt' ? (d.defaultValue() || 'Not noted on the delivery receipt') : undefined));
    const shot = n => p.screenshot({ path: `/tmp/shots/pw-${name}-${n}.png`, fullPage: true });
    const wide = async n => { const w = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth); if (w > 1) errs.push(`${name} ${n}: page scrolls sideways by ${w}px`); };

    if (name === 'desk') {
      // the Paperwork screen: upload the template as it is
      await p.goto('http://localhost:3000/paperwork', { waitUntil: 'networkidle' });
      await p.getByRole('heading', { name: 'Paperwork and extra charges' }).waitFor();
      await shot('0-empty'); await wide('paperwork empty');
      await p.locator('.dropzone input[type=file]').setInputFiles(sheet);
      await p.getByText('The file is clean').waitFor();
      await shot('1-checked');
      await p.getByRole('button', { name: 'Save these to the orders' }).click();
      await p.getByText('Saved. Paperwork details for').waitFor();
      await p.getByRole('button', { name: 'Approve all' }).waitFor();
      await shot('2-loaded'); await wide('paperwork loaded');
      await p.getByRole('button', { name: 'Approve', exact: true }).first().click();
      await p.getByText('Approved:').first().waitFor();
      // the order panel
      await p.goto('http://localhost:3000/orders', { waitUntil: 'networkidle' });
      await p.locator('input[type=search], input[placeholder*="earch"]').first().fill(order.number);
      await p.getByText(order.number).first().click();
      const d = p.locator('[data-paperwork]');
      await d.waitFor();
      await d.locator('select').first().selectOption('lumper');
      await d.getByLabel(/^Amount, \$/).fill('185');
      await d.getByPlaceholder('Receipt number, times in and out, who agreed it').fill('Receipt 20417');
      await d.getByRole('button', { name: /Add and approve/ }).click();
      await d.getByText('Lumper fee').first().waitFor();
      await d.locator('.dropzone input[type=file]').setInputFiles([pdf, png]);
      await d.getByText('signed-delivery-receipt.pdf').waitFor();
      await d.getByText('crushed-pallet.png').waitFor();
      await d.locator('.dropzone input[type=file]').setInputFiles('/tmp/e2e/page.html');
      await p.getByText('is not a kind of file that can be stored').waitFor();
      await d.getByRole('button', { name: 'Private' }).first().click();
      await d.getByRole('button', { name: 'Shared' }).waitFor();
      await d.getByLabel('Bill of lading number').fill('BOL-48213');
      await d.getByLabel('Pieces shipped').fill('22');
      await d.getByLabel('Pieces received').fill('21');
      await d.getByLabel('Received by').fill('M. Alvarez');
      await d.getByRole('button', { name: 'Save details' }).click();
      await d.getByText('Last saved').waitFor();
      await p.getByRole('button', { name: 'Invoice now' }).click();
      await p.getByText(/Invoice INV/).first().waitFor();
      await p.locator('.drawer .db').evaluate(el => el.scrollTo(0, 0));
      await p.waitForTimeout(500);
      await p.screenshot({ path: '/tmp/shots/pw-desk-3-order.png' });
      const el = await p.locator('.drawer .db');
      const h = await el.evaluate(e => e.scrollHeight);
      await p.setViewportSize({ width: 1366, height: Math.min(h + 120, 3400) });
      await p.waitForTimeout(400);
      await p.screenshot({ path: '/tmp/shots/pw-desk-4-order-full.png' });
      await p.setViewportSize(vp);
      const lines = await p.locator('.drawer').innerText();
      if (!lines.includes('Lumper fee')) errs.push('the lumper fee is not on the invoice in the order panel');
    }
    // the customer's side, through a "view as" key for the order's customer
    const key = (await call('/api/portal-admin/links', { customer_id: order.customer_id })).key;
    const cctx = await b.newContext({ viewport: vp, deviceScaleFactor: 1 });
    await cctx.addInitScript((t) => window.localStorage.setItem('tms_token', t), key);
    const q = await cctx.newPage();
    q.on('pageerror', e => errs.push(name + ' customer PAGEERROR ' + String(e).slice(0, 300)));
    q.on('response', r => { if (r.status() >= 500) errs.push('HTTP ' + r.status() + ' ' + r.url()); });
    q.on('dialog', d => d.accept());
    await q.goto(`http://localhost:3000/portal/shipments/${order.id}`, { waitUntil: 'networkidle' });
    const s = q.locator('[data-shipment-documents]');
    await s.waitFor();
    const text = await s.innerText();
    const sharedCount = ['signed-delivery-receipt.pdf', 'crushed-pallet.png'].filter(n => text.includes(n)).length;
    if (sharedCount !== 1) errs.push(`${name}: the customer should see exactly the one shared file, sees ${sharedCount}`);
    if (!text.includes('BOL-48213')) errs.push(name + ': the customer does not see the bill of lading number');
    if (!(await q.locator('body').innerText()).includes('Lumper fee')) errs.push(name + ': the customer does not see the lumper fee on its invoice');
    fs.writeFileSync(`/tmp/e2e/packing-list-${name}.csv`, `pallet,cartons\n1,40\n2,${name.length}\n`);
    await s.locator('select').first().selectOption('packing_list');
    await s.locator('.dropzone input[type=file]').setInputFiles(`/tmp/e2e/packing-list-${name}.csv`);
    await s.getByText('Your file is stored with this shipment').waitFor();
    await s.getByText(`packing-list-${name}.csv`).waitFor();
    const [dl] = await Promise.all([q.waitForEvent('download'), s.getByRole('button', { name: `Download packing-list-${name}.csv` }).click()]);
    if (dl.suggestedFilename() !== `packing-list-${name}.csv`) errs.push(name + ': download name ' + dl.suggestedFilename());
    if (name === 'desk') {
      await s.getByText('File a claim').click();
      await s.getByLabel(/Amount you are claiming/).fill('640');
      await s.getByLabel('What happened').fill('One carton short, noted by the receiver on the delivery receipt');
      await s.getByRole('button', { name: 'File claim' }).click();
      await s.getByText(/Claim CLM\d+ is filed/).waitFor();
    }
    await q.waitForTimeout(600);
    await q.screenshot({ path: `/tmp/shots/pw-${name}-5-customer.png`, fullPage: true });
    const w = await q.evaluate(() => document.documentElement.scrollWidth - window.innerWidth); if (w > 1) errs.push(`${name} customer shipment: page scrolls sideways by ${w}px`);
    await cctx.close();

    // back in the office: the customer's file and claim have arrived
    await p.goto('http://localhost:3000/paperwork', { waitUntil: 'networkidle' });
    await p.getByText(`packing-list-${name}.csv`).waitFor();
    await p.getByText('From customer').first().waitFor();
    if (name === 'desk') {
      await p.getByText(/CLM\d+ · Shortage|CLM\d+ · Damage/).first().waitFor();
      // approving asks for the amount inside the card (no pop-up box), filled in with what the customer claimed
      const card = p.locator('.panel.flat', { hasText: /CLM\d+/ });
      await card.getByRole('button', { name: 'Approve', exact: true }).click();
      await card.getByRole('button', { name: 'Approve claim' }).click();
      await p.getByRole('button', { name: 'Mark paid' }).waitFor();
    }
    await p.waitForTimeout(500);
    await shot('6-office'); await wide('paperwork office');
    await ctx.close();
  }
  console.log(errs.length ? errs.join('\n') : 'no errors');
  await b.close();
})().catch(e => { console.log('SCRIPT FAIL', String(e).slice(0, 800)); process.exit(1); });
