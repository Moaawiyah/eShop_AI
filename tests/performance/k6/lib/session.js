// Sign-in of a seeded customer and the CSRF token of the session (ADR-0004).
import http from 'k6/http';
import { check } from 'k6';
import { API, PASSWORD, customerEmail } from './config.js';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

// Returns the CSRF token of a fresh signed-in session, or null when sign-in failed.
export function signIn(customerNumber) {
  const tags = { op: 'auth', group: 'auth', phase: 'setup' };
  const guest = http.get(`${API}/auth/csrf`, { tags });
  if (guest.status !== 200) return null;
  const body = JSON.stringify({ email: customerEmail(customerNumber), password: PASSWORD });
  const headers = { ...JSON_HEADERS, 'X-CSRF-Token': guest.json('csrf_token') };
  const signed = http.post(`${API}/auth/sign-in`, body, { headers, tags });
  if (!check(signed, { 'sign-in 200': (r) => r.status === 200 })) return null;
  const fresh = http.get(`${API}/auth/csrf`, { tags }); // the session id rotated at sign-in
  return fresh.status === 200 ? fresh.json('csrf_token') : null;
}

export function writeHeaders(csrf, extra = {}) {
  return { ...JSON_HEADERS, 'X-CSRF-Token': csrf, ...extra };
}
