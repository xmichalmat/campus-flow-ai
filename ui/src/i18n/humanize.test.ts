import { describe as describeSuite, expect, it } from 'vitest';
import type { RunEvent } from '../api/types';
import { describe, fmtTime } from './index';

const liveEvent = (type: string, payload: Record<string, unknown>): RunEvent => ({
  schema_version: 'ui-events/1.0',
  run_id: 'run1',
  seq: 1,
  timestamp: '',
  type,
  board_revision: 1,
  actor_id: 'O1',
  decision_source: 'DETERMINISTIC',
  payload: { backend_source: 'DETERMINISTIC', ...payload },
});

describeSuite('Update 1.4 Czech event humanization', () => {
  it('humanizes OWNER_STRATEGY and LAST_CHANCE_SEARCH with preference deviations', () => {
    const strat = describe(
      liveEvent('OWNER_STRATEGY', { backend_source: 'MODEL', status: 'ACCEPTED', choice: 'EARLY', model: 'qwen3.5:4b', consumed: true }),
      null,
    );
    expect(strat.text).toBe('Volba strategie agenta');
    expect(strat.result).toContain('Přijato');
    expect(strat.result).toContain('dřívější bloky dne');
    expect(strat.result).toContain('qwen3.5:4b');

    const lc = describe(
      liveEvent('LAST_CHANCE_SEARCH', {
        phase: 'CONFLICT_CLOSURE',
        status: 'COMMITTED',
        newly_assigned: 1,
        preference_deviations: { outside_teacher_preferred: ['E1'], outside_early_slots: [], relocated_events: ['E2'] },
      }),
      null,
    );
    expect(lc.text).toBe('Automatické hledání volných termínů (přesun blokující události)');
    expect(lc.result).toContain('Uloženo do rozvrhu');
    expect(lc.result).toContain('+1 událostí');
    expect(lc.result).toContain('mimo preferované časy (1)');
    expect(lc.result).toContain('přesunuto 1');
  });

  it('omits empty timestamp placeholder instead of rendering nedostupné', () => {
    expect(fmtTime('')).toBe('');
  });
});
