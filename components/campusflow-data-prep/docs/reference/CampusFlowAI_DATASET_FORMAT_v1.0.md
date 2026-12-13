# CampusFlowAI — Normalizovaný formát plánovacích dat

**Verze kontraktu:** `campusflowai/1.0`  
**Stav:** návrh specifikace k implementaci a schválení (draft)  
**Základ:** export MENDELU v0.3-hybrid, formát `campus-v2.0`  
**Určení:** veřejné vstupní rozhraní aplikace CampusFlowAI, nezávislé na univerzitě a zdroji dat.

## 1. Účel a hranice rozhraní

CampusFlowAI přijímá **hotový normalizovaný plánovací problém** a volitelně také už existující rozvrh. Nezáleží na tom, zda vstup pochází z UIS, Excelu, školního ERP, ručního formuláře nebo syntetického generátoru. Přípravu, čištění, deduplikaci, aproximace a převod z cizích formátů musí provést uživatel nebo samostatná pomocná aplikace před importem.

```mermaid
flowchart TD
  A[UIS / Excel / ERP / ruční zadání] --> B[Externí konvertor a příprava dat]
  B --> C[CampusFlowAI dataset v1.0]
  C --> D[Import a striktní validace]
  D --> E[Interní plánovací model]
  E --> F[Centralizovaný nebo víceagentní plánovač]
  F --> G[Společný validátor výsledku]
  G --> H[Výsledný rozvrh]
```

Import nesmí odhadovat kapacity, doplňovat učitele, sestavovat skupiny, slučovat předměty podle jmen, generovat události, provádět scraping ani automaticky přepisovat nevalidní hodnoty. Může ověřit vstup, vytvořit indexy a deterministicky sestavit interní reprezentaci bez změny významu dat. Syntetická data jsou povolena, ale musí být připravena předem a označena v metadatech.

Pojem „rozvrh“ rozlišujeme:

| Pojem | Význam |
|---|---|
| Planning problem | Předměty/komponenty, skupiny, zdroje, události a omezení. Povinný vstup. |
| Existing schedule | Existující přiřazení událostí k místnostem a časům. Volitelný vstup pro replanning, nikoli náhrada problému. |
| Reference schedule | Referenční řešení pro nezávislé vyhodnocení. Není součástí plánovacího vstupu. |
| Result schedule | Nově vypočítaný výstup CampusFlowAI. |

## 2. Rozsah první verze

Kontrakt 1.0 reprezentuje jeden opakující se typový týden jednoho akademického období. Kalendář má explicitní nepravidelně rozmístěné, ale stejně dlouhé a nepřekrývající se časové bloky. Každá událost zabírá právě jeden blok. Všechny sekce jedné výukové komponenty mají stejný počet bloků a stejného vyučujícího.

Není podporováno: střídání sudého/lichého týdne, termínové výjimky a svátky, více vyučujících v jedné události, výuka zabírající více souvislých slotů, online místnosti, nepravidelná výuka, individuální časová okna v rámci slotu nebo různé délky slotů. Takové případy nelze zjednodušit bez výslovného rozhodnutí při přípravě dat. Pokud budou potřeba, patří do další verze kontraktu a plánovacího modelu.

Tento návrh zachovává většinu struktury `campus-v2.0`, ale není jeho binárně kompatibilní kopií. Nové soubory a pole jsou návrhové požadavky na CampusFlowAI, nikoli tvrzení, že současný runtime je již umí načíst.

## 3. Balíček a verzování

Dataset je adresář nebo ZIP s následujícími soubory přímo v kořeni balíčku. ZIP je transportní obal, nikoli odlišný datový formát. Bez vnořeného druhého archivu.

```text
my-university-dataset/
  catalog_manifest.json      # povinné: verze a integrita
  calendar.json              # povinné: časová mřížka
  buildings.json             # povinné: budovy a přesuny
  rooms.json                 # povinné: místnosti a vybavení
  teachers.json              # povinné: vyučující a dostupnost
  groups.json                # povinné: skupiny (nové)
  students.json              # povinné: anonymní účastníci
  agents.json                # povinné: logické plánovací jednotky
  courses.json               # povinné: plánovatelné komponenty předmětů
  sections.json              # povinné: konkrétní paralelky a přípustné místnosti
  events.json                # povinné: jednotlivé požadované bloky
  existing_schedule.json     # volitelné: stávající přiřazení a zámky
  provenance.json            # volitelné: zdroj a původ dat
```

Výstupní rozvrh, výzkumné reporty, referenční witness, konfigurace LLM a surová osobní data do vstupního balíčku nepatří. Aplikace nepřebírá ani nespouští kód ze ZIPu. Všechny soubory, kromě manifestu samotného, musí být uvedeny v manifestu; neznámé soubory jsou v profilu 1.0 odmítnuty.

### 3.1 Obecná pravidla JSON

- UTF-8 bez BOM, validní JSON podle RFC 8259, bez komentářů, duplicitních klíčů, NaN, Infinity a trailing commas.
- Kořen souboru je objekt pouze u manifestu, kalendáře a provenance; ostatní soubory mají kořen pole objektů.
- Všechna uvedená pole jsou povinná, není-li výslovně řečeno jinak. Žádné `null`, implicitní defaulty ani neznámá pole.
- ID je case-sensitive neprázdný řetězec, max. 128 znaků, ve formátu `[A-Za-z0-9][A-Za-z0-9._:-]*`. ID je neprůhledné: nesmí se parsovat význam z prefixu ani vyžadovat číselný formát. Unikátní v rámci typu entity a datasetu, stabilní mezi revizemi. Např. `MENDELU:BRNO:A` a `MENDELU:LEDNICE:A` jsou odlišná ID.
- Textové názvy jsou neprázdné UTF-8 řetězce. Nejsou klíči identity. Nesmí obsahovat řídicí znaky. Pole odkazů neobsahují duplicity. Pořadí entit není významové.
- `integer` je celé číslo, `boolean` je JSON `true`/`false`; stringy `"10"` a `"true"` nelze zaměnit za čísla či booleany.
- Hodnota `0` znamená skutečně nulovou modelovanou kapacitu daného vybavení, nikoli neznámou hodnotu. Prázdné `unavailable_slots` znamená dostupnost ve všech slotech daného kalendáře; prázdné preference znamenají žádnou deklarovanou preferenci.
- Všechna fakta, předpoklady a odhady již musí být použitelné jako vstup. Pokud parametr není znám, konvertor jej musí explicitně vyřešit, nebo dataset není připraven k importu. Import nesmí odhadovat.

### 3.2 Základní typy

`Slot = { "day": integer, "period": integer }` — oba odkazy do kalendáře. `Assignment = { "event_id": ID, "day": integer, "period": integer, "room_id": ID }` — jedno konkrétní přiřazení. `RoomType = BASIC | COMPUTER | CHEMISTRY | ELECTRO`. `Priority = P | PV | V`. `BoardType = NONE | WHITEBOARD | SMART` (nově normativně uzavřený slovník). Rozšíření enumů vyžaduje podporu plánovače, ne pouhé povolení nového řetězce.

### 3.3 Manifest — `catalog_manifest.json`

| Pole | Typ | Význam |
|---|---|---|
| `format_version` | string | přesně `campusflowai/1.0` |
| `dataset_id` | ID | stabilní identita problému |
| `revision` | integer >= 1 | verze obsahu téhož datasetu |
| `name` | string | název pro UI |
| `academic_period` | string | označení období, např. `2026/2027-ZS` nebo `experiment-01` |
| `data_kind` | enum | `real`, `hybrid`, `synthetic` — deklarace dodavatele, nikoli certifikace reality |
| `files` | array | objekty `{file: string, sha256: string}` pro všechny ostatní přítomné soubory |

`file` je přesný povolený název souboru, nikoli cesta. `sha256` je 64 malých hex znaků SHA-256 z přesných bajtů souboru. Manifest nehashuje sám sebe. Identitu konkrétního importovaného snapshotu tvoří též SHA-256 bajtů manifestu. Hash kontroluje integritu, nikoli autenticitu odesílatele. Změna obsahu vyžaduje nový manifest a revizi. Major změna kontraktu se nesmí automaticky přijímat; neznámá verze je chyba. Uložené výsledky musí odkazovat na přesný snapshot.

## 4. Čas a fyzické zdroje

### 4.1 `calendar.json`

Objekt:

| Pole | Typ | Význam |
|---|---|---|
| `days` | integer[] | neprázdný seznam unikátních dnů, 0 = pondělí, …, 6 = neděle |
| `periods` | object[] | neprázdný seznam bloků společných pro každý den |
| `periods[].period` | integer >= 0 | unikátní ID bloku; nemusí být souvislé |
| `periods[].start_minute` | integer | minuty od místní půlnoci, 0–1439 |
| `periods[].end_minute` | integer | konec v minutách, 1–1440, výlučný |

Intervaly `[start_minute, end_minute)` musí mít kladnou, pro všechny bloky stejnou délku, bez vzájemného překryvu. Identifikátor periody neurčuje pořadí; chronologii určuje `start_minute`. Mezery jsou přestávky. Slot je kartézský součin `days × periods`. Nepředpokládat 5 dnů, 6 bloků ani 75 minut. Čas je lokální rozvrhový čas; verze 1.0 nepoužívá absolutní datum nebo časové pásmo k výpočtu.

### 4.2 `buildings.json`

| Pole | Typ | Význam |
|---|---|---|
| `building_id` | ID | identita budovy |
| `dominant_type` | RoomType | orientační typ budovy, metadata, ne tvrdé omezení |
| `travel_minutes` | map<ID, integer >= 0> | čas potřebný na přesun z této budovy do každé budovy v datasetu |

Každý řádek matice obsahuje právě všechny `building_id`, včetně vlastního s hodnotou 0. Matice smí být asymetrická (směr od zdroje k cíli); pokud runtime asymetrii nepodporuje, odmítne takový dataset explicitně. Nepředpokládat názvy A–D ani automatickou nulovou vzdálenost mezi odlišnými budovami. Přesuny mezi místnostmi v téže budově jsou v tomto modelu nulové. Neexistující cestu lze vyjádřit konzervativní konečnou dobou delší než celý modelovaný den; 0 není zákaz přesunu.

### 4.3 `rooms.json`

| Pole | Typ | Význam |
|---|---|---|
| `room_id` | ID | identita místnosti |
| `building_id` | ID | FK do buildings |
| `room_type` | RoomType | hlavní plánovací typ |
| `capacity` | integer >= 1 | maximální počet účastníků podle zadaného modelu |
| `equipment` | object | kapacity a schopnosti níže |
| `unavailable_slots` | Slot[] | tvrdá nedostupnost |

Povinná pole `equipment`:

| Pole | Typ | Význam |
|---|---|---|
| `pc_count` | integer >= 0 | dostupné pracovní stanice pro účastníky |
| `chemistry_count` | integer >= 0 | chemická pracoviště |
| `electro_count` | integer >= 0 | elektrotechnická pracoviště |
| `isolated_circuit` | boolean | schopnost pro elektrotechnickou výuku |
| `board` | BoardType | deklarovaný typ tabule |

Kapacita místnosti není počet počítačů. Vybavení může být větší než modelovaná kapacita místnosti; nelze z něj automaticky dopočítat fyzická sedadla. Importovaný katalog vyjadřuje disponibilní zdroje v rámci scénáře, ne nezávisle ověřené fyzické skutečnosti.

## 5. Účastníci a agenti

### 5.1 `teachers.json`

| Pole | Typ | Význam |
|---|---|---|
| `teacher_id` | ID | stabilní pseudonym vyučujícího |
| `course_ids` | ID[] | komponenty, které tento vyučující skutečně vede v modelu |
| `unavailable_slots` | Slot[] | tvrdá nedostupnost |
| `preferred_periods` | integer[] | měkká preference bloků ve všech dnech, FK do calendar.periods |

Každá komponenta má právě jednoho vyučujícího. `course_ids` je inverzní index vztahu `courses.teacher_id` a musí mu přesně odpovídat. Nejde o katalog kvalifikací ani seznam všech předmětů, které by osoba mohla vyučovat. Pokud různé paralelky vedou různí učitelé, musí přípravná aplikace použít oddělené komponenty a korektně zachovat individuální zápisy. Preferované periody nejsou tvrdá dostupnost.

### 5.2 `groups.json` (nové)

| Pole | Typ | Význam |
|---|---|---|
| `group_id` | ID | identita kohorty/skupiny |
| `name` | string | uživatelský název |

Skupina je administrativní/logická příslušnost, ne paralelka předmětu. Jeden student je v právě jedné skupině. Jedna sekce může obsluhovat více skupin. Počet studentů není duplicitní autoritativní pole ve skupině; vypočte se z `students.group_id`. Pro verzi 1.0 má každá skupina alespoň jednoho studenta a právě jednoho agenta. Bez reálných individuálních dat je možné připravit konzistentní pseudonymní model účastníků před importem, ale nelze pouze nahradit zápisy celkovým počtem bez ztráty informace o kolizích.

### 5.3 `students.json`

| Pole | Typ | Význam |
|---|---|---|
| `student_id` | ID | neprůhledný pseudonym účastníka |
| `group_id` | ID | FK do groups |
| `enrolled_section_ids` | ID[] | skutečné modelované účasti, FK do sections |
| `unavailable_slots` | Slot[] | tvrdá nedostupnost |

Student navštěvuje všechny události všech sekcí, do kterých je zapsán. Nejvýše jedna sekce jedné komponenty na studenta. Student může mít více různých komponent téhož akademického předmětu (přednáška a cvičení). Kapacita a individuální kolize se odvozují právě z těchto zápisů, nikdy z celkového počtu členů skupiny nebo z priority agenta. Každá sekce má alespoň jednoho zapsaného studenta. Každý student má alespoň jeden zápis.

Očekávaný počet účastníků sekce `s`:

```text
attendees(s) = { student_id | s.section_id ∈ student.enrolled_section_ids }
demand(s) = |attendees(s)|
```

### 5.4 `agents.json`

| Pole | Typ | Význam |
|---|---|---|
| `agent_id` | ID | logická plánovací jednotka |
| `group_id` | ID | právě jedna reprezentovaná skupina |
| `home_building_id` | ID | referenční budova, metadata (nikoli omezení lokality) |
| `theme` | string | jméno/tematický popis agenta |
| `memberships` | array | unikátní objekty `{course_id: ID, priority: Priority}` |

`P` = povinný, `PV` = povinně volitelný, `V` = volitelný. Jde o vztah komponenty ke skupině, nikoli univerzální vlastnost předmětu. Členství neznamená automaticky individuální zápis. Všechny komponenty navštěvované členy skupiny musí být uvedeny v memberships, ale volitelná nabídka může zůstat bez zápisu dané skupiny. Vlastnictví komponenty je nezávislé na počtu agentů, kteří ji využívají. Jeden vlastník, více členství. Vlastník musí mít komponentu ve svých memberships. Agenti zde nejsou LLM modely; výběr Qwen, DeepSeek či jiného modelu a vyjednávací protokol patří do runtime konfigurace, nikoli datového kontraktu.

Centralizovaný solver pracuje nad identickým problémem a stejnými tvrdými omezeními jako agentní větev. Agenti nesmějí vytvořit duplicitní události sdíleného předmětu.

## 6. Předměty, sekce a požadované události

### 6.1 `courses.json`

V návaznosti na MENDELU hybrid je `course` plánovatelná výuková komponenta, nikoli nutně celý akademický předmět. Např. programování má samostatnou přednáškovou a cvičební komponentu s odlišným typem místnosti.

| Pole | Typ | Význam |
|---|---|---|
| `course_id` | ID | ID komponenty |
| `name` | string | název komponenty pro UI |
| `owner_agent_id` | ID | právě jeden plánovací vlastník |
| `teacher_id` | ID | vyučující všech sekcí komponenty |
| `room_type` | RoomType | požadovaný typ místnosti (přesná shoda) |
| `blocks_per_section` | integer >= 1 | počet bloků každé sekce za týden |
| `distinct_days` | boolean | pokud true, bloky téže sekce musí být v různých dnech |

Volitelná pole: `parent_course_id` (ID akademického konceptu pro seskupování komponent v UI; neprůhledný štítek, není FK do courses), `activity_type` (`lecture`, `exercise`, `seminar`, `laboratory`, `other`). Tato metadata sama o sobě nezavádějí další omezení. ECTS, programové plány, fakulty a akreditace nejsou nutnými plánovacími vstupy. Pokud z nich vznikají bloky a zápisy, jejich převod proběhl před importem.

### 6.2 `sections.json`

| Pole | Typ | Význam |
|---|---|---|
| `section_id` | ID | identita konkrétní paralelky |
| `course_id` | ID | FK do courses |
| `group_ids` | ID[] | neprázdný seznam zastoupených skupin |
| `allowed_room_ids` | ID[] | neprázdná explicitní množina povolených místností (nové, tvrdé omezení) |

`group_ids` musí přesně odpovídat množině skupin účastníků této sekce. Všechny skupiny musí mít odpovídající komponentu v agent memberships. Pokud dvě skupiny chodí na stejnou přednášku, existuje jedna sekce s oběma skupinami a jednou množinou událostí.

`allowed_room_ids` přenáší požadavky na lokalitu, konkrétní laboratoř nebo další institucionální omezení. Musí obsahovat jen existující místnosti odpovídající `course.room_type`; nejde o implicitní „všechny místnosti“. Ani jedna položka v seznamu nezaručuje dostupnost, kapacitu a vybavení; ty se vyhodnotí nezávisle. Další konkrétní požadavky (např. tabule SMART nebo specializovaný přístroj mimo enumy) vyřeší externí konvertor vytvořením explicitního seznamu způsobilých místností. Import nesmí odvozovat povolené místnosti z názvu kurzu, home buildingu nebo kódu města.

### 6.3 `events.json`

| Pole | Typ | Význam |
|---|---|---|
| `event_id` | ID | identita jedné požadované rozvrhové jednotky |
| `section_id` | ID | FK do sections |
| `ordinal` | integer >= 1 | pořadové číslo bloku v sekci |

Pro každou sekci musí existovat právě `blocks_per_section` událostí, s ordinaly `1..blocks_per_section`. Každá událost se plánuje právě jednou a využívá jeden slot. Ordinal není chronologické omezení. Stejná sekce může mít bloky v různých místnostech, pokud jsou přípustné. Vstupní `events.json` je **poptávka**, nikoli již naplánovaný rozvrh; neobsahuje čas nebo místnost. Import nesmí bloky automaticky generovat či měnit jejich počet.

### 6.4 Diagram vztahů

```mermaid
erDiagram
    BUILDING ||--o{ ROOM : contains
    BUILDING ||--o{ AGENT : home
    GROUP ||--|| AGENT : represented_by
    GROUP ||--|{ STUDENT : contains
    AGENT ||--o{ COURSE : owns
    AGENT }o--o{ COURSE : memberships
    TEACHER ||--o{ COURSE : teaches
    COURSE ||--|{ SECTION : has
    SECTION }o--|{ GROUP : represented
    STUDENT }o--|{ SECTION : enrolled
    SECTION ||--|{ EVENT : demands
    SECTION }o--|{ ROOM : allowed
    EVENT ||--o| ASSIGNMENT : scheduled_as
    ROOM ||--o{ ASSIGNMENT : hosts
```

Kardinality v diagramu znázorňují logické vztahy; normativní jsou pravidla jednotlivých souborů. `memberships`, `group_ids`, `enrolled_section_ids` a `allowed_room_ids` jsou normalizované odkazy uložené v polích, ne duplikované objekty entit.

## 7. Import existujícího rozvrhu a výstup aplikace

### 7.1 `existing_schedule.json` (volitelné)

Pole objektů s pěti povinnými poli:

| Pole | Typ | Význam |
|---|---|---|
| `event_id` | ID | událost z events.json |
| `day` | integer | den z calendar.days |
| `period` | integer | perioda z calendar.periods |
| `room_id` | ID | místnost z rooms.json |
| `locked` | boolean | je-li true, toto přiřazení je tvrdý požadavek replanningu |

Povoleno je úplné i částečné přiřazení, nejvýše jeden záznam na event. Chybějící event znamená dosud nepřiřazenou událost. Při `locked=false` je existující přiřazení pouze výchozí informace, nikoli zámek nebo automatický optimalizační cíl. V režimu replanning lze zachování nezamčených přiřazení zahrnout do výslovně zvolené měkké cílové funkce. Při `locked=true` se musí zachovat den, perioda i místnost. Strukturální a referenční chyby se odmítají vždy; nezamčená přiřazení mohou mít detekované konflikty, protože je uživatel může chtít opravit. Porušení tvrdých omezení mezi zamčenými událostmi je blokující chyba pro replanning. Kompletní existující rozvrh neumožňuje vynechat plánovací vstup.

Režimy aplikace se vybírají explicitně:

- `fresh`: vytvoří nový rozvrh; žádný existující schedule není předán plánovači. Pokud dataset obsahuje zámky, musí uživatel zvolit `replan` nebo připravit vstup bez zámků (neignorovat je tiše).
- `replan`: řeší tentýž problém se závaznými zámky a volitelně s penalizací změn nezamčených událostí.
- `validate_existing`: pouze kontrola uživatelského rozvrhu proti problému, včetně informace o neobsazených událostech.

Režimy a jejich implementace jsou návrh API, ne existující CLI.

### 7.2 `schedule.json` (výstup, mimo vstupní balíček)

Pole `Assignment` objektů, bez `locked`. Kompletní přípustné řešení obsahuje právě jednu položku na každý event. Pro neúplný běh lze uložit částečné přiřazení, ale nesmí být označeno jako platný úplný rozvrh. Výstupní `result_manifest.json` má alespoň `format_version`, `dataset_id`, `dataset_revision`, `input_manifest_sha256`, `mode`, `run_id`, `solver_status`, `complete`, `hard_violation_count`, `schedule_sha256`; statusy např. `FEASIBLE`, `OPTIMAL`, `INFEASIBLE`, `UNKNOWN`, `ERROR` (pro neoptimalizační validaci použít samostatný report, nikoli smyšlený solver status). `schedule_sha256` je hash výstupního souboru. Metriky, objective a rozpad porušení ulož do samostatného reportu. Výstup označ jako validní jen po nezávislém replay společným validátorem.

Pro opětovný import výsledku jej externí nástroj přenese do `existing_schedule.json`, doplní explicitní `locked` hodnoty a přegeneruje manifest. Výstupní rozvrh se tím nestane novým seznamem požadovaných událostí.

### 7.3 Referenční řešení

`reference_schedule.json` z MENDELU v0.3 není `existing_schedule.json`. Je to benchmarkový witness. Ulož jej mimo vstupní balíček a workspace agentů, dostupný pouze hodnoticí komponentě. Cold-start solver a agentní nástroje nesmějí číst referenční přiřazení, ani prostřednictvím ZIPu, logů, sidecarů či MCP. Referenční řešení není podmínkou importu uživatelova datasetu.

## 8. Normativní omezení plánovače

Všechny tvrdé podmínky platí pro centralizovanou i decentralizovanou větev a finální validátor:

| ID | Tvrdá podmínka |
|---|---|
| H01 | Každý event právě jednou, platný slot a platná místnost. |
| H02 | Místnost patří do allowed_room_ids sekce a má přesně požadovaný room_type. |
| H03 | room.capacity >= počet unikátních účastníků sekce. |
| H04 | COMPUTER: pc_count >= počet účastníků; CHEMISTRY: chemistry_count >= počet účastníků; ELECTRO: electro_count >= počet účastníků a isolated_circuit=true. BASIC nemá automatický požadavek na počet zařízení. Tabule sama o sobě není automatický hard constraint. |
| H05 | Jedna místnost nejvýše jedna událost v jednom slotu. |
| H06 | Jeden vyučující nejvýše jedna událost v jednom slotu. |
| H07 | Jeden student nejvýše jedna navštěvovaná událost v jednom slotu. |
| H08 | Žádná událost v nedostupném slotu místnosti, vyučujícího ani kteréhokoliv účastníka. |
| H09 | Počet událostí odpovídá blocks_per_section; při distinct_days=true leží bloky stejné sekce v různých dnech. |
| H10 | Každý student a vyučující musí mít mezi chronologicky po sobě jdoucími událostmi v témže dni dost času na přesun. |
| H11 | V režimu replan jsou respektována všechna locked přiřazení. |

Pro H10 platí `next.start_minute - previous.end_minute >= travel_minutes[previous.building_id][next.building_id]`, při reprezentaci mapy po řádcích použij `previousBuilding.travel_minutes[nextBuilding.id]`. Přes noc se přesun v typovém týdnu nekontroluje. Přesun se počítá podle skutečných minut, nikoli rozdílu indexů bloků. Skupina sama o sobě nepřidává kolizi mezi všemi jejími členy; kolize vychází z individuální účasti. Pokud organizace potřebuje další skupinové omezení, aktuální profil jej musí výslovně odmítnout nebo musí být věrně reprezentováno při přípravě dat.

**Měkké vstupy:** `preferred_periods`, priority členství, případně stabilita nezamčeného rozvrhu. Přesnou penalizaci, váhy, normalizaci, rozpočet, solver, seed a LLM konfiguraci určuje oddělená runtime/experimentální konfigurace. Preference nemají přednost před tvrdými omezeními. `home_building_id` a `dominant_type` jsou metadata; nevytvářejí skryté hard constraints ani automatické penalizace. V benchmarku musí obě větve používat stejnou explicitně definovanou cílovou funkci, pokud se porovnává kvalita.

## 9. Validace a chování importní vrstvy

Import probíhá transakčně a fail-closed. Před úspěšným importem nesmí změnit aktivní dataset, spustit plánování ani zapisovat částečný model do produkčního stavu. Používej read-only původní snapshot a oddělenou interní kopii/identitu runu.

| Brána | Kontrola |
|---|---|
| G0 Transport | bezpečné názvy ZIPu, žádné absolutní cesty, `..`, symlinky, duplicity cest, vnořené archivy, binární spustitelný obsah; limity počtu souborů, velikosti a dekomprese |
| G1 Integrita | podporovaná verze, přesný seznam souborů, SHA-256, UTF-8 a JSON bez duplicitních klíčů |
| G2 Struktura | JSON Schema 2020-12 pro každý typ souboru, `additionalProperties:false`, typy a rozsahy, enumy, povinná pole |
| G3 Vztahy | unikátní ID, FK, matice přesunů, sloty, vlastník/memberships, inverse teacher, group/student/section konzistence a kompletní event ordinals |
| G4 Sémantika | žádný nepodporovaný význam; nekladné kapacity a nevalidní časové intervaly odmítnout; odvodit domény eventů bez úpravy vstupu |
| G5 Diagnostika řešitelnosti | prázdné domény, příliš mnoho distinct days, kolize zámků, kapacitní/workload bounds; jasně oddělit validitu kontraktu a prokázanou neřešitelnost |
| G6 Runtime | zvolit režim, ověřit podporu všech omezení, teprve poté naplánovat; samostatný checker výsledku |

Povinné hlavní kolekce buildings, rooms, teachers, groups, students, agents, courses, sections, events jsou neprázdné. Každá komponenta má alespoň jednu sekci. Všechna pole referencí mají unikátní hodnoty; všechny odkazované entity existují. Sloty v nedostupnostech a preferencích jsou platné. Duplicitní nebo chybějící vazby se neodvozují automaticky.

Příklad diagnostiky (navrhovaný formát):

```json
{
  "status": "REJECTED",
  "schema_valid": true,
  "semantic_valid": false,
  "feasibility_status": "NOT_TESTED",
  "issues": [
    {
      "severity": "ERROR",
      "code": "UNKNOWN_ROOM_ID",
      "file": "sections.json",
      "pointer": "/0/allowed_room_ids/0",
      "entity_id": "S:PROG:01",
      "message": "Room ID R:UNKNOWN does not exist."
    }
  ]
}
```

Doporučené kódy: `UNSUPPORTED_VERSION`, `UNSAFE_ARCHIVE`, `HASH_MISMATCH`, `SCHEMA_ERROR`, `DUPLICATE_ID`, `UNKNOWN_REFERENCE`, `UNKNOWN_ROOM_ID`, `INVALID_SLOT`, `INVALID_TRAVEL_MATRIX`, `INCONSISTENT_ENROLMENT`, `INVALID_EVENT_COUNT`, `UNSUPPORTED_CONSTRAINT`, `EMPTY_EVENT_DOMAIN`, `LOCK_CONFLICT`. Chyba obsahuje soubor, JSON Pointer (RFC 6901), ID entity pokud existuje a popis. Nezapisovat celé osobní záznamy do logu.

Strukturální/semantická chyba znamená `REJECTED`. Správně zformátovaný, avšak prokazatelně neřešitelný problém je validním datasetem pro diagnostiku, ne automaticky rozbitým importem. Lze jej přijmout jako diagnostický snapshot, ale běžné plánování se může zastavit s jasným důvodem. Rozliš `ACCEPTED` / `REJECTED`, dále `NOT_TESTED`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN` pro nezávislý stav řešitelnosti. Prázdná doména je důkaz neřešitelnosti daného eventu; timeout není důkaz. Replanning s konfliktními zámky blokovat bez tiché relaxace. Nikdy automaticky nevytvářet místnosti ani nezvyšovat kapacity.

## 10. Provenance, soukromí a bezpečnost

`provenance.json` je volitelný objekt s povinnými poli `sources` (pole objektů `{source_id: ID, description: string, kind: enum}`, enum `real`, `hybrid`, `synthetic`) a `assumptions` (pole objektů `{file: string, pointer: string, classification: enum, method: string, source_ids: ID[]}`). `classification` = `observed`, `derived`, `approximated`, `synthetic`, `transformed`. Pointer odkazuje na existující hodnotu v normalizovaném souboru. `source_ids` mohou být prázdné u čistě syntetických hodnot; všechny uvedené ID musí existovat v sources. Na jeden soubor a pointer nejvýše jeden klasifikační záznam. Neobsahuje originální dokumenty, přihlašovací údaje ani absolutní cesty. U hybridních a syntetických vstupů je silně doporučeno dodat vysvětlení generovaných parametrů; jejich absence nemění validitu plánovacího modelu, pouze snižuje auditovatelnost. Pro výzkumný benchmark může evaluátor požadovat podrobnější evidenci mimo importní kontrakt.

Studenti a učitelé mají pouze stabilní neprůhledné identifikátory. Nevyžadují se jména, rodná čísla, e-maily, login ani jiné osobní údaje. Identifikační mapy musí zůstat u správce zdrojových dat. Pseudonymizovaná data mohou stále být osobními údaji; omezit přístup, dobu uchování a předávání externím LLM. Agentům poskytovat jen nezbytné konfliktní vztahy a zdroje; nedávat jim kompletní soubory, pokud je nepotřebují. Texty názvů jsou nedůvěryhodná data, ne instrukce pro LLM. Žádné spouštění kódu, externích odkazů či automatické načítání zdrojů z provenance. Pro reálné nasazení samostatně stanovit oprávnění, retenční politiku a právní základ.

## 11. Migrace MENDELU v0.3 → CampusFlowAI 1.0

### 11.1 Skutečně dodaný formát

V `mendelu-v0.3-hybrid-campusflow.zip` je osm katalogů s 12 soubory pod `scenarios/.../campusflow/`, schema `config/campusflow_generalized.schema.json` a původní pozorované schema `config/campusflow_observed.schema.json`. Například `scenarios/small/seed-42-matched/campusflow/` má 5 agentů, 1 budovu, 13 místností, 29 plánovacích komponent, 29 sekcí, 54 eventů, 7 učitelů, 50 studentů a kalendář o 30 slotech. Manifest deklaruje `campus-v2.0`. Skupiny jsou implicitní, typy místností a priority jsou řetězce. Generalizované schéma upravuje matici přesunů, ale není důkazem skutečného runtime kontraktu. V exportech se vyskytují BASIC, COMPUTER, CHEMISTRY, tabule WHITEBOARD/SMART a priority P/PV; generátorová konfigurace i dokumentace referenčního formátu počítají rovněž s ELECTRO a V. Hodnota NONE je návrhová konvence 1.0.

V1.0 navrhuje záměrně drobné breaking changes. Příprava probíhá samostatným migračním nástrojem (ne importní vrstvou):

| Legacy | V1.0 migrace |
|---|---|
| calendar, buildings, rooms, teachers, students, agents, events | zachovat hodnoty a ID, ověřit nové striktní invariants |
| implicitní group_id | vytvořit explicitní groups.json z jednoznačných skupin a metadat, bez vymýšlení nových členství |
| courses | zachovat komponenty, volitelně doplnit parent_course_id a activity_type z crosswalku |
| sections | doplnit allowed_room_ids jako přesný průnik typu a lokality: budovy/místnosti vyhovující section_cities a building_cities z canonical_crosswalk.json; respektovat další původní hard eligibility, pokud existuje |
| legacy provenance | převést pro nový formát, nebo ponechat detailní důkazy v odděleném auditním archivu |
| reference_schedule.json + reference_solution.json | oddělit pro evaluátor; neimportovat jako existing_schedule |
| catalog_manifest | nové format_version, dataset_id, revision, metadata a hashe přenesených souborů |
| assumptions / canonical_crosswalk / generation_config / source_inputs / validation / feasibility | uchovat mimo runtime jako evidence; žádná skrytá plánovací podmínka nesmí zůstat pouze v nich |

Původní sidecar `canonical_crosswalk.json` obsahuje `section_cities`, `building_cities`, mapování konceptů na komponenty aj. Lokalita není v původním `sections.json`, proto je její migrace do allowed_room_ids klíčová. Při chybějícím či nejednoznačném mapování se konverze zastaví, neodstraní omezení. Referenční řešení se po migraci validuje mimo runtime. Porovnej počty, zápisy, každou povolenou doménu eventu a hard constraints před/po migraci. Pokud nová invarianta neodpovídá legacy katalogu, reportuj rozdíl a řeš ve vnější migraci, nikdy tichým přepsáním vstupu při importu.

### 11.2 Vztah k současné integraci

Stávající `CAMPUSFLOW_IMPORT_CONTRACT.md` a integrační zadání řeší připojení legacy benchmarku. Tento dokument je návrh budoucího veřejného kontraktu aplikace, ne náhrada již provedené nebo běžící integrace. Nejdříve ověř skutečný loader, interní model a omezení. Teprve po schválení zaveď samostatný v1.0 importer, externí migrátor, schémata a testy. Legacy vstupy mohou zůstat podporované přes vlastní izolovaný adapter, nikoliv přes heuristické rozpoznávání uživatelských dat.

## 12. Kompletní minimální příklad

Následující příklad je autorská syntetická instance (nikoliv MENDELU fakta). Dva agenti sdílejí přednášku; každý má vlastní cvičení. Všechny povinné soubory jsou uvedeny; volitelný existing_schedule je částečný rozvrh s jedním zámkem. Konkrétní manifest níže obsahuje hashe přesných UTF-8 souborů ve formátu compact JSON s jedním LF na konci. Při kopírování použij přesně uvedené řádky včetně koncového LF; jiné formátování vyžaduje přepočet hashů.

### `catalog_manifest.json`

```json
{"format_version":"campusflowai/1.0","dataset_id":"DEMO:SHARED","revision":1,"name":"Sdílená výuka","academic_period":"experiment-01","data_kind":"synthetic","files":[{"file":"agents.json","sha256":"29e61b5d4f0ea22ea2b6558b76bca53920acd91e0954cfae59d1638a15f8d9a1"},{"file":"buildings.json","sha256":"757edc8c47b8d5827f5baaf8337a79aec4421919e0082026ca81dbb524333b35"},{"file":"calendar.json","sha256":"f976aea399be2c6ed47337b283d052fd2abebf72d2566a4cd99d1d091bd6f0b6"},{"file":"courses.json","sha256":"e7d6da7945177bcb0345b97470f29bbce16e81a6a3fe6f62a4d03a4fe7fbbf12"},{"file":"events.json","sha256":"b03c04597c73cff0ad2b0818331addd09238d5fae4794092e7de418ccea63292"},{"file":"existing_schedule.json","sha256":"cbf8ad4a077094f9239522378bedc2d43088a7f6aeef9a9ec49814bd58010c5e"},{"file":"groups.json","sha256":"42c96b030aad3e947b662720ff7e646c197280ba1e05f497d64b26223419c500"},{"file":"rooms.json","sha256":"40319bf37fc1806eee5cd8dad9e937215192ef564d53edd8715ed6bda73638a9"},{"file":"sections.json","sha256":"b957bec2d65406bd1ab5d5df6b18664059df17580c2db889ed0fb48c286cb95a"},{"file":"students.json","sha256":"47e27bc41e54dffc3791a1c08c4fe95eaa99b54ec0d70a7b723915b096124aec"},{"file":"teachers.json","sha256":"bb841d567fe8e82ca2aae0a442b2ccd3d1e6b63846f1f363c14c74a800656355"}]}
```

### `calendar.json`

```json
{"days":[0,1],"periods":[{"period":0,"start_minute":480,"end_minute":555},{"period":1,"start_minute":570,"end_minute":645}]}
```

### `buildings.json`

```json
[{"building_id":"B:A","dominant_type":"BASIC","travel_minutes":{"B:A":0,"B:Q":10}},{"building_id":"B:Q","dominant_type":"COMPUTER","travel_minutes":{"B:A":10,"B:Q":0}}]
```

### `rooms.json`

```json
[{"room_id":"R:A1","building_id":"B:A","room_type":"BASIC","capacity":4,"equipment":{"pc_count":0,"chemistry_count":0,"electro_count":0,"isolated_circuit":false,"board":"WHITEBOARD"},"unavailable_slots":[]},{"room_id":"R:Q1","building_id":"B:Q","room_type":"COMPUTER","capacity":2,"equipment":{"pc_count":2,"chemistry_count":0,"electro_count":0,"isolated_circuit":false,"board":"SMART"},"unavailable_slots":[]}]
```

### `groups.json`

```json
[{"group_id":"G:1","name":"Informatika"},{"group_id":"G:2","name":"Datová analytika"}]
```

### `agents.json`

```json
[{"agent_id":"A:1","group_id":"G:1","home_building_id":"B:Q","theme":"Informatika","memberships":[{"course_id":"C:LEC","priority":"P"},{"course_id":"C:EX","priority":"P"}]},{"agent_id":"A:2","group_id":"G:2","home_building_id":"B:A","theme":"Datová analytika","memberships":[{"course_id":"C:LEC","priority":"P"},{"course_id":"C:EX","priority":"P"}]}]
```

### `courses.json`

```json
[{"course_id":"C:LEC","name":"Programování – přednáška","owner_agent_id":"A:1","teacher_id":"T:1","room_type":"BASIC","blocks_per_section":1,"distinct_days":false,"parent_course_id":"C:PROG","activity_type":"lecture"},{"course_id":"C:EX","name":"Programování – cvičení","owner_agent_id":"A:1","teacher_id":"T:2","room_type":"COMPUTER","blocks_per_section":1,"distinct_days":false,"parent_course_id":"C:PROG","activity_type":"exercise"}]
```

### `sections.json`

```json
[{"section_id":"S:L","course_id":"C:LEC","group_ids":["G:1","G:2"],"allowed_room_ids":["R:A1"]},{"section_id":"S:X1","course_id":"C:EX","group_ids":["G:1"],"allowed_room_ids":["R:Q1"]},{"section_id":"S:X2","course_id":"C:EX","group_ids":["G:2"],"allowed_room_ids":["R:Q1"]}]
```

### `events.json`

```json
[{"event_id":"E:L","section_id":"S:L","ordinal":1},{"event_id":"E:X1","section_id":"S:X1","ordinal":1},{"event_id":"E:X2","section_id":"S:X2","ordinal":1}]
```

### `teachers.json`

```json
[{"teacher_id":"T:1","course_ids":["C:LEC"],"unavailable_slots":[],"preferred_periods":[0]},{"teacher_id":"T:2","course_ids":["C:EX"],"unavailable_slots":[],"preferred_periods":[1]}]
```

### `students.json`

```json
[{"student_id":"U:1","group_id":"G:1","enrolled_section_ids":["S:L","S:X1"],"unavailable_slots":[]},{"student_id":"U:2","group_id":"G:1","enrolled_section_ids":["S:L","S:X1"],"unavailable_slots":[]},{"student_id":"U:3","group_id":"G:2","enrolled_section_ids":["S:L","S:X2"],"unavailable_slots":[]},{"student_id":"U:4","group_id":"G:2","enrolled_section_ids":["S:L","S:X2"],"unavailable_slots":[]}]
```

### `existing_schedule.json`

```json
[{"event_id":"E:L","day":0,"period":0,"room_id":"R:A1","locked":true}]
```

### Příklad přípustného výstupu `schedule.json`

```json
[
  {"event_id":"E:L","day":0,"period":0,"room_id":"R:A1"},
  {"event_id":"E:X1","day":0,"period":1,"room_id":"R:Q1"},
  {"event_id":"E:X2","day":1,"period":1,"room_id":"R:Q1"}
]
```

V přednášce jsou čtyři účastníci, v každém cvičení dva. Sdílená přednáška se plánuje jednou. Zámek přednášky je zachován. Přestávka mezi přednáškou a cvičením prvního dne je 15 minut, což splňuje přesun 10 minut. Obě cvičení využívají tutéž počítačovou místnost a vyučujícího, avšak v různých slotech. Příklad je ručně sestavený a níže uvedené kontroly musí implementace skutečně provést.

## 13. Požadavky na implementaci a testování

Pro schválení kontraktu vytvořit v CampusFlowAI samostatné verzované JSON Schema soubory pro uvedených 13 typů vstupů, referenční validní fixture, sémantický validátor a společný evaluator výsledků. JSON Schema ověří tvar, typy a lokální omezení, nikoli všechny vztahy napříč soubory. Implementace musí držet normativní sémantiku tohoto dokumentu; změny dokumentovat a verzovat. Doporučené rozhraní (koncept): `validate(package) -> ImportReport`, `load(validated_snapshot) -> PlanningProblem`, `solve(problem, options) -> ScheduleResult`, `validate_schedule(problem, assignments, locks) -> ValidationReport`. Konkrétní API určí skutečný runtime.

Minimální regresní sada:

- Validní minimální fixture, dataset s nestandardními ID a libovolným počtem budov/dnů/slotů; import bez witnessu; opakovaný import stejného snapshotu.
- Hash mismatch, zip traversal, nepodporovaná verze, duplicitní JSON klíče, chybějící/neznámá pole a nevalidní enumy, duplicitní ID a dangling FK.
- Chybná matice, nenulová diagonála, asymetrie, neplatné periody, překrývající se nebo nestejně dlouhé bloky, neplatná nedostupnost.
- Nesoulad učitele a course_ids, více vlastníků nebo chybějící membership, odlišné skupiny a zápisy, chybějící/duplicitní ordinaly, nesprávná příslušnost room ID.
- Mutace rozvrhu: překročená kapacita, nedostatek pracovních stanic, nesprávný typ, nepovolená místnost (lokalita), kolize místnosti/učitele/studenta, nedostupnost, distinct_days, nedostatečný přesun, chybějící/duplicitní event, porušení zámku.
- Validní, ale neřešitelný dataset, timeout/UNKNOWN, neúplný existující rozvrh, opravitelné kolize nezamčených eventů, neslučitelné zámky. Oddělit strukturální chyby od neřešitelnosti.
- Konverze všech osmi MENDELU katalogů, parity check originálního witnessu mimo agentní runtime, round-trip ID, identické hard constraints v obou plánovacích větvích. Původní syntetický dataset a běžící experimenty zachovat.

### Odpovědnosti komponent

| Komponenta | Odpovědnost |
|---|---|
| Externí přípravná aplikace | čtení cizích formátů, mapování, agregace, aproximace, tvorba sekcí/eventů/skupin, export a vlastní validace |
| Dataset importer | bezpečný transport, integrita, schema, FK, sémantika, převod do interní reprezentace |
| Planning engine | hledání rozvrhu, nikoli opravy vstupních faktů |
| Coordinator / agents | vlastnictví úloh, koordinace nad sdílenými zdroji, vyjednávání |
| Schedule evaluator | nezávislé ověření všech tvrdých omezení, měření měkkých cílů |
| Result exporter | verze a serializace výsledku, vazba na původní snapshot |

## 14. Zdroje, rozhodnutí a otevřené body

Podkladové soubory použité při návrhu:

- `mendelu-v0.3-hybrid-campusflow.zip/config/campusflow_generalized.schema.json` a `campusflow_observed.schema.json`.
- `scenarios/small/seed-42-matched/campusflow/*.json` uvnitř stejného archivu; porovnání slovníků napříč osmi katalogy.
- `scenarios/small/seed-42-matched/canonical_crosswalk.json` a `validation.json`.
- `docs/04_approximation_methodology.md`, `docs/07_feasibility_validation.md`, `docs/10_campusflow_integration_guide.md` v archivu.
- `CAMPUSFLOW_IMPORT_CONTRACT.md` a `01_synthetic_dataset_analysis.md` z dosavadní integrační dokumentace.

**Nové návrhové volby:** verze `campusflowai/1.0`, explicitní groups, explicitní allowed_room_ids, volitelný existující rozvrh se zámky, nový manifest, uzavřené enumy, striktní typování a omezení na typový týden se stejně dlouhými bloky. Tyto volby nejsou původními vlastnostmi exportu MENDELU v0.3. Zachovávají jádro stávajícího formátu, ale činí jej srozumitelným pro uživatelský import a nezávislým na konkrétní univerzitě.

**Otevřené body:** ověřit, zda současný CampusFlow runtime zvládá nové domény místností, asymetrickou matici, zámky, obecné enumy, odlišné kalendáře a skupinovou kardinalitu; rozhodnout budoucí podporu agregovaných kohort, různě dlouhých a vícetýdenních událostí, více učitelů a flexibilního vybavení. Bez zdrojového kódu a reálného testu nelze prohlásit v1.0 za implementovanou. Tento dokument není spustitelné JSON Schema ani důkaz funkčního importu. Schválení specifikace musí předcházet změnám běžícího projektu.

**Hlavní pravidlo:** CampusFlowAI řeší dodaný plánovací problém. Externí přípravná aplikace zodpovídá za to, že problém je již normalizovaný, explicitní a vhodný pro plánování. Importní vrstva jej validuje, nikoli dotváří.
