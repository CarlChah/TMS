// Walks the home screens in a real browser the way each desk would use them, on a desktop and on a phone:
// the one-click switcher, Setup > Home screen, the work list and where its links lead, acting from a list row,
// and the owner choosing a desk for someone on the Team page.
// Needs the API on :8000 and the web app on :3000. Screenshots go to the folder given as the first argument.
const { chromium } = require('playwright');
const out = process.argv[2] || '/tmp/shots';
const base = process.env.WEB || 'http://localhost:3000';
const api = process.env.API || 'http://localhost:8000';
const DESKS = { manager: 'Manager', dispatch: 'Dispatch', planning: 'Planning', service: 'Customer service', billing: 'Billing', fleet: 'Fleet' };
let failed = 0;
const step = async (name, fn) => { try { await fn(); console.log('ok   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ': ' + String(e.message).split('\n')[0]); } };
const must = (ok, why) => { if (!ok) throw new Error(why); };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 950 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(e.message));
  const heading = (page, label) => page.getByRole('heading', { name: label + ' home', exact: true });
  // switch with the button beside the heading, the way a person would
  const switchTo = async (page, label) => {
    await page.locator('.homeswitch .menutrigger').click();
    await page.locator('.homeswitch .menuitem').filter({ hasText: new RegExp('^' + label) }).click();
    await heading(page, label).waitFor();
    await page.getByRole('heading', { name: 'Needs attention' }).waitFor();
  };
  const queue = (page, label) => page.locator('.queueitem').filter({ hasText: label });
  const count = async (page, label) => +(await queue(page, label).locator('.n').innerText());

  await p.goto(base + '/signin');
  await p.getByRole('button', { name: 'Try the demo without an account' }).click();
  await step('a new demo opens on the manager home, with the map', async () => {
    await heading(p, 'Manager').waitFor();
    await p.locator('.maplibregl-canvas').waitFor();
  });
  await step('nothing delivered yet reads "n/a", not a perfect score', async () => {
    const onTime = p.locator('.tile').filter({ hasText: 'On time' }).first();
    await onTime.getByText('n/a').waitFor();
  });
  await step('the note about home screens shows once and stays dismissed', async () => {
    await p.locator('.homehint').getByText('home screen.').waitFor();
    await p.locator('.homehint').getByRole('button', { name: 'Got it' }).click();
    must(!(await p.locator('.homehint').count()), 'the note is still there');
    await p.reload(); await heading(p, 'Manager').waitFor(); await p.waitForTimeout(600);
    must(!(await p.locator('.homehint').count()), 'the note came back after a reload');
  });

  // a day and a half of freight, so every desk has work on its lists
  const token = await p.evaluate(() => localStorage.getItem('tms_token'));
  const auth = { Authorization: 'Bearer ' + token };
  must((await p.request.post(api + '/api/sim/step', { headers: auth, data: { minutes: 2160 }, timeout: 120000 })).ok(), 'could not move the clock');
  await p.reload(); await heading(p, 'Manager').waitFor(); await p.waitForTimeout(2500);

  await step('Setup > Home screen opens the chooser, and picking a desk goes to its home', async () => {
    await p.locator('.menubar').getByRole('button', { name: 'Setup' }).click();
    await p.locator('.menupanel').getByRole('link', { name: 'Home screen' }).click();
    await p.waitForURL('**/homescreen');
    must(await p.locator('.deskcard').count() === 6, 'expected six desks');
    must(await p.locator('.deskcard[aria-pressed=true]').innerText().then((t) => t.startsWith('Manager')), 'the manager card is not marked as yours');
    await p.screenshot({ path: out + '/home-screen-chooser.png' });
    await p.locator('.deskcard').filter({ hasText: /^Fleet/ }).click();
    await heading(p, 'Fleet').waitFor();
  });

  for (const [id, label] of Object.entries(DESKS)) await step(label + ' home, by the one-click switch', async () => {
    await p.goto(base + '/');
    await switchTo(p, label);
    await p.waitForTimeout(id === 'manager' || id === 'dispatch' ? 4000 : 1200);
    if (id !== 'dispatch') must(await p.locator('.homeshortitem').count(), 'no shortcuts');
    if (id !== 'dispatch') must(await p.locator('.homelist').count() >= 3, 'lists are missing');
    must((await p.evaluate(() => document.documentElement.scrollWidth)) <= 1440, 'the page scrolls sideways');
    await p.screenshot({ path: `${out}/home-${id}.png`, fullPage: true });
    // every "needs attention" item leads to a screen that opens
    const hrefs = await p.locator('.queueitem').evaluateAll((els) => els.map((e) => e.getAttribute('href')));
    must(hrefs.length >= 5, 'the work list is short');
    for (const h of hrefs) { const r = await p.request.get(base + h.split('#')[0].split('?')[0]); must(r.ok(), h + ' gave ' + r.status()); }
  });

  await step('the choice is saved to the account, so it survives a reload', async () => {
    await switchTo(p, 'Planning');
    await p.reload(); await heading(p, 'Planning').waitFor();
    const me = await (await p.request.get(api + '/api/auth/me', { headers: auth })).json();
    must(me.user.desk === 'planning', 'the account says ' + me.user.desk);
  });
  await step('a list row opens the order', async () => {
    await p.locator('[data-list=waiting] .hometable button.linkish').first().click();
    await p.locator('.drawer').waitFor();
    await p.keyboard.press('Escape');
  });
  await step('planning: "Spot offers open" opens Orders on exactly those offers', async () => {
    const n = await count(p, 'Spot offers open');
    await queue(p, 'Spot offers open').click();
    await p.waitForURL('**/orders?**source=spot**');
    await p.getByRole('button', { name: /spot offers from the load board/ }).waitFor();
    await p.locator('tbody tr').first().waitFor();
    must(await p.locator('tbody tr').count() === n, `the home counted ${n}, the screen lists ${await p.locator('tbody tr').count()}`);
  });
  await step('customer service: "Promised by tonight" opens Orders on exactly those orders', async () => {
    await p.goto(base + '/'); await switchTo(p, 'Customer service');
    const n = await count(p, 'Promised by tonight');
    must(n > 0, 'nothing is due today in the sample');
    await queue(p, 'Promised by tonight').click();
    await p.waitForURL('**/orders?**due=today**');
    const chip = p.getByRole('button', { name: /promised by the end of today/ });
    await chip.waitFor(); await p.locator('tbody tr').first().waitFor();
    must(await p.locator('tbody tr').count() === n, `the home counted ${n}, the screen lists ${await p.locator('tbody tr').count()}`);
    await chip.click();  // the chip clears the filter
    await p.waitForFunction((k) => document.querySelectorAll('tbody tr').length > k, n);
  });
  await step('billing: "Mark paid" on a row takes the invoice off the list', async () => {
    await p.goto(base + '/'); await switchTo(p, 'Billing');
    const before = await count(p, 'Invoices unpaid');
    must(before > 0, 'no unpaid invoice in the sample');
    const row = p.locator('[data-list=unpaid] tbody tr').first();
    const number = await row.locator('td').first().innerText();
    await row.getByRole('button', { name: 'Mark paid' }).click();
    await p.locator('.toast').filter({ hasText: number + ' marked paid' }).waitFor();
    await p.waitForFunction(([label, n]) => [...document.querySelectorAll('.queueitem')].some((e) => e.textContent.includes(label) && e.querySelector('.n').textContent === String(n)), ['Invoices unpaid', before - 1]);
    must(!(await p.locator('[data-list=unpaid] tbody tr').filter({ hasText: number }).count()), number + ' is still listed');
  });
  await step('billing: "Invoices unpaid" opens Finance on the invoices tab', async () => {
    await queue(p, 'Invoices unpaid').click();
    await p.waitForURL('**/finance?tab=invoices');
    await p.locator('table').getByText(/^INV\d+/).first().waitFor();
  });
  await step('manager: "Alerts to decide" lands on the alerts panel of the control tower', async () => {
    await p.goto(base + '/'); await switchTo(p, 'Manager');
    await queue(p, 'Alerts to decide').click();
    await p.waitForURL('**/tower#alerts');
    await p.getByRole('heading', { name: 'Control tower' }).waitFor();
    await p.locator('#alerts').waitFor(); await p.waitForTimeout(800);
    must(await p.locator('#alerts').evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.top < window.innerHeight; }), 'the alerts panel is not on screen');
  });
  await step('the menu still lists Home and the control tower', async () => {
    await p.locator('.menubar').getByRole('button', { name: /^Operations/ }).click();
    await p.locator('.menupanel').getByRole('link', { name: /^Home/ }).first().waitFor();
    await p.locator('.menupanel').getByRole('link', { name: /^Control tower/ }).waitFor();
    await p.keyboard.press('Escape');
  });

  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, storageState: await ctx.storageState() });
  const m = await phone.newPage();
  m.on('pageerror', (e) => errors.push(e.message));
  for (const label of Object.values(DESKS)) await step(label + ' home fits a phone', async () => {
    await m.goto(base + '/'); await switchTo(m, label); await m.waitForTimeout(1200);
    const w = await m.evaluate(() => document.documentElement.scrollWidth);
    must(w <= 392, 'page is ' + w + 'px wide');
  });
  await step('on a phone a long list becomes cards, with its button in reach', async () => {
    await m.goto(base + '/'); await switchTo(m, 'Billing');
    const list = m.locator('[data-list=unpaid]');
    await list.locator('tbody tr').first().waitFor();
    must(!(await list.locator('thead').isVisible()), 'the table header is still showing');
    must(await list.locator('.scroll').evaluate((e) => e.scrollWidth <= e.clientWidth + 1), 'the list scrolls sideways');
    const box = await list.getByRole('button', { name: 'Mark paid' }).first().boundingBox();
    must(box && box.x + box.width <= 390, 'the button is off the screen');
    await list.screenshot({ path: out + '/home-billing-phone.png' });
  });
  await phone.close();

  // a real account: the owner picks a desk for a new person and for someone already on the team
  const owner = await (await p.request.post(api + '/api/auth/signup', { data: { email: `owner${Date.now()}@example.com`, password: 'a long password', name: 'Olive Owner', company: 'Sample Carrier Co' } })).json();
  const team = await browser.newContext({ viewport: { width: 1440, height: 950 }, deviceScaleFactor: 2 });
  await team.addInitScript((t) => localStorage.setItem('tms_token', t), owner.token);
  const t = await team.newPage();
  t.on('pageerror', (e) => errors.push(e.message));
  let link = '';
  await step('a new account opens on the manager home', async () => {
    await t.goto(base + '/'); await heading(t, 'Manager').waitFor();
  });
  await step('Team: the owner invites someone onto the billing desk', async () => {
    await t.goto(base + '/team'); await t.getByText('Give someone access').waitFor();
    await t.getByLabel('Their desk').selectOption('billing');
    await t.getByRole('button', { name: 'Make an invite link' }).click();
    await t.getByText('Billing desk').first().waitFor();
    link = await t.locator('.linkbox code').innerText();
    must(link, 'no invite link is shown');
    await t.screenshot({ path: out + '/team-desk.png' });
  });
  await step('the invited person is told their desk and lands on its home', async () => {
    const fresh = await browser.newContext({ viewport: { width: 1440, height: 950 } });
    const j = await fresh.newPage();
    await j.goto(base + new URL(link).pathname + new URL(link).search);
    await j.getByText('on the billing desk').waitFor();
    await j.getByLabel('Your name').fill('Cal Clerk');
    await j.getByLabel('Email').fill(`clerk${Date.now()}@example.com`);
    await j.getByLabel('Password').fill('a long password');
    await j.getByRole('button', { name: 'Join', exact: true }).click();
    await heading(j, 'Billing').waitFor();
    await fresh.close();
  });
  await step('Team: the owner moves that person to another desk', async () => {
    await t.reload(); await t.getByLabel('Desk for Cal Clerk').waitFor();
    must(await t.getByLabel('Desk for Cal Clerk').inputValue() === 'billing', 'the team list does not show the billing desk');
    await t.getByLabel('Desk for Cal Clerk').selectOption('service');
    await t.locator('.toast').filter({ hasText: 'Cal Clerk now opens on the customer service home screen' }).waitFor();
  });
  await step('Team: changing your own desk changes your own home', async () => {
    await t.getByLabel('Desk for Olive Owner').selectOption('fleet');
    await t.locator('.toast').filter({ hasText: 'You now open on the fleet home screen' }).waitFor();
    await t.goto(base + '/'); await heading(t, 'Fleet').waitFor();
  });

  if (errors.length) { failed++; console.log('FAIL page errors: ' + errors.slice(0, 3).join(' | ')); }
  await browser.close();
  console.log(failed ? failed + ' failed' : 'all passed');
  process.exit(failed ? 1 : 0);
})();
