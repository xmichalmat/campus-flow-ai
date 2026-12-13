import { httpApi } from './http';
import { getBrowserSessionStorage } from '../utils/storage';
import { createMockApi } from './mock/adapter';
import type { Api } from './types';

// The mock path is opt-in and compiled only into development mode.
const params = typeof location === 'undefined' ? new URLSearchParams() : new URLSearchParams(location.search);
const speed = Number(params.get('mockSpeed') ?? 1);
export const explicitMock = import.meta.env.DEV && params.get('mock') === '1';
export const api: Api = explicitMock
  ? createMockApi({ storage: getBrowserSessionStorage(), speed: Number.isFinite(speed) && speed >= 0 ? speed : 1 })
  : httpApi;
