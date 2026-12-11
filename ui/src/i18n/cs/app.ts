// Czech text of the application shell: top bar, navigation and connection state.
export const app = {
  name: 'CampusFlowAI',
  skipToContent: 'Přeskočit na obsah',
  mainNav: 'Hlavní navigace',
  nav: { datasets: 'Datasety', planning: 'Plánování', result: 'Výsledek' },
  caseWaiting: 'Případ čeká na rozhodnutí',
  casesWaiting: (count: number) => `Případy čekající na rozhodnutí: ${count}`,
  connectionLost: 'Spojení ztraceno, stav je zastaralý',
  connectionActive: 'Spojení aktivní',
  mockBadge: 'DEMO / MOCK',
  mockBadgeTitle: 'Data a události jsou ukázkové (demo režim). Nejde o skutečné výpočty.',
  loading: 'Načítání stavu…',
};
