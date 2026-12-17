// Checkout concurrency (NFR-REL-001, PRD 14.1): 50 simultaneous purchase attempts, from 50 distinct
// accounts, for one product with exactly 10 units on hand (set by run.sh before this script runs).
// Each attempt is sent twice at the same instant with the SAME Idempotency-Key, so the replay
// path races the first submission. The outcome is verified in the database afterwards
// (tests/performance/tools/verify_checkout.py): this file only prints what each client saw.
import http from 'k6/http';
import { check, sleep } from 'k6';
import exec from 'k6/execution';
import { API, CUSTOMER_OFFSET, RUN } from './lib/config.js';
import { signIn, writeHeaders } from './lib/session.js';

const ATTEMPTS = parseInt(__ENV.ATTEMPTS || '50', 10);
const PRODUCT_ID = parseInt(__ENV.PRODUCT_ID, 10);
const ADDRESS = {
  full_name: 'Perf Customer', line1: '1 Synthetic Way', city: 'Testville', region: 'CA',
  postal_code: '94000', country_code: 'US',
};

export const options = {
  scenarios: {
    attempts: { executor: 'per-vu-iterations', vus: ATTEMPTS, iterations: 1, maxDuration: '5m' },
  },
  thresholds: { checks: ['rate==1'] },
};

export function setup() {
  return { startAt: Date.now() + (ATTEMPTS * 0.5 + 15) * 1000 }; // after the staggered sign-ins
}

export default function (setupData) {
  const vu = exec.vu.idInTest;
  const customer = CUSTOMER_OFFSET + vu;
  sleep((vu - 1) * 0.5); // Argon2id uses 64 MiB per sign-in: do not start 50 at once
  const csrf = signIn(customer);
  if (!check(csrf, { 'signed in': (c) => c !== null })) return;
  const cart = http.put(`${API}/cart/items/${PRODUCT_ID}`, JSON.stringify({ quantity: 1 }), {
    headers: writeHeaders(csrf),
  });
  if (!check(cart, { 'cart set': (r) => r.status === 200 })) return;
  const total = cart.json('shipping_options').find((o) => o.method === 'standard').total_cents;
  const body = JSON.stringify({
    shipping_address: ADDRESS, shipping_method: 'standard', payment_outcome: 'approved',
    expected_total_cents: total,
  });
  const key = `perfconc-${RUN}-${vu}-${setupData.startAt}`.slice(0, 64);
  const request = ['POST', `${API}/orders`, body, { headers: writeHeaders(csrf, { 'Idempotency-Key': key }) }];
  const wait = setupData.startAt - Date.now();
  if (wait > 0) sleep(wait / 1000); // the barrier: every VU fires within milliseconds of the others
  const [first, second] = http.batch([request, request]);
  const outcome = (r) => ({
    status: r.status,
    order_number: r.status === 201 || r.status === 200 ? r.json('order_number') : null,
    code: r.status >= 400 ? r.json('code') : null,
  });
  // VUs share no memory: each one prints its outcome; run.sh keeps the OUTCOME lines of the log.
  const record = { vu, customer, key, total, first: outcome(first), second: outcome(second) };
  console.log(`OUTCOME ${JSON.stringify(record)}`);
}
