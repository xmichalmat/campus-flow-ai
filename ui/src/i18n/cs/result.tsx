// Czech text of the result screen: verdict, validation, feedback, follow-up run and export.
// A .tsx file because a few sentences wrap inline elements supplied by the component.
import type { ReactNode } from 'react';

export const result = {
  title: 'Výsledek',
  runNotFinished: (runId: ReactNode, planningLink: ReactNode) => <>Běh {runId} ještě neskončil. Průběh sledujte v {planningLink}.</>,
  noRunFinished: (planningLink: ReactNode) => <>Zatím neskončil žádný běh. Začněte v {planningLink}.</>,
  // Text of the link passed to the two sentences above.
  planningLink: 'Plánování',
  loadFailed: (error: string) => `Výsledek se nepodařilo načíst: ${error}`,
  loading: 'Načítání výsledku…',
  runPicker: 'Běh (předchozí výsledky zůstávají zachovány)',
  // Appended to a run option, hence the leading comma.
  followsRun: (parentRunId: string) => `, navazuje na ${parentRunId}`,

  verdict: {
    valid: 'Všechny události jsou přiřazeny, žádné tvrdé porušení, nezávislé přehrání prošlo. Platný rozvrh nemusí být optimální.',
    validationOnly: (hardViolations: number, missing: number) =>
      `Kontrola našla ${hardViolations} tvrdých porušení a ${missing} chybějících přiřazení. Solver se nespouštěl.`,
    notValid: 'Tento výsledek není platný úplný rozvrh. Zastavení ani vyčerpání pokusů nejsou důkazem neřešitelnosti.',
  },

  summary: {
    title: 'Shrnutí běhu',
    runId: 'ID běhu',
    parentRun: 'Rodičovský běh',
    // Appended to the parent run ID, hence the leading comma.
    parentCase: (caseId: string) => `, případ ${caseId}`,
    noParentRun: 'Žádný',
    dataset: 'Dataset',
    datasetRevision: (name: string, revision: number) => `${name}, revize ${revision}`,
    snapshot: 'Snímek dat',
    mode: 'Režim',
    planner: 'Plánovač',
    notUsed: 'Nepoužívá se',
    timeBudget: 'Časový rozpočet',
    seconds: (count: number) => `${count} s`,
    penalization: 'Penalizace změn',
    yes: 'Ano',
    no: 'Ne',
    feedbackPassed: 'Předané připomínky',
    noFeedback: 'Žádné',
    runStatus: 'Stav běhu',
    solverStatus: 'Stav solveru',
    noSolver: 'Nepoužívá se, běh bez solveru',
    // Follows the solver status.
    solverStatusNote: '(nenahrazuje nezávislé ověření)',
    duration: 'Doba běhu',
    softMetrics: 'Metriky měkkých cílů',
    backendVersion: 'Verze systému',
    gitRevision: 'Git revize',
  },

  validation: {
    title: 'Nezávislá validace',
    assigned: 'Přiřazeno',
    missing: 'Chybějící přiřazení',
    noneMissing: 'Žádné',
    hardViolationsTotal: 'Tvrdá porušení celkem',
    independentReplay: 'Nezávislé přehrání',
    byRule: 'Rozpad tvrdých porušení podle pravidla',
    collisions: 'Kolize přiřazených událostí',
  },

  checkedSchedule: 'Kontrolovaný rozvrh',
  finalSchedule: 'Výsledný rozvrh',

  feedback: {
    title: 'Připomínky',
    binding: (runId: ReactNode, snapshotId: ReactNode, revision: ReactNode) => (
      <>Vazba (automaticky): běh {runId}, snímek dat {snapshotId}, revize rozvrhu {revision}. Připomínka je měkký požadavek, rozvrh sama nezmění.</>
    ),
    target: 'Cíl',
    events: 'Události',
    type: 'Typ',
    preferredDay: 'Preferovaný den',
    preferredPeriod: 'Preferovaná perioda',
    preferredRoom: 'Preferovaná místnost',
    choose: 'Vyberte',
    reason: 'Odůvodnění',
    reasonHelp: 'Volný text se ukládá jako prostý text k posouzení člověkem. Není to instrukce pro model. Tvrdá změna vstupu (například dostupnost učitele) vyžaduje nový dataset.',
    submit: 'Odeslat připomínku',
    // Why the feedback cannot be submitted right now.
    blocked: {
      offline: 'Bez spojení nelze připomínku odeslat ani schválit.',
      noReason: 'Doplňte odůvodnění.',
      noEvent: 'Vyberte aspoň jednu událost.',
      noTarget: 'Vyberte, koho nebo čeho se připomínka týká.',
      needsEvent: 'Tento typ připomínky potřebuje konkrétní událost.',
      noTime: 'Vyberte preferovaný den a periodu.',
      noRoom: 'Vyberte preferovanou místnost.',
    },
    none: 'K tomuto běhu zatím není žádná připomínka. Vyplňte formulář, nebo klikněte na událost v rozvrhu.',
    meta: (author: string, createdAt: string, revision: number, target: string) => `${author}, ${createdAt}, revize ${revision}, cíl: ${target}`,
    wholeScheduleTarget: 'celý rozvrh',
    // Both are appended to the meta line, hence the leading comma.
    requestedSlot: (slot: string) => `, požadováno: ${slot}`,
    requestedRoom: (room: string | undefined) => `, požadovaná místnost: ${room}`,
    interpretation: (kind: string, text: string) => `Interpretace systému (${kind}): ${text}`,
    approvedByOperator: 'Schváleno operátorem',
    approveInterpretation: 'Schválit interpretaci',
  },

  replan: {
    title: 'Nové přeplánování z připomínek',
    none: 'Žádná připomínka není přijata k přeplánování. Nejdřív schvalte interpretaci systému u strukturované připomínky.',
    feedbackForNewRun: 'Připomínky pro nový běh',
    needsNewDataset: 'Nedostupné: vyžaduje nový připravený dataset a nový import.',
    prepare: 'Připravit nový běh',
    otherRunActive: 'Jiný běh právě běží.',
    confirmInPlanning: 'Nový běh potvrdíte spuštěním v Plánování. Tento výsledek zůstane zachován.',
    chooseFeedback: 'Vyberte aspoň jednu připomínku.',
    help: 'Nový běh použije stejný snímek dat a zachová tvrdé zámky. Opětovný import výsledku jako existujícího rozvrhu musí připravit externí nástroj (existing_schedule.json, zámky, nový manifest). Aplikace výsledný schedule.json za vstupní balíček neprohlašuje.',
  },

  export: {
    title: 'Export',
    incomplete: 'DEMO DRAFT — neúplný nebo neplatný výstup',
    download: 'Stáhnout',
    help: 'Soubory vytváří systém ze skutečného snapshotu výsledku (filtry rozvrhu export nemění). Jsou to výstupy běhu, ne vstupní dataset.',
  },
  openInTimetable: 'Otevřít v samostatném Rozvrhu',
  openAssistant: 'Asistent rozvrhu (MOCK)',

  dev: { verdict: 'Verdikt', runStatus: 'Stav běhu', solverStatus: 'Stav solveru', mode: 'Režim' },
};
