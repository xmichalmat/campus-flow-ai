// The only place where the adapter is chosen. To connect a real backend, put an implementation
// of the `Api` interface here (e.g. createHttpApi(baseUrl)); the components do not change.
import { createMockApi } from './mock/adapter';
import type { Api } from './types';

// ?mockSpeed=0.2 speeds up the mock scenario replay (1 = default pace).
const speed = Number(new URLSearchParams(location.search).get('mockSpeed') ?? 1);

export const api: Api = createMockApi({ storage: sessionStorage, speed: Number.isFinite(speed) && speed >= 0 ? speed : 1 });
