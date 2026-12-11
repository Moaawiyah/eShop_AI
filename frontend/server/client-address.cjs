"use strict";
/**
 * Pure logic of the trusted-proxy boundary (SHOP-040, SECURITY T-19): which
 * address is the client, given the socket peer and an `X-Forwarded-For` header.
 * No side effects; `trusted-proxy.cjs` applies it to every request.
 */
const net = require("node:net");

/** Canonical text of an IP address (IPv4-mapped IPv6 becomes IPv4), or null. */
function normalizeAddress(raw) {
  if (typeof raw !== "string") return null;
  let value = raw.trim();
  if (value.startsWith("[") && value.includes("]")) {
    value = value.slice(1, value.indexOf("]"));
  } else if (/^\d{1,3}(\.\d{1,3}){3}:\d+$/.test(value)) {
    value = value.slice(0, value.lastIndexOf(":"));
  }
  const zone = value.indexOf("%");
  if (zone !== -1) value = value.slice(0, zone);
  const family = net.isIP(value);
  if (family === 0) return null;
  if (family === 4) return value;
  const lower = value.toLowerCase();
  const dotted = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/.exec(lower);
  if (dotted && net.isIPv4(dotted[1])) return dotted[1];
  const hex = /^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/.exec(lower);
  if (hex) {
    const high = parseInt(hex[1], 16);
    const low = parseInt(hex[2], 16);
    return `${high >> 8}.${high & 255}.${low >> 8}.${low & 255}`;
  }
  return lower;
}

/**
 * Parses `TRUSTED_PROXY_ADDRESSES` (comma-separated IPs and CIDR ranges).
 * Empty or undefined trusts nobody. Throws on `*` or any malformed entry.
 * @returns {(address: string) => boolean} whether an address is a trusted proxy
 */
function parseTrustedProxies(value) {
  const list = new net.BlockList();
  const entries = (value ?? "")
    .split(",")
    .map((e) => e.trim())
    .filter(Boolean);
  for (const entry of entries) {
    const invalid = new Error(
      `TRUSTED_PROXY_ADDRESSES: invalid entry "${entry}" (expected an IP address or CIDR range; "*" is not allowed)`,
    );
    const [host, prefix, ...rest] = entry.split("/");
    const address = normalizeAddress(host ?? "");
    if (address === null || rest.length > 0 || entry.includes("*"))
      throw invalid;
    const family = net.isIPv4(address) ? "ipv4" : "ipv6";
    if (prefix === undefined) {
      list.addAddress(address, family);
      continue;
    }
    const bits = Number(prefix);
    const max = family === "ipv4" ? 32 : 128;
    // A mapped IPv6 range (`::ffff:10.0.0.0/104`) would shift by 96 bits; refuse it.
    if (!/^\d{1,3}$/.test(prefix) || bits > max || host !== address)
      throw invalid;
    list.addSubnet(address, bits, family);
  }
  return (address) => {
    const normalized = normalizeAddress(address);
    if (normalized === null) return false;
    return list.check(normalized, net.isIPv4(normalized) ? "ipv4" : "ipv6");
  };
}

/**
 * The client address: the chain is the forwarded entries followed by the socket
 * peer; walk it from the right past trusted proxies, the first untrusted entry
 * is the client. An untrusted peer is the client and its header is ignored.
 * An unparseable entry stops the walk at the trusted hop that relayed it.
 * @returns {string | null} null only when the peer address is unknown
 */
function resolveClientAddress(peer, forwardedFor, isTrusted) {
  const socket = normalizeAddress(peer);
  if (socket === null) return null;
  if (!isTrusted(socket)) return socket;
  const header = typeof forwardedFor === "string" ? forwardedFor : "";
  const entries = header
    .split(",")
    .map((e) => e.trim())
    .filter(Boolean);
  let client = socket;
  for (let i = entries.length - 1; i >= 0; i -= 1) {
    const address = normalizeAddress(entries[i] ?? "");
    if (address === null) return client;
    client = address;
    if (!isTrusted(address)) return address;
  }
  return client;
}

module.exports = {
  normalizeAddress,
  parseTrustedProxies,
  resolveClientAddress,
};
