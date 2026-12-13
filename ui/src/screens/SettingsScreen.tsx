import { live } from '../api/http';
import { useEffect } from 'react';
import { useStore, errorText } from '../store';
// Settings screen — safe mock provider/model/policy configurator (M07).
// Strictly presentation/demo only: ZERO real API key inputs, ZERO secret storage, ZERO fetch calls.
import { CheckCircle, Plus, Pulse, ShieldWarning, Trash } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
import { Badge, Dl, ICON, Notice, Panel, val } from '../components/ui';
import { t } from '../i18n';
import {
  createDefaultSettings,
  evaluateSettingsPolicy,
  loadDemoSettings,
  saveDemoSettings,
  simulateProviderHealthCheck,
  validateProviderProfile,
  type CostTier,
  type DemoSettings,
  type MockHealthStatus,
  type MockProviderProfile,
  type ProviderKind,
} from '../settings/model';
import { newId } from '../store';

const PROVIDER_KIND_LABEL: Record<ProviderKind, string> = {
  ollama: 'Ollama (lokální URL)',
  google_ai_studio: 'Google AI Studio',
  openrouter: 'OpenRouter',
  cloudflare_workers_ai: 'Cloudflare Workers AI',
  groq: 'Groq',
};

const TIER_LABEL: Record<CostTier, string> = {
  local: 'Lokální',
  free_tier: 'Free-tier (omezená kvóta)',
  paid: 'Placený (paid)',
  unknown: 'Neznámý tarif',
};

const HEALTH_UI: Record<MockHealthStatus, { label: string; tone: 'neutral' | 'ok' | 'warn' | 'danger' }> = {
  NOT_TESTED: { label: 'Netestováno (MOCK)', tone: 'neutral' },
  CONNECTED: { label: 'Připojeno (MOCK)', tone: 'ok' },
  UNAVAILABLE: { label: 'Nedostupné (MOCK)', tone: 'danger' },
  QUOTA_EXHAUSTED: { label: 'Kvóta vyčerpána (MOCK)', tone: 'warn' },
};

export function SettingsScreen() {
  const mock = useStore().caps?.mock;
  return mock ? <MockSettings /> : <RuntimeSettings />;
}

function RuntimeSettings() {
  const [result, setResult] = useState<Awaited<ReturnType<typeof live.models>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState<boolean | null>(null);
  const refresh = () => Promise.all([live.models(), live.ready()]).then(([models, status]) => {
    setResult(models); setReady(status.ready); setError(null);
  }, problem => setError(errorText(problem)));
  useEffect(() => { void refresh(); }, []);
  return <div className="page">
    <h1>{t.app.nav.settings}</h1>
    <Panel title="Místní modely" actions={<button className="btn" onClick={() => void refresh()}>Obnovit</button>}>
      {error && <Notice tone="danger">{error}</Notice>}
      {result && <>
        <p>Poskytovatel <strong>{result.provider}</strong> · {ready ? 'Připraven' : 'Čeká na dostupné modely nebo úložiště'}</p>
        <p>Požadovaná teplota {result.requested_temperature}. Dostupné modely {result.available.join(', ') || '—'}.</p>
        <ul>{Object.entries(result.assignments).map(([role, model]) => <li key={role}>{role} · {model} {result.available.includes(model) ? '' : '(nedostupný)'}</li>)}</ul>
        <p className="help">Přiřazení rolí se mění v souboru TOML na tomto počítači a načítá se při startu backendu.</p>
      </>}
    </Panel>
  </div>;
}

function MockSettings() {
  const [settings, setSettings] = useState<DemoSettings>(() => loadDemoSettings());
  const [healthNote, setHealthNote] = useState<Record<string, string>>({});
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);

  // New demo provider form state (NO secret/password input!).
  const [newName, setNewName] = useState('');
  const [newKind, setNewKind] = useState<ProviderKind>('ollama');
  const [newTier, setNewTier] = useState<CostTier>('local');
  const [newUrl, setNewUrl] = useState('http://127.0.0.1:11434');
  const [newModel, setNewModel] = useState('demo-custom-model');

  const policyIssues = useMemo(
    () =>
      evaluateSettingsPolicy(settings, {
        providerId: settings.role_mappings.planner_agent.provider_id,
        temperature: settings.decision_temperature,
        requiresLlm: true,
      }),
    [settings],
  );

  const persist = (next: DemoSettings, msg?: string) => {
    setSettings(next);
    const issue = saveDemoSettings(next);
    setSavedNotice(issue ? issue.message : (msg ?? 'Demo konfigurace uložena (pouze nesekretní nastavení v relaci).'));
  };

  const updateProvider = (id: string, patch: Partial<MockProviderProfile>) => {
    const next: DemoSettings = {
      ...settings,
      providers: settings.providers.map(p => (p.id === id ? { ...p, ...patch } : p)),
    };
    const updated = next.providers.find(p => p.id === id);
    if (updated) {
      const errs = validateProviderProfile(updated);
      if (errs.length) {
        setProfileError(errs.join(' '));
        return;
      }
    }
    setProfileError(null);
    persist(next);
  };

  const addProvider = () => {
    const candidate: MockProviderProfile = {
      id: newId('prov'),
      kind: newKind,
      name: newName.trim(),
      tier: newTier,
      enabled: true,
      endpoint_url: newUrl.trim(),
      credential_state: 'NONE',
      simulated_health: 'NOT_TESTED',
      default_model_id: newModel.trim(),
      quota_requests_limit: null,
      quota_requests_used: null,
      mock_only: true,
    };
    const errs = validateProviderProfile(candidate);
    if (errs.length) {
      setProfileError(errs.join(' '));
      return;
    }
    setProfileError(null);
    const next: DemoSettings = {
      ...settings,
      providers: [...settings.providers, candidate],
      models: [
        ...settings.models,
        {
          model_id: candidate.default_model_id,
          label: `${candidate.default_model_id} (vlastní demo text)`,
          provider_id: candidate.id,
          context_window: null,
          supports_temperature: true,
          enabled: true,
          cost_per_1k_tokens_usd: null,
          synthetic: true,
        },
      ],
    };
    setNewName('');
    persist(next, `Demo profil „${candidate.name}“ přidán.`);
  };

  const runSimulatedHealth = (p: MockProviderProfile) => {
    const res = simulateProviderHealthCheck(p);
    setHealthNote(prev => ({ ...prev, [p.id]: res.detail }));
    updateProvider(p.id, { simulated_health: res.status });
  };

  const resetDefaults = () => {
    const def = createDefaultSettings();
    setHealthNote({});
    setProfileError(null);
    persist(def, 'Obnoveno výchozí bezpečné demo nastavení (cloud/paid vypnuto, temperature 0.01).');
  };

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.app.nav.settings}</h1>
        <Badge tone="warn">{t.app.mockBadge}</Badge>
      </div>

      <Notice tone="warn">
        <strong>Bezpečný demo konfigurátor (bez reálných klíčů a bez sítě):</strong> do tohoto rozhraní nikdy nezadávejte skutečné API klíče. Žádná URL ani model se v mock režimu nevolá po síti. Skutečná správa tajemství, SSRF ochrana, autentizace a finanční limity jsou odloženy do backendové integrace (<code>DEFERRED</code>).
      </Notice>

      {savedNotice && <Notice tone="ok">{savedNotice}</Notice>}
      {profileError && <Notice tone="danger">{profileError}</Notice>}

      <Panel title="Globální politika, rozpočet a výchozí parametry (DEMO)">
        <div className="toolbar">
          <div className="field">
            <label htmlFor="set-temp">Výchozí teplota rozhodování CampusFlow (0–2)</label>
            <input
              id="set-temp"
              type="number"
              step="0.01"
              min="0"
              max="2"
              value={settings.decision_temperature}
              onChange={e => persist({ ...settings, decision_temperature: Number(e.target.value) })}
            />
            <p className="help">Výchozí hodnota 0.01 pro rozhodovací roli (konfigurace CampusFlow, nikoli nastavení AGY relace).</p>
          </div>
          <div className="field">
            <label htmlFor="set-timeout">Timeout požadavku (s)</label>
            <input
              id="set-timeout"
              type="number"
              min="1"
              max="600"
              value={settings.request_timeout_s}
              onChange={e => persist({ ...settings, request_timeout_s: Number(e.target.value) })}
            />
          </div>
          <div className="field">
            <label htmlFor="set-tokens">Limit tokenů na běh (prázdné = neznámý)</label>
            <input
              id="set-tokens"
              type="number"
              min="0"
              value={settings.max_tokens_per_run ?? ''}
              onChange={e => persist({ ...settings, max_tokens_per_run: e.target.value === '' ? null : Number(e.target.value) })}
            />
          </div>
          <div className="field">
            <label htmlFor="set-budget">Rozpočet USD (prázdné = neznámý)</label>
            <input
              id="set-budget"
              type="number"
              step="0.01"
              min="0"
              value={settings.budget_limit_usd ?? ''}
              onChange={e => persist({ ...settings, budget_limit_usd: e.target.value === '' ? null : Number(e.target.value) })}
            />
          </div>
        </div>

        <label className="check">
          <input
            type="checkbox"
            checked={settings.allow_cloud_inference}
            onChange={e => persist({ ...settings, allow_cloud_inference: e.target.checked })}
          />
          Povolit cloudovou inferenci (demo přepínač; výchozí vypnuto)
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={settings.allow_paid_inference}
            onChange={e => persist({ ...settings, allow_paid_inference: e.target.checked })}
          />
          Povolit placenou inferenci / paid fallback (demo přepínač; výchozí vypnuto — žádné skutečné peníze)
        </label>

        <div className="toolbar">
          <div className="field grow">
            <label htmlFor="set-role-planner">Primární demo provider pro plánovací agenty</label>
            <select
              id="set-role-planner"
              value={settings.role_mappings.planner_agent.provider_id}
              onChange={e => {
                const prov = settings.providers.find(p => p.id === e.target.value);
                persist({
                  ...settings,
                  role_mappings: {
                    ...settings.role_mappings,
                    planner_agent: { provider_id: e.target.value, model_id: prov?.default_model_id ?? '' },
                  },
                });
              }}
            >
              {settings.providers.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name} ({TIER_LABEL[p.tier]})
                </option>
              ))}
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="set-fallback">Záložní fallback provider (demo routing)</label>
            <select
              id="set-fallback"
              value={settings.fallback_provider_id ?? ''}
              onChange={e => persist({ ...settings, fallback_provider_id: e.target.value || null })}
            >
              <option value="">Bez fallbacku</option>
              {settings.providers.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name} ({TIER_LABEL[p.tier]})
                </option>
              ))}
            </select>
          </div>
        </div>

        {policyIssues.length > 0 && (
          <div aria-live="polite">
            {policyIssues.map(pi => (
              <Notice key={pi.code} tone={pi.severity === 'ERROR' ? 'danger' : 'warn'}>
                <strong className="mono">{pi.code}:</strong> {pi.message}
              </Notice>
            ))}
          </div>
        )}

        <div className="actions">
          <button type="button" className="btn" onClick={resetDefaults}>
            Obnovit výchozí bezpečnou konfiguraci
          </button>
        </div>
      </Panel>

      <Panel title={`Demo profily poskytovatelů (${settings.providers.length})`}>
        <ul className="rows">
          {settings.providers.map(p => {
            const h = HEALTH_UI[p.simulated_health];
            return (
              <li key={p.id}>
                <div className="panel-head" style={{ width: '100%' }}>
                  <p>
                    <strong>{p.name}</strong> <Badge tone="neutral">{PROVIDER_KIND_LABEL[p.kind]}</Badge>{' '}
                    <Badge tone={p.tier === 'paid' ? 'warn' : p.tier === 'local' ? 'ok' : 'info'}>{TIER_LABEL[p.tier]}</Badge>{' '}
                    <Badge tone={h.tone}>{h.label}</Badge>
                  </p>
                  <label className="check">
                    <input type="checkbox" checked={p.enabled} onChange={e => updateProvider(p.id, { enabled: e.target.checked })} />
                    Aktivní
                  </label>
                </div>

                <Dl
                  items={[
                    ['Simulovaný endpoint (nevolá se)', <span className="mono wrap">{p.endpoint_url}</span>],
                    ['Výchozí demo model', <span className="mono">{p.default_model_id}</span>],
                    [
                      'Demo stav pověření (bez klíče)',
                      p.tier === 'local' ? (
                        'Lokální bez klíče'
                      ) : p.credential_state === 'DEMO_PRESENT' ? (
                        <Badge tone="ok" icon={<CheckCircle {...ICON} />}>Simulované pověření nastaveno (DEMO)</Badge>
                      ) : (
                        <Badge tone="warn" icon={<ShieldWarning {...ICON} />}>Bez demo pověření</Badge>
                      ),
                    ],
                    [
                      'Simulovaná kvóta požadavků',
                      p.quota_requests_limit == null ? val(null) : <span className="num">{p.quota_requests_used ?? 0}/{p.quota_requests_limit}</span>,
                    ],
                  ]}
                />

                <div className="actions">
                  {p.tier !== 'local' && (
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        updateProvider(p.id, {
                          credential_state: p.credential_state === 'DEMO_PRESENT' ? 'NONE' : 'DEMO_PRESENT',
                        })
                      }
                    >
                      {p.credential_state === 'DEMO_PRESENT' ? 'Odebrat demo pověření' : 'Vytvořit demo pověření (bez klíče)'}
                    </button>
                  )}
                  <button type="button" className="btn" onClick={() => runSimulatedHealth(p)}>
                    <Pulse size={16} aria-hidden /> Test připojení (MOCK, bez sítě)
                  </button>
                  <select
                    aria-label={`Simulovaný stav pro ${p.name}`}
                    value={p.simulated_health}
                    onChange={e => updateProvider(p.id, { simulated_health: e.target.value as MockHealthStatus })}
                    style={{ width: 'auto' }}
                  >
                    <option value="CONNECTED">Stav: Připojeno (MOCK)</option>
                    <option value="UNAVAILABLE">Stav: Nedostupné (MOCK)</option>
                    <option value="QUOTA_EXHAUSTED">Stav: Kvóta vyčerpána (MOCK)</option>
                    <option value="NOT_TESTED">Stav: Netestováno</option>
                  </select>
                  {settings.providers.length > 1 && (
                    <button
                      type="button"
                      className="btn danger"
                      onClick={() =>
                        persist(
                          {
                            ...settings,
                            providers: settings.providers.filter(x => x.id !== p.id),
                            fallback_provider_id: settings.fallback_provider_id === p.id ? null : settings.fallback_provider_id,
                          },
                          `Profil „${p.name}“ odebrán.`,
                        )
                      }
                    >
                      <Trash size={14} aria-hidden /> Odebrat
                    </button>
                  )}
                </div>
                {healthNote[p.id] && <p className="help" role="status">{healthNote[p.id]}</p>}
              </li>
            );
          })}
        </ul>
      </Panel>

      <Panel title="Přidat demo profil poskytovatele">
        <div className="toolbar">
          <div className="field grow">
            <label htmlFor="add-name">Název profilu</label>
            <input id="add-name" type="search" value={newName} onChange={e => setNewName(e.target.value)} placeholder="Např. Místní Ollama lab" autoComplete="off" />
          </div>
          <div className="field">
            <label htmlFor="add-kind">Typ</label>
            <select id="add-kind" value={newKind} onChange={e => setNewKind(e.target.value as ProviderKind)}>
              {(Object.keys(PROVIDER_KIND_LABEL) as ProviderKind[]).map(k => (
                <option key={k} value={k}>{PROVIDER_KIND_LABEL[k]}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="add-tier">Tarif</label>
            <select id="add-tier" value={newTier} onChange={e => setNewTier(e.target.value as CostTier)}>
              {(Object.keys(TIER_LABEL) as CostTier[]).map(k => (
                <option key={k} value={k}>{TIER_LABEL[k]}</option>
              ))}
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="add-url">Simulovaná URL (nikdy se nevolá)</label>
            <input id="add-url" type="search" value={newUrl} onChange={e => setNewUrl(e.target.value)} autoComplete="off" />
          </div>
          <div className="field">
            <label htmlFor="add-model">Demo model ID</label>
            <input id="add-model" type="search" value={newModel} onChange={e => setNewModel(e.target.value)} autoComplete="off" />
          </div>
        </div>
        <div className="actions">
          <button type="button" className="btn primary" onClick={addProvider}>
            <Plus size={16} aria-hidden /> Přidat demo profil
          </button>
        </div>
      </Panel>

      <Panel title="Syntetický registr demo modelů">
        <p className="help">
          Modely, velikosti kontextu a ceny níže jsou výhradně syntetická ukázková data (nejsou aktuální nabídkou poskytovatelů). Neznámé ceny zůstávají „nedostupné“.
        </p>
        <ul className="rows">
          {settings.models.map(m => (
            <li key={`${m.provider_id}-${m.model_id}`}>
              <p>
                <span className="mono">{m.model_id}</span> <strong>{m.label}</strong>{' '}
                {!m.supports_temperature && <Badge tone="warn">nepodporuje temperature</Badge>}
              </p>
              <p className="small muted">
                Kontext: {val(m.context_window)} · Cena / 1k tokenů: {m.cost_per_1k_tokens_usd == null ? val(null) : `$${m.cost_per_1k_tokens_usd}`}
              </p>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}
