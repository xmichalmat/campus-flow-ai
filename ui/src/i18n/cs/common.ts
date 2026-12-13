// Czech text shared across screens.
export const common = {
  // BCP 47 tags: full locale for date and time formatting, language for case-insensitive search.
  locale: 'cs-CZ',
  lang: 'cs',
  days: ['Pondělí', 'Úterý', 'Středa', 'Čtvrtek', 'Pátek', 'Sobota', 'Neděle'],
  daysShort: ['Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne'],
  unavailable: 'nedostupné',
  sourceUnavailable: 'původ nedostupný',
  period: (periodId: number | string) => `perioda ${periodId}`,
  noActiveDataset: 'Není aktivní dataset.',
  tableScroll: 'Tabulka, posouvá se vodorovně',
  showMore: (count: number) => `Zobrazit další (${count})`,
  devNames: 'Interní názvy pro vývojáře',
};
