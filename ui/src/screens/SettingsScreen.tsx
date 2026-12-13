import { useEffect, useState, type FormEvent } from 'react';
import { live, type ModelRole, type ProviderCheck, type ProviderConfig, type ProviderId, type ProviderProfile } from '../api/http';
import { Notice, Panel } from '../components/ui';
import { errorText, useStore } from '../store';
import { t } from '../i18n';

const PROVIDERS: [ProviderId, string][] = [
  ['ollama', 'Ollama'], ['openrouter', 'OpenRouter'], ['cloudflare', 'Cloudflare Workers AI'],
  ['gemini', 'Google AI Studio'], ['groq', 'Groq'],
];
const ROLES: [ModelRole, string][] = [
  ['default', 'Výchozí model vlastníka'], ['QUALITY_STRATEGY', 'Strategie kvality'],
  ['PEER', 'Vyjednávání'], ['PREFERENCE', 'Preference'], ['PDF_EXTRACTION', 'Extrakce PDF'],
];
const STATUS: Record<string, string> = {
  PROVIDER_DISABLED: 'Poskytovatel je vypnutý.',
  MODEL_AVAILABLE: 'Model je v inventáři. Inference nebyla součástí tohoto testu.',
  MODEL_UNAVAILABLE: 'Vybraný model v inventáři chybí.',
  PROVIDER_UNAVAILABLE: 'Místní inventář není dostupný.',
  LOCAL_ONLY: 'Místní režim blokuje vzdálené služby.',
  CREDENTIAL_FIELDS_MISSING: 'Doplňte přístupové údaje.',
  PAID_ROUTING_BLOCKED: 'Vybraný model nemá povolenou bezplatnou variantu.',
  AUTHENTICATION_FAILED: 'Poskytovatel odmítl přístupové údaje.',
  PERMISSION_DENIED: 'Účet nebo projekt nedovolil přístup.',
  NETWORK_ERROR: 'Poskytovatel je dočasně nedostupný.',
  RATE_LIMITED: 'Poskytovatel omezil počet požadavků nebo čerpání kvóty.',
  METADATA_AVAILABLE_FREE_TIER_UNVERIFIED: 'Model byl nalezen. Podmínky nulové ceny stále vyžadují ověření; inference je blokována.',
  FREE_TIER_UNVERIFIED: 'Podmínky nulové ceny nebyly ověřeny. Síťový požadavek byl zablokován.',
};

export function SettingsScreen() {
  const dataset = useStore().dataset;
  const [config, setConfig] = useState<ProviderConfig | null>(null);
  const [checks, setChecks] = useState<Partial<Record<ProviderId, ProviderCheck>>>({});
  const [removals, setRemovals] = useState<Partial<Record<ProviderId, boolean>>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
    setConfig(current => current && ({ ...current, providers: {
      ...current.providers, [id]: { ...current.providers[id], ...patch },
    } }));
    setChecks(current => ({ ...current, [id]: undefined }));
    setNotice(null);
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!config || busy) return;
    const secretUpdates: Partial<Record<ProviderId, string | null>> = {};
    for (const [id] of PROVIDERS) {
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
      setConfig(await live.saveProviderConfig(config, secretUpdates));
      setChecks({});
      setRemovals({});
      setNotice('Nastavení je uložené.');
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  const test = async (id: ProviderId) => {
    setError(null);
    setChecks(current => ({ ...current, [id]: undefined }));
    setBusy(true);
    try {
      const check = await live.testProvider(id);
      setChecks(current => ({ ...current, [id]: check }));
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };

  return <div className="page">
    <h1>{t.app.nav.settings}</h1>
    {error && <Notice tone="danger">{error}</Notice>}
    {notice && <Notice tone="ok">{notice}</Notice>}
    {!config ? <button className="btn" onClick={() => void refresh()}>Načíst nastavení</button> :
      <form onSubmit={event => void save(event)}>
        <Panel title="Přístup k modelům">
          <label className="check"><input type="checkbox" checked={config.local_only}
            onChange={event => setConfig({ ...config, local_only: event.target.checked })} /> Pouze místní zpracování</label>
          <p>Požadovaná teplota {config.requested_temperature}. Vzdálené volání potřebuje ověřené bezplatné oprávnění.</p>
        </Panel>
        {PROVIDERS.map(([id, title]) => {
          const provider = config.providers[id];
          const check = checks[id];
          return <Panel key={id} title={title} actions={<button type="button" className="btn" disabled={busy}
            onClick={() => void test(id)}>Otestovat uložené nastavení</button>}>
            <label className="check"><input type="checkbox" checked={provider.enabled}
              onChange={event => setProfile(id, { enabled: event.target.checked })} /> Povolit poskytovatele</label>
            <div className="toolbar">
              <label className="field">Model<input required maxLength={160} value={provider.model}
                list={id === 'ollama' ? 'ollama-models' : undefined}
                onChange={event => setProfile(id, { model: event.target.value })} /></label>
              {id === 'ollama' ? <label className="field">Místní adresa
                <select value={provider.base_url ?? 'http://127.0.0.1:11434'}
                  onChange={event => setProfile(id, { base_url: event.target.value })}>
                  <option>http://127.0.0.1:11434</option><option>http://localhost:11434</option>
                </select>
              </label> : <>
                <label className="field">Nový přístupový klíč<input name={`credential-${id}`} type="password"
                  autoComplete="new-password" maxLength={2048} disabled={!!removals[id]}
                  placeholder={config.credentials[id] ? 'Uloženo · prázdné pole zachová klíč' : 'Klíč chybí'} /></label>
                {config.credentials[id] && <label className="check"><input type="checkbox" checked={!!removals[id]}
                  onChange={event => setRemovals({ ...removals, [id]: event.target.checked })} /> Při uložení odebrat klíč</label>}
              </>}
              {id === 'cloudflare' && <label className="field">Account ID<input value={provider.account_id ?? ''}
                maxLength={32} onChange={event => setProfile(id, { account_id: event.target.value || null })} /></label>}
            </div>
            {check && <p role="status">{STATUS[check.status] ?? 'Poskytovatele nelze ověřit.'}
              {check.missing.map(field => field === 'credential' ? ' Chybí klíč.' : ' Chybí Account ID.')}
              {check.models.length > 0 && ` Dostupné modely: ${check.models.join(', ')}.`}</p>}
          </Panel>;
        })}
        <datalist id="ollama-models">{config.available_local_models.map(model => <option key={model} value={model} />)}</datalist>
        <Panel title="Role modelů">
          {ROLES.map(([role, label]) => {
            const selection = config.assignments[role];
            return <fieldset key={role} className="toolbar">
              <legend>{label}</legend>
              <label className="field">Poskytovatel<select value={selection.provider} onChange={event => {
                const provider = event.target.value as ProviderId;
                setConfig({ ...config, assignments: { ...config.assignments, [role]: { provider, model: null } } });
              }}>{PROVIDERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
              <label className="field">Model<input maxLength={160} list={selection.provider === 'ollama' ? 'ollama-models' : undefined}
                value={selection.model ?? ''} placeholder={config.providers[selection.provider].model}
                onChange={event => setConfig({ ...config, assignments: { ...config.assignments,
                  [role]: { ...selection, model: event.target.value || null } } })} /></label>
            </fieldset>;
          })}
        </Panel>
        {dataset && <Panel title={`Vlastníci · ${dataset.name}`}>
          <p>Volby platí pouze pro tento otisk datasetu. Bez vlastní volby se použije výchozí model vlastníka.</p>
          {dataset.agents.map(agent => {
            const owners = config.owner_overrides[dataset.snapshot_id] ?? {};
            const selection = owners[agent.agent_id];
            const update = (provider: ProviderId | '', model: string | null) => {
              const next = { ...owners };
              if (provider) next[agent.agent_id] = { provider, model };
              else delete next[agent.agent_id];
              setConfig({ ...config, owner_overrides: { ...config.owner_overrides, [dataset.snapshot_id]: next } });
            };
            return <fieldset key={agent.agent_id} className="toolbar">
              <legend>{agent.agent_id} · {agent.topic}</legend>
              <label className="field">Poskytovatel<select value={selection?.provider ?? ''} onChange={event =>
                update(event.target.value as ProviderId | '', null)}>
                <option value="">Zděděný výchozí model</option>
                {PROVIDERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select></label>
              {selection && <label className="field">Model<input maxLength={160} value={selection.model ?? ''}
                placeholder={config.providers[selection.provider].model} onChange={event =>
                  update(selection.provider, event.target.value || null)} /></label>}
            </fieldset>;
          })}
        </Panel>}
        <div className="actions">
          <button type="submit" className="btn primary" disabled={busy}>Uložit nastavení</button>
          <button type="button" className="btn" disabled={busy} onClick={() => void refresh()}>Načíst uložené nastavení</button>
        </div>
      </form>}
  </div>;
}
