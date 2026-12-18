// The six workload operations of PRD 14.1. Every request carries `op`, `group` and `phase` tags;
// `group` maps to the NFR: list (PERF-001), detail (PERF-002), cart (PERF-003).
import http from 'k6/http';
import { Counter, Rate } from 'k6/metrics';
import { API, phase, pick } from './config.js';
import { writeHeaders } from './session.js';

export const serverErrors = new Rate('server_errors'); // 5xx and timeouts (NFR-PERF-004)
export const rejections = new Counter('business_rejections'); // expected 4xx answers

const TIMEOUT = '30s';
const ADDRESS = {
  full_name: 'Perf Customer',
  line1: '1 Synthetic Way',
  city: 'Testville',
  region: 'CA',
  postal_code: '94000',
  country_code: 'US',
};

export function record(response, op, group) {
  const tags = { op, group, phase: phase() };
  serverErrors.add(response.status >= 500 || response.status === 0, tags);
  if (response.status >= 400 && response.status < 500) rejections.add(1, tags);
  if (__ENV.DEBUG_ERRORS === '1' && response.status >= 400) {
    console.error(`${op} ${response.status} ${JSON.stringify(response.request.headers)} ${String(response.body).slice(0, 60)}`);
  }
  return response;
}

function get(path, op, group) {
  const tags = { op, group, phase: phase() };
  return record(http.get(`${API}${path}`, { tags, timeout: TIMEOUT }), op, group);
}

export const listing = (data, random) =>
  get(`/products?${pick(random, data.listings)}`, 'listing', 'list');
export const search = (data, random) => get(`/search?${pick(random, data.searches)}`, 'search', 'list');
export const detail = (data, random) =>
  get(`/products/${pick(random, data.products).slug}`, 'detail', 'detail');

// The comparison page loads each product of the group in parallel (frontend compare/page.tsx).
export function compare(data, random) {
  const tags = { op: 'compare', group: 'detail', phase: phase() };
  const requests = pick(random, data.compare_groups).map((slug) => [
    'GET',
    `${API}/products/${slug}`,
    null,
    { tags, timeout: TIMEOUT },
  ]);
  return http.batch(requests).map((r) => record(r, 'compare', 'detail'));
}

function mutate(state, method, path, body, op, headers = {}) {
  const tags = { op, group: 'cart', phase: phase() };
  const params = { tags, timeout: TIMEOUT, headers: writeHeaders(state.csrf, headers) };
  const payload = body === null ? null : JSON.stringify(body);
  const response = record(http.request(method, `${API}${path}`, payload, params), op, 'cart');
  if (response.status === 401) state.csrf = null; // the session expired: sign in again
  return response;
}

function remember(state, response) {
  if (response.status === 200) state.cart = response.json();
  return response;
}

// Cart operations: view, add a product, change a quantity.
export function cart(state, data, random) {
  const lines = state.cart ? state.cart.lines : [];
  const roll = random();
  if (lines.length === 0 || roll < 0.4) {
    const product = pick(random, data.products);
    const body = { quantity: 1 + Math.floor(random() * 2) };
    return remember(state, mutate(state, 'PUT', `/cart/items/${product.id}`, body, 'cart'));
  }
  if (roll < 0.7) {
    return remember(state, get('/cart', 'cart', 'cart'));
  }
  const line = pick(random, lines);
  const body = { quantity: 1 + Math.floor(random() * 3) };
  return remember(
    state,
    mutate(state, 'PUT', `/cart/items/${line.product.product_id}`, body, 'cart'),
  );
}

let sequence = 0;
function idempotencyKey(vu, random) {
  sequence += 1;
  const salt = Math.floor(random() * 1e9).toString(36);
  return `perf-${vu}-${sequence}-${salt}-${Date.now().toString(36)}`.slice(0, 64);
}

// Checkout with a simulated approved payment; an empty cart is filled first (counted as a cart op).
export function checkout(state, data, random, vu) {
  if (!state.cart || state.cart.lines.length === 0) return cart(state, data, random);
  const standard = state.cart.shipping_options.find((o) => o.method === 'standard');
  const body = {
    shipping_address: ADDRESS,
    shipping_method: 'standard',
    payment_outcome: 'approved',
    expected_total_cents: standard.total_cents,
  };
  const key = idempotencyKey(vu, random);
  const response = mutate(state, 'POST', '/orders', body, 'checkout', { 'Idempotency-Key': key });
  if (response.status === 201 || response.status === 409) state.cart = null; // cleared or stale
  return response;
}
