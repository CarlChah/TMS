// Opens every desk's home screen in a real browser, on a desktop and a phone, and checks the chooser under Setup.
// Needs the API on :8000 and the web app on :3000. Screenshots go to the folder given as the first argument.
const { chromium } = require('playwright');
const out = process.argv[2] || '/tmp/shots';
const base = process.env.WEB || 'http://localhost:3000';
const DESKS = { manager: 'Manager', dispatch: 'Dispatch', planning: 'Planning', service: 'Customer service', billing: 'Billing', fleet: 'Fleet' };
let failed = 0;
const step = async (name, fn) => { try { await fn(); console.log('ok   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ': ' + String(e.message).split('\n')[0]); } };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 950 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(e.message));
  await p.goto(base + '/signin');
  await p.getByRole('button', { name: 'Try the demo without an account' }).click();
  await step('a new demo opens on the manager home', async () => {
    await p.getByRole('heading', { name: 'Manager home' }).waitFor();
    await p.locator('.maplibregl-canvas').waitFor();
  });
  await p.getByRole('button', { name: '+6 h' }).click();
  await p.waitForTimeout(4000);
  await step('Setup > Home screen opens the chooser', async () => {
    await p.locator('.menubar').getByRole('button', { name: 'Setup' }).click();
    await p.locator('.menupanel').getByRole('link', { name: 'Home screen' }).click();
    await p.waitForURL('**/homescreen');
    if (await p.getByRole('radio').count() !== 6) throw new Error('expected six desks');
    await p.screenshot({ path: out + '/home-screen-chooser.png' });
  });
  for (const [id, label] of Object.entries(DESKS)) await step(label + ' home', async () => {
    await p.goto(base + '/homescreen');
    await p.getByRole('radio', { name: new RegExp('^' + label) }).click();
    await p.getByRole('radio', { name: new RegExp('^' + label), checked: true }).waitFor();
    await p.goto(base + '/');
    await p.getByRole('heading', { name: label + ' home' }).waitFor();
    await p.getByRole('heading', { name: 'Needs attention' }).waitFor();
    await p.waitForTimeout(id === 'manager' || id === 'dispatch' ? 4000 : 1200);
    if (id !== 'dispatch' && !(await p.locator('.homeshortitem').count())) throw new Error('no shortcuts');
    await p.screenshot({ path: `${out}/home-${id}.png` });
    // every "needs attention" item leads to a screen that opens
    const hrefs = await p.locator('.queueitem').evaluateAll((els) => els.map((e) => e.getAttribute('href')));
    for (const h of hrefs.filter((h) => h && h.startsWith('/'))) { const r = await p.request.get(base + h.split('#')[0].split('?')[0]); if (!r.ok()) throw new Error(h + ' gave ' + r.status()); }
  });
  await step('a row opens the order', async () => {
    await p.goto(base + '/homescreen'); await p.getByRole('radio', { name: /^Planning/ }).click(); await p.getByRole('radio', { name: /^Planning/, checked: true }).waitFor();
    await p.goto(base + '/'); await p.locator('.hometable button.linkish').first().click();
    await p.locator('.drawer').waitFor();
  });
  await step('the choice survives a reload', async () => {
    await p.reload(); await p.getByRole('heading', { name: 'Planning home' }).waitFor();
  });
  await step('the control tower is still one click away', async () => {
    await p.goto(base + '/tower'); await p.getByRole('heading', { name: 'Control tower' }).waitFor(); await p.locator('.maplibregl-canvas').waitFor();
  });
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, storageState: await ctx.storageState() });
  const m = await phone.newPage();
  for (const [id, label] of Object.entries(DESKS)) await step(label + ' home fits a phone', async () => {
    await m.goto(base + '/homescreen'); await m.getByRole('radio', { name: new RegExp('^' + label) }).click(); await m.getByRole('radio', { name: new RegExp('^' + label), checked: true }).waitFor();
    await m.goto(base + '/'); await m.getByRole('heading', { name: label + ' home' }).waitFor(); await m.waitForTimeout(1200);
    const w = await m.evaluate(() => document.documentElement.scrollWidth);
    if (w > 392) throw new Error('page is ' + w + 'px wide');
  });
  if (errors.length) { failed++; console.log('FAIL page errors: ' + errors.slice(0, 3).join(' | ')); }
  await browser.close();
  console.log(failed ? failed + ' failed' : 'all passed');
  process.exit(failed ? 1 : 0);
})();
