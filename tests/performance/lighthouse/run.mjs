// Lighthouse, mobile profile (the CLI default: Moto G emulation, simulated slow 4G, 4x CPU slowdown),
// against the production build of the home, listing and product pages (PRD 14.1, NFR-PERF-005/006).
// Three runs per page, medians reported. Lighthouse cannot measure INP: that is inp/measure.mjs.
// Usage: node lighthouse/run.mjs --base URL --category SLUG --product SLUG --out DIR --raw DIR
import { execFileSync } from 'node:child_process';
import { gzipSync } from 'node:zlib';
import { mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const args = Object.fromEntries(
  process.argv.slice(2).reduce((pairs, v, i, all) => (i % 2 ? pairs : [...pairs, [v.replace(/^--/, ''), all[i + 1]]]), []),
);
const RUNS = Number(args.runs || 3);
const pages = {
  home: '/',
  listing: `/c/${args.category}`,
  product: `/p/${args.product}`,
};
const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
mkdirSync(args.out, { recursive: true });
mkdirSync(args.raw, { recursive: true });

function lighthouse(url, file) {
  const bin = join(here, '..', 'node_modules', '.bin', 'lighthouse');
  const flags = ['--output=json', `--output-path=${file}`, '--quiet', '--only-categories=performance,accessibility',
    '--chrome-flags=--headless=new --no-sandbox --disable-gpu'];
  for (let attempt = 1; ; attempt += 1) { // a browser start-up on a busy machine can fail: retry twice
    try {
      execFileSync(bin, [url, ...flags], { stdio: ['ignore', 'ignore', 'inherit'] });
      return;
    } catch (error) {
      if (attempt >= 3) throw error;
    }
  }
}

function once(name, path, run) {
  const file = join(args.raw, `lh-${name}-run${run}.json`);
  lighthouse(`${args.base}${path}`, file);
  const report = JSON.parse(readFileSync(file, 'utf8'));
  const a = report.audits;
  const sample = {
    run,
    performance: report.categories.performance.score * 100,
    accessibility: report.categories.accessibility.score * 100,
    lcp_ms: a['largest-contentful-paint'].numericValue,
    cls: a['cumulative-layout-shift'].numericValue,
    tbt_ms: a['total-blocking-time'].numericValue,
    fcp_ms: a['first-contentful-paint'].numericValue,
    speed_index_ms: a['speed-index'].numericValue,
    benchmark_index: report.environment.benchmarkIndex,
    lighthouse_version: report.lighthouseVersion,
    form_factor: report.configSettings.formFactor,
    throttling_method: report.configSettings.throttlingMethod,
    runtime_errors: report.runtimeError ? report.runtimeError.code : null,
  };
  writeFileSync(`${file}.gz`, gzipSync(readFileSync(file)));
  rmSync(file);
  return sample;
}

const summary = { tool: 'lighthouse', base: args.base, runs: RUNS, pages: {} };
for (const [name, path] of Object.entries(pages)) {
  const samples = [];
  for (let run = 1; run <= RUNS; run += 1) samples.push(once(name, path, run));
  const keys = ['performance', 'accessibility', 'lcp_ms', 'cls', 'tbt_ms', 'fcp_ms', 'speed_index_ms'];
  summary.pages[name] = { path, samples, median: Object.fromEntries(keys.map((k) => [k, median(samples.map((s) => s[k]))])) };
}
writeFileSync(join(args.out, 'lighthouse-summary.json'), JSON.stringify(summary, null, 1));
for (const [name, p] of Object.entries(summary.pages)) console.log(name, JSON.stringify(p.median));
