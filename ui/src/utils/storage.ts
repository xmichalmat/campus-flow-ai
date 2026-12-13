// Safe versioned storage helper. Protects against malformed JSON, unsupported schema versions,
// disabled/restricted storage (SecurityError) and QuotaExceededError without ever calling clear().

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem?(key: string): void;
}

export type StorageErrorKind = 'UNAVAILABLE' | 'CORRUPT_JSON' | 'UNSUPPORTED_VERSION' | 'QUOTA_EXCEEDED' | 'WRITE_FAILED';

export interface StorageIssue {
  key: string;
  kind: StorageErrorKind;
  message: string;
}

interface Envelope<T> {
  v: number;
  data: T;
}

// In-memory mirror, scoped PER storage object. It is only used to keep a storage that started failing
// (e.g. SecurityError on read) usable within the same page. It must never be shared between unrelated
// consumers: a storage-less instance (storage === null) has no cross-instance memory at all.
let memoryByStorage = new WeakMap<object, Map<string, string>>();
function memoryFor(storage: StorageLike): Map<string, string> {
  let m = memoryByStorage.get(storage);
  if (!m) {
    m = new Map<string, string>();
    memoryByStorage.set(storage, m);
  }
  return m;
}
let lastIssue: StorageIssue | null = null;
const issueListeners = new Set<(issue: StorageIssue | null) => void>();

function reportIssue(issue: StorageIssue | null) {
  lastIssue = issue;
  issueListeners.forEach(fn => fn(issue));
}

export function getLastStorageIssue(): StorageIssue | null {
  return lastIssue;
}

export function clearStorageIssue(): void {
  reportIssue(null);
}

export function subscribeStorageIssue(cb: (issue: StorageIssue | null) => void): () => void {
  issueListeners.add(cb);
  return () => {
    issueListeners.delete(cb);
  };
}

export function getBrowserSessionStorage(): StorageLike | null {
  try {
    if (typeof sessionStorage === 'undefined') return null;
    // Probe access in case browser privacy settings throw SecurityError.
    void sessionStorage.length;
    return sessionStorage;
  } catch {
    reportIssue({
      key: 'sessionStorage',
      kind: 'UNAVAILABLE',
      message: 'Úložiště relace prohlížeče (sessionStorage) není dostupné. Aplikace běží pouze v paměti.',
    });
    return null;
  }
}

export function readVersioned<T>(
  storage: StorageLike | null | undefined,
  key: string,
  version: number,
  fallback: T,
  migrateLegacy?: (raw: unknown) => T | null,
): { value: T; issue: StorageIssue | null } {
  let raw: string | null = null;
  if (storage) {
    try {
      raw = storage.getItem(key);
    } catch {
      const issue: StorageIssue = {
        key,
        kind: 'UNAVAILABLE',
        message: `Nelze číst klíč ${key} z úložiště prohlížeče. Použije se stav v paměti.`,
      };
      reportIssue(issue);
      raw = memoryFor(storage).get(key) ?? null;
      if (raw == null) return { value: fallback, issue };
    }
  }
  // No storage: every consumer starts from its own in-memory state (no cross-instance sharing).

  if (raw == null) return { value: fallback, issue: null };

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    const issue: StorageIssue = {
      key,
      kind: 'CORRUPT_JSON',
      message: `Uložená data (${key}) jsou poškozená. Použit bezpečný výchozí stav bez mazání ostatních dat.`,
    };
    reportIssue(issue);
    return { value: fallback, issue };
  }

  if (parsed && typeof parsed === 'object' && 'v' in parsed && 'data' in parsed) {
    const env = parsed as Envelope<T>;
    if (env.v === version) return { value: env.data, issue: null };
    const issue: StorageIssue = {
      key,
      kind: 'UNSUPPORTED_VERSION',
      message: `Uložená data (${key}) mají nepodporovanou verzi schématu (${String(env.v)}). Použit výchozí stav.`,
    };
    reportIssue(issue);
    return { value: fallback, issue };
  }

  // Allow safe migration of unversioned legacy UI 1.0 payloads (preserving valid fields).
  if (migrateLegacy) {
    const migrated = migrateLegacy(parsed);
    if (migrated != null) return { value: migrated, issue: null };
  }

  const issue: StorageIssue = {
    key,
    kind: 'UNSUPPORTED_VERSION',
    message: `Uložená data (${key}) nemají rozpoznaný formát. Použit výchozí stav.`,
  };
  reportIssue(issue);
  return { value: fallback, issue };
}

export function writeVersioned<T>(storage: StorageLike | null | undefined, key: string, version: number, data: T): StorageIssue | null {
  const serialized = JSON.stringify({ v: version, data } satisfies Envelope<T>);
  if (!storage) return null;
  memoryFor(storage).set(key, serialized);
  try {
    storage.setItem(key, serialized);
    return null;
  } catch (e) {
    const isQuota = e instanceof DOMException && (e.name === 'QuotaExceededError' || e.code === 22);
    const issue: StorageIssue = {
      key,
      kind: isQuota ? 'QUOTA_EXCEEDED' : 'WRITE_FAILED',
      message: isQuota
        ? `Úložiště prohlížeče je plné (${key}). Stav je držen v paměti, po obnovení stránky se nemusí zachovat.`
        : `Zápis do úložiště (${key}) selhal. Aplikace pokračuje v paměti.`,
    };
    reportIssue(issue);
    return issue;
  }
}

export function removeStoredKey(storage: StorageLike | null | undefined, key: string): void {
  if (!storage) return;
  memoryFor(storage).delete(key);
  try {
    if (typeof storage.removeItem === 'function') {
      storage.removeItem(key);
    } else {
      storage.setItem(key, '');
    }
  } catch {
    // Non-fatal: in-memory state is already cleared.
  }
}

export function resetMemoryFallbackForTests(): void {
  memoryByStorage = new WeakMap<object, Map<string, string>>();
  lastIssue = null;
}
