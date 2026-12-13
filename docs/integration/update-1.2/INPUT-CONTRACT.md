# Vstupy pro automatické doplnění v Update 1.2

Normalizovaný vstup zůstává ve formátu [`campusflowai/1.0`](../../../components/campusflow-data-prep/docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md). Příprava přijímá jeden ZIP s PDF nebo více samostatných PDF. Rozpracovaný job uchovává otisky zdrojů a vazbu na identitu modelu, prompty, schémata a zdrojové soubory extraktoru. Pokračování s jinou vazbou vyžaduje novou úlohu. Hotová kompatibilní extrakce se při obnovení neopakuje.

Ke generování je nutný JSON objekt `approved` (výslovné povolení simulace), `synthetic_sources_attested` (výchozí `false`) a `profile`. Profil přijímá celočíselné `seed`, `students`, `groups`, `owners`, `rooms`, `buildings`, `days`, `slots` a `minutes`. Výchozí profil používá hodnoty 42, 1000, 20, 20, 40, 4, 5, 6 a 75. V klientu se pro nejvýše pět PDF nabízí 36 studentů, 3 skupiny a vlastníci, 8 místností a 2 budovy. Jeden vlastník odpovídá jedné skupině. Základní kalendář začíná v 08:00, používá 15minutové přestávky a po třetím bloku 45 minut.

Vstupní `CourseDraft` nese zdrojový otisk, stranu a citaci. Deterministická část vyžaduje doloženou nebo ručně zkontrolovanou identitu předmětu, typ komponenty, identifikátor jediného odpovědného vyučujícího, počet paralelek, týdenní frekvenci, délku odpovídající jednomu bloku, typ místnosti a podmínku odlišných dnů. Uvedené vybavení se zachová v přesné způsobilé doméně sekce. Víc vyučujících, nerozpoznané vybavení, nejasné hodnoty nebo neslučitelné délky vyžadují kontrolu. ECTS nenahrazuje délku ani frekvenci. Když předmět uvádí počet studentů, profil se musí vejít do doložených počtů.

| Tabulky | Význam při automatickém doplnění |
| --- | --- |
| `dataset_meta.json`, `academic_calendar.json` | Verze, klasifikace, původ a kalendář. Uživatelská metadata vyžadují odpovídající klasifikaci a zapnutou provenanci. |
| `buildings.csv`, `building_travel.csv`, `rooms.csv` | Konečný katalog a úplná směrová matice. Syntetické časy přesunů jsou ilustrativní. |
| `teachers.csv`, `sections.csv`, `planning_ownership.csv` | Doložené identity, sekce a odvozené rozdělení práce. Povolené místnosti zůstávají samostatně pro každou sekci. |
| `groups.csv`, `agents.csv`, `students.csv`, `study_plans.csv` | Syntetické kohorty, jedno zastoupení každé skupiny, přesné zápisy do sekcí a ukázkové priority. |

Smíšený režim zachovává bajty všech přiložených tabulek. Nepřiložené tabulky se dopočítají. Vynechané volitelné sloupce dostupnosti, preferencí a vybavení používají označené výchozí hodnoty. Cizí identifikátory a omezení se automaticky nepřepisují. Pokud dodané tabulky tvoří závislou skupinu, doplňte odpovídající vazby nebo nahrajte opravenou sadu. Například vlastní skupiny musí souhlasit se studenty, zástupci a sekcemi. Syntetické hodnoty předpokládají otevřenou dostupnost, omezenou kapacitu a konzistentní skupiny studentů napříč povinnými komponentami. Změnu profilu nebo faktů ověřte novým sestavením. Aplikace nezveřejňuje neúspěšný výstup ani řešitelský důkaz.

Nejasný a reálný původ při syntetickém doplnění znamená `hybrid`. Čistě fiktivní zdroje lze po výslovném potvrzení zpracovat jako `synthetic`, pokud žádná přiložená tabulka nepřidává neurčený původ. Obojí zachovává nezávislý stav validity balíčku a řešitelnosti. Na hybridní balíček se před použitím uplatní místní autorizace.
