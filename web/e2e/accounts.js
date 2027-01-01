// Click-through of accounts against a running stack (API on :8000, web on :3000).
// Run from web/: node e2e/accounts.js
const { chromium } = require('playwright');
const SHOTS = process.env.SHOTS || require('os').tmpdir();
(async () => {
  const b = await chromium.launch();
  const errs = [], log = (...a) => console.log(...a);
  const watch = (p, who) => {
    p.on('console', m => { if (m.type() === 'error' && !/401|403|Failed to load resource/.test(m.text())) errs.push(who + ' console: ' + m.text().slice(0, 200)); });
    p.on('pageerror', e => errs.push(who + ' PAGEERROR ' + String(e).slice(0, 300)));
    p.on('response', r => { if (r.status() >= 500) errs.push(who + ' HTTP ' + r.status() + ' ' + r.url()); });
    p.on('dialog', d => d.accept());
  };
  const step = async (name, fn) => { try { await fn(); log('ok   ', name); } catch (e) { log('FAIL ', name, '::', String(e.message).split('\n')[0].slice(0, 260)); errs.push('step ' + name); } };
  const stamp = Date.now();
  const ctxA = await b.newContext({ viewport: { width: 1440, height: 900 } });
  const a = await ctxA.newPage(); watch(a, 'A');
  const U = 'http://localhost:3000';

  await step('a signed-out visitor is sent to sign-in', async () => {
    await a.goto(U + '/orders', { waitUntil: 'networkidle' });
    await a.waitForURL(/\/signin\?next=%2Forders/);
    await a.getByRole('button', { name: 'Try the demo without an account' }).waitFor();
    await a.screenshot({ path: SHOTS + '/signin.png' });
  });
  await step('try the demo: a private sample carrier with moving trucks', async () => {
    await a.getByRole('button', { name: 'Try the demo without an account' }).click();
    await a.waitForURL(U + '/');
    await a.getByText('Guest demo').waitFor();
    await a.getByText('Live', { exact: true }).waitFor({ timeout: 15000 });
    await a.waitForTimeout(4000);
    await a.screenshot({ path: SHOTS + '/guest-home.png' });
  });
  let clockAsGuest = '';
  await step('save the guest demo to an account', async () => {
    await a.getByRole('button', { name: 'Pause' }).click();
    await a.getByRole('button', { name: 'Run', exact: true }).waitFor();
    await a.getByRole('button', { name: '+6 h' }).click();
    await a.waitForFunction(() => /1\d:\d\d/.test(document.querySelector('.clock')?.textContent || ''), null, { timeout: 30000 });
    clockAsGuest = (await a.locator('.clock').textContent()).trim();
    await a.getByRole('link', { name: 'Save to an account' }).click();
    await a.waitForURL(/\/signin/);
    await a.getByLabel('Your name').fill('Ada Lovelace');
    await a.getByLabel('Company').fill('Acme Trucking');
    await a.getByLabel('Email').fill(`ada${stamp}@example.com`);
    await a.getByLabel('Password').fill('correct horse battery');
    await a.screenshot({ path: SHOTS + '/create.png' });
    await a.getByRole('button', { name: 'Save this demo to an account' }).click();
    await a.waitForURL(U + '/');
    await a.getByText('Acme Trucking').waitFor();
    await a.waitForFunction(() => /\d\d:\d\d/.test(document.querySelector('.clock')?.textContent || ''));
    const now = (await a.locator('.clock').textContent()).trim();
    if (now !== clockAsGuest) throw new Error(`clock moved or reset: ${clockAsGuest} -> ${now}`);
  });
  await step('sign out, a wrong password is refused, the right one brings the data back', async () => {
    await a.getByRole('button', { name: 'Sign out' }).click();
    await a.waitForURL(/\/signin/);
    await a.getByLabel('Email').fill(`ada${stamp}@example.com`);
    await a.getByLabel('Password').fill('this is not right');
    await a.getByRole('button', { name: 'Sign in' }).last().click();
    await a.getByText('do not match an account').waitFor();
    await a.getByLabel('Password').fill('correct horse battery');
    await a.getByRole('button', { name: 'Sign in' }).last().click();
    await a.waitForURL(U + '/');
    await a.waitForFunction(() => /\d\d:\d\d/.test(document.querySelector('.clock')?.textContent || ''));
    const now = (await a.locator('.clock').textContent()).trim();
    if (now !== clockAsGuest) throw new Error(`data not kept: ${clockAsGuest} -> ${now}`);
  });
  let invite = '', drvLink = '';
  await step('team page: invite a dispatcher and make a driver view-as link', async () => {
    await a.getByRole('link', { name: 'Team' }).click();
    await a.getByRole('heading', { name: 'Team and access' }).waitFor();
    await a.getByRole('button', { name: 'Make an invite link' }).click();
    invite = await a.locator('.linkbox code').innerText();
    if (!/\/join\?code=/.test(invite)) throw new Error('no invite link: ' + invite);
    await a.locator('label.field select').first().selectOption('driver');
    await a.locator('label.field select').nth(1).selectOption({ index: 3 });
    await a.getByRole('button', { name: 'Make a 24-hour view-as link' }).click();
    await a.waitForFunction(() => /\/enter\?token=/.test(document.querySelector('.linkbox code')?.textContent || ''));
    drvLink = await a.locator('.linkbox code').innerText();
    await a.screenshot({ path: SHOTS + '/team.png', fullPage: true });
  });
  await step('the invited dispatcher joins and sees the same company', async () => {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
    const d = await ctx.newPage(); watch(d, 'D');
    await d.goto(invite, { waitUntil: 'networkidle' });
    await d.getByRole('heading', { name: 'Join Acme Trucking' }).waitFor();
    await d.screenshot({ path: SHOTS + '/join.png' });
    await d.getByLabel('Your name').fill('Dan Dispatcher');
    await d.getByLabel('Email').fill(`dan${stamp}@example.com`);
    await d.getByLabel('Password').fill('another good password');
    await d.getByRole('button', { name: 'Join' }).click();
    await d.waitForURL(U + '/');
    await d.getByText('Acme Trucking').waitFor();
    await d.waitForFunction(() => /\d\d:\d\d/.test(document.querySelector('.clock')?.textContent || ''));
    const now = (await d.locator('.clock').textContent()).trim();
    if (now !== clockAsGuest) throw new Error('dispatcher sees a different clock');
    await d.goto(U + '/team', { waitUntil: 'networkidle' });
    await d.getByText('Only the account owner can invite people').waitFor();
    await ctx.close();
  });
  await step('the driver link opens the phone view and nothing else', async () => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const d = await ctx.newPage(); watch(d, 'DRV');
    await d.goto(drvLink, { waitUntil: 'networkidle' });
    await d.waitForURL(/\/driver/);
    await d.waitForTimeout(2500);
    await d.screenshot({ path: SHOTS + '/driver-phone.png' });
    const code = await d.evaluate(async () => (await fetch('http://localhost:8000/api/orders', { headers: { Authorization: 'Bearer ' + localStorage.getItem('tms_token_driver') } })).status);
    if (code !== 403) throw new Error('driver could read orders: ' + code);
    await d.goto(U + '/orders', { waitUntil: 'networkidle' });
    await d.waitForURL(/\/driver/);
    await ctx.close();
  });
  await step('a second company is separate from the first', async () => {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
    const p = await ctx.newPage(); watch(p, 'B');
    await p.goto(U + '/signin?mode=create', { waitUntil: 'networkidle' });
    await p.getByLabel('Your name').fill('Bob');
    await p.getByLabel('Company').fill('Bolt Freight');
    await p.getByLabel('Email').fill(`bob${stamp}@example.com`);
    await p.getByLabel('Password').fill('correct horse battery');
    await p.getByRole('button', { name: 'Create account' }).last().click();
    await p.waitForURL(U + '/', { timeout: 20000 });
    await p.getByText('Bolt Freight').waitFor();
    await p.waitForTimeout(1500);
    const clock = (await p.locator('.clock').textContent()).trim();
    if (!/Day 1 of/i.test(clock)) throw new Error('new company did not start on day 1: ' + clock);
    await p.goto(U + '/team', { waitUntil: 'networkidle' });
    await p.getByRole('heading', { name: 'Team and access' }).waitFor();
    if (await p.getByText('Ada Lovelace').count()) throw new Error('company B can see company A people');
    await ctx.close();
  });
  await step('sign-in page on a phone has no sideways scroll', async () => {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
    const p = await ctx.newPage(); watch(p, 'M');
    await p.goto(U + '/signin', { waitUntil: 'networkidle' });
    const over = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    if (over > 1) throw new Error('scrolls sideways by ' + over);
    await p.screenshot({ path: SHOTS + '/signin-phone.png', fullPage: true });
    await ctx.close();
  });
  await b.close();
  log(errs.length ? 'PROBLEMS\n' + errs.join('\n') : 'no errors');
  process.exit(errs.length ? 1 : 0);
})();
