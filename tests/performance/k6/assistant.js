// AI assistant with the mock provider (NFR-PERF-007, PRD 14.1 specialized tests): 5 constant virtual
// users for 5 minutes sending the AI evaluation queries (tests/ai/data/eval_queries.json), one
// guest session per VU, one conversation per query, think time 1 to 3 s. A 2 minute warm-up is
// excluded like in the API test. The evaluation set is written for the 530-product demo catalog; on
// the 10,000-product perf dataset some answers are "no match", which does not change the cost model.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { SharedArray } from 'k6/data';
import { Rate } from 'k6/metrics';
import { API, RUN, WARMUP_S, STEADY_S, phase, vuRandom, pick } from './lib/config.js';
import { thinkTime } from './lib/mix.js';
import { writeHeaders } from './lib/session.js';

const queries = new SharedArray('queries', () => JSON.parse(open(__ENV.EVAL_QUERIES_FILE)).queries);
const assistantErrors = new Rate('assistant_errors'); // 5xx, timeouts and 429
const VUS = parseInt(__ENV.AI_VUS || '5', 10);

export const options = {
  scenarios: {
    assistant: {
      executor: 'constant-vus', vus: VUS, duration: `${WARMUP_S + STEADY_S}s`, gracefulStop: '30s',
    },
  },
  thresholds: {
    'http_req_duration{phase:steady,op:assistant}': ['p(95)<1000'],
    'assistant_errors{phase:steady}': ['rate<0.01'],
    'http_reqs{phase:steady,op:assistant}': ['count>=0'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  noCookiesReset: true, // the guest session cookie must survive across iterations
};

const state = { csrf: null };

export default function () {
  const random = state.random || (state.random = vuRandom());
  if (!state.csrf) {
    const guest = http.get(`${API}/auth/csrf`, { tags: { op: 'auth', phase: 'setup' } });
    if (guest.status !== 200) { sleep(1); return; }
    state.csrf = guest.json('csrf_token');
  }
  const query = pick(random, queries);
  let conversation = null;
  for (const turn of query.turns) {
    const body = { message: turn };
    if (conversation) body.conversation_id = conversation;
    const tags = { op: 'assistant', phase: phase() };
    const response = http.post(`${API}/assistant/messages`, JSON.stringify(body), {
      headers: writeHeaders(state.csrf), tags, timeout: '30s',
    });
    assistantErrors.add(response.status >= 500 || response.status === 0 || response.status === 429, tags);
    if (!check(response, { 'assistant answered 200': (r) => r.status === 200 })) break;
    conversation = response.json('conversation_id');
    sleep(thinkTime(random));
  }
}

export function handleSummary(data) {
  const m = data.metrics['http_req_duration{phase:steady,op:assistant}'];
  const v = m ? m.values : {};
  const result = {
    test: 'assistant', run: RUN, vus: VUS, warmup_s: WARMUP_S, steady_s: STEADY_S,
    smoke: __ENV.SMOKE === '1',
    requests: (data.metrics['http_reqs{phase:steady,op:assistant}'] || { values: {} }).values.count,
    p50: v.med, p90: v['p(90)'], p95: v['p(95)'], p99: v['p(99)'], max: v.max, avg: v.avg,
    error_rate: (data.metrics['assistant_errors{phase:steady}'] || { values: {} }).values.rate,
    thresholds_passed: Object.values(data.metrics).every(
      (x) => !x.thresholds || Object.values(x.thresholds).every((t) => t.ok)),
  };
  return { [`/out/assistant-run${RUN}.json`]: JSON.stringify(result, null, 1) };
}
