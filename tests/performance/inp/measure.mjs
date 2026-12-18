// INP (NFR-PERF-005: <= 200 ms) of the home, listing and product pages, measured with real input
// events. Lighthouse cannot report INP in a lab run (it needs interactions), so this script drives
// a mobile-emulated Chromium (Pixel 7 profile, touch input, 4x CPU slowdown and Lighthouse's
// slow-4G network profile through CDP) with scripted taps, key presses and typing, while the
// `web-vitals` library (attribution build, `onINP`, reportAllChanges) records the metric inside
// the page. INP is the value after the last interaction; three fresh runs per page, median
// reported. Total Blocking Time is NOT used as INP. A page where fewer than MIN_INTERACTIONS
// scripted interactions registered is reported as NOT VERIFIED.
// Usage: node inp/measure.mjs --base URL --category SLUG --product SLUG --out DIR
import { chromium, devices } from 'playwright-core';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { steps } from './steps.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const args = Object.fromEntries(
  process.argv.slice(2).reduce((pairs, v, i, all) => (i % 2 ? pairs : [...pairs, [v.replace(/^--/, ''), all[i + 1]]]), []),
);
const RUNS = Number(args.runs || 3);
const CPU_SLOWDOWN = Number(args.cpu || 4);
const MIN_INTERACTIONS = 8;
const pages = { home: '/', listing: `/c/${args.category}`, product: `/p/${args.product}` };
const webVitals = readFileSync(join(here, '..', 'node_modules/web-vitals/dist/web-vitals.attribution.iife.js'), 'utf8');
const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];

async function measure(browser, name, path) {
  const context = await browser.newContext({ ...devices['Pixel 7'] });
  const page = await context.newPage();
  await page.addInitScript(`${webVitals}\nwindow.webVitals = webVitals;`); // `var` stays local to the script
  await page.addInitScript(() => {
    window.__inp = null;
    window.__events = 0;
    window.webVitals.onINP((m) => { window.__inp = { value: m.value, rating: m.rating, a: m.attribution }; }, { reportAllChanges: true });
    new PerformanceObserver((list) => { window.__events += list.getEntries().filter((e) => e.interactionId).length; })
      .observe({ type: 'event', durationThreshold: 16, buffered: true });
  });
  const cdp = await context.newCDPSession(page);
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU_SLOWDOWN });
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { // Lighthouse mobile "slow 4G"
    offline: false, latency: 150, downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8,
  });
  await page.goto(`${args.base}${path}`, { waitUntil: 'load' });
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForTimeout(1500); // hydration finished before the first interaction (lab practice)
  const done = [];
  const skipped = [];
  for (const [label, action] of steps[name](page, args)) {
    try { await action(); done.push(label); } catch { skipped.push(label); }
    await page.waitForTimeout(600); // let the frame after the interaction be presented
  }
  await page.waitForTimeout(1000);
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); // flush the final value
  const result = await page.evaluate(() => ({ inp: window.__inp, registered: window.__events }));
  await context.close();
  const a = (result.inp || {}).a || {};
  return {
    inp_ms: result.inp ? result.inp.value : null, rating: result.inp ? result.inp.rating : null,
    registered_interactions: result.registered, steps_done: done.length, steps_skipped: skipped,
    slowest_target: a.interactionTarget ? a.interactionTarget.slice(0, 80) : null, input_delay_ms: a.inputDelay ?? null,
    processing_ms: a.processingDuration ?? null, presentation_delay_ms: a.presentationDelay ?? null,
  };
}

const browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] });
const summary = {
  tool: 'playwright+web-vitals', web_vitals_version: JSON.parse(readFileSync(join(here, '..', 'node_modules/web-vitals/package.json'), 'utf8')).version,
  browser: browser.version(), device: 'Pixel 7 (touch)', cpu_slowdown: CPU_SLOWDOWN, network: 'slow 4G (1.6 Mbps, 150 ms)', pages: {},
};
for (const [name, path] of Object.entries(pages)) {
  const samples = [];
  for (let run = 1; run <= RUNS; run += 1) samples.push({ run, ...(await measure(browser, name, path)) });
  const valid = samples.filter((s) => s.inp_ms !== null && s.registered_interactions >= MIN_INTERACTIONS);
  summary.pages[name] = {
    path, samples,
    median_inp_ms: valid.length === RUNS ? median(valid.map((s) => s.inp_ms)) : null,
    status: valid.length === RUNS ? 'MEASURED' : 'NOT VERIFIED',
  };
}
await browser.close();
mkdirSync(args.out, { recursive: true });
writeFileSync(join(args.out, 'inp-summary.json'), JSON.stringify(summary, null, 1));
for (const [name, p] of Object.entries(summary.pages)) console.log(name, p.status, p.median_inp_ms, p.samples.map((s) => `${s.inp_ms}/${s.registered_interactions}`).join(' '));
