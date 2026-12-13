// Safe mock Settings / Provider configurator model (M07).
// Strictly presentation/demo only: ZERO real API keys, ZERO network fetch calls, ZERO real billing.
// Persists only non-secret demo configuration in versioned storage (cfai.settings).

import { getBrowserSessionStorage, readVersioned, writeVersioned, type StorageLike } from '../utils/storage';

export type ProviderKind = 'ollama' | 'google_ai_studio' | 'openrouter' | 'cloudflare_workers_ai' | 'groq';
export type CostTier = 'local' | 'free_tier' | 'paid' | 'unknown';
export type MockCredentialState = 'NONE' | 'DEMO_PRESENT';
export type MockHealthStatus = 'NOT_TESTED' | 'CONNECTED' | 'UNAVAILABLE' | 'QUOTA_EXHAUSTED';

export interface MockModelEntry {
  model_id: string;
  label: string;
  provider_id: string;
  context_window: number | null;
  supports_temperature: boolean;
  enabled: boolean;
  cost_per_1k_tokens_usd: number | null; // null = unknown (never displayed as 0)
  synthetic: true;
}

export interface MockProviderProfile {
  id: string;
  kind: ProviderKind;
  name: string;
  tier: CostTier;
  enabled: boolean;
  endpoint_url: string; // Never used for fetch in mock mode!
  credential_state: MockCredentialState; // Boolean/enum only — never a real secret string!
  simulated_health: MockHealthStatus;
  default_model_id: string;
  quota_requests_limit: number | null; // null = unknown
  quota_requests_used: number | null; // null = unknown
  mock_only: true;
}

export interface DemoSettings {
  schema_version: 1;
  providers: MockProviderProfile[];
  models: MockModelEntry[];
  role_mappings: {
    planner_agent: { provider_id: string; model_id: string };
    arbiter: { provider_id: string; model_id: string };
    assistant: { provider_id: string; model_id: string };
  };
  fallback_provider_id: string | null;
  allow_cloud_inference: boolean; // default false
  allow_paid_inference: boolean; // default false
  decision_temperature: number; // CampusFlow config default: 0.01 (not AGY session temperature)
  request_timeout_s: number;
  max_tokens_per_run: number | null;
  budget_limit_usd: number | null; // null = unknown/not configured (never 0)
}

export const SETTINGS_STORAGE_KEY = 'cfai.settings';
const SETTINGS_VERSION = 1;

export function createDefaultSettings(): DemoSettings {
  return {
    schema_version: 1,
    providers: [
      {
        id: 'prov-ollama-local',
        kind: 'ollama',
        name: 'Ollama (lokální demo)',
        tier: 'local',
        enabled: true,
        endpoint_url: 'http://127.0.0.1:11434',
        credential_state: 'NONE',
        simulated_health: 'CONNECTED',
        default_model_id: 'demo-local-qwen-14b',
        quota_requests_limit: null,
        quota_requests_used: null,
        mock_only: true,
      },
      {
        id: 'prov-google-aistudio',
        kind: 'google_ai_studio',
        name: 'Google AI Studio (demo free-tier)',
        tier: 'free_tier',
        enabled: true,
        endpoint_url: 'https://generativelanguage.googleapis.com',
        credential_state: 'DEMO_PRESENT',
        simulated_health: 'CONNECTED',
        default_model_id: 'demo-gemini-flash',
        quota_requests_limit: 100,
        quota_requests_used: 12,
        mock_only: true,
      },
      {
        id: 'prov-openrouter',
        kind: 'openrouter',
        name: 'OpenRouter (demo paid)',
        tier: 'paid',
        enabled: true,
        endpoint_url: 'https://openrouter.ai/api/v1',
        credential_state: 'NONE',
        simulated_health: 'UNAVAILABLE',
        default_model_id: 'demo-reasoning-pro',
        quota_requests_limit: 50,
        quota_requests_used: 0,
        mock_only: true,
      },
      {
        id: 'prov-cloudflare',
        kind: 'cloudflare_workers_ai',
        name: 'Cloudflare Workers AI (demo)',
        tier: 'free_tier',
        enabled: false,
        endpoint_url: 'https://api.cloudflare.com/client/v4/accounts/demo/ai',
        credential_state: 'NONE',
        simulated_health: 'QUOTA_EXHAUSTED',
        default_model_id: 'demo-cf-llama-8b',
        quota_requests_limit: 50,
        quota_requests_used: 50,
        mock_only: true,
      },
      {
        id: 'prov-groq',
        kind: 'groq',
        name: 'Groq (demo unknown tier)',
        tier: 'unknown',
        enabled: false,
        endpoint_url: 'https://api.groq.com/openai/v1',
        credential_state: 'NONE',
        simulated_health: 'NOT_TESTED',
        default_model_id: 'demo-groq-fast',
        quota_requests_limit: null,
        quota_requests_used: null,
        mock_only: true,
      },
    ],
    models: [
      { model_id: 'demo-local-qwen-14b', label: 'Demo Local 14B (syntetický)', provider_id: 'prov-ollama-local', context_window: 32768, supports_temperature: true, enabled: true, cost_per_1k_tokens_usd: 0, synthetic: true },
      { model_id: 'demo-gemini-flash', label: 'Demo Flash (syntetický)', provider_id: 'prov-google-aistudio', context_window: 128000, supports_temperature: true, enabled: true, cost_per_1k_tokens_usd: null, synthetic: true },
      { model_id: 'demo-reasoning-pro', label: 'Demo Reasoning Pro (bez temperature)', provider_id: 'prov-openrouter', context_window: 128000, supports_temperature: false, enabled: true, cost_per_1k_tokens_usd: 0.005, synthetic: true },
      { model_id: 'demo-cf-llama-8b', label: 'Demo CF 8B (syntetický)', provider_id: 'prov-cloudflare', context_window: 8192, supports_temperature: true, enabled: true, cost_per_1k_tokens_usd: null, synthetic: true },
      { model_id: 'demo-groq-fast', label: 'Demo Fast (syntetický)', provider_id: 'prov-groq', context_window: 32768, supports_temperature: true, enabled: false, cost_per_1k_tokens_usd: null, synthetic: true },
    ],
    role_mappings: {
      planner_agent: { provider_id: 'prov-ollama-local', model_id: 'demo-local-qwen-14b' },
      arbiter: { provider_id: 'prov-ollama-local', model_id: 'demo-local-qwen-14b' },
      assistant: { provider_id: 'prov-ollama-local', model_id: 'demo-local-qwen-14b' },
    },
    fallback_provider_id: null,
    allow_cloud_inference: false,
    allow_paid_inference: false,
    decision_temperature: 0.01,
    request_timeout_s: 30,
    max_tokens_per_run: 16000,
    budget_limit_usd: null,
  };
}

export function isValidHttpUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export interface PolicyIssue {
  code: string;
  message: string;
  severity: 'ERROR' | 'WARNING';
}

export function validateProviderProfile(p: MockProviderProfile): string[] {
  const errors: string[] = [];
  if (!p.name.trim()) errors.push('Název profilu je povinný.');
  if (!isValidHttpUrl(p.endpoint_url)) errors.push('Endpoint musí být platná http:// nebo https:// URL (v demo režimu se nevolá).');
  if (!p.default_model_id.trim()) errors.push('Výchozí demo model musí být vyplněn.');
  if (p.quota_requests_limit != null && (!Number.isInteger(p.quota_requests_limit) || p.quota_requests_limit < 0)) {
    errors.push('Limit požadavků musí být nezáporné celé číslo nebo nevyplněný (neznámý).');
  }
  if (p.quota_requests_used != null && (!Number.isInteger(p.quota_requests_used) || p.quota_requests_used < 0)) {
    errors.push('Využité požadavky musí být nezáporné celé číslo nebo nevyplněné.');
  }
  return errors;
}

export function evaluateSettingsPolicy(
  settings: DemoSettings,
  opts: { providerId?: string | null; temperature?: number | null; requiresLlm?: boolean } = {},
): PolicyIssue[] {
  const issues: PolicyIssue[] = [];
  const temp = opts.temperature ?? settings.decision_temperature;

  if (!Number.isFinite(temp) || temp < 0 || temp > 2) {
    issues.push({
      code: 'INVALID_TEMPERATURE',
      severity: 'ERROR',
      message: 'Teplota rozhodování musí být číslo v rozsahu 0 až 2 (výchozí hodnota 0.01).',
    });
  }

  if (!Number.isFinite(settings.request_timeout_s) || settings.request_timeout_s < 1 || settings.request_timeout_s > 600) {
    issues.push({
      code: 'INVALID_TIMEOUT',
      severity: 'ERROR',
      message: 'Timeout požadavku musí být v rozsahu 1 až 600 sekund.',
    });
  }

  const fb = settings.fallback_provider_id ? settings.providers.find(p => p.id === settings.fallback_provider_id) : null;
  if (fb) {
    if (!fb.enabled) {
      issues.push({ code: 'FALLBACK_DISABLED', severity: 'WARNING', message: `Záložní profil „${fb.name}“ je deaktivován.` });
    }
    if (fb.tier === 'paid' && !settings.allow_paid_inference) {
      issues.push({
        code: 'PAID_FALLBACK_BLOCKED',
        severity: 'ERROR',
        message: `Placený fallback (${fb.name}) je blokován, protože placená inference není explicitně povolena (demo policy).`,
      });
    }
    if (fb.tier !== 'local' && !settings.allow_cloud_inference) {
      issues.push({
        code: 'CLOUD_FALLBACK_BLOCKED',
        severity: 'ERROR',
        message: `Cloudový fallback (${fb.name}) vyžaduje explicitní povolení cloudové inference.`,
      });
    }
  }

  if (!opts.requiresLlm) return issues;

  const targetProviderId = opts.providerId ?? settings.role_mappings.planner_agent.provider_id;
  const prov = settings.providers.find(p => p.id === targetProviderId);
  if (!prov || !prov.enabled) {
    issues.push({
      code: 'PROVIDER_UNAVAILABLE',
      severity: 'ERROR',
      message: 'Zvolený demo provider pro LLM-asistovaný běh není aktivní.',
    });
    return issues;
  }

  if (prov.tier !== 'local' && !settings.allow_cloud_inference) {
    issues.push({
      code: 'CLOUD_INFERENCE_DISABLED',
      severity: 'ERROR',
      message: `Profil „${prov.name}“ vyžaduje povolení cloudové inference v Nastavení.`,
    });
  }
  if (prov.tier === 'paid' && !settings.allow_paid_inference) {
    issues.push({
      code: 'PAID_INFERENCE_DISABLED',
      severity: 'ERROR',
      message: `Profil „${prov.name}“ je placený a placená inference je vypnutá.`,
    });
  }
  if (prov.tier !== 'local' && prov.credential_state !== 'DEMO_PRESENT') {
    issues.push({
      code: 'DEMO_CREDENTIAL_MISSING',
      severity: 'ERROR',
      message: `Profil „${prov.name}“ nemá nastavený stav demo pověření (v mock režimu jde pouze o simulovaný příznak).`,
    });
  }
  if (prov.simulated_health === 'UNAVAILABLE') {
    issues.push({
      code: 'PROVIDER_HEALTH_UNAVAILABLE',
      severity: 'ERROR',
      message: `Simulovaný health check hlásí, že profil „${prov.name}“ je nedostupný (MOCK).`,
    });
  }
  if (
    prov.simulated_health === 'QUOTA_EXHAUSTED' ||
    (prov.quota_requests_limit != null && prov.quota_requests_used != null && prov.quota_requests_used >= prov.quota_requests_limit)
  ) {
    issues.push({
      code: 'PROVIDER_QUOTA_EXHAUSTED',
      severity: 'ERROR',
      message: `Simulovaná kvóta profilu „${prov.name}“ je vyčerpaná (MOCK).`,
    });
  }

  const modelId =
    settings.role_mappings.planner_agent.provider_id === prov.id
      ? settings.role_mappings.planner_agent.model_id
      : prov.default_model_id;
  const model = settings.models.find(m => m.model_id === modelId);
  if (model && !model.supports_temperature && opts.temperature != null) {
    issues.push({
      code: 'UNSUPPORTED_TEMPERATURE_PARAM',
      severity: 'ERROR',
      message: `Demo model „${model.label}“ nepodporuje parametr temperature. Zvolte jiný model nebo ponechte parametr neaktivní.`,
    });
  }

  return issues;
}

/**
 * Simulates a provider health check WITHOUT making any network call.
 */
export function simulateProviderHealthCheck(p: MockProviderProfile): { status: MockHealthStatus; detail: string } {
  if (!p.enabled) return { status: 'UNAVAILABLE', detail: 'MOCK: Profil je deaktivován.' };
  if (!isValidHttpUrl(p.endpoint_url)) return { status: 'UNAVAILABLE', detail: 'MOCK: Neplatná syntaxe URL.' };
  if (p.tier !== 'local' && p.credential_state !== 'DEMO_PRESENT') {
    return { status: 'UNAVAILABLE', detail: 'MOCK: Chybí simulované pověření (žádný skutečný klíč nebyl odeslán).' };
  }
  if (p.quota_requests_limit != null && p.quota_requests_used != null && p.quota_requests_used >= p.quota_requests_limit) {
    return { status: 'QUOTA_EXHAUSTED', detail: `MOCK: Simulovaná kvóta vyčerpána (${p.quota_requests_used}/${p.quota_requests_limit}).` };
  }
  if (p.simulated_health === 'UNAVAILABLE') {
    return { status: 'UNAVAILABLE', detail: 'MOCK: Simulovaný výpadek dostupnosti (žádné síťové volání).' };
  }
  if (p.simulated_health === 'QUOTA_EXHAUSTED') {
    return { status: 'QUOTA_EXHAUSTED', detail: 'MOCK: Simulovaná vyčerpaná kvóta (žádné síťové volání).' };
  }
  return { status: 'CONNECTED', detail: `MOCK: Simulované připojení v pořádku (${p.tier}, bez reálné inference).` };
}

export function loadDemoSettings(storage: StorageLike | null = getBrowserSessionStorage()): DemoSettings {
  const { value } = readVersioned<DemoSettings>(storage, SETTINGS_STORAGE_KEY, SETTINGS_VERSION, createDefaultSettings());
  return value;
}

export function saveDemoSettings(settings: DemoSettings, storage: StorageLike | null = getBrowserSessionStorage()) {
  return writeVersioned(storage, SETTINGS_STORAGE_KEY, SETTINGS_VERSION, settings);
}
