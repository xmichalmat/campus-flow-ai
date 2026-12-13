// Non-secret theme preference manager (light | dark | system).
import { getBrowserSessionStorage, readVersioned, writeVersioned, type StorageLike } from './utils/storage';

export type ThemeMode = 'light' | 'dark' | 'system';

const THEME_KEY = 'cfai.theme';
const THEME_VERSION = 1;

function getThemeStorage(): StorageLike | null {
  try {
    if (typeof localStorage !== 'undefined') {
      void localStorage.length;
      return localStorage;
    }
  } catch {
    // Fall back to sessionStorage or memory.
  }
  return getBrowserSessionStorage();
}

export function loadThemeMode(storage: StorageLike | null = getThemeStorage()): ThemeMode {
  const { value } = readVersioned<ThemeMode>(storage, THEME_KEY, THEME_VERSION, 'light');
  return value === 'dark' || value === 'system' || value === 'light' ? value : 'light';
}

export function resolveEffectiveTheme(mode: ThemeMode): 'light' | 'dark' {
  if (mode === 'light' || mode === 'dark') return mode;
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  return 'light';
}

export function applyThemeMode(mode: ThemeMode, storage: StorageLike | null = getThemeStorage()): 'light' | 'dark' {
  writeVersioned(storage, THEME_KEY, THEME_VERSION, mode);
  const resolved = resolveEffectiveTheme(mode);
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
    document.documentElement.dataset.themeMode = mode;
    const cs = document.querySelector('meta[name="color-scheme"]');
    if (cs) cs.setAttribute('content', resolved);
    const tc = document.querySelector('meta[name="theme-color"]');
    if (tc) tc.setAttribute('content', resolved === 'dark' ? '#121616' : '#f1f4f4');
  }
  return resolved;
}
