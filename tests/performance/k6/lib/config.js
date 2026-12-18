// Shared configuration, the seeded generator and the run phases (PRD 14.1).
import exec from 'k6/execution';

export const BASE_URL = __ENV.BASE_URL || 'http://backend:8000';
export const API = `${BASE_URL}/api/v1`;
export const SEED = parseInt(__ENV.SEED || '20261201', 10);
export const RUN = parseInt(__ENV.RUN || '1', 10);
export const PASSWORD = __ENV.PERF_CUSTOMER_PASSWORD;
export const CUSTOMER_OFFSET = parseInt(__ENV.CUSTOMER_OFFSET || '0', 10);
export const VUS = parseInt(__ENV.VUS || '20', 10);

// PRD 14.1: warm-up 2 min (excluded), ramp-up 1 min, steady state 10 min, ramp-down 30 s.
// SMOKE=1 shrinks every duration for a functional check; results of a smoke run are never reported.
const smoke = __ENV.SMOKE === '1';
// WARMUP_S, RAMP_UP_S, STEADY_S and RAMP_DOWN_S override a duration (the assistant test uses no ramps).
const seconds = (name, full, short) => parseInt(__ENV[name] || String(smoke ? short : full), 10);
export const WARMUP_S = seconds('WARMUP_S', 120, 10);
export const RAMP_UP_S = seconds('RAMP_UP_S', 60, 5);
export const STEADY_S = seconds('STEADY_S', 600, 20);
export const RAMP_DOWN_S = seconds('RAMP_DOWN_S', 30, 5);

// mulberry32: a small seedable generator (k6 has no seedable Math.random).
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// One generator per VU, seeded from the dataset seed, the run number and the VU number.
export function vuRandom() {
  return rng(SEED * 1000 + RUN * 100 + exec.vu.idInTest);
}

export const pick = (random, list) => list[Math.floor(random() * list.length)];
export const between = (random, low, high) => low + random() * (high - low);

// Which part of the run the current instant belongs to; only `steady` is reported.
export function phase() {
  const t = exec.instance.currentTestRunDuration / 1000;
  if (t < WARMUP_S) return 'warmup';
  if (t < WARMUP_S + RAMP_UP_S) return 'ramp';
  if (t < WARMUP_S + RAMP_UP_S + STEADY_S) return 'steady';
  return 'down';
}

export function customerEmail(number) {
  return `customer${String(number).padStart(4, '0')}@example.test`;
}
