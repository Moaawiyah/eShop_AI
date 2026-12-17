/**
 * Security response headers (NFR-SEC-008, SHOP-019, SHOP-082).
 *
 * Static headers are set by `next.config.ts` for every route. The
 * Content-Security-Policy is per request: `src/proxy.ts` generates a nonce and
 * sets the policy from `contentSecurityPolicy({ dev, nonce })`; Next.js reads
 * the nonce from the policy and stamps it on its own inline scripts and on the
 * `next-themes` script (via the ThemeProvider `nonce` prop).
 * `upgrade-insecure-requests` and HSTS are deliberately absent: there is no
 * TLS locally, and both belong to the TLS-terminating edge (a later stage).
 */

export type SecurityHeader = { key: string; value: string };

export function contentSecurityPolicy({
  dev,
  nonce,
}: {
  dev: boolean;
  nonce: string;
}): string {
  // Production: only scripts that carry this request's nonce run, and
  // 'strict-dynamic' lets those load their own chunks. No 'unsafe-inline'
  // (it is ignored next to a nonce by modern browsers anyway; leaving it out
  // makes the intent explicit and fails closed in old ones).
  // `next dev` needs eval for React's debugging reconstruction and a
  // WebSocket for HMR.
  const scriptSrc = dev
    ? `'self' 'nonce-${nonce}' 'strict-dynamic' 'unsafe-eval'`
    : `'self' 'nonce-${nonce}' 'strict-dynamic'`;
  const connectSrc = dev ? "'self' ws:" : "'self'";
  return [
    "default-src 'self'",
    `script-src ${scriptSrc}`,
    // Style attributes: React `style={{...}}`, Radix/shadcn positioning and the
    // Next font/CSS injection use inline styles, which a nonce cannot cover
    // (nonces do not apply to style attributes). Styles cannot execute script;
    // the residual risk is CSS-based data exfiltration, accepted for the demo.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src ${connectSrc}`,
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join("; ");
}

/** Static headers; the CSP is added per request by `src/proxy.ts`. */
export function securityHeaders(): SecurityHeader[] {
  return [
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=()",
    },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ];
}
