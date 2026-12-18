// Threshold declarations (they also make k6 compute the tagged sub-metrics) and the JSON summary
// of the steady state. Only requests tagged `phase:steady` are reported (PRD 14.1).
export const GROUPS = { list: 300, detail: 200, cart: 500 }; // NFR-PERF-001 to 003: p95 in ms
export const OPS = ['listing', 'search', 'detail', 'compare', 'cart', 'checkout'];
const STATUSES = [200, 201, 401, 403, 404, 409, 422, 429, 500, 502, 503, 504, 0];

const sub = (metric, tags) =>
  `${metric}{${Object.entries(tags).map(([k, v]) => `${k}:${v}`).join(',')}}`;
const steady = { phase: 'steady' };

export function thresholds() {
  const t = { [sub('server_errors', steady)]: ['rate<0.01'] }; // NFR-PERF-004
  for (const [group, limit] of Object.entries(GROUPS)) {
    t[sub('http_req_duration', { ...steady, group })] = [`p(95)<${limit}`];
    t[sub('server_errors', { ...steady, group })] = ['rate>=0'];
    t[sub('http_reqs', { ...steady, group })] = ['count>=0'];
  }
  for (const op of OPS) {
    t[sub('http_req_duration', { ...steady, op })] = ['p(95)>=0'];
    t[sub('http_reqs', { ...steady, op })] = ['count>=0'];
    for (const status of STATUSES) t[sub('http_reqs', { ...steady, op, status })] = ['count>=0'];
  }
  return t;
}

const count = (data, tags) =>
  (data.metrics[sub('http_reqs', { ...steady, ...tags })] || { values: { count: 0 } }).values.count;

function durations(data, tags) {
  const m = data.metrics[sub('http_req_duration', { ...steady, ...tags })];
  if (!m) return null;
  const v = m.values;
  const n = count(data, tags);
  return { count: n, p50: v.med, p90: v['p(90)'], p95: v['p(95)'], p99: v['p(99)'], max: v.max, avg: v.avg };
}

export function steadySummary(data, extra) {
  const errors = data.metrics[sub('server_errors', steady)];
  const total = OPS.reduce((s, op) => s + ((durations(data, { op }) || {}).count || 0), 0);
  const result = { ...extra, groups: {}, ops: {}, statuses: {}, request_mix_percent: {} };
  for (const group of Object.keys(GROUPS)) result.groups[group] = durations(data, { group });
  for (const op of OPS) {
    result.ops[op] = durations(data, { op });
    result.statuses[op] = {};
    for (const status of STATUSES) {
      const n = count(data, { op, status });
      if (n) result.statuses[op][status] = n;
    }
    result.request_mix_percent[op] = total ? ((result.ops[op] || {}).count || 0) * 100 / total : 0;
  }
  result.steady_requests = total;
  result.server_error_rate = errors ? errors.values.rate : null;
  result.business_rejections = (data.metrics.business_rejections || { values: { count: 0 } }).values.count;
  result.thresholds_passed = Object.values(data.metrics).every(
    (m) => !m.thresholds || Object.values(m.thresholds).every((t) => t.ok),
  );
  return result;
}
