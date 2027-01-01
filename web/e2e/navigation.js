// Drives the top menu, the phone menu, search and the attention list in a real browser.
// Needs the API on :8000 and the web app on :3000. Screenshots go to the folder given as the first argument.
const { chromium } = require('playwright');
const out = process.argv[2] || '/tmp/shots';
const base = process.env.WEB || 'http://localhost:3000';
let failed = 0;
const step = async (name, fn) => { try { await fn(); console.log('ok   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ': ' + String(e.message).split('\n')[0]); } };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(e.message));
  await p.goto(base + '/signin');
  await p.getByRole('button', { name: 'Try the demo without an account' }).click();
  await p.getByRole('heading', { name: 'Manager home' }).waitFor(); // a new demo opens on the manager's home screen
  await p.getByRole('button', { name: '+6 h' }).click();
  await p.waitForTimeout(4000);

  await step('every screen opens from its dropdown', async () => {
    const menus = { Operations: ['Dispatch board', 'Orders', 'LTL network', 'Control tower', 'Home'], Planning: ['Planning', 'What-if lab'], 'Fleet and customers': ['Fleet and drivers', 'Customers'],
      'Billing and reports': ['Paperwork', 'Finance and emissions', 'Service'], Setup: ['Your data', 'Home screen', 'How it works'] };
    for (const [menu, items] of Object.entries(menus)) for (const item of items) {
      await p.locator('.menubar').getByRole('button', { name: menu }).click();
      const link = p.locator('.menupanel').getByRole('link', { name: item });
      const href = await link.getAttribute('href');
      await link.click();
      await p.waitForURL((u) => u.pathname === href);
      if (await p.locator('.menupanel').count()) throw new Error('menu stayed open after ' + item);
    }
  });
  await step('a menu closes on Escape and on a click outside', async () => {
    const b = p.locator('.menubar').getByRole('button', { name: 'Planning' });
    await b.click(); await p.locator('.menupanel').waitFor(); await p.keyboard.press('Escape'); await p.locator('.menupanel').waitFor({ state: 'detached' });
    await b.click(); await p.locator('.menupanel').waitFor(); await p.mouse.click(700, 700); await p.locator('.menupanel').waitFor({ state: 'detached' });
    await b.focus(); await p.keyboard.press('Enter'); await p.keyboard.press('ArrowDown'); await p.keyboard.press('ArrowDown'); await p.keyboard.press('Enter');
    await p.waitForURL('**/whatif');
  });
  await step('screenshots of the menu', async () => {
    await p.goto(base + '/tower'); await p.getByRole('heading', { name: 'Needs attention' }).waitFor(); await p.waitForTimeout(2500);
    await p.locator('.menubar').getByRole('button', { name: 'Operations' }).click();
    await p.screenshot({ path: out + '/menu-open.png' });
    await p.keyboard.press('Escape');
    await p.getByRole('button', { name: /Run settings/ }).click();
    await p.screenshot({ path: out + '/run-settings.png' });
    await p.getByLabel('Autopilot').waitFor();
    await p.keyboard.press('Escape');
  });
  await step('search finds a screen, an order and a truck', async () => {
    await p.keyboard.press('Control+k');
    const box = p.getByRole('combobox');
    await box.fill('invoices');
    await p.getByRole('option', { name: /Finance and emissions/ }).waitFor();
    await box.fill('T1');
    await p.locator('.jumplist .eyebrow', { hasText: 'Trucks' }).waitFor();
    await p.screenshot({ path: out + '/search.png' });
    const res = await p.request.get('http://localhost:8000/api/orders?limit=1', { headers: { Authorization: 'Bearer ' + await p.evaluate(() => localStorage.getItem('tms_token')) } });
    const number = (await res.json()).orders[0].number;
    await box.fill(number);
    await p.getByRole('option', { name: new RegExp(number) }).waitFor();
    await p.keyboard.press('Enter');
    await p.locator('.drawer h2', { hasText: number }).waitFor();
    await p.locator('.drawer .dh').getByRole('button', { name: 'Close' }).click();
    await p.keyboard.press('/');
    await p.getByRole('combobox').fill('drivers legal hours');
    await p.keyboard.press('Enter');
    await p.waitForURL('**/fleet');
  });
  await step('the attention list links to the right screens', async () => {
    await p.goto(base + '/tower'); await p.getByRole('heading', { name: 'Needs attention' }).waitFor();
    await p.getByRole('link', { name: /Driver messages unread/ }).click();
    await p.waitForURL('**/fleet?tab=drivers');
    await p.getByRole('tab', { name: /Drivers/, selected: true }).waitFor();
    await p.goBack();
    await p.getByRole('link', { name: /Spot offers open/ }).click();
    await p.waitForURL('**/orders?status=booked&source=spot');
    await p.locator('button.pill.on', { hasText: 'Booked' }).waitFor();
    await p.getByRole('button', { name: /spot offers from the load board/ }).waitFor();
  });
  await step('no old company name on staff, sign-in or learn screens', async () => {
    for (const u of ['/', '/learn', '/data', '/signin']) { await p.goto(base + u); await p.waitForTimeout(1200); if (/harborline/i.test(await p.locator('body').innerText())) throw new Error('old name on ' + u); }
  });

  for (const [name, width, height] of [['tablet', 900, 1100], ['phone', 390, 800]]) await step(name + ': one Menu button reaches every screen, nothing scrolls sideways', async () => {
    await p.setViewportSize({ width, height });
    await p.goto(base + '/tower'); await p.getByRole('heading', { name: 'Needs attention' }).waitFor(); await p.waitForTimeout(1500);
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (wide > 1) throw new Error('page is ' + wide + 'px wider than the screen');
    await p.getByRole('button', { name: /^Menu/ }).click();
    await p.locator('.menusheet').waitFor();
    await p.screenshot({ path: `${out}/${name}-menu.png` });
    if (await p.locator('.menusheet a.menuitem').count() !== 15) throw new Error('expected 15 screens in the menu');
    await p.locator('.menusheet a.menuitem[href="/orders"]').click();
    await p.waitForURL('**/orders'); await p.locator('.menusheet').waitFor({ state: 'detached' });
    await p.screenshot({ path: `${out}/${name}-top.png` });
  });

  if (errors.length) { failed++; console.log('FAIL page errors: ' + errors.slice(0, 3).join(' | ')); }
  await browser.close();
  console.log(failed ? failed + ' step(s) failed' : 'all steps passed');
  process.exit(failed ? 1 : 0);
})();
