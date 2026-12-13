// Safe cryptographic & ID utilities. Never uses Math.random() as a cryptographic replacement
// and never fabricates a SHA-256 hash when Web Crypto (crypto.subtle) is unavailable.

export interface CryptoCapabilities {
  hasRandomUUID: boolean;
  hasGetRandomValues: boolean;
  hasSubtleDigest: boolean;
}

export function detectCryptoCapabilities(cryptoObj: Crypto | undefined = typeof globalThis !== 'undefined' ? globalThis.crypto : undefined): CryptoCapabilities {
  return {
    hasRandomUUID: typeof cryptoObj?.randomUUID === 'function',
    hasGetRandomValues: typeof cryptoObj?.getRandomValues === 'function',
    hasSubtleDigest: typeof cryptoObj?.subtle?.digest === 'function',
  };
}

let fallbackCounter = 0;

function uuidFromRandomValues(cryptoObj: Crypto): string {
  const bytes = new Uint8Array(16);
  cryptoObj.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // RFC 4122 version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // RFC 4122 variant 1
  const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0'));
  return `${hex.slice(0, 4).join('')}-${hex.slice(4, 6).join('')}-${hex.slice(6, 8).join('')}-${hex.slice(8, 10).join('')}-${hex.slice(10, 16).join('')}`;
}

/**
 * Generates a unique request/entity identifier.
 * Uses crypto.randomUUID -> crypto.getRandomValues -> deterministic monotonic counter (never Math.random).
 */
export function safeRandomId(
  prefix: string,
  cryptoObj: Crypto | undefined = typeof globalThis !== 'undefined' ? globalThis.crypto : undefined,
): string {
  if (typeof cryptoObj?.randomUUID === 'function') {
    return `${prefix}-${cryptoObj.randomUUID()}`;
  }
  if (typeof cryptoObj?.getRandomValues === 'function') {
    return `${prefix}-${uuidFromRandomValues(cryptoObj)}`;
  }
  fallbackCounter += 1;
  return `${prefix}-local-${Date.now().toString(36)}-${fallbackCounter.toString(36)}`;
}

export type HashResult = { ok: true; hash: string } | { ok: false; reason: string };

/**
 * Computes a real SHA-256 hex digest using Web Crypto.
 * Returns { ok: false } instead of fabricating a fake hash when running outside a Secure Context (localhost / HTTPS).
 */
export async function safeSha256(
  text: string,
  cryptoObj: Crypto | undefined = typeof globalThis !== 'undefined' ? globalThis.crypto : undefined,
): Promise<HashResult> {
  if (typeof cryptoObj?.subtle?.digest !== 'function') {
    return {
      ok: false,
      reason: 'Web Crypto (SHA-256) není v tomto kontextu prohlížeče dostupné (vyžaduje localhost nebo HTTPS). Hash nebyl spočítán.',
    };
  }
  try {
    const buf = await cryptoObj.subtle.digest('SHA-256', new TextEncoder().encode(text));
    const hash = [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
    return { ok: true, hash };
  } catch {
    return {
      ok: false,
      reason: 'Výpočet SHA-256 přes Web Crypto selhal. Hash nebyl spočítán.',
    };
  }
}

export function getCryptoContextWarning(cryptoObj: Crypto | undefined = typeof globalThis !== 'undefined' ? globalThis.crypto : undefined): string | null {
  const caps = detectCryptoCapabilities(cryptoObj);
  if (caps.hasSubtleDigest && (caps.hasRandomUUID || caps.hasGetRandomValues)) return null;
  if (!caps.hasSubtleDigest) {
    return 'Prohlížeč běží bez zabezpečeného kontextu Web Crypto (localhost / HTTPS). Exportované SHA-256 hashe nejsou v demo režimu dostupné a nebudou falšovány.';
  }
  return 'Kryptografický generátor ID není plně dostupný; používá se náhradní lokální čítač.';
}
