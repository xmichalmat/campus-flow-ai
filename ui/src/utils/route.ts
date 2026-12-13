// Pure routing & follow-up helpers (usable in both React screens and Node-environment Vitest tests).
import type { Mode } from '../api/types';

export function safeDecodeSegment(seg: string): string {
  try {
    return decodeURIComponent(seg);
  } catch {
    return seg;
  }
}

export function parseHashRoute(hash: string): string[] {
  const cleaned = hash.replace(/^#\/?/, '');
  if (!cleaned) return ['dashboard'];
  return cleaned.split('/').map(safeDecodeSegment);
}

// M01.5: A follow-up run carrying confirmed feedback NEVER prefills validate_existing.
export function followUpModeFor(mode: Mode, hasExistingSchedule: boolean): 'replan' | 'fresh' {
  if (mode === 'validate_existing') return hasExistingSchedule ? 'replan' : 'fresh';
  return mode;
}
