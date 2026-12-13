# CampusFlow AI · první integrace aplikace

**Výsledek: READY_WITH_LIMITATIONS** pro lokální demonstraci. Živý průchod vytvořil
54 z 54 přiřazení, nezávislá validace potvrdila úplnost a nula tvrdých porušení.
Připravená extrakce použila vydané predikce. Plánování použilo živé strategie Ollama.

## Výchozí stav a historie

Původní checkout byl na `format-prepper` se shodou s `origin/format-prepper`.
Index a sledované i běžné nesledované soubory byly čisté. V původním pracovním
stromu byl již ignorovaný `.DS_Store`. Výchozí `main` odpovídala `origin/main`.
Repozitář měl jediný pracovní strom.

| Zdroj | Ověřený commit |
| --- | --- |
| `main` před integrací | `4b9bf84b66f2363ca73e83b4d81f370df5c3debc` |
| `engine` | `a9510f6c3a90fb196172f57d0642b0179f8416f2` |
| `ui` | `564764a89a8cf6dc383206edf90cc55273e93e40` |
| `format-prepper` | `0406939566542f05e058850f1a20c9f1b420c6b8` |

Větve měly společného předka ve výchozí `main`. Integrační větev
`integration/full-application` vznikla z tohoto commitu a postupně sloučila
`engine` (`006320f`), `ui` (`a4d0d60`) a `format-prepper` (`4bc7979`).
Jediný konflikt vznikl v `.gitignore`. Pravidla obou větví byla spojena a
kořenové pravidlo pro `runs/` bylo ukotveno, aby neblokovalo přibalený zmrazený běh
přípravy dat. Komponenty a jejich historie zůstaly zachované.

Implementační commit je `5bb29bc9d116d13e3e4343830af54060a1882897`.
Závěrečný dokumentační commit je následný integrační tip. Přesné ověřené SHA
tohoto tipu, stav lokální `main` a výsledek úklidu jsou v doprovodném delivery
manifestu a souboru `git-verification.json` v archivu důkazů. Remote `origin`
zůstal ve výchozím stavu. Push nebyl proveden.

## Architektura a rozhraní

- `src/campusflow/` nadále poskytuje H68_ACTIVE a kanonické HTTP API. Nástroje pro
  plánování, vyjednávání, matematické sondy, kontrolu souhlasu a validaci používají
  dosavadní implementaci. Algoritmy plánování se během integrace neměnily.
- `ui/` používá produkční adaptér pro stávající endpointy a zachovává obrazovky,
  stavový model i vizuální styl. Výchozí cesta nevolá simulátor. Adaptér mapuje
  aliasované entity, nahrává ZIP, hlídá revize a zobrazuje potvrzené snímky tabule.
  Stream přenáší reálné události a navazuje od posledního kurzoru. Při výpadku SSE
  je k dispozici stránkované HTTP čtení. Časy, které API neposkytuje, zůstávají
  neznámé. Modelová účast a fallback vycházejí z odpovědi enginu.
- Stejný origin na loopbacku obsluhuje lokální Vite proxy. Uživatel během
  bootstrapu vybere přístupový soubor pro roli `decision_maker`. Prohlížeč drží token
  v paměti, předává jej autentizovaným požadavkům a neposílá ho ve veřejném buildu
  ani v URL. Backend dále ověřuje origin a role. Formulář nastavení modelu ukazuje
  skutečný inventář, připravenost a role. Přiřazení se mění v soukromém TOML a
  načítá se při startu. Požadovaná teplota je `0.01`.
- `components/campusflow-data-prep/` zůstává samostatnou aplikací s vlastním
  prostředím. Nové endpointy `/preparation/jobs` poskytují omezenou úlohu, stav
  a zrušení. Backend spouští explicitní argumenty bez shellu s pracovním adresářem
  komponenty, odděleným prostředím procesu, časovým limitem a dočasnými kopiemi.
  Zrušení ukončí proces úlohy. Kanonický import má samostatný stav validace.
  Živá extrakce sdílí jeden slot pro místní inference s plánováním. Report krátké
  živé extrakce zůstává podkladem k ruční kontrole.
- Integrace nepřidává měnící se závislosti ani dalšího poskytovatele. Kimi byl
  dostupný v inventáři e-INFRA, ale oba poradní dotazy na teplotě `0.0` skončily
  odpovědí `empty_response`. Poslaly pouze obecné popisy bez zdrojů a dat.
  Kontrolu rozhraní jsem dokončil lokálně.

## Dataset a provedený průchod

Vydaný ZIP je syntetický `DEMO:SEED42:MATCHED`, `campusflowai/1.0`, revize 2.
Jeho SHA-256 je `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431`.
Manifest má SHA-256 `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10`.
Přímý HTTP import vrátil `ACCEPTED` bez konverze. Porovnání devíti kolekcí
v původním ZIPu s objekty kanonického importéru potvrdilo shodu všech zadaných
polí a kalendáře. Zahrnuje to identifikátory, vazby událostí a sekcí, zápisy
studentů, vlastnictví, priority, povolené místnosti, dostupnost a přesuny.
Ověřeno bylo 54 událostí, 29 sekcí a 29 komponent, 50 studentů, 5 skupin,
5 agentů, 7 vyučujících, 13 místností, 2 budovy a kalendář 5 × 6.

Backend poté spustil připravenou úlohu. CLI ověřilo uložené extrakce pro 25 PDF,
aplikovalo tři auditované opravy a vytvořilo shodný manifest. Všechna datová
členění prošla kontrolou součtů kanonickým importérem. Prohlížeč vybral tento
importovaný dataset a spustil H68_ACTIVE.

| Měření | Pozorování |
| --- | --- |
| Stav a ukončení | `DONE` / `FEASIBLE` |
| Úplnost a nezávislá validace | 54/54, 0 chybějících, 0 duplicit, 0 tvrdých porušení |
| Poskytovatel, model a náklady | Místní Ollama, `qwen3.5:4b`, 0 USD externích API |
| Účast vlastníků | 5 z 5. Pět přijatých a použitých návrhů, 10 potvrzených owner operací s modelovým zdrojem. |
| Atribuce | `PRODUCT_HYBRID_COMPLETE`, 0 potvrzených fallback operací |
| Kvalita velkého dema | `QUALITY_END / NOT_APPLICABLE`, bez modelové sondy kvality v tomto běhu |
| Kvalita kontrolního datasetu | `QUALITY_STRATEGY` přijala modelovou volbu `HOTSPOT_SWAP_2`. CP-SAT ji použil v jedné sondě, která nenašla přípustné zlepšení. |
| Export | Platný ZIP, ověřený SHA-256 z HTTP a CRC. Rozvrh v ZIP byl shodný s potvrzenou tabulí. |

První průchod v Chrome vykonal výběr tokenu, nastavení, přípravu, spuštění,
monitorování reálných událostí, výsledek a stažení. Druhý průchod z finálního
checkoutu přes `start.sh` znovu ověřil přihlášení, připravený import, zobrazení
rozvrhu a export existujícího výsledku. Po očekávaných 401 před výběrem tokenu
nebyly zaznamenány chyby konzole ani neúspěšné požadavky. Oba porty byly po
řízeném zastavení uzavřené.

## Opravy a otevřené položky

- Běžící engine může mezi čtením snímku a odesláním příkazu zvýšit revizi.
  Adaptér opakuje výhradně explicitně odmítnutou zastaralou podmínku, omezeně
  a se stejným ID požadavku. Živé opakování potvrdilo pauzu, obnovu i zrušení.
- První volně formulovaná preference vrátila `CLARIFY`. Další přesné zadání
  vrátilo `PREVIEW_READY`. Schválení vytvořilo nezávisle platný navazující výsledek.
  UI používá skutečný identifikátor schváleného návrhu.
- V reálném rozhraní jsou skryté ovládací prvky asistenta, simulátoru a ručních
  změn rozvrhu, které API nenabízí. Interaktivní úprava přiřazení modelů zůstává
  v hostitelském TOML.
- Živá jednodokumentová extrakce nebyla spuštěna. Handoff rozhodnutí a
  fallback při výpadku SSE nebyly vyvolány v živém browserovém průchodu. Handoff
  a sekvence mají regresní pokrytí. Formátovač zůstává bez OCR a plně
  připnutého lockfilu. Použitá teplota v Ollama zůstává nepotvrzená.
- Build hlásí větší frontendový balík. Backend test klient vydal varování o
  deprecaci integrace s `httpx`. Produkční sestavení i relevantní testy prošly.

## Akceptační brány

| Brána | Stav | Ověření |
| --- | --- | --- |
| I01 Komponenty a historie | PASS | Tři normální merge commity, původní reference zachovány. |
| I02 Instalace a build | PASS | Instalace do izolovaných prostředí, produkční build, skutečné importní cesty. |
| I03 Start služeb | PASS | Samostatný backend, produkční frontend a řízené zastavení. |
| I04 Skutečné API | PASS | Chrome použil normální produkční cestu a spustil živý běh. |
| I05 Auth a modely | PASS | Role bearer, stejný origin, 401/403 a reálné modely. |
| I06 Původní dataset | PASS | Kanonický import, shoda všech zadaných polí a kalendáře. |
| I07 Připravený dataset | PASS | Oddělený proces, auditované opravy, shodný manifest, platný import. |
| I08 Živý hybridní rozvrh | PASS | 54/54, skutečné strategie, nezávislá validace; modelová kvalita doložena samostatně. |
| I09 Průběh a výsledky | PASS | Skutečné události a tabule, validace, kvalita a export. |
| I10 Regrese | PASS | 99 engine/backend, 46 Format Prepper, 31 frontend. |
| I11 Reprodukce | PASS | Start z finálního checkoutu, [příručka](QUICKSTART.md). |
| I12 Git a důkazy | PASS | Kontrola indexu, syntetického ZIP a výstupů, ověřený manifest. |

Podrobné příkazy a inventář HTTP zkoušek jsou v [TEST-RESULTS.md](TEST-RESULTS.md).
