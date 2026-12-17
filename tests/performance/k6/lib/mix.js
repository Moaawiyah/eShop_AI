// The weighted operation mix of PRD 14.1, in shares of REQUESTS. An operation that sends several
// requests (compare: 2 to 4, mean 3) is drawn less often so its share of requests stays as listed.
import { between, pick } from './config.js';

export const SHARES = [
  { op: 'listing', share: 35, requestsPerOp: 1 },
  { op: 'search', share: 25, requestsPerOp: 1 },
  { op: 'detail', share: 20, requestsPerOp: 1 },
  { op: 'cart', share: 10, requestsPerOp: 1 },
  { op: 'checkout', share: 5, requestsPerOp: 1 },
  { op: 'compare', share: 5, requestsPerOp: 3 },
];
const WEIGHTS = SHARES.map((s) => ({ op: s.op, weight: s.share / s.requestsPerOp }));
const TOTAL = WEIGHTS.reduce((sum, w) => sum + w.weight, 0);

export function drawOperation(random) {
  let roll = random() * TOTAL;
  for (const w of WEIGHTS) {
    roll -= w.weight;
    if (roll < 0) return w.op;
  }
  return WEIGHTS[0].op;
}

// Think time: uniform 1 to 3 seconds, drawn from the VU's seeded generator.
export const thinkTime = (random) => between(random, 1, 3);
export { pick };
