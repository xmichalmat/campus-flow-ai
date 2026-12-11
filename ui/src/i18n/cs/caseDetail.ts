// Czech text of the case screen: conflict detail, escalation dossier and the human decision.
export const caseDetail = {
  backToMonitoring: 'Zpět na monitoring',
  loadFailed: (error: string) => `Případ se nepodařilo načíst: ${error}`,
  loading: 'Načítání případu…',
  // Followed by the case ID.
  title: 'Případ',
  // The three headlines are followed by a full stop and the case summary.
  humanDecisionRequested: 'Systém žádá lidské rozhodnutí',
  humanDecisionWasRequested: 'Systém si vyžádal lidské rozhodnutí',
  runEndedUndecided: 'Běh skončil dřív, než byl případ rozhodnut',
  toDecision: 'Přejít k rozhodnutí',

  identity: {
    title: 'Identita a stav',
    run: 'Běh',
    boardRevision: 'Aktuální revize rozvrhu',
    conflictType: 'Typ konfliktu',
    rule: 'Pravidlo',
    affectedParticipants: 'Dotčení účastníci',
    parties: 'Strany',
    affectedGroups: 'Dotčené skupiny',
    attempts: 'Pokusy o řešení',
    lastFailure: 'Důvod posledního neúspěchu',
    transfer: 'Přesun mezi budovami',
    transferDetail: (fromBuildingId: string, toBuildingId: string, availableMin: number, requiredMin: number) =>
      `${fromBuildingId} do ${toBuildingId}: k dispozici ${availableMin} min, potřeba ${requiredMin} min`,
  },

  events: {
    title: 'Dotčené události',
    event: 'Událost',
    component: 'Komponenta',
    owner: 'Vlastník',
    committedAssignment: 'Potvrzené přiřazení',
    // Appended directly after the slot text, hence the leading space.
    hardLockSuffix: ' (tvrdý zámek)',
  },
  unassigned: 'Nepřiřazeno',

  facts: {
    title: 'Fakta a argumenty stran',
    verified: 'Ověřeno',
    unverified: 'Neověřeno',
    verifiedArgument: 'Ověřený argument',
    unverifiedArgument: 'Neověřený argument',
    unknown: 'Neznámé',
  },

  history: {
    title: 'Historie nabídek, vet a pokusů',
    infeasibleProof: 'Důkaz neřešitelnosti',
    infeasibleProven: 'Ano, doloženo',
    infeasibleNotProven: 'Ne, není doložen',
    solverState: 'Stav solveru',
    budgetExhausted: 'Vyčerpání rozpočtu',
    yes: 'Ano',
    no: 'Ne',
    escalationHelp: 'Vyčerpání povolených pokusů znamená eskalaci, ne důkaz matematické neřešitelnosti.',
  },

  alternatives: {
    title: 'Dostupné alternativy',
    none: 'Systém žádnou alternativu nenašel.',
    rejectedByOperator: 'Odmítnuta operátorem',
    event: 'Událost',
    before: 'Před',
    after: 'Po',
    impacts: 'Dopady',
    preconditions: 'Předpoklady',
    select: (alternativeId: string) => `Vybrat alternativu ${alternativeId} pro rozhodnutí`,
  },

  decision: {
    title: 'Rozhodnutí',
    noActions: 'V tomto případu teď není nabízena žádná akce.',
    runEnded: 'Běh už skončil, rozhodnutí nelze odeslat. Pokračovat lze jen novým během, který připravíte z Výsledku nebo z evidence rozhodnutí níže.',
    offeredActions: 'Nabízené akce',
    // Followed by the impact text from the backend.
    impact: 'Dopad:',
    // Followed by the reason from the backend.
    unavailable: 'Nedostupné:',
    alternative: 'Alternativa',
    noAlternative: 'Žádná alternativa není k dispozici.',
    chooseAlternativeAbove: 'zatím nevybrána. Vyberte ji v panelu Dostupné alternativy.',
    commentRequired: 'Komentář (povinný)',
    commentOptional: 'Komentář (nepovinný)',
    commentHelp: 'Komentář se uloží do auditní evidence případu jako prostý text.',
    // Followed by the board revision number.
    confirm: 'Rozumím dopadům a potvrzuji rozhodnutí nad revizí rozvrhu',
    send: 'Odeslat rozhodnutí',
    locksHelp: 'Importované tvrdé zámky nelze v probíhajícím běhu uvolnit. Konfliktní zámky se opravují ve vstupních datech a novým importem.',
    staleRevision: 'Stav případu se mezitím změnil. Zkontrolujte aktuální údaje a potvrďte rozhodnutí znovu.',
    verificationFailed: 'Ověření rozhodnutí selhalo. Rozvrh se nezměnil a případ znovu čeká na rozhodnutí.',
    // Followed by the label of the decision state.
    currentState: 'Aktuální stav rozhodnutí:',
    // Why the decision cannot be sent right now.
    blocked: {
      offline: 'Bez spojení nelze rozhodnutí odeslat.',
      noAction: 'Vyberte akci.',
      noAlternative: 'Vyberte alternativu.',
      noComment: 'Doplňte komentář, u této akce je povinný.',
      notConfirmed: 'Potvrďte, že rozumíte dopadům.',
      sending: 'Rozhodnutí odesláno, čeká se na odpověď.',
    },
  },

  log: {
    title: 'Evidence rozhodnutí',
    meta: (at: string, comment: string) => `${at}, komentář: ${comment}`,
    noComment: 'bez komentáře',
    // "handoffBefore <handoff ID> handoffAfter"
    handoffBefore: 'Předání',
    handoffAfter: 'je uloženo. Původní běh nepokračuje automaticky.',
    newRunAfterThisOne: 'Nový běh lze připravit, až tento skončí.',
    prepareLinkedRun: 'Připravit nový běh s vazbou na případ',
  },

  dev: { reason: 'Důvod eskalace', actions: 'Nabízené akce', decisions: 'Rozhodnutí a jejich stav', lastReply: 'Poslední odpověď' },
};
