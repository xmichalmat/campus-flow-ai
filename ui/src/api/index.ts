// The only place where the adapter is chosen. To connect a real backend in a future iteration,
// replace `createMockApi` with a real implementation of `Api`.
import { getBrowserSessionStorage } from '../utils/storage';
import { createMockApi } from './mock/adapter';
import type { Api } from './types';

// ?mockSpeed=0.2 speeds up the mock scenario replay (1 = default pace).
function readMockSpeed(): number {
  try {
    const raw = new URLSearchParams(location.search).get('mockSpeed');
    if (raw == null) return 1;
    const speed = Number(raw);
    return Number.isFinite(speed) && speed >= 0 ? speed : 1;
  } catch {
    return 1;
  }
}

export const api: Api = createMockApi({ storage: getBrowserSessionStorage(), speed: readMockSpeed() });
