import { useEffect, useState, type FormEvent } from 'react';
import { live, type ModelRole, type ProviderCheck, type ProviderConfig, type ProviderId, type ProviderProfile } from '../api/http';
import { Badge, Notice, Panel } from '../components/ui';
import { errorText, useStore } from '../store';
import { t } from '../i18n';

const EXTERNAL_PROVIDERS: [ProviderId, string][] = [
  ['openrouter', 'OpenRouter'],
  ['cloudflare', 'Cloudflare Workers AI'],
  ['gemini', 'Google AI Studio'],
  ['groq', 'Groq'],
];
const ALL_PROVIDERS: [ProviderId, string][] = [['ollama', 'Ollama (místní)'], ...EXTERNAL_PROVIDERS];
const ROLES: [ModelRole, string, string][] = [
  ['default', 'Hlavní model plánování', 'Rozhodování vlastníků předmětů a poradní panel'],
  ['QUALITY_STRATEGY', 'Optimalizace kvality', 'Výběr operátorů pro zlepšení rozvrhu'],
  ['PEER', 'Vyjednávání agentů', 'Sémantická domluva mezi vlastníky'],
  ['PREFERENCE', 'Zpracování preferencí', 'Náhled živých preferencí nad výsledkem'],
  ['PDF_EXTRACTION', 'Extrakce PDF sylabů', 'Převod vlastních sylabů PDF do tabulek'],
];
const STATUS: Record<string, string> = {
  PROVIDER_DISABLED: 'Poskytovatel je vypnutý.',
  MODEL_AVAILABLE: 'Ollama běží a zvolený model je dostupný v místním inventáři.',
  MODEL_UNAVAILABLE: 'Vybraný model v místním inventáři Ollama chybí.',
  PROVIDER_UNAVAILABLE: 'Místní server Ollama není dostupný.',
  LOCAL_ONLY: 'Místní režim blokuje vzdálené služby.',
  CREDENTIAL_FIELDS_MISSING: 'Doplňte přístupové údaje.',
  PAID_ROUTING_BLOCKED: 'Vybraný model nemá povolenou bezplatnou variantu.',
  AUTHENTICATION_FAILED: 'Poskytovatel odmítl přístupové údaje.',
  PERMISSION_DENIED: 'Účet nebo projekt nedovolil přístup.',
  NETWORK_ERROR: 'Poskytovatel je dočasně nedostupný.',
  RATE_LIMITED: 'Poskytovatel omezil počet požadavků nebo čerpání kvóty.',
  METADATA_AVAILABLE_FREE_TIER_UNVERIFIED: 'Model byl nalezen. Podmínky nulové ceny vyžadují ověření; inference je blokována.',
  FREE_TIER_UNVERIFIED: 'Ověřte aktuální podmínky nulové ceny zvoleného modelu a účtu.',
  ZERO_COST_ELIGIBLE: 'Nulová cena a kvóta byly ověřeny. Lze spustit jeden test s fiktivním obsahem.',
  INFERENCE_VERIFIED: 'Test s fiktivním obsahem vrátil platnou strukturovanou odpověď.',
  SYNTHETIC_PROBE_ALREADY_USED: 'Povolený pokus pro tohoto poskytovatele je vyčerpaný.',
  SYNTHETIC_PROBE_ATTESTATION_REQUIRED: 'Před testem potvrďte oprávnění a nulovou cenu.',
  TIMEOUT: 'Odpověď poskytovatele překročila časový limit.',
  PROVIDER_OVERLOADED: 'Poskytovatel hlásí dočasné přetížení.',
  INVALID_RESPONSE: 'Odpověď poskytovatele neodpovídá očekávanému formátu.',
  MODEL_IDENTITY_MISMATCH: 'Odpovídající model se liší od ověřené volby.',
  BILLING_BLOCKED: 'Vrácený údaj o ceně vyřadil poskytovatele z testu s nulovou cenou.',
};

export function SettingsScreen() {
  const dataset = useStore().dataset;
  const [config, setConfig] = useState<ProviderConfig | null>(null);
  const [checks, setChecks] = useState<Partial<Record<ProviderId, ProviderCheck>>>({});
  const [removals, setRemovals] = useState<Partial<Record<ProviderId, boolean>>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [consent, setConsent] = useState(false);

  const refresh = async () => {
    try {
      setConfig(await live.providerConfig());
      setChecks({});
      setRemovals({});
      setError(null);
    } catch (problem) { setError(errorText(problem)); }
  };
  useEffect(() => { void refresh(); }, []);

  const setProfile = (id: ProviderId, patch: Partial<ProviderProfile>) => {
    setConfig(current => current && ({
      ...current,
      providers: { ...current.providers, [id]: { ...current.providers[id], ...patch } },
    }));
    setChecks(current => ({ ...current, [id]: undefined }));
    setNotice(null);
  };

  const setPrimaryOllamaModel = (model: string) => {
    setConfig(current => {
      if (!current) return current;
      const nextAssignments = { ...current.assignments };
      for (const [role] of ROLES) {
        if (role !== 'PDF_EXTRACTION' && nextAssignments[role].provider === 'ollama') {
          nextAssignments[role] = { provider: 'ollama', model };
        }
      }
      return {
        ...current,
        providers: { ...current.providers, ollama: { ...current.providers.ollama, model } },
        assignments: nextAssignments,
      };
    });
    setChecks(current => ({ ...current, ollama: undefined }));
    setNotice(null);
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!config || busy) return;
    const secretUpdates: Partial<Record<ProviderId, string | null>> = {};
    for (const [id] of EXTERNAL_PROVIDERS) {
      const field = event.currentTarget.elements.namedItem(`credential-${id}`);
      if (field instanceof HTMLInputElement) {
        if (removals[id]) secretUpdates[id] = null;
        else if (field.value.trim()) secretUpdates[id] = field.value;
        field.value = '';
      }
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await live.saveProviderConfig(config, secretUpdates);
      setConfig(saved);
      setChecks({});
      setRemovals({});
      setNotice(`Nastavení modelů bylo uloženo (revize ${saved.revision}).`);
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  const test = async (id: ProviderId, synthetic = false) => {
    setConsent(false);
    setError(null);
    setChecks(current => ({ ...current, [id]: undefined }));
    setBusy(true);
    try {
      const check = await live.testProvider(id, synthetic);
      setChecks(current => ({ ...current, [id]: check }));
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  const localModels = config?.available_local_models ?? [];
  const ollama = config?.providers.ollama;
  const primaryModel = config?.assignments.default.model || ollama?.model || '';
  const modelInInventory = localModels.includes(primaryModel);
  const selectableLocalModels = primaryModel && !localModels.includes(primaryModel)
    ? [primaryModel, ...localModels]
    : localModels;

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.app.nav.settings}</h1>
        {config && (
          <Badge tone={localModels.length > 0 && modelInInventory ? 'ok' : 'warn'}>
            {localModels.length > 0 ? `Ollama: ${localModels.length} modelů` : 'Ollama nedostupná'}
          </Badge>
        )}
      </div>

      {error && <Notice tone="danger">{error}</Notice>}
      {notice && <Notice tone="ok">{notice}</Notice>}

      {!config ? (
        <Panel title="Načítání nastavení">
          <button type="button" className="btn" onClick={() => void refresh()}>Načíst nastavení</button>
        </Panel>
      ) : (
        <form onSubmit={event => void save(event)}>
          <Panel
            title="Místní modely (Ollama)"
            actions={
              <button type="button" className="btn" disabled={busy} onClick={() => void test('ollama')}>
                Otestovat připojení Ollama
              </button>
            }
          >
            <p className="help">
              Zpracování probíhá lokálně přes Ollama (teplota {config.requested_temperature}). Žádná data z rozvrhu se neodesílají externím poskytovatelům.
            </p>

            <div className="toolbar">
              <label className="field grow" htmlFor="primary-ollama-model">
                Hlavní model pro plánování
                {selectableLocalModels.length > 0 ? (
                  <select
                    id="primary-ollama-model"
                    value={primaryModel}
                    onChange={event => setPrimaryOllamaModel(event.target.value)}
                  >
                    {selectableLocalModels.map(model => (
                      <option key={model} value={model}>
                        {model}{localModels.includes(model) ? '' : ' (není v inventáři)'}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    id="primary-ollama-model"
                    required
                    maxLength={160}
                    value={primaryModel}
                    onChange={event => setPrimaryOllamaModel(event.target.value)}
                  />
                )}
              </label>

              <label className="field" htmlFor="ollama-url">
                Místní adresa Ollama
                <select
                  id="ollama-url"
                  value={ollama?.base_url ?? 'http://127.0.0.1:11434'}
                  onChange={event => setProfile('ollama', { base_url: event.target.value })}
                >
                  <option>http://127.0.0.1:11434</option>
                  <option>http://localhost:11434</option>
                </select>
              </label>
            </div>

            {localModels.length > 0 ? (
              <p className="small muted">
                Nalezené nainstalované modely: <span className="mono">{localModels.join(', ')}</span>
              </p>
            ) : (
              <Notice tone="warn">V místní službě Ollama nebyl nalezen žádný model. Zkontrolujte, že Ollama běží.</Notice>
            )}

            {checks.ollama && (
              <Notice tone={checks.ollama.status === 'MODEL_AVAILABLE' ? 'ok' : 'warn'}>
                <span role="status">{STATUS[checks.ollama.status] ?? checks.ollama.status}</span>
              </Notice>
            )}

            <div className="actions">
              <button type="submit" className="btn primary" disabled={busy}>Uložit nastavení</button>
              <button type="button" className="btn" disabled={busy} onClick={() => void refresh()}>Obnovit z uloženého</button>
              <a className="btn" href="#/planning">Pokračovat na Plánování</a>
            </div>
          </Panel>

          <Panel title="Podrobné přiřazení rolí">
            <details>
              <summary>Nastavit samostatné modely pro jednotlivé role (kvalita, vyjednávání, preference, extrakce PDF)</summary>
              <div style={{ display: 'grid', gap: 12, marginTop: 12 }}>
                {ROLES.map(([role, labelText, helpText]) => {
                  const selection = config.assignments[role];
                  const effectiveModel = selection.model ?? config.providers[selection.provider].model;
                  return (
                    <fieldset key={role} className="toolbar">
                      <legend>{labelText} <span className="small muted">({helpText})</span></legend>
                      <label className="field">
                        Poskytovatel
                        <select
                          value={selection.provider}
                          onChange={event => {
                            const provider = event.target.value as ProviderId;
                            setConfig({ ...config, assignments: { ...config.assignments, [role]: { provider, model: null } } });
                            setNotice(null);
                          }}
                        >
                          {ALL_PROVIDERS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                        </select>
                      </label>
                      <label className="field grow">
                        Model
                        {selection.provider === 'ollama' && localModels.length > 0 ? (
                          <select
                            value={effectiveModel}
                            onChange={event => {
                              setConfig({
                                ...config,
                                assignments: { ...config.assignments, [role]: { ...selection, model: event.target.value || null } },
                              });
                              setNotice(null);
                            }}
                          >
                            {(!localModels.includes(effectiveModel) ? [effectiveModel, ...localModels] : localModels).map(m => (
                              <option key={m} value={m}>{m}</option>
                            ))}
                          </select>
                        ) : (
                          <input
                            maxLength={160}
                            value={selection.model ?? ''}
                            placeholder={config.providers[selection.provider].model}
                            onChange={event => {
                              setConfig({
                                ...config,
                                assignments: { ...config.assignments, [role]: { ...selection, model: event.target.value || null } },
                              });
                              setNotice(null);
                            }}
                          />
                        )}
                      </label>
                    </fieldset>
                  );
                })}
              </div>
            </details>
          </Panel>

          <Panel title="Pokročilé nastavení a externí poskytovatelé">
            <details>
              <summary>Pouze místní režim, OpenRouter, Cloudflare, Google AI Studio, Groq a přepisy pro vlastníky</summary>
              <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={config.local_only}
                    onChange={event => setConfig({ ...config, local_only: event.target.checked })}
                  />
                  Pouze místní zpracování (doporučeno pro hybridní a školní data)
                </label>

                <label className="check">
                  <input
                    type="checkbox"
                    checked={config.providers.ollama.enabled}
                    onChange={event => setProfile('ollama', { enabled: event.target.checked })}
                  />
                  Povolit poskytovatele Ollama
                </label>

                {EXTERNAL_PROVIDERS.map(([id, title]) => {
                  const provider = config.providers[id];
                  const check = checks[id];
                  return (
                    <Panel
                      key={id}
                      title={title}
                      actions={
                        <button type="button" className="btn" disabled={busy} onClick={() => void test(id)}>
                          Ověřit model a nulovou cenu
                        </button>
                      }
                    >
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={provider.enabled}
                          onChange={event => setProfile(id, { enabled: event.target.checked })}
                        />
                        Povolit poskytovatele
                      </label>
                      <div className="toolbar">
                        <label className="field">
                          Model
                          <input
                            required
                            maxLength={160}
                            value={provider.model}
                            onChange={event => setProfile(id, { model: event.target.value })}
                          />
                        </label>
                        <label className="field">
                          Nový přístupový klíč
                          <input
                            name={`credential-${id}`}
                            type="password"
                            autoComplete="new-password"
                            maxLength={2048}
                            disabled={!!removals[id]}
                            placeholder={config.credentials[id] ? 'Uloženo · prázdné pole zachová klíč' : 'Klíč chybí'}
                          />
                        </label>
                        {config.credentials[id] && (
                          <label className="check">
                            <input
                              type="checkbox"
                              checked={!!removals[id]}
                              onChange={event => setRemovals({ ...removals, [id]: event.target.checked })}
                            />
                            Při uložení odebrat klíč
                          </label>
                        )}
                        {id === 'cloudflare' && (
                          <label className="field">
                            Account ID
                            <input
                              value={provider.account_id ?? ''}
                              maxLength={32}
                              onChange={event => setProfile(id, { account_id: event.target.value || null })}
                            />
                          </label>
                        )}
                      </div>
                      {check && (
                        <div>
                          <p role="status">
                            {check.model && <strong>{check.model} · </strong>}
                            {STATUS[check.status] ?? 'Poskytovatele nelze ověřit.'}
                            {check.missing.map(field => (field === 'credential' ? ' Chybí klíč.' : ' Chybí Account ID.'))}
                          </p>
                          {check.status === 'ZERO_COST_ELIGIBLE' && !check.synthetic_probe_used && (
                            <fieldset>
                              <legend>Jednorázový test připojení</legend>
                              <label className="check">
                                <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
                                Povolím jeden požadavek s fiktivním obsahem při ověřené nulové ceně.
                              </label>
                              <button type="button" className="btn" disabled={busy || !consent} onClick={() => void test(id, true)}>
                                Spustit bezplatný fiktivní test
                              </button>
                            </fieldset>
                          )}
                        </div>
                      )}
                    </Panel>
                  );
                })}

                {dataset && (
                  <Panel title={`Vlastníci datasetu · ${dataset.name}`}>
                    <p className="small muted">Volby platí pouze pro tento otisk datasetu. Bez vlastní volby se použije hlavní model plánování.</p>
                    {dataset.agents.map(agent => {
                      const owners = config.owner_overrides[dataset.snapshot_id] ?? {};
                      const selection = owners[agent.agent_id];
                      const update = (provider: ProviderId | '', model: string | null) => {
                        const next = { ...owners };
                        if (provider) next[agent.agent_id] = { provider, model };
                        else delete next[agent.agent_id];
                        setConfig({ ...config, owner_overrides: { ...config.owner_overrides, [dataset.snapshot_id]: next } });
                      };
                      return (
                        <fieldset key={agent.agent_id} className="toolbar">
                          <legend>{agent.agent_id} · {agent.topic}</legend>
                          <label className="field">
                            Poskytovatel
                            <select value={selection?.provider ?? ''} onChange={event => update(event.target.value as ProviderId | '', null)}>
                              <option value="">Zděděný výchozí model</option>
                              {ALL_PROVIDERS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                            </select>
                          </label>
                          {selection && (
                            <label className="field">
                              Model
                              <input
                                maxLength={160}
                                value={selection.model ?? ''}
                                placeholder={config.providers[selection.provider].model}
                                onChange={event => update(selection.provider, event.target.value || null)}
                              />
                            </label>
                          )}
                        </fieldset>
                      );
                    })}
                  </Panel>
                )}

                <div className="actions">
                  <button type="submit" className="btn primary" disabled={busy}>Uložit pokročilé nastavení</button>
                </div>
              </div>
            </details>
          </Panel>
        </form>
      )}
    </div>
  );
}
