// Czech labels for backend codes, grouped by the field they describe.
export const codes = {
  runStatus: {
    STARTING: 'Spouští se', RUNNING: 'Běží', WAITING_FOR_HUMAN: 'Čeká na rozhodnutí', PAUSED: 'Pozastaveno', VALIDATING: 'Finální validace',
    STOPPING: 'Zastavuje se', STOPPED: 'Zastaveno', FINISHED: 'Dokončeno', FAILED: 'Selhalo', TIMEOUT: 'Vypršel časový limit',
  },
  phase: {
    init: 'Inicializace', local: 'Lokální návrhy', conflicts: 'Řešení konfliktů', arbitration: 'Arbitráž', optimization: 'Optimalizace',
    validation: 'Finální validace', solving: 'Centrální solver',
    READY: 'Připraveno', RUNNING: 'Probíhá plánování', HUMAN_HANDOFF: 'Čeká na rozhodnutí',
    DONE: 'Dokončeno', SCOPED_REVIEW: 'Dokončeno v upraveném rozsahu', PAUSED: 'Pozastaveno',
    CANCELLED: 'Zastaveno', VALIDATED_EXISTING: 'Zkontrolováno',
  },
  agentState: {
    IDLE: 'Čeká', LOCAL_SEARCH: 'Hledá lokálně', NEGOTIATING: 'Vyjednává', WAITING_REPLY: 'Čeká na odpověď', ARBITRATION: 'Arbitráž', DONE: 'Dokončil', ERROR: 'Chyba',
  },
  gate: { G0: 'Transport', G1: 'Integrita', G2: 'Struktura', G3: 'Vztahy', G4: 'Sémantika', G5: 'Diagnostika řešitelnosti', G6: 'Prostředí běhu a režim' },
  gateState: { PENDING: 'Čeká', RUNNING: 'Probíhá', PASSED: 'Prošla', FAILED: 'Selhala', SKIPPED: 'Přeskočena', NOT_EVALUATED: 'Vyhodnotí se po výběru režimu' },
  importStatus: { UPLOADING: 'Nahrává se', VALIDATING: 'Validuje se', ACCEPTED: 'Přijato', REJECTED: 'Odmítnuto' },
  severity: { ERROR: 'Chyba', WARNING: 'Varování', INFO: 'Informace' },
  solvability: { NOT_TESTED: 'Netestováno', FEASIBLE: 'Řešitelné', INFEASIBLE: 'Prokazatelně neřešitelné', UNKNOWN: 'Neznámé (není důkaz neřešitelnosti)' },
  mode: { fresh: 'Nový rozvrh', replan: 'Přeplánování', validate_existing: 'Kontrola existujícího rozvrhu' },
  planner: { multiagent: 'Víceagentní', centralized: 'Centralizovaný' },
  source: {
    LLM: 'LLM', DETERMINISTIC: 'Deterministické', FORCED: 'Vynucené', FALLBACK: 'Náhradní postup', MOCK_REPLAY: 'Demo přehrávání', HUMAN: 'Člověk', SYSTEM: 'Systém',
  },
  caseStatus: { OPEN: 'Otevřený', NEGOTIATING: 'Vyjednává se', ARBITRATION: 'Arbitráž', WAITING_FOR_HUMAN: 'Čeká na rozhodnutí', VERIFYING: 'Ověřuje se', RESOLVED: 'Vyřešený' },
  caseType: {
    room: 'Místnost', teacher: 'Učitel', student: 'Studenti', availability: 'Dostupnost', capacity: 'Kapacita', equipment: 'Vybavení', transfer: 'Přesun mezi budovami', lock: 'Tvrdý zámek',
  },
  actor: { coordinator: 'Koordinátor', validator: 'Validátor', solver: 'Solver', human: 'Operátor' },
  action: {
    DEFER: 'Odložit', ABORT: 'Ukončit', RESUME: 'Pokračovat',
    APPROVE_ALTERNATIVE: 'Schválit alternativu', REJECT_ALTERNATIVE: 'Odmítnout alternativu', REQUEST_ALTERNATIVE: 'Požádat o novou alternativu',
    ADD_PREFERENCE: 'Přidat upřesnění', KEEP_OPEN: 'Ponechat otevřené', TERMINATE_RUN: 'Ukončit běh', APPROVE_UNLOCK: 'Schválit interní odemčení',
  },
  decisionState: { ACCEPTED: 'Přijato', VERIFYING: 'Ověřuje se', APPLIED: 'Aplikováno', REJECTED: 'Odmítnuto', REQUIRES_NEW_RUN: 'Vyžaduje nový běh' },
  verification: { VERIFIED: 'Ověřeno', UNVERIFIED: 'Neověřeno', FAILED: 'Ověření selhalo' },
  verdict: {
    VALID_COMPLETE: 'Platný úplný rozvrh', INCOMPLETE: 'Neúplný rozvrh', INVALID: 'Rozvrh s tvrdými porušeními', UNKNOWN: 'Stav neznámý',
    STOPPED: 'Běh zastaven, výsledek není platný', FAILED: 'Běh selhal', TIMEOUT: 'Vypršel časový limit, rozvrh je neúplný',
    UNRESOLVED_ESCALATION: 'Nevyřešená eskalace, rozvrh neúplný', VALIDATION_REPORT: 'Validační report existujícího rozvrhu',
  },
  solverStatus: { FEASIBLE: 'Řešitelné', OPTIMAL: 'Optimální', INFEASIBLE: 'Neřešitelné', NO_CANDIDATE: 'Žádný kandidát', UNKNOWN: 'Neznámý' },
  replay: { PASSED: 'Prošlo', FAILED: 'Selhalo', NOT_RUN: 'Neproběhlo' },
  feedbackType: { COMMENT: 'Obecný komentář', PREFER_TIME: 'Preferovat jiný čas', PREFER_ROOM: 'Preferovat místnost', KEEP_ASSIGNMENT: 'Zachovat přiřazení', REVIEW_CONFLICT: 'Přezkoumat konflikt' },
  feedbackScope: { SCHEDULE: 'Celý rozvrh', EVENTS: 'Vybrané události', GROUP: 'Skupina', TEACHER: 'Učitel', ROOM: 'Místnost' },
  feedbackStatus: { DRAFT: 'Koncept', SUBMITTED: 'Odesláno', ACCEPTED_FOR_REPLAN: 'Přijato k přeplánování', REJECTED: 'Odmítnuto', APPLIED: 'Použito', NOT_APPLIED: 'Nepoužito' },
  interpretation: { SOFT_PREFERENCE: 'Měkká preference', DIAGNOSTIC_QUERY: 'Diagnostický dotaz', NEEDS_NEW_DATASET: 'Vyžaduje nový dataset' },
  priority: { P: 'P (povinný)', PV: 'PV (povinně volitelný)', V: 'V (volitelný)' },
  kind: { board: 'Rozvrh a návrhy', conflict: 'Konflikty', negotiation: 'Vyjednávání', arbitration: 'Arbitráž', solver: 'Solver', human: 'Lidský vstup', lifecycle: 'Životní cyklus', agent: 'Stavy agentů' },
  count: { events: 'Výukové události', components: 'Komponenty', sections: 'Sekce', groups: 'Skupiny', students: 'Studenti', teachers: 'Učitelé', agents: 'Agenti', buildings: 'Budovy', rooms: 'Místnosti' },
};
