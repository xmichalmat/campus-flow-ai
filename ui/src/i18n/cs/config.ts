// Czech text of the planning screen: run configuration and the summary before the explicit start.
export const config = {
  title: 'Plánování',
  // The import link is rendered between the two parts.
  needsDatasetBefore: 'Plánování potřebuje přijatý dataset. ',
  importLink: 'Importujte dataset',
  needsDatasetAfter: ' a vraťte se sem.',

  // Follow-up run notice; the run ID and case ID are rendered between the parts.
  followUp: {
    run: 'Navazující běh k běhu ',
    andCase: ' a případu ',
    feedback: (feedbackIds: string) => `. Předává potvrzené připomínky jako měkké požadavky: ${feedbackIds}`,
    end: '. Použije stejný snímek dat.',
  },

  // Configuration panel
  configTitle: 'Konfigurace běhu',
  mode: 'Režim',
  // Keyed by the backend mode code.
  modeHelp: {
    fresh: 'Nový rozvrh bez existujících přiřazení. Nelze spustit, pokud vstup obsahuje tvrdé zámky.',
    replan: 'Oprava existujícího rozvrhu. Všechny tvrdé zámky se zachovají.',
    validate_existing: 'Pouze kontrola existujícího rozvrhu. Výstupem je validační report, ne řešení solveru.',
  },
  modeNotOffered: 'Systém tento režim nenabízí.',
  noExistingSchedule: 'Dataset neobsahuje existující rozvrh.',
  unavailable: (reason: string) => `Nedostupné: ${reason}`,
  planner: 'Plánovač',
  budgetLabel: 'Časový rozpočet (sekundy)',
  budgetRange: (min: number, max: number) => `Zadejte celé číslo od ${min} do ${max} sekund.`,
  budgetHelp: 'Vyčerpání rozpočtu není důkaz neřešitelnosti.',
  penalizeChanges: 'Penalizovat změny nezamčených přiřazení',
  demoScenario: 'Ukázkový průběh (DEMO)',
  methodProfile: 'Profil metody (DEMO konfigurace)',
  seedLabel: 'Seed (volitelný, celé číslo ≥ 0)',
  seedHelp: 'Parametr se uloží do metadat demo běhu; bez reálného solveru neovlivňuje optimalizaci.',
  conflictLimitLabel: 'Limit opakovaných konfliktů před eskalací (1–20)',
  softObjectivesLegend: 'Měkké cíle (podle schopností runtime)',
  settingsLink: 'Upravit demo providery v Nastavení',
  methodProfileSummary: 'Profil metody',
  seedSummary: 'Seed',
  conflictLimitSummary: 'Limit konfliktů',
  demoScenarioSummary: 'Demo scénář',

  // Summary panel
  summaryTitle: 'Shrnutí před spuštěním',
  dataset: 'Dataset',
  datasetRevision: (name: string, revision: number) => `${name}, revize ${revision}`,
  snapshot: 'Snímek dat',
  manifestHash: 'Hash manifestu',
  modeNotSelected: 'Nevybrán',
  notUsed: 'Nepoužívá se',
  budget: 'Časový rozpočet',
  seconds: (value: number) => `${value} s`,
  budgetInvalid: 'Neplatný',
  penalization: 'Penalizace změn',
  yes: 'Ano',
  no: 'Ne',
  gateG6: 'Brána G6 (prostředí běhu a režim)',
  cannotStart: 'Běh v tomto režimu nelze spustit. Blokující problémy se opravují ve vstupních datech mimo aplikaci.',
  starting: 'Spouští se…',
  startRun: 'Spustit plánování',
  // Why the start button is disabled.
  blockedReason: {
    offline: 'Bez spojení nelze běh spustit.',
    noMode: 'Vyberte režim.',
    noPlanner: 'Není k dispozici žádný podporovaný plánovač.',
    checking: 'Systém ověřuje režim.',
    checkFailed: 'Ověření režimu selhalo, běh nelze spustit.',
    issues: 'Běh blokují problémy uvedené ve shrnutí.',
    budget: 'Opravte časový rozpočet.',
    starting: 'Čeká se na potvrzení spuštění a ID běhu.',
  },
};
