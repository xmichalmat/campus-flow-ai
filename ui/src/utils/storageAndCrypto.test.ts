import { expect, test } from 'vitest';
import { safeRandomId, safeSha256 } from './crypto';
import { readVersioned, removeStoredKey, resetMemoryFallbackForTests, writeVersioned, type StorageLike } from './storage';

function memStorage(initial: Record<string, string> = {}): StorageLike & { data: Record<string, string>; cleared: boolean } {
  const data = { ...initial };
  return {
    data,
    cleared: false,
    getItem: k => (k in data ? data[k] : null),
    setItem: (k, v) => {
      data[k] = v;
    },
    removeItem: k => {
      delete data[k];
    },
  };
}

test('M01.1: malformed JSON and unsupported schema version fall back safely without touching unrelated keys', () => {
  resetMemoryFallbackForTests();
  const s = memStorage({ 'cfai.ui': '{corrupt-json', 'unrelated.key': 'keep-me' });
  const r1 = readVersioned(s, 'cfai.ui', 1, { ok: true });
  expect(r1.value).toEqual({ ok: true });
  expect(r1.issue?.kind).toBe('CORRUPT_JSON');
  expect(s.data['unrelated.key']).toBe('keep-me');

  s.setItem('cfai.mock', JSON.stringify({ v: 99, data: {} }));
  const r2 = readVersioned(s, 'cfai.mock', 1, { empty: true });
  expect(r2.value).toEqual({ empty: true });
  expect(r2.issue?.kind).toBe('UNSUPPORTED_VERSION');
  expect(s.data['unrelated.key']).toBe('keep-me');
});

test('M01.1: QuotaExceededError falls back to memory without crashing', () => {
  resetMemoryFallbackForTests();
  const throwingStorage: StorageLike = {
    getItem: () => null,
    setItem: () => {
      throw new DOMException('Quota exceeded', 'QuotaExceededError');
    },
  };
  const issue = writeVersioned(throwingStorage, 'cfai.ui', 1, { runId: 'run-1' });
  expect(issue?.kind).toBe('QUOTA_EXCEEDED');
  removeStoredKey(throwingStorage, 'cfai.ui');
});

test('BUG-002 regression: in-memory mirror is scoped per storage object and never shared with storage-less consumers', () => {
  resetMemoryFallbackForTests();
  // Storage-less writes leave no trace for another storage-less reader.
  expect(writeVersioned(null, 'cfai.mock', 1, { n: 1 })).toBeNull();
  expect(readVersioned(null, 'cfai.mock', 1, { n: 0 }).value).toEqual({ n: 0 });

  // A storage whose reads start throwing falls back to ITS OWN mirror only.
  let broken = false;
  const flaky: StorageLike = {
    getItem: () => {
      if (broken) throw new DOMException('denied', 'SecurityError');
      return null;
    },
    setItem: () => {},
  };
  const other = memStorage();
  writeVersioned(flaky, 'cfai.ui', 1, { mine: true });
  writeVersioned(other, 'cfai.ui', 1, { other: true });
  broken = true;
  const r = readVersioned(flaky, 'cfai.ui', 1, { mine: false });
  expect(r.value).toEqual({ mine: true });
  expect(r.issue).toBeNull();
});

test('M01.7: safeRandomId falls back cleanly without randomUUID and safeSha256 never fabricates hashes without subtle', async () => {
  const getRandomValuesOnly = {
    getRandomValues<T extends ArrayBufferView>(arr: T): T {
      const view = new Uint8Array(arr.buffer, arr.byteOffset, arr.byteLength);
      for (let i = 0; i < view.length; i++) view[i] = i + 1;
      return arr;
    },
  } as unknown as Crypto;

  const id1 = safeRandomId('req', getRandomValuesOnly);
  expect(id1).toMatch(/^req-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);

  const noCrypto = {} as Crypto;
  const id2 = safeRandomId('req', noCrypto);
  expect(id2.startsWith('req-local-')).toBe(true);

  const hashRes = await safeSha256('hello', noCrypto);
  expect(hashRes.ok).toBe(false);
});
