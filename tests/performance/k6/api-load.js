// PE-1 API load test (PRD 14.1): 20 signed-in virtual users, weighted seeded journey, think time
// 1 to 3 s. Warm-up 2 min (excluded), ramp-up 1 min, steady state 10 min, ramp-down 30 s.
// Only the steady state is reported. Run through tests/performance/run.sh.
import { sleep } from 'k6';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import {
  RAMP_DOWN_S, RAMP_UP_S, RUN, STEADY_S, VUS, WARMUP_S, CUSTOMER_OFFSET, vuRandom,
} from './lib/config.js';
import { signIn } from './lib/session.js';
import { drawOperation, thinkTime } from './lib/mix.js';
import * as ops from './lib/ops.js';
import { steadySummary, thresholds } from './lib/summary.js';

const workload = new SharedArray('workload', () => [JSON.parse(open(__ENV.WORKLOAD_FILE))]);

export const options = {
  scenarios: {
    warmup: {
      executor: 'constant-vus', vus: VUS, duration: `${WARMUP_S}s`, gracefulStop: '0s', exec: 'journey',
    },
    measure: {
      executor: 'ramping-vus',
      startTime: `${WARMUP_S}s`,
      startVUs: 0,
      stages: [
        { duration: `${RAMP_UP_S}s`, target: VUS },
        { duration: `${STEADY_S}s`, target: VUS },
        { duration: `${RAMP_DOWN_S}s`, target: 0 },
      ],
      gracefulRampDown: '0s',
      gracefulStop: '5s',
      exec: 'journey',
    },
  },
  thresholds: thresholds(),
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  noCookiesReset: true, // the session cookie must survive across iterations
};

const state = { csrf: null, cart: null };

export function journey() {
  const data = workload[0];
  const random = state.random || (state.random = vuRandom());
  // Customer numbers 1..VUS (+ offset): one account per VU, so checkout accounts are distinct.
  const customer = CUSTOMER_OFFSET + ((exec.vu.idInTest - 1) % VUS) + 1;
  if (!state.csrf) {
    sleep(((customer - 1) % VUS) * 0.4); // stagger sign-ins: Argon2id uses 64 MiB each
    state.csrf = signIn(customer);
    if (!state.csrf) { sleep(1); return; }
  }
  const op = drawOperation(random);
  if (op === 'cart') ops.cart(state, data, random);
  else if (op === 'checkout') ops.checkout(state, data, random, exec.vu.idInTest);
  else ops[op](data, random);
  sleep(thinkTime(random));
}

export function handleSummary(data) {
  const summary = steadySummary(data, {
    test: 'api-load', run: RUN, vus: VUS, warmup_s: WARMUP_S, ramp_up_s: RAMP_UP_S,
    steady_s: STEADY_S, ramp_down_s: RAMP_DOWN_S, smoke: __ENV.SMOKE === '1',
  });
  return { [`/out/api-load-run${RUN}.json`]: JSON.stringify(summary, null, 1) };
}
