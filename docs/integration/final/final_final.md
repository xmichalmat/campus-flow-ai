# CampusFlow AI — závěrečná dokumentace projektu

**Vývoj decentralizovaného hybridního systému pro tvorbu univerzitních rozvrhů s využitím LLM agentů a OR-Tools CP-SAT**

**Stav dokumentace:** 13. prosince 2026, Update 1.5  
**Rozsah:** experimentální fáze 1–6.8, produktová integrace, aktualizace 1.1–1.5 a funkční specifikace výsledné aplikace.  
**Připravenost:** funkční lokální výzkumný a demonstrační prototyp; nikoli kvalifikovaný produkční univerzitní systém.

> Tento dokument syntetizuje dochované výzkumné reporty, dodací manifesty, datový kontrakt a integrační evidenci. Výsledky jsou historická měření v příslušných verzích, nikoli nově spuštěné benchmarky. Zadání a návrhy architektury jsou odlišeny od skutečně ověřených schopností. Identifikátory zdrojů [E01]–[E24] odkazují na přehled podkladů na konci dokumentu.

## Abstrakt

CampusFlow AI vznikl jako experiment zkoumající možnosti využití jazykových modelů při univerzitním rozvrhování. Z původního návrhu textové změny existujícího rozvrhu se projekt rozvinul v decentralizované plánování, v němž každý logický agent odpovídá za vlastní výukové události a spolupracuje s ostatními vlastníky při konfliktech o sdílené zdroje. LLM neprodukují nekontrolovaný finální rozvrh. Volí strategii, využívají omezené nástroje, případně hodnotí konkrétní návrhy; matematické přiřazení provádí CP-SAT a přijetí změn řídí hostitelská politika a nezávislá validace.

Výzkum prokázal praktický přínos omezeného koaličního hledání, důležitost přesného rozsahu oprav, účinnost stručných typovaných modelových protokolů a možnost aktivní modelové účasti nad většími katalogy. Neprokázal obecnou kvalitativní ani rychlostní převahu LLM nad stejně informovanou deterministickou politikou. Naopak, silné deterministické strategie často dosahovaly stejných nebo lepších výsledků za podstatně kratší čas. Výsledná aplikace proto používá aktivní hybridní architekturu, nikoli neomezené autonomní rozhodování LLM.

Po Phase 6.8 vznikl HTTP backend, samostatný nástroj přípravy dat z PDF a webové uživatelské rozhraní. Následná integrace a pět produktových aktualizací doplnily konfiguraci poskytovatelů, vlastní vstupy, lokální autorizaci hybridních dat, vícečlennou arbitráž, automatickou záchrannou fázi, editor datasetů a statistiky dodržení omezení. Poslední ověřený Update 1.5 vytvořil 268 z 268 událostí nad hybridním katalogem MENDELU LARGE, bez tvrdých porušení, s 20 spotřebovanými modelovými rozhodnutími a 51,5 % splněných časových preferencí pedagogů. Jde o výsledek konkrétního běhu, nikoli o záruku řešitelnosti všech rozvrhů.

---

# ČÁST I — Průběh experimentu a integrace

## 1. Motivace, výzkumná otázka a metodika

Univerzitní rozvrhování kombinuje kapacity učeben, dostupnost pedagogů, zápisy studentů, výukové bloky, specializované vybavení a přesuny mezi budovami. Změna jediného požadavku může ovlivnit více vlastníků a již existující rezervace. Projekt proto zkoumá, zda lze rozvrh vytvořit a opravovat prostřednictvím spolupráce samostatně odpovědných agentů, místo toho, aby každá změna automaticky vyžadovala centrální přepočet celého kampusu.

Původní návrh pracoval s myšlenkou převodu přirozeně formulované změny na formální omezení a zvažoval ITC-2007 jako referenční zdroj. Tato původní motivace není totožná s pozdějším multiagentním implementačním experimentem: skutečný první prototyp je doložen na syntetickém katalogu `campus-v2`, nikoli hotovým produktem nad ITC. Přirozený jazyk se později v omezeném rozsahu vrátil při tvorbě preferencí a při přípravě vstupních dat z PDF. [E01]

### 1.1 Výzkumné otázky

- Lze nezávislé lokální rozvrhy koordinovat tak, aby vznikl globálně validní výsledek?
- Kdy je nezbytné rozšířit opravu na více vlastníků a jak získat jejich souhlas?
- Lze oddělit strategii od exekuce tak, aby model skutečně ovlivnil výpočet, ale nemohl porušit tvrdá pravidla?
- Přináší živá LLM strategie více než deterministická volba při stejném pozorování, kandidátech a rozpočtu?
- Jaké jsou náklady v čase, operacích, inferencích a případně externích API výdajích?
- Jak přenést výzkumný protokol do bezpečně použitelné aplikace?

### 1.2 Jak se výsledky měřily

Výzkum postupně používal deterministické baseline, simulované modelové odpovědi, skutečné lokální a cloudové inference, párová srovnání, ablace a nezávislé přehrávání transakcí. Při srovnávání se podle fáze fixoval dataset, výchozí rozvrh, seed, počet solverových operací nebo wall-time. Rozpočet operací a časový rozpočet nejsou zaměnitelné: inference může spotřebovat velkou část času bez jediné solverové operace.

Důležité je odlišovat:

| Pojem | Význam |
|---|---|
| `FEASIBLE` | Existuje doložené přípustné řešení zkoumané úlohy. |
| `OPTIMAL` | Řešič prokázal optimum konkrétního modelu a cíle, ne nutně všech možných metrik. |
| `INFEASIBLE` | Neproveditelnost daného modelu a rozsahu. Lokální neproveditelnost není důkaz globální neproveditelnosti. |
| `UNKNOWN`, timeout, limit | Výpočet nedal průkazný výsledek v povoleném rozpočtu. |
| Validita částečného rozvrhu | Existující přiřazení jsou přípustná; nemusí být naplánováno vše. |
| Spotřebovaná modelová akce | Validní volba modelu skutečně použitá další logikou. |
| Kauzální přínos | Změna výsledku přičitatelná rozhodnutí modelu ve srovnatelné kontrolní variantě. |
| Fallback | Výslovně označená náhradní politika; není modelovým úspěchem. |

Výzkumné závěry nelze odvozovat pouze z počtu testů nebo počtu volání modelu. Počty testů v jednotlivých fázích se mění s rozsahem sady, archivací a dostupností soukromých dat a nelze je sčítat jako unikátní testy.

## 2. Phase 1 — první decentralizovaný prototyp

**Problém:** nejprve vytvořit důvěryhodné plánovací jádro a porovnat nezávislé plánování, centrální řešení a vyjednávání.

První funkční verze byla offline Python CLI aplikace. Čtyři původní specifikace (`final.md`, `buildings.md`, `subject-sets.md`, `planner-prompt.md`) byly deterministicky převedeny do katalogu `campus-v2`. Pět logických vlastníků S1–S5 mělo své události a lokální řešič. Sdílený Board udržoval verzované rezervace, vlastnictví, souhlasy a atomický zápis. Nezávislý validátor nebyl závislý na OR-Tools.

Byly definovány čtyři režimy:

| Režim | Princip |
|---|---|
| M0 / `independent` | Nezávislé lokální CP-SAT výpočty bez vyjednávání. |
| M1 / `central` | Jeden centrální model jako referenční výpočet. |
| M2 / `multi-rule` | Lokální řešení a vyjednávání řízené deterministickými pravidly. |
| M3 / `multi-llm` | Model řadí přípustné návrhy; skutečné zápisy podléhají stejné validaci. |

Priorita P/PV/V určovala ochranu a cenu přesunů, nikoli povolení porušit tvrdé omezení. Oprava minimalizovala lexikograficky přesuny P, PV, V a následně další náklady. Nový konflikt se nesměl pouze přemístit jinam. Board přijímal jen autorizované změny.

**Ověření:** 52 offline testů prošlo. Nad 52 událostmi a čerstvým seedem 42 vzniklo 15 konfliktů. Centrální M1 dosáhl nuly; M2 skončil na sedmi. Na pěti kontrolovaných řešitelných dev případech uspěly M1 i M2; případ N7 měl prázdnou doménu povinných chemických událostí a doloženou neproveditelnost. V N1 se odstranil jeden konflikt přesunem V, bez přesunu P/PV. Mock M3 byl funkční, ale živá inference ještě nebyla provedena. [E01]

**Závěr:** architektura prokazatelně uchovávala bezpečnost transakcí, ale monotónní malé opravy neměly zaručenou konvergenci. To je výchozí motivace dalších fází.

## 3. Phase 2 — živé modely, free-tier a měření

Druhá fáze rozšířila prototyp o společný LLM router a oficiální HTTP adaptéry pro Ollama, Groq, Google Gemini, Cloudflare a OpenRouter. Přidala privátní konfiguraci, limity napříč běhy, validaci strukturovaných odpovědí, evidenci chyb a tokenů a zásadu neaktivovat placený fallback. Externí požadavek vyžadoval odpovídající povolení a ověření tarifu. Historický audit odhalil nevhodnou přítomnost hodnot připomínajících tajemství v příkladové konfiguraci; byly odstraněny z příkladu a report doporučil rotaci. Dokumentace nemá obsahovat jejich hodnoty.

Testy narostly z 52 na 73. Centrální rameno E03 opět odstranilo 15 konfliktů, deterministické E04 ponechalo sedm. První modelové běhy narazily na chyby providerů nebo stejnou stagnaci. Cílené živé piloty s lokálním Qwenem a Groq odstranily jednotlivý konflikt. Takové malé případy neznamenaly, že se podařil plný heterogenní běh všech pěti vlastníků.

Při počátečním ověření E00 odpověděl lokální `qwen3.5:9b` a Groq `openai/gpt-oss-120b`; Gemini a Cloudflare vykázaly síťovou chybu, OpenRouter narazil na rate limit. Modelové odpovědi nebyly automaticky akceptovány. Ukázalo se například, že formálně nesprávné pořadí nebo obrácené pochopení priority je třeba zachytit na hostiteli. [E02]

**Závěr:** živá inference je technicky možná, ale dostupnost a správnost poskytovatele jsou samostatné problémy. Doplnění modelu nezměnilo základní mez lokálního hledání.

## 4. Phase 2.2 — přenositelná inferenční knihovna

Provider integrace byla oddělena do samostatně použitelné knihovny, nezávislé na CampusFlow a OR-Tools. Ověřila se instalovatelná distribuce s pěti šablonami, nativní strukturované výstupy a jednotná telemetrie. Knihovna měla 34 úspěšných testů a CampusFlow 76.

Skutečné úspěšné HTTP odpovědi poskytly Ollama, Cloudflare, OpenRouter a Groq. Gemini zůstalo podle tehdejšího stavu přetížené. V pilotu P04 skutečně pracovaly tři providery ze čtyř nakonfigurovaných, ale výsledek zůstal na sedmi konfliktech stejně jako deterministický P01. P04 trval 46,43 s, P01 5,81 s. Jednokonfliktové P02 a P03 skončily validním přesunem V. Simulované chyby P05 zůstaly oddělené od živých výsledků. [E03]

**Závěr:** přenositelnost providerů se podařila; přínos LLM proti stejné deterministické politice dosud nebyl prokázán.

## 5. Phase 3 — změna architektury oprav a koalice

Stagnace prvního prototypu vedla k analýze rozsahu lokálních úloh. Příliš široká oprava vlastníka vyžadovala současné řešení nesouvisejících zamčených konfliktů. Nová strategie pracovala s přesnějším malým scope a dokázala přizvat vlastníky skutečných blokátorů.

Základní rodiny metod B0–B4 porovnávaly starší pravidlový postup, přesnější lokální opravu, omezené koalice, modelové strategické řízení a centrální referenci. Ve třech opakováních nad stejným 52-eventovým draftem skončila nově kalibrovaná B0 na čtyřech konfliktech, zatímco B1, B2, B3 a B4 skončily na nule. Starší baseline 15 → 7 byla zachována zvlášť, protože používala jiné parametry. Úspěch tohoto vstupu nelze připsat koalicím ani LLM: B1 již stačila.

Samostatné řetězové scénáře však prokázaly přínos koalic mezi dvěma, třemi a pěti vlastníky. Při společném scope se ostatní rezervace fixovaly. Jeden závěrečný případ obsahoval deset agentů a 20 událostí, z nichž deset zůstalo mimo podproblém. Qwen vyžádal blokátory a deterministický dispatcher podle jeho akce rozšířil rozsah. Ve dvou opakováních stačilo pět solverových operací; kontrola B2 potřebovala šest. To je konkrétní důkaz strategického vlivu v omezeném scénáři, nikoli univerzální převaha. [E04]

**Závěr:** zlepšení organizace matematické úlohy může mít větší efekt než výměna modelu. Koalice mají význam zejména tam, kde jedna lokální změna nestačí.

## 6. Phase 4 — větší syntetický kampus a vyjednávání s užitkem

Experiment byl rozšířen na `campus-v4`, 132 fyzických událostí a 30 scénářů. Dvacet šest mělo svědky proveditelnosti, čtyři strukturální důkaz neproveditelnosti. Přidaly se stropy ústupků, utility vlastníků, podmíněný souhlas, veto, protinabídky a metriky férovosti (maximum, průměr a Gini normalizovaných ústupků).

| Metoda | Časový rozpočet: validní / 26 | Operační rozpočet: validní / 26 |
|---|---:|---:|
| B1 | 26 | 25 |
| B2 | 10 | 6 |
| B4 | 26 | 26 |

B1 a B4 představovaly diagnosticky odlišně omezené politiky; jejich vyšší úspěšnost nelze přímo vykládat jako selhání koalic při stejných souhlasech. V časové matici B2 proběhlo 53 nabídek, tři veta, osm podmíněných commitů, z toho jeden měnil více vlastníků. V odděleném CF4-X01 se atomicky změnily události čtyř vlastníků a 15 rezervací mimo scope zůstalo zachováno. Byly pozorovány skutečné protinabídky i odlišné modelové volby v malém pilotu, ale bez robustního důkazu obecné kvalitativní převahy. [E05]

**Závěr:** souhlas je legitimní omezení, ne chyba solveru. Vznikl důležitý rozdíl mezi matematicky řešitelným a protokolárně přípustným problémem.

## 7. Phase 5 a 5B — koaliční hybrid, lokální a cloudové modely

### 7.1 Phase 5: lokální experimenty

Cílem bylo lépe vybírat koalice, generovat protinabídky a oddělit přínos hledání od politiky souhlasu. Na 15 cílených certifikovaných případech bylo ověřeno 208 podmnožin vlastníků při pevných vnějších rezervacích. B2-hybrid dosáhl 66 platných dohod v 90 bězích a respektoval 24 vet.

Na historické sadě při desetiooperačním limitu starší B2 uspěla v 18/78 bězích a B2-hybrid v 30/78. Při časovém rozpočtu měly obě 30/78. B1+consent dosáhla rovněž 30/78. Experiment tedy prokázal konkrétní zlepšení koaličního mechanismu, ne automatickou výhodu nad stejně omezenou jednodušší politikou.

Lokální testy modelů:

| Model | Pokusy | Validní akce |
|---|---:|---:|
| `deepseek-r1:8b` | 6 | 0 |
| `qwen3.5:4b` | 2 | 2 |
| `qwen3.5:9b` | 8 | 7 |

DeepSeek narážel na timeouty, Qwen poskytoval použitelné strategické odpovědi. Šestnáct volání vedlo k devíti platným akcím a ve čtyřech z osmi párů k odlišnému validnímu rozvrhu. Regrese: 177 testů. [E06]

### 7.2 Phase 5B: cloudové doplnění

Samostatné opakování zachovalo historické scénáře a přidalo cloudové páry. Regresní sada měla 186 testů. Byla znovu ověřena certifikace koalic a souhlasů. Živé cloudové testy použily `openai/gpt-oss-120b` přes Groq, `nvidia/nemotron-3.5-lightning:free` přes OpenRouter a `@cf/meta/llama-3.3-70b-instruct-fp8-fast` přes Cloudflare. Cloudflare v tomto konkrétním pilotu neposkytla platnou akci; Groq jeden platný hlas a OpenRouter dvě platné akce ve dvou pokusech. Gemini se nespouštělo.

Ve třech cloudových párech vznikly tři validní výsledky, ve dvou odlišná oprava od deterministické. Provozní záznamy uvádějí 0 USD externích nákladů. Časy nebyly příznivé oproti pravidlům; například OpenRouter pár v operačním rozpočtu 3,813 s oproti 0,009 s. [E07]

**Závěr:** heterogenní agenty lze skutečně zapojit, ale formální validita, změna řešení a kvalita výsledku jsou rozdílné metriky.

## 8. Phase 6 — agent jako aktivní strategický účastník

V Phase 6 se agent posunul od hlasování o předem připravené nabídce k výběru další přípustné akce. Mohl požádat o lokální výpočet, vysvětlení blokátoru, přizvat vlastníka nebo nabídnout transakci. Všichni logičtí agenti stále běželi v jednom procesu s oddělenými schránkami. Gateway hlídala oprávnění, revize, rozpočty a zápis. Nešlo o síť několika nezávislých serverů.

Statická analýza doložila 16 historických případů, které byly neproveditelné již pod zámky, i bez měkkých stropů. Deterministický A0 měl shodnou úspěšnost 30/78 jako R1/R2, ale méně operací a výrazně nižší latenci. Živé modely vykonaly 57 platných rozhodnutí, z toho 40 strategických požadavků na nástroje; nevytvářely přímo přiřazení. Čtyři kauzální replaye ukázaly dvě změny finálního rozvrhu. V některých bězích se po vyčerpání inference používal explicitní fallback (122 akcí), a proto nelze celý výsledek označit za autonomní práci modelu.

Nezávisle zkontrolováno 399 zveřejněných rozvrhů a 1030 revizí mezi 915 běhy, 185 regresních testů. [E08]

**Závěr:** aktivnější strategické role jsou realizovatelné, avšak model nemůže získat oprávnění k přesunu pouhým tvrzením, že je změna výhodná.

## 9. Phase 6.1 — nestranná arbitráž a pět neúspěšných pokusů

Byly formalizovány třídy ochrany (neměnné, chráněné, preferované a flexibilní) a syntetické delegace. Historický mechanismus umožňoval uvolnit konkrétní chráněné přiřazení pouze na základě jednoúčelového oprávnění svázaného s vlastníkem, revizí a transakcí. Po úspěchu se obnovila původní ochrana. Zámky, které nelze uvolnit, zůstaly neměnné.

Zaveden byl strop pěti neúspěšných pokusů stejného konfliktu, po jehož dosažení se případ předával člověku. Historie a omezení měla přetrvat i při změně nabídky. Statické referenční svědky po syntetických delegacích existovaly pro všech 16 původních blokací.

| Metoda | Časový rozpočet | Operační rozpočet |
|---|---:|---:|
| D0 | 30/78 | 30/78 |
| D1 | 75/78 | 72/78 |

D1 významně zvýšila dosažitelnost v experimentální souhlasové politice. Živé modelové požadavky vytvořily 14 nových kandidátů, avšak v této etapě nebyl doložen dokončený živý protinabídkový cyklus bez fallbacku. Brána přijala nula živých arbitrážních rozhodnutí; tři byla nahrazena pravidlem. Regrese: 208 testů. [E09]

**Závěr:** mechanismus autorizovaného uvolnění fungoval v syntetické studii, ale neznamená automatické oprávnění uvolňovat reálné institucionální rezervace. Ve výsledné aplikaci je arbitr poradní a veřejné uvolnění chráněných rezervací není volně dostupná akce.

## 10. Phase 6.2 — typované nástroje, opravy odpovědí a skutečné protinabídky

Model dostal přesnější kontext s identitou aktéra, revizí a přípustnými referencemi. Odpověď sestavovala formální scope, omezení, cíl či vyloučení; po zamítnutí mohl tentýž model podat až dvě opravy. Audit rozlišoval modelovou volbu, mechanické směrování a fallback.

Qwen 4B v dev sadě T1 prošel napoprvé 7/8 a po opravě 8/8; na holdout sadě 8/8. Qwen 9B v dev T1 rovněž 7/8 → 8/8. Proběhlo 112 živých lokálních požadavků. Živý arbitr doložil pět rozhodnutí, z nichž dvě vedla ke spotřebování oprávnění. Tři přísné protinabídkové cykly a jedno kauzálně smíšené dokončení byly zaznamenány. Obtížný D03 zůstal nedořešený, D06 potřeboval jedenáct solverových kroků. Regrese: 237 testů. [E10]

**Závěr:** typová kvalifikace a opravy zlepšily ovladatelnost nástrojů; samotná validní syntaxe ještě neprokazuje kvalitní strategii.

## 11. Phase 6.3 — akademický kontext a optimalizace po validním rozvrhu

Arbitr získal doložitelné akademické parametry: kredity, deduplikované studijní programy, zatížení studentů a pedagogů, priority a historii ústupků. Experimentální bodování sloužilo pro srovnání, nikoli jako institucionálně schválené hodnoty. Rozhodnutí muselo odkazovat na ověřená fakta; pouhý odkaz na existenci oprávnění nestačil.

Živá arbitráž vedla ke spotřebování oprávnění v šesti bězích. Zároveň byla zavedena následná decentralizovaná optimalizace už validního rozvrhu. Zlepšení vzniklo v 9/12 konstrukčních rodinách při operačním limitu; čtyři optimalizační zápisy byly přísně připsané živým volbám. U společného přesunu dvou vlastníků se studentské čekání snížilo z 240 na 30 minut. Neprokázal se užitečný nadstandardní parametr CP-SAT nad kontrolou. D03 nadále nebyl vyřešen, D06 vyžadoval jedenáct operací. Celkem 72 lokálních volání, 260 hlavních testů. [E11]

**Závěr:** kvalita rozvrhu je samostatná etapa po splnitelnosti. Akademické hodnocení, provozní dopad a souhlas nelze zaměnit za jednu metriku.

## 12. Phase 6.4 — normalizace vstupu a obecný runtime

Vznikl veřejný formát `campusflowai/1.0`, třináct schémat pro jeho povinné a volitelné soubory, striktní importer adresáře a ZIPu, obecný plánovací model a nezávislý checker H01–H11. Změnil se přístup k cestování: ověřují se skutečně po sobě jdoucí události každého účastníka v jednom dni a směrová matice minut, nikoli pouze rozdíly indexů slotů. Zamčený importovaný rozvrh je neměnný.

Z 57 veřejných pilotů vzniklo 54 úplných nezávisle ověřených rozvrhů; přehráno 224 veřejných revizí. Centrální a deterministické plánování uspělo na dvou syntetických hustotách až do 1000 událostí. Optimalizační toy případ se zlepšil ze 160 na 20 minut, ve větších úlohách bylo nutné hlídat výměnu čekání za delší přesun. Deset živých lokálních požadavků Qwen 4B/9B dalo deset formálně použitelných návrhů; dvě rozšíření scope pomohla proti owner-only, totéž však zvládla deterministická koalice. Regrese: 288 hlavních a 9 archivních testů podle dodacího manifestu. [E12]

**Závěr:** od této fáze již plánování není pevně spojené s jediným syntetickým kampusem. Veřejný kontrakt umožnil připravovat nezávislé datové komponenty a budoucí UI.

## 13. Phase 6.5 — hybridní MENDELU a autorizace místní simulace

Vedle syntetických experimentů vznikla samostatná datová větev odvozená z údajů MENDELU. Nešlo o autentický kompletní provozní rozvrh univerzity: kombinovala dostupné podklady a transparentně doplněné údaje. Všech osm hybridních katalogů bylo migrováno z `campus-v2.0` do `campusflowai/1.0`; 664 domén událostí bylo porovnáno se zdrojovou reprezentací bez změny přípustných kombinací. Osm referenčních rozvrhů bylo ověřeno pouze evaluátorem, nikoli poskytnuto plánovači.

Po původních bezpečnostních blokacích vzniklo výslovné oprávnění k lokální výzkumné simulaci pro vybrané otisky C04, C02 a C01. `HostPolicy` zachovává vlastníky, přesnou revizi a nabídku, veta, chráněné rezervace a rozpočet přesunů. Simulovaný souhlas nesmí být vydáván za skutečný souhlas pedagogů nebo univerzity.

| Katalog | Události | C0 centrální čas | A65 lokální čas | C0 RSS | A65 RSS |
|---|---:|---:|---:|---:|---:|
| C04 | 38 | 1,02 s | 0,25 s | 133,2 MiB | 112,4 MiB |
| C02 | 133 | 7,18 s | 3,09 s | 317,7 MiB | 166,2 MiB |
| C01 | 268 | 19,19 s | 8,12 s | 681,1 MiB | 249,0 MiB |

Všechny tři centrální a decentralizované výstupy byly úplné a validní. C0 vykazovala optimum svého cíle, A65 proveditelnost. Nejde tedy o stejné optimalizační úlohy ani robustní důkaz rychlostní převahy. A64 a A65 našly stejné rozvrhy, žádná koaliční oprava nebyla v těchto třech případech nutná. Největší katalog měl 82 181 povolených kombinací místností a časů. Adaptivní lex optimalizace na společném startu C01 snížila čekání o 2790 minut za cenu jedné další porušené preference; Pareto varianta snížila o 1440 minut bez tohoto zhoršení. Dva živé požadavky Qwen byly typově správné, ale nepřinesly použitelný plán. [E13]

**Závěr:** migrace a lokální matematické plánování větších dat byly prokázány. Otázkou zůstala skutečná role LLM na těchto případech a opakovatelnost.

## 14. Phase 6.6 — přísná LLM autonomie proti silné deterministické politice

Tato fáze byla důležitým negativním výsledkem výzkumu. Cílem bylo férově měřit živé strategické rozhodování, nikoli počítat skryté náhradní kroky jako úspěchy LLM. Vznikla matice různých strategií, lokálních a autorizovaných cloudových modelů, pořadí vlastníků a seedů. Silná D66 rozdělovala práci na dávky a používala `constraint_first`, tedy přednost obtížněji umístitelných událostí/vlastníků.

| Katalog | Přísný Qwen 4B | Přísný Qwen 9B | Přísný mix | Hybrid spuštěný při blokaci |
|---|---:|---:|---:|---:|
| C04 | 0/38 | 7/38 | 0/38 | 38/38 |
| C02 | 12/133 | 0/133 | 12/133 | 133/133 |
| C01 | 23/268 | 42/268 | 23/268 | 250/268 |

Všech devět přísných běhů nad MENDELU zůstalo neúplných, zejména kvůli `UNKNOWN_FIELD` a `MANDATORY_CAP_REQUIRES_ASSIGNED_SCOPE`. Hybrid dokončil první dva katalogy bez jediného LLM volání, třetí nedokončil. D66 `constraint_first` naopak dokončil všechny tři seedy každého katalogu; u C01 přibližně za 3,4 s se dvěma koaličními commity. Přísný Qwen 9B na C01 spotřeboval 286,30 s a skončil na 42 událostech.

Proběhlo 249 lokálních runtime požadavků. OpenRouter Nemotron poskytl šest úspěšných HTTP odpovědí; další požadavek na Gemma skončil 429. Groq, Cloudflare a Gemini zůstaly v tomto experimentu blokované stavem bezplatného tarifu či přetížení. Kimi přes e-INFRA sloužil odděleně vývoji; jeho runtime pokus byl odmítnut gateway před odesláním. Externí zpracování MENDELU bylo blokované. [E14]

**Závěr:** bohatý modelový protokol byl příliš chybový pro malé modely; silná deterministická baseline je zásadní. Spouštět LLM pouze při problému je praktické, ale na běžných případech se tím model může vytratit z výzkumné architektury.

## 15. Phase 6.7 — uzavřený protokol, graf důkazů a portfolio

Protokol R67 nahradil příliš volný R66 menšími schématy podle fáze práce. Hostitel svázal odpověď s revizí, nonce a stavem, omezil identifikátory a zabránil modelu zadávat nepřípustná pole. Přibyl graf důkazů o blokátorech, epizodická paměť platných výsledků a portfolio alternativních strategií. Kontrolní politiky měly stejné informace, aby byl oddělen přínos modelu od přínosu grafu.

| Model | R66 holdout – platné napoprvé | R67 holdout – platné napoprvé |
|---|---:|---:|
| Qwen 4B | 1/8 | 8/8 |
| Qwen 9B | 5/8 | 8/8 |

Ve všech R67 dev a holdout buňkách bylo 8/8 platných a užitečných akcí; celkem 64 živých požadavků při porovnání R66/R67. To potvrzuje zlepšení na testovaných typech, nikoli bezchybnost všech budoucích výstupů. Z 40 kauzálních přehrání dosáhla modelová portfolia devíti zisků proti owner-only, čtyř proti D67-single a nuly proti stejně informovanému D67-portfolio. Přínos vycházel převážně z lepšího výběru scope, grafu důkazů, CP-SAT a LNS sousedství. Robustní H67 na standardním pořadí dokončila C04, C02 i C01 bez LLM. Přísné režimy stále měly obtíže se stagnací a rozpočtem. Celkem 339 hlavních/přenosných a devět archivních testů. [E15]

**Závěr:** podařilo se odstranit velkou část protokolárních chyb, ale nebyla prokázána výhoda LLM nad silným deterministickým portfoliem. Pro výsledný prototyp bylo rozhodnuto dát modelu běžnou aktivní roli i za cenu delšího výpočtu.

## 16. Phase 6.8 — finální aktivní hybridní výzkumné jádro

Politika `H68_ACTIVE` je jediná běžná plánovací politika nové fasády. Každý způsobilý vlastník dostává krátkou typovanou strategickou volbu před běžnou dávkou a volba se následně skutečně použije. Model nerozhoduje o konkrétních neověřených rezervacích, ale o matematické úloze a pořadí práce. CP-SAT, kontrola souhlasu, zámky a nezávislý checker zůstaly závazné.

Byla opravena reziduální fronta nezapsaných událostí po částečné koaliční opravě a uchování historie konfliktu. Přibylo spojování překrývajících se neuzavřených případů do sdíleného rozpočtu, podepsané checkpointy, řízené pozastavení, obnovení a zrušení. Živý peer mohl podat preferenční protinávrh; teprve nově vypočtený návrh a nový přesný souhlas umožnily zápis. Akademický poradce zůstal poradní. Přirozená preference skupiny se převedla na typovaný požadavek, po schválení na nový validní navázaný výstup.

### 16.1 Výsledky nad MENDELU

| Katalog | Rozvrh | Stav | Pokrytí vlastníků | Modelové sondy kvality | H68 plán / kvalita | D67 plán |
|---|---:|---|---:|---:|---:|---:|
| C04 | 38/38 | PRODUCT_HYBRID_COMPLETE | 5/5 | 5 | 9,95 / 1,97 s | 0,19 s |
| C02 | 133/133 | PRODUCT_HYBRID_COMPLETE | 10/10 | 36 | 14,80 / 4,34 s | 1,41 s |
| C01 | 268/268 | HYBRID_DEGRADED | 19/19 | 48 | 30,86 / 8,37 s | 4,77 s |

C01 byl validní a úplný, ale měl jeden explicitní deterministický opravný commit. C04 a C02 byly plně aktivní demonstrace. V tomto měření nebyla zjišťována špičková RSS. První tři párově přehrané modelové strategie zopakovaly výchozí volbu, tedy bez prokázaného kauzálního zisku. Náročné kontroly C02-desc a C01-asc skončily 127/133 a 257/268, syntetický řetězec 4/5. Jiných pět MENDELU katalogů nebylo spuštěno bez oprávnění.

### 16.2 Optimalizace a důkazy přínosu

| Katalog | Výchozí čekání studentů | H68 po optimalizaci | D67-Q ze stejného startu |
|---|---:|---:|---:|
| C04 | 25 665 min | 21 105 min | 21 105 min |
| C02 | 180 475 min | 176 605 min | 179 755 min |
| C01 | 714 475 min | 678 055 min | 683 485 min |

Na společném startu O0 pro C01 kleslo čekání z 650 405 minut na 623 645 u H68, u D67-Q na 637 445. Jde o užitečný pozorovaný rozdíl v konkrétním výchozím stavu a jednom seedu, nikoli obecný důkaz převahy. Živá syntetická preference skupiny vedla k poklesu 160 → 20 minut. Všechny výsledky musí respektovat tvrdé podmínky a přípustné kompromisy.

Celkem 63 skutečných požadavků na `qwen3.5:4b` s požadovanou teplotou 0,01, bez runtime chyb podle manifestu. Vývojový Kimi poskytl dva ze dvou abstraktních posudků; MENDELU zůstalo lokálně. 353 hlavních/přenosných, devět archivních a samostatně vykázaných 14 cílených testů. [E16]

**Ukončení výzkumné etapy:** `CONDITIONAL_GO` pro C04 a C02, C01 degradovaný; plná backendová integrace tehdy `NO_GO`. Výpočetní čas byl akceptován jako cena aktivní modelové účasti. Další fáze 6.9 nebyla nutná: prioritou se stal funkční produkt.

## 17. Syntéza výzkumu: co bylo prokázáno a co nikoli

| Tvrzení | Stav důkazu |
|---|---|
| Lokální agenti mohou koordinovat validní rozvrh. | Prokázáno na kontrolovaných syntetických i vybraných hybridních datech. |
| Omezené koalice umí řešit konflikty nedostupné samotnému vlastníkovi. | Prokázáno na cílených scénářích s fixovaným okolím. |
| Souhlasy, veta, zámky a revize lze vynutit mimo LLM. | Prokázáno transakčními a negativními testy. |
| Typovaný stručný protokol zlepšuje správnost výstupu malých LLM. | Prokázáno na párové kvalifikační sadě R66/R67. |
| LLM mohou skutečně ovlivnit plánovací nebo optimalizační operaci. | Prokázáno živými rozhodnutími, protinabídkami a vybranými replayi. |
| LLM obecně překonávají stejně informovanou deterministickou politiku. | Neprokázáno; řada experimentů ukazuje opačný výkonový výsledek. |
| Decentralizace je vždy rychlejší než centrální řešení. | Neprokázáno; některá měření mají rozdílné cíle a souhlasové podmínky. |
| Libovolný vstup lze vždy plně naplánovat. | Ne; existují neproveditelné i rozpočtově omezené případy. |
| Systém je připraven na institucionální nasazení. | Neověřeno; současný rozsah je místní výzkumná simulace. |

Klíčovým výsledkem není tvrzení, že LLM je lepší solver. Přínosem je bezpečná architektura, v níž se dá experimentovat se strategickým rozhodováním více agentů a objektivně kontrolovat jeho důsledky.

---

## 18. Přechod od experimentů k aplikaci — HTTP backend

Po Phase 6.8 vznikla samostatná HTTP vrstva nad existující fasádou `HybridBackend`. FastAPI a Uvicorn obsluhují `/api/v1` na lokálním loopbacku. Plánování běží v řízeném workeru mimo obsluhu běžných HTTP dotazů, takže UI může zobrazovat skutečně zapsaný stav i během inference. Perzistentní úložiště katalogů, run index, podepsané checkpointy a journal příkazů zajišťují audit a obnovu. Přístup je autentizovaný a role se odvozují z hostitelského přístupu, nikoli z libovolné hodnoty poslané klientem.

Byly implementovány import, spuštění běhu, snapshot rozvrhu, události a SSE, příkazy pause/resume/cancel, konflikty, preference a export. Prokázán byl skutečný restart procesu po pozastavení: rozpočet pokračoval z jedné rezervované inference na tři, zachoval se kurzor a dřívější export. Nejasný efekt příkazu po náhlém pádu může nadále vyžadovat kontrolu operátora.

V HTTP kampani C04 vzniklo 38/38 a C02 133/133, s 6 a 11 spotřebovanými modelovými strategiemi. Samostatný syntetický protinávrh vedl k validnímu 3/3 a schválení preference k validnímu navázanému 2/2. Celkem 34 lokálních runtime požadavků. Manifest uvádí 328 hlavních testů, devět archivních, devět cílených a všech 12 akceptačních bran PASS. Výsledek `LOCAL_UI_INTEGRATION_GO`. Frontend ještě nebyl propojen; cloud a institucionální režim nebyly součástí tohoto GO. [E17]

## 19. Samostatné komponenty — engine, UI a Format Prepper

### 19.1 Git a distribuce

Pro snadnou kompletaci byly komponenty rozděleny do větví `engine`, `ui`, `format-prepper`. Engine byl balen jako čistá distribuce se skutečnou tranzitivní závislostí na předchozích fázích, nikoli pouze adresář Phase 6.8. Historické benchmarky, soukromé datasety, referenční rozvrhy, tajemství a runtime databáze neměly být součástí běžného Git balíčku. Komponenty se importovaly do samostatných worktree, poté se zachovaly jejich commity a bezpečně uvolnily větve pro Sourcetree. Samostatný checkout může obsahovat ignorované lokální soubory (např. `node_modules`), které v jiné větvi vypadají jako nesledované; není to změna historie Gitu.

### 19.2 Uživatelské rozhraní

UI vznikalo nezávisle podle `CampusFlowAI_UI_SPEC_v1.0.md`. React/TypeScript/Vite rozhraní původně pracovalo s mock adaptérem a společným API typem. Obrazovky byly připraveny pro import, konfiguraci modelů, plánování, monitoring, rozvrh, konflikty, preference a výsledky. Výzkumné funkce bylo nutné mapovat na skutečná API, nikoli vydávat simulovaná tlačítka za funkční.

### 19.3 Format Prepper

Samostatný Python CLI nástroj `campusflow-prep`, release `1.0.0-demo` (package `1.0.0.dev0`), extrahuje strukturované informace ze sylabů, kombinuje je s rozvrhovými tabulkami, umožňuje kontrolu a vytváří normalizovaný ZIP. Zachovává vlastní prostředí a relativní cesty ke schématům a promptům.

Demonstrační dataset `DEMO:SEED42:MATCHED` revize 2 obsahuje 54 událostí, 29 komponent/sekcí, 50 studentů, pět skupin a pět agentů. Původní experiment zpracoval 25 ilustrativních PDF, 29 komponent a 287/290 porovnaných polí před ruční kontrolou. Tři hodnoty `distinct_days` byly opraveny proti zdrojovým stránkám. 46 offline testů prošlo, krátký živý Qwen 9B pilot trval 48,1 s. Připravený režim opakuje validované uložené extrakce; není novou inferencí. Nezávislý checker našel 54/54 bez porušení, ale tehdy nebyla ověřena kompatibilita s hlavním runtime. [E18]

## 20. První kompletní integrace — verze 1.0

Větve `engine` (`a9510f6`), `ui` (`564764a`) a `format-prepper` (`0406939`) se sloučily do `integration/full-application` nad `main` (`4b9bf84`). Jediný zaznamenaný konflikt při merge byl v `.gitignore`; bylo nutné zachovat přibalené extrakce připraveného dema. Výsledný lokální `main` byl fast-forward na `444ffc8`, bez změny původních komponent a bez push.

UI začalo používat reálný HTTP adaptér, autentizované SSE a stránkovaný fallback. Vite proxy zachovala lokální origin. Backend spouštěl parser přes subprocess bez shellu s explicitním pracovním adresářem, odděleným prostředím, timeoutem a adresářem úlohy. Nastavení modelů bylo zpočátku pouze pro čtení, měnilo se přes TOML. `setup.sh` a `start.sh` umožnily sestavení a spuštění celku.

V prvním reálném průchodu Chrome se z připravených predikcí 25 PDF a tří oprav vytvořil dataset, který byl importován bez konverze a beze ztráty zadaných polí. H68 s živým Qwen 4B naplánovala 54/54 bez tvrdých porušení; pět vlastníků spotřebovalo pět strategií, deset owner commitů mělo modelový zdroj. Kvalitativní fáze hlavního dema byla `NOT_APPLICABLE`; kontrolní dataset ověřil modelovou volbu operátoru, ale bez zlepšení. Export se shodoval s potvrzenou tabulí. Druhý browserový průchod ověřil finální startup. 99 backend/engine testů (8 skipped), 46 parser a 31 UI, celkem 176 úspěšných, 12/12 integračních bran. [E19]

**Výsledek:** `READY_WITH_LIMITATIONS`, funkční integrovaná aplikace. Po prvním používání se ukázaly další produktové potřeby, které nezávislé komponentové testy nepokrývaly.

## 21. Update 1.1 — vlastní vstupy a správa poskytovatelů

První integrace umožňovala pouze připravené demo, krátkou extrakci a import hotového normalizovaného ZIPu. Vlastní ZIP se sylaby byl v plánovacím importéru správně odmítán, protože obsahoval PDF, ne povinné katalogové JSON soubory. Uživatel rovněž potřeboval skutečně editovat modely a používat vlastní klíče, místo read-only výpisu konfigurace.

Zadání Update 1.1 požadovalo bulk PDF joby, postupné zpracování, kontrolu, checkpointy a doplňkové tabulky; UI mělo zpřístupnit Ollamu a čtyři cloudové providery, jejich klíče a modelové role. Mock adaptéry měly zůstat pouze v testech, ne v běžném uživatelském režimu. Při přechodu mezi Codexem a Gemini Neon High měl `PROGRESS.md` uchovávat stav, rozhodnutí a testy.

Pozdější API evidence Update 1.4 dokládá skutečné endpointy bulk přípravy, kontroly a review, nastavení modelů, provider config a provider test. Update 1.5 ověřil perzistenci nastavení a živou přípravu. Samostatný závěrečný archiv Update 1.1 není v podkladech, proto nelze uvést jeho přesný počet testů ani tvrdit, že v této verzi byly živě ověřeny všechny cloudové služby. [E20]

## 22. Update 1.2 — autorizace hybridních dat, generování tabulek a free-tier

Při použití LARGE se objevila chyba `LOCAL_SIMULATION_GRANT_REQUIRED`, protože hybridní vstup neměl lokální výzkumný grant. Zásadní změnou bylo zpřístupnit autorizaci konkrétního otisku uživateli, nikoli změnit `data_kind` nebo vyřadit bezpečnostní kontrolu. Nový grant nesmí automaticky povolovat externí inferenci. Pozdější OpenAPI dokládá endpointy pro udělení a odebrání lokálního grantu a průchody 1.4/1.5 prokazují autorizovaný import stejného LARGE.

Dalším tématem byla možnost připravovat dataset bez ruční tvorby všech dvanácti rozvrhových tabulek. Sylaby dodávají akademické a výukové skutečnosti; studenti, učebny, reálné časové dostupnosti nebo zápisy nejsou nutně obsažené. Zadání proto rozlišilo vlastní, odvozené a výslovně povolené syntetické údaje. Pozdější UI nabízí vlastní, automatické a doplňovací režimy.

Třetí problém `FREE_TIER_UNVERIFIED` se týkal ověření nároku na bezplatný model. Historická politika z Phase 2 používala časově omezené ověření; aktuální příčina měla být potvrzena v kódu. Zadání požadovalo oddělit autentizaci, dostupnost modelu, tarif a skutečnou inferenci, ne prostě vypnout bezpečnost. V novější evidenci jsou dostupné provider endpointy, ale samostatný výsledkový manifest 1.2 chybí. Nelze potvrdit, že všechny cloudové klíče či aktuální tarify prošly živou zkouškou. [E20]

## 23. Update 1.3 — nová kola řešení konfliktu a panel arbitrů

Uživatel nad LARGE zaznamenal konflikt O16. Po jednom neúspěšném owner solve a čtyřech koalicích se vyčerpal limit. Ostatní vlastníci dosáhli revize 51, celkem 262/268. Stisknutí RESUME opakovaně předalo tentýž konflikt bez nové práce (56 operací, stejná revize). Chyba byla reprodukována na skutečném stavu.

Nová verze oddělila celkovou historii od human-authorized recovery round s dalšími nejvýše pěti neúspěšnými pokusy. Původní záznamy a globální rozpočty se nenulují. Diagnostické CP-SAT sondy vypočítávají skutečné varianty, ověřují jejich svědky a vysvětlují dopady. Člověk může schválit přesně ohraničený návrh nebo odložit způsobilou sekci do upraveného rozsahu; v této verzi byl takový výstup ještě převážně čtecí.

Arbitráž byla rozšířena na akademickou, dopadovou a spravedlnostní roli. Každá hlasuje samostatně, většina vyžaduje alespoň dva platné shodné hlasy pro přípustnou možnost. V živém syntetickém případu Qwen 4B dal tři platné hlasy pro variantu bez přesunu, shodnou i s deterministickým srovnáním. První delší protokol měl dva timeouty a jednu odmítnutou odpověď; zkrácení pomohlo.

Nad LARGE všech osm sond v rozsahu šesti až sedmi událostí skončilo INFEASIBLE. Vzniklo 16 způsobilých náhledů pro ruční dořešení, ale žádný validní svědek 268/268. Syntetický scénář potvrdil dvě ověřené alternativy, nový commit a export 4/4 po odložení jedné z pěti událostí. SMALL opět 54/54. 11 bran PASS, jedna PARTIAL (LARGE). [E21]

## 24. Update 1.4 — jednoduché ovládání a záchranné plánování

Technický postup Update 1.3 byl pro uživatele příliš složitý. Gemini Neon High zjednodušil hlavní obrazovky, skryl technické detaily do pokročilých sekcí a odstranil povinnost psát potvrzovací text. Backend nadále kontroluje roli, revizi, hash, přesné event IDs, souhlasy a idempotenci.

Zásadní změnou je `LAST_CHANCE_SEARCH` před předáním člověku. Fáze FREE_SLOT prohledává kompletní tvrdě přípustnou doménu, ignoruje měkké preference a reverzibilní EARLY zúžení. Fáze CONFLICT_CLOSURE hledá omezené přesuny blokujících pohyblivých událostí (v reportované implementaci max. tři vlastníci, 12 událostí, 12 sond za průchod, cíl MIN_DISRUPTION). Rezerva je součástí jednoho globálního rozpočtu; nedochází k opakování stejných sond ani uvolnění tvrdých omezení. Výchozí operační limit byl zvýšen na 96.

**Výsledek LARGE:** stejný otisk jako v 1.3, 268/268, nula tvrdých porušení, bez lidského zásahu, 20 spotřebovaných modelových rozhodnutí, 24 modelově řízených kvalitativních sond. Dvanáct záchranných pokusů dalo pět commitů, dvě události mimo časové preference a dvě přesunuté existující události. Záchranné commity jsou deterministické a nepočítají se jako LLM ani běžný fallback. Výsledek jasně doložil praktický přínos nového mechanismu oproti předchozí stagnaci.

Vynechání způsobilé události nově vytváří navázaný běh, který opravdu pokračuje s nezměněným rodičem a kumulativním rozpočtem. V browserovém syntetickém testu vznikl validní 4/4, původní úplnost 4/5; samostatné automatické testy pokryly pokračování, opakované vynechání a restart. 129 engine/backend testů (8 skipped), 49 parser, 33 UI, 10/10 bran, 17 screenshotů skutečného průchodu. Klasifikace `READY_WITH_LIMITATIONS`. [E22]

## 25. Update 1.5 — editor datasetu, oprava tabulek a statistiky

Aktualizace nad bazí `b37a1c6` ve větvi `update/1.5-dataset-editor` měla tři pracovní balíky.

**WP1 (`fa85b06`):** upload tabulek dříve používal ZIP-only přijímač s jedním souborem, odmítal archiv s kořenovou složkou a četl náhled jen z post-build artefaktu automatického režimu. Dílčí upload přepisoval předchozí data. Oprava umožnila jeden plochý nebo jednosložkový ZIP či 1–12 jednotlivých CSV/JSON, atomické sloučení a nahrazení, kontrolu sloupců/řádků, okamžitý náhled a odstranění. Chybná dávka nepoškodí staré tabulky. Vlastní hybridní tabulky neztrácejí klasifikaci.

**WP2 (`060a91c`):** lokální editor ukládá koncept serverově, kontroluje `expected_draft_revision` a `request_id`, bezpečně aplikuje atomické dávky a publikuje novou neměnnou revizi přes kanonický importer. Kompetence pedagoga jsou oddělené od skutečně vyučovaných předmětů a zůstávají v samostatné evidenci `campusflow-competencies/1.0`. Odebrání vyučujícího s přidělenou výukou vyžaduje přeřazení. Zamčené události nelze zneplatnit. Nový hybridní snapshot potřebuje vlastní autorizaci.

**WP3 (`11e8913`):** nový deterministický výpočet statistik nad konkrétním datasetem a rozvrhem. Výsledky v UI a `constraint-statistics.json` odlišují tvrdá pravidla H01–H11, časové preference učitelů, původní/retained úplnost a objektivní kvalitu. Nevyhodnocené či neaplikovatelné preference se nepočítají jako splněné; porušení se nesmí zaokrouhlit na 100,0 %.

### 25.1 Finální živé výsledky

| Dataset | Přiřazeno | Tvrdá porušení | Měkké preference | LLM rozhodnutí |
|---|---:|---:|---:|---:|
| SMALL rev. 2 | 54/54 | 0 | 20/54 = 37,0 % | 5 |
| SMALL editovaná rev. 3 | 54/54 | 0 | 16/54 = 29,6 % | 5 |
| MENDELU LARGE rev. 1 | 268/268 | 0 | 138/268 = 51,5 % | 20 |

LARGE měl 19/19 způsobilých vlastníků (z 20 logických agentů), pět last-chance commitů, 24 kvalitativních sond a nula běžných fallback commitů. U všech tří běhů je doložena živá Ollama `qwen3.5:4b`. Zhoršení měkkých preferencí u editovaného SMALL není samo o sobě chybou: změnilo se několik podmínek současně. Výsledek ukazuje, že editor skutečně ovlivňuje plánování.

Přes browser byl přijat celý LARGE vstup 113 PDF a 12 tabulek. Samostatný čerstvý dvou-PDF průchod s Qwen 9B trval 87 s, oba dokumenty ACCEPTED, žádný review ani failed, sestavený dataset byl nezávisle FEASIBLE se čtyřmi událostmi. **Nová extrakce všech 113 PDF nebyla provedena.** Regrese: 139 backend/engine, 49 parser, 33 frontend, celkem 221 prošlých; osm volitelných přeskočených testů. Produkční build a 23 skutečných screenshotů. Po restartu byly zachovány čtyři datasety, tři historické běhy i konfigurace. Starý rozvrh si zachoval identický otisk. [E23]

## 26. Souhrn vývojové cesty

| Etapa | Dominantní otázka | Hlavní výsledek |
|---|---|---|
| 1–2.2 | Bezpečné lokální řešení, živá inference | Funkční prototyp a provider knihovna, stagnace většího draftu. |
| 3–5B | Scope, koalice, protinabídky a férovost | Prokázaný přínos omezených koalic a živé modelové volby, žádná obecná převaha LLM. |
| 6–6.3 | Iniciativa, souhlasy, arbitráž, kvalita | Typované nástroje, eskalace a bezpečně schválené zlepšení. |
| 6.4–6.5 | Obecný kontrakt a větší data | Import `campusflowai/1.0`, migrace a lokální MENDELU. |
| 6.6–6.7 | Férové srovnání modelových strategií | Negativní výsledky přísné autonomie, zlepšení R67 a silné baseline. |
| 6.8 | Aktivní model jako běžná součást | H68_ACTIVE a funkční lokální fasáda. |
| Backend + 1.0 | Přenos do aplikace | Reálné HTTP, UI a parser, 54/54. |
| 1.1–1.2 | Vlastní vstupy a konfigurace | Bulk příprava, lokální granty, nastavení providerů. |
| 1.3 | Zásah člověka | Recovery rounds, alternativy, tři arbitři. |
| 1.4 | Praktické použití | Jednoduché UI, dokončení LARGE 268/268. |
| 1.5 | Úpravy vstupu a měření | Editor revizí, opravené tabulky, statistiky a živý PDF walkthrough. |

---
# ČÁST II — Co výsledný systém umí

## 27. Architektura a rozdělení odpovědnosti

CampusFlow AI je lokální webová aplikace pro přípravu, kontrolu, úpravu a plánování typového týdenního rozvrhu. Její výzkumné jádro zůstává hybridní. Systém je modulární a jednotlivé části mají rozdílnou odpovědnost:

```mermaid
flowchart TD
  U[Uživatel / rozhodovatel] --> UI[React + TypeScript UI]
  UI -->|REST, autentizované SSE| API[FastAPI / Uvicorn]
  API --> STORE[Lokální datasety, koncepty, checkpointy a journal]
  API -->|CLI subprocess| PREP[Format Prepper]
  PREP -->|Extrakce a kontrola| PDF[PDF + doplňkové tabulky]
  PREP -->|Normalizovaný ZIP| IMP[Kanonický importer]
  API --> IMP
  IMP --> BOARD[H68_ACTIVE / sdílený Board]
  BOARD --> AG[Logičtí vlastníci]
  AG --> ROUTER[LLM router]
  ROUTER --> OLL[Ollama]
  ROUTER --> CLOUD[Autorizovaní externí poskytovatelé]
  AG --> CP[OR-Tools CP-SAT]
  CP --> CHECK[Nezávislý checker H01–H11]
  CHECK -->|Validace a přesné souhlasy| BOARD
  BOARD -->|Konflikt| REC[Koalice, last chance, arbitráž]
  REC -->|Pokud nutné| UI
  BOARD --> RES[Výsledek, statistiky a export]
  RES --> UI
```

Šipky znázorňují logické vztahy, nikoli síť nezávislých agentních serverů. Parser je samostatný subprocess, agentní engine je provozován v jednom lokálním backendovém procesu. Výpočty jsou decentralizované z hlediska vlastnictví a rozsahu rozhodování; infrastruktura a pravomoc potvrdit sdílený stav jsou centralizované u hostitele. Použití společného modelu několika logickými agenty z nich nedělá jeden agent ani několik samostatných neuronových modelů.

| Vrstva | Hlavní odpovědnost | Co nedělá |
|---|---|---|
| UI (`ui/`) | Zadání, konfigurace, přehled, rozhodnutí uživatele | Neurčuje platnost rozvrhu, nevymýšlí modelové události. |
| HTTP backend (`src/campusflow/http_backend/`) | Autentizace, joby, API, perzistence, projekce, editor | Není samostatným jazykovým modelem. |
| Engine (`phase6_8/` a tranzitivní moduly) | Strategie, dávky, koalice, obnova, validované transakce | Neobchází souhlasy ani tvrdá omezení. |
| CP-SAT | Matematické hledání konkrétních slotů a místností | Neinterpretuje volné texty ani neposuzuje institucionální oprávnění. |
| LLM | Výběr strategie, protinávrh, interpretace, poradní hodnocení | Nemá neomezené právo měnit Board. |
| Checker | Nezávisle kontroluje výstup a jeho úplnost | Nespoléhá na tvrzení modelu o validitě. |
| Format Prepper (`components/campusflow-data-prep/`) | PDF, tabulky, normalizace, příprava dat | Neřídí vlastní výsledný univerzitní rozvrh. |
| Lokální úložiště | Verze vstupů, běhy, nastavení, historie příkazů | Nezaručuje distribuovanou dostupnost ani bezchybnou obnovu po každém možném pádu. |

## 28. Datový model a import

### 28.1 Kanonický transportní formát

Aplikace přijímá normalizovaný ZIP podle `campusflowai/1.0`. Nejde o ZIP s libovolnou směsí dokumentů. Povinné soubory leží přímo v kořeni; manifest obsahuje SHA-256 všech ostatních souborů. Formát má stabilní identifikátor datasetu, revizi, název, akademické období, deklaraci původu dat a přesný inventář. [E12, E24]

| Soubor | Význam |
|---|---|
| `catalog_manifest.json` | Verze, identita, revize, `data_kind`, součty obsahu. |
| `calendar.json` | Dny, periody a jejich skutečné časové intervaly. |
| `buildings.json` | Budovy a směrové časy přesunů. |
| `rooms.json` | Kapacity, typy, vybavení a nedostupnost místností. |
| `teachers.json` | Vyučující, skutečné přiřazení komponent, tvrdé nedostupnosti a preferované periody. |
| `groups.json` | Administrativní skupiny studentů. |
| `students.json` | Pseudonymy, skupiny, konkrétní zápisy do sekcí a nedostupnosti. |
| `agents.json` | Logičtí vlastníci, skupiny a členství komponent s prioritou P/PV/V. |
| `courses.json` | Plánovatelné komponenty, vlastník, vyučující, typ učebny a počet bloků. |
| `sections.json` | Paralelky, skupiny a explicitní povolené místnosti. |
| `events.json` | Jednotlivé požadované bloky, identita sekce a ordinal. |
| `existing_schedule.json` | Volitelný existující rozvrh a zamčená přiřazení. |
| `provenance.json` | Volitelné doložení původu, zdrojů a transformací. |

`Course` je plánovatelná komponenta, nikoli nutně celý akademický předmět; například přednáška a cvičení mohou být dvě komponenty. Každá má jednoho vyučujícího a jednoho vlastníka. Sekce je konkrétní paralelka, která může mít více skupin. Event je fyzická požadovaná jednotka výuky. Každý student se účastní všech eventů svých sekcí. Jeden společný event nevzniká dvakrát pouze proto, že ho navštěvují dvě skupiny. Kapacita a kolize se odvozují z unikátních skutečně zapsaných studentů, nikoli z administrativního počtu skupiny.

```text
Group 1 ── N Student
Group 1 ── 1 Agent (v profilu 1.0)
Agent 1 ── N Course (vlastnictví)
Agent N ── M Course (členství + priorita)
Teacher 1 ── N Course (skutečně vyučuje)
Course 1 ── N Section
Section 1 ── N Event
Student N ── M Section (zápis)
Section N ── M Room (povolené prostory)
Room N ── 1 Building
Assignment = event_id + day + period + room_id
```

### 28.2 Validace a diagnostika

Import je transakční a odmítnutí nesmí přepsat předchozí validní aktivní dataset. Zkoumá transportní bezpečnost, integritu hashů, typy a povinná pole, cizí klíče, domény a sémantiku, diagnostiku splnitelnosti a runtime oprávnění. Schémata nepřijímají libovolná pole či neznámou major verzi. ID jsou neprůhledné a case-sensitive. Import nesmí sám opravovat neznámou místnost, zvyšovat kapacitu ani domýšlet zápis studenta.

| Brána | Kontrola |
|---|---|
| G0 | Bezpečný ZIP, limity, žádné nebezpečné cesty, symlinky nebo duplicitní položky. |
| G1 | Verze, inventář, SHA-256 a korektní JSON. |
| G2 | Schéma, typy, povinná pole, povolené enumy. |
| G3 | Referenční integrita, identita, zápisy a úplnost poptávky. |
| G4 | Sémantická podpora a odvození domén bez změny vstupu. |
| G5 | Diagnostika řešitelnosti, např. prázdná doména či kolize zámků. |
| G6 | Runtime režim a oprávnění, následná nezávislá validace výstupu. |

Validní datový kontrakt nezaručuje řešitelnost. Správně zformátovaný, ale neproveditelný problém lze uchovat pro diagnostiku; běžné plánování se může zastavit. Chybný ZIP nebo porušená referenční integrita jsou jiný typ chyby. `LOCAL_SIMULATION_GRANT_REQUIRED` je stav oprávnění, nikoli vadný rozvrhový údaj.

### 28.3 Původ dat a revize

`synthetic`, `hybrid` a `real` jsou deklarace původu; samy o sobě neověřují realitu ani právní oprávnění. Pro lokální hybridní simulaci je vyžadováno explicitní oprávnění pro přesný fingerprint, oddělené od cloudového zpracování. Změna obsahu vytvoří jiný otisk a novou revizi. Vstupy a výsledky historických runů jsou neměnné. Referenční řešení a ground truth patří evaluátoru, nikoli modelům ani runtime plánovači.

## 29. Příprava dat z PDF sylabů

### 29.1 Workflow

Uživatel může načíst jednotlivé PDF či ZIP s více dokumenty. Format Prepper zpracuje podporované textové rozložení, získá akademické a výukové skutečnosti a vyžádá kontrolu nejasností. Typické extrahované údaje zahrnují identifikaci a název, výukové komponenty, bloky a dobu výuky, vyučujícího, paralelky, požadovaný typ prostoru nebo podmínku různých dnů, pokud jsou ve zdroji doložené. ECTS může být důležité pro akademický kontext, ale není povinným polem kanonického Course v1.0.

Příprava má tři odlišné režimy:

1. **Vlastní tabulky:** uživatel poskytne odpovídající organizační data.
2. **Vytvořit automaticky:** aplikace doplní modelová data podle zvoleného profilu a schválené simulace.
3. **Doplnit chybějící tabulky:** existující uživatelské tabulky se zachovají a chybějící se doplní v souladu se schématy a původem.

Každý režim potřebuje věcně konzistentní údaje. Výstup LLM není okamžitě autoritativní: přezkoumá se struktura, nejasnosti a vztahy. Syntetická učebna nebo student nesmí být prezentováni jako skutečná univerzitní evidence. Chybějící tvrdé pravidlo nelze tiše nahradit libovolným předpokladem. Automatické doplnění je především demonstrační funkce, nikoli rekonstrukce reálného informačního systému ze sylabů.

### 29.2 Dvanáct doplňkových tabulek

| Soubor | Účel |
|---|---|
| `dataset_meta.json` | Identita, typ dat a provenance. |
| `academic_calendar.json` | Časový model akademického týdne. |
| `buildings.csv` | Katalog budov. |
| `building_travel.csv` | Směrové přesunové časy. |
| `rooms.csv` | Učebny, vybavení a kapacity. |
| `teachers.csv` | Vyučující, nedostupnosti, preferované periody. |
| `groups.csv` | Kohorty/skupiny. |
| `agents.csv` | Logické jednotky odpovědnosti. |
| `students.csv` | Modelovaní účastníci. |
| `study_plans.csv` | Studijní vazby a zápisy. |
| `sections.csv` | Paralelky a rozvrhové vztahy. |
| `planning_ownership.csv` | Vlastnictví komponent a příslušnost. |

V Update 1.5 lze nahrát plochý ZIP, ZIP s jednou společnou složkou nebo 1–12 jednotlivých CSV/JSON. UI zobrazuje stav jednotlivých tabulek, počet řádků, náhled, odebrání a šablony. Backend provede validaci a atomické sloučení či nahrazení. Neplatný upload nepoškodí dříve přijaté tabulky. Při sestavení se zachová `data_kind`, vzniká normalizovaný ZIP a report řešitelnosti. Aplikace jej poté může předat hlavnímu importéru.

### 29.3 Živá a připravená extrakce

Živá extrakce skutečně volá model, standardně `qwen3.5:9b`. Bulk job má stav, příkazy START/PAUSE/RESUME/CANCEL/RETRY, review a perzistentní záznamy. Dokumenty se zpracovávají sekvenčně. Operace přerušení musí zachovat již dokončené záznamy, ne předstírat okamžitou možnost zrušit každou probíhající inferenci. Příprava je samostatný proces s vlastním cwd, bezpečnými argumenty a job-specifickým výstupem. Zásadní kontrola probíhá při sestavení a importu.

Připravené demo naproti tomu znovu využívá uložené extrakce 25 PDF a tři auditované opravy. Je vhodné pro rychlou reprodukci známého datasetu, ale není důkazem nové PDF inference.

Ověřený Update 1.5 přijal 113 PDF a všech 12 LARGE tabulek a samostatně čerstvě extrahoval dva dokumenty za 87 s. Při podobné rychlosti může plná lokální extrakce 113 PDF trvat řádově desítky minut až přibližně hodinu a půl; nejde o změřený čas celého LARGE běhu. OCR skenů není implementováno; raster-only dokument má být označen `needs_ocr`. Přesnost na ilustrativních sylabech nelze zobecnit na všechny layouts a instituce.

## 30. Editor datasetu a experimentální scénáře

Editor je dostupný v **Datasety → Aktivní dataset → Upravit dataset**, pro roli `decision_maker`. Route v Update 1.5 je `#/datasets/edit/<snapshot_id>`. Server ukládá koncept do `state/editor-drafts/<draft_id>/draft.json`. Jednotlivé změny lze kombinovat do atomické dávky; chyba jedné operace vrací dávku do předchozího validního stavu. Současné editace hlídá revize konceptu a identifikátor příkazu zabraňuje duplicitní aplikaci.

| Oblast | Podporované zásahy v 1.5 |
|---|---|
| Vyučující | Přidání, bezpečné odebrání, tvrdá nedostupnost po dnech/periodách, preferované periody. |
| Kompetence | Kandidátní předměty, evidence oddělená od skutečného přiřazení. |
| Předměty/sekce | Explicitní změna pedagoga, počet bloků, distinct_days, povolené učebny. |
| Učebny | Kapacita, typ, vybavení, nedostupnost. |
| Studenti/skupiny | Vybrané údaje a hromadná dostupnost skupin; v UI omezený vzorek prvních 250 studentů. |
| Struktura kalendáře, budovy, cestovní matice a vlastnictví | Pouze čtení v této verzi. |

`Teacher.course_ids` je inverzní seznam aktuálně vyučovaných komponent a musí odpovídat `Course.teacher_id`. Kompetence („Může vyučovat“) mají vlastní sidecar `state/competencies/<fingerprint>.json`. Přidání kompetence nemění rozvrh. Explicitní přeřazení vyžaduje kompetenci cílového pedagoga nebo její doložené přidání, správnou aktualizaci inverzních vazeb a validaci. Učitele nelze odstranit s nevyřešenými přiřazeními. Sidecar je lokální evidence s vlastním exportním endpointem; nelze předpokládat, že je součástí základního přenositelného ZIPu v1.0.

Při uložení nové revize se přepočítá manifest, zvaliduje celý ZIP a vytvoří nový snapshot. Grant rodiče se na nový hybridní otisk automaticky nepřenáší. Rozvrh z původní revize je nadále kontrolován podle původních podmínek. Uživatel může spustit novou variantu a srovnat výsledky, například po změně dostupnosti či přeřazení výuky. Autonomní výměna vyučujících podle kompetencí za běhu není doložena jako funkce; editor poskytuje explicitní výběr člověkem.

## 31. Plánovací jádro, strategie a zdroje

### 31.1 Režimy a logičtí agenti

Historické benchmarky obsahují centralizované, deterministické, strict LLM a hybridní profily. Běžný produkt používá `H68_ACTIVE`; centrální a čistě deterministické implementace slouží především jako referenční a opravné komponenty, nikoli jako automaticky zaměnitelné produktové režimy. Fasáda podporuje fresh, replan a validate_existing (poslední je validace, ne plánování). Dostupnost jednotlivých akcí UI má odpovídat runtime capabilities.

Každý logický agent je odpovědný za své komponenty a jejich eventy. Vidí omezený kontext svého podproblému, sdílené rezervace a relevantní blokátory. Nemusí mít samostatný LLM ani samostatný proces. Jeden model může obsloužit postupně mnoho vlastníků, ale strategie a autorizace jsou přiřazeny konkrétnímu aktérovi. Model a logický vlastník jsou odlišné entity.

Pořadí `constraint_first` upřednostňuje omezené podproblémy. Owner strategie se získá před dávkou; v H68 byla opakovaně použita pro další dávky vlastníka. Volby typu `OPEN` či reverzibilní `EARLY` určují přípustné hledání, nikoli výsledek přidělení. `OPEN` v konkrétním běhu může být shodná s deterministickým defaultem. To je stále skutečně spotřebované modelové rozhodnutí, avšak ne samostatný důkaz přínosu.

### 31.2 Matematické řešení

CP-SAT pracuje s konečnými kompatibilními možnostmi `(event, day, period, room)`. Kompatibilita vyplývá z hard constraints a kalendáře. Řešič vyhledává přiřazení pro schválený scope; vnější již zapsané rezervace zůstávají pevné, pokud nebyla jejich změna přesně povolena. CP-SAT řeší omezení a zvolené cíle, nikoli sporné akademické priority nebo oprávnění.

Tvrdé podmínky podle kanonického checkeru:

| ID | Přesný význam |
|---|---|
| H01 | Každý požadovaný event právě jednou, platný slot a platná místnost. |
| H02 | Místnost je v `allowed_room_ids` a odpovídá požadovanému room type. |
| H03 | Kapacita odpovídá počtu unikátních účastníků sekce. |
| H04 | Příslušné vybavení (PC, chemie, elektro a izolovaný obvod dle typu). |
| H05 | Jedna místnost nejvýše jedna událost ve stejném slotu. |
| H06 | Jeden pedagog nejvýše jedna událost ve stejném slotu. |
| H07 | Jeden student nejvýše jedna navštěvovaná událost ve stejném slotu. |
| H08 | Žádná událost v explicitně nedostupném slotu místnosti, pedagoga či účastníka. |
| H09 | Správný počet bloků sekce a při `distinct_days=true` různé dny. |
| H10 | Dostatek času pro směrový přesun mezi navazujícími událostmi každé osoby v témže dni. |
| H11 | Respektování zamčených přiřazení při přeplánování. |

H10 používá skutečný rozdíl mezi začátkem další události a koncem předchozí. Například patnáctiminutová mezera nemůže pokrýt dvacetiminutový přesun. Přes noc se tento požadavek nevyhodnocuje. Zámky, ochrana rezervací, vlastnictví a souhlasy jsou navíc vynucovány hostitelskou transakční politikou; nejsou redukovány na jediný procentuální ukazatel.

### 31.3 Transakce a koaliční vyjednávání

Board reprezentuje potvrzený společný rozvrh. Každá nabídka má konkrétní základní revizi, otisk stavu a scope. Agent vyžádá změnu nebo výpočet a případně zahrne další vlastníky. Koalice může současně přesunout více souvisejících událostí, což odstraňuje situaci, kdy izolovaný tah nestačí. Musí existovat přesné potřebné souhlasy; při protinávrhu se přepočítá nová nabídka a vyžádá nový souhlas. Veto nebo ochrana rezervace mají přednost před modelovým doporučením. Zápis je atomický a nesmí zavést nová nepřípustná přiřazení. Zastaralá nebo duplicitní transakce nemá způsobit druhý efekt.

Neúspěch jednoho lokálního scope neznamená neexistenci globálního rozvrhu. Systém sleduje reziduální události, blokátory, historii a omezený počet pokusů. Překrývající se konflikty nesmějí snadno obejít limit vytvořením nového identifikátoru.

## 32. Konflikty a spolupráce s člověkem

### 32.1 Automatická obnova

Normální plánování → vlastník/koalice → poslední záchranná fáze → případ člověka. V Update 1.4 je záchranná fáze součástí H68, nikoli úprava datasetu. `FREE_SLOT` rozšíří zúžené strategické domény na všechny tvrdě povolené časy a místnosti, které odpovídají omezením. `CONFLICT_CLOSURE` zkouší omezený koaliční přesun existujících pohyblivých událostí. Nepřekonává H01–H11, zámky ani veta. Překročení měkké preference zaznamená. Přínos last-chance kroků se eviduje odděleně od modelových akcí.

Výchozí limit běžného rozhraní Update 1.4 je 96 nativních operací (1–128), 32 LLM volání (1–64), 180 s pro plánování a 24 kvalitativních operací / 45 s; jde o výchozí hodnoty API v dodané verzi, nikoli o odhad doby všech běhů. Nastavení může být jiné. Rozpočet času, volání a operací není automaticky obnovován po restartu, vynechání či novém kole.

### 32.2 Diagnostika a arbitráž

Při zbylém konfliktu může systém vypočítat alternativy nad konkrétním stavem. Nabízí pouze doložené kandidáty; u varianty jsou uvedeny přesuny, nová přiřazení, zbylé události, dopad a potřebné souhlasy. Pokud solver v omezeném scope nic nenajde, systém nesmí návrh vymyslet ani tvrdit globální neproveditelnost. Diagnostické sondy samy ještě rozvrh nemění.

Poradní panel tří rolí posoudí stejné přípustné návrhy z různých pohledů:

- Akademický: doložená důležitost, priority, kredity, programy a návaznosti, jsou-li dostupné.
- Dopadový: změny a zatížení studentů/pedagogů, přesuny a konkrétní dopady.
- Spravedlnostní: dosavadní ústupky a opakované znevýhodnění vlastníků.

Samostatné modelové odpovědi se validují proti důkazům. Dva platné shodné hlasy pro tutéž možnost tvoří většinové doporučení; při neshodě či abstenci se předává dostupná evidence. Ani většina sama změnu neprovede. Akademické údaje nesmějí být domýšlené, pokud v aktuálním katalogu nejsou. Panel je prokázaný v živém syntetickém testu, ne jako všeobecně lepší rozhodovatel. V OpenAPI 1.4 jsou podporovány hlavní modelové role; samostatnou editaci každé arbitrážní role nelze z dodané konfigurace 1.4 bez další evidence garantovat.

### 32.3 Rozhodnutí člověka

Zjednodušené české UI umožňuje použít dostupný ověřený návrh, povolit nové omezené kolo, odložit případ nebo ukončit běh. Způsobilou událost či sekci lze vynechat k ručnímu dořešení. Nepožaduje se opisování technických identifikátorů ani potvrzovací fráze. Backend stále kontroluje roli, revizi, hash, přesný výběr, souhlasy a idempotenci. Opakování RESUME nad vyčerpanou linií bez nového oprávnění je odmítnuto.

Vynechání vytvoří navázaný běh, nikoli destruktivní změnu původního katalogu. Zbylé aktivní události lze dále plánovat v rámci kumulativního rozpočtu. Původní jmenovatel zůstává zachován a export eviduje `deferred-events.json` a validaci ponechaného rozsahu. Chráněná či zamčená výuka se nesmí libovolně odstranit. Například validní 4/4 po vynechání jedné z pěti je pouze 4/5 původní úplnosti.

## 33. Optimalizace a měkké preference

Po nalezení validního rozvrhu může následovat omezené hledání kvalitnějšího řešení. LLM zvolí například pořadí použití sousedství nebo operátor `HOTSPOT_SWAP_2`; CP-SAT spočítá přípustný přesun. Přesuny lze posuzovat podle čekání studentů, čekání učitelů, cestování, měkkých preferencí, využití kapacity a dopadu na jednotlivce a skupiny. Historické experimenty zkoušely lexikografické a Pareto politiky. Ne každý běh nalezne zlepšení a kvalita může být `NOT_APPLICABLE` při absenci vhodného rozsahu. Validní řešení nemusí být optimální. Pareto kontrola některých fází brání zlepšování jedné metriky za nepřípustnou cenu v jiné; přesná pravidla závisí na zvolené verzi politiky.

Přirozený text lze v podporovaném scénáři převést na `MINIMIZE_GROUP_GAP`. Nejednoznačná skupina vyžaduje upřesnění. Systém zobrazí strukturovaný náhled a po schválení vytvoří nový navázaný výstup, aniž by přepsal původní rozvrh. Tato funkce nepředstavuje obecný překladač libovolného slovního omezení do CP-SAT; tvrdé změny patří do editace vstupního datasetu a nové revize.

## 34. LLM konfigurace a poskytovatelé

Výchozí lokální demonstrace používá `qwen3.5:4b` pro plánování a `qwen3.5:9b` pro extrakci. V nastavení lze zobrazit inventář skutečně dostupných Ollama modelů, uložit konfiguraci, vybrat default a specializované role `QUALITY_STRATEGY`, `PEER`, `PREFERENCE`, `PDF_EXTRACTION` a individuální owner override vázaný na fingerprint datasetu. Požadovaná runtime teplota je 0,01; efektivní teplota nemusí být providerem potvrzena. Role je účel požadavku, model je konkrétní poskytovatel a identifikátor.

| Poskytovatel | Historicky používaný / testovaný model |
|---|---|
| Ollama | `qwen3.5:4b`, `qwen3.5:9b`; zkoušen i `deepseek-r1:8b`. |
| OpenRouter | `nvidia/nemotron-3.5-lightning:free`, dříve Gemma free. |
| Groq | `openai/gpt-oss-120b`. |
| Cloudflare | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` a jiné experimentální tagy. |
| Google AI Studio | `gemini-3.8-flash` jako historická konfigurace, často blokovaná/přetížená. |

Tyto názvy jsou záznamem experimentů, nikoli aktuálním katalogem či garancí nulové ceny. Model je editovatelný. API Update 1.4 obsahuje `settings/config` GET/POST, `settings/models`, `settings/providers` a provider test. Konfigurace umožňuje povolit poskytovatele, zadat model, Cloudflare account ID, lokální režim a write-only aktualizace tajemství; odpověď zobrazuje stav přítomnosti klíče, ne jeho hodnotu. Provider test může odděleně vyžadovat syntetický inferenční test a doložení nulového účtování.

Cloudová funkčnost závisí na dostupnosti modelu, účtu, tarifu, kvótě, schválení dat a bezpečné politice. Samotné HTTP 200 při výpisu modelů není důkaz bezplatné inference. Poslední end-to-end ověření 1.5 je lokální; nelze z něj tvrdit, že všechny cloudové konfigurace jsou právě funkční. Soukromé hybridní MENDELU podklady nemají být automaticky odesílány externím poskytovatelům. Kimi přes e-INFRA je doložen především jako vývojová asistence; není standardní runtime provider výsledné demonstrace. Codex a Gemini Neon High vyvíjely software, nejsou tím automaticky provozními plánovacími agenty.

## 35. Výsledky, statistiky a jejich interpretace

### 35.1 Tři rozdílné metriky

**Tvrdá validita.** Pro úplný validní rozvrh musí všechna aplikovatelná tvrdá pravidla projít. Statistika v1.5 uvádí počet vyhodnocených instancí každého H01–H11, počet porušení a procento. Není to známka z jedenácti položek. Jmenovatele se liší podle pravidla a vstupu. Jediné porušení stačí k nevaliditě bez ohledu na vysoké souhrnné procento. Zaokrouhlovací pojistka nikdy neukáže 100,0 % při nenulovém počtu porušení.

**Úplnost.** Podíl skutečně naplánovaných původních událostí. Při vynechání se zvlášť uvádí původní a ponechaný rozsah. Chybějící či vynechaný event nemůže zmizet z původní statistiky.

**Měkké preference.** Aktuální implementace měří `Teacher.preferred_periods`. Jedna naplánovaná událost učitele s deklarovanou preferencí tvoří jednu aplikovatelnou instanci. Splněna je, když perioda patří do deklarované množiny. Prázdné preference jsou `not_applicable_events`; chybějící nebo vynechané události jsou `not_evaluated_missing`. Při nulovém jmenovateli se zobrazuje N/A, nikoli 100 %.

Výpočet měkké úspěšnosti:

```text
soft_satisfaction = 100 * satisfied_instances / evaluated_instances
original_completeness = 100 * original_assigned / original_total
retained_completeness = 100 * retained_assigned / retained_total
```

Výsledek preferencí je křížově kontrolován proti `planning.measure()["potential"][3]` (porušení preferovaných period). Procento měkkých preferencí není procentem všech možných cílů. Čekání, cestování a nevyužitá kapacita jsou samostatné metriky v přirozených jednotkách; čekání je součet přes jednotlivé osoby a nemá význam délky jednoho týdne jedné osoby.

### 35.2 Příklad posledních naměřených výsledků

| Metrika | SMALL rev. 2 | SMALL rev. 3 | LARGE rev. 1 |
|---|---:|---:|---:|
| Naplánováno | 54/54 | 54/54 | 268/268 |
| Tvrdá porušení | 0 | 0 | 0 |
| Splněné časové preference | 20 | 16 | 138 |
| Porušené časové preference | 34 | 38 | 130 |
| Úspěšnost preferencí | 37,0 % | 29,6 % | 51,5 % |

Závěr pro LARGE: splnitelnost je plně doložena, časové preference pedagogů mají významnou rezervu. Bez párové optimalizační reference na totožném snapshotu nelze určit, kolik ze 130 porušení bylo skutečně nevyhnutelných. Nelze také tvrdit, že pokles mezi revizemi SMALL je způsoben pouze novým pedagogem: změnilo se více požadavků současně.

### 35.3 Výstupní artefakty

Výsledek UI zobrazuje stav, úplnost, validitu, časové preference, rozvrh, skutečnou aktivitu modelů a případné vynechané události. Rozbalením statistik jsou dostupné počty po pravidlech a seznam porušených preferencí. Export ZIP podle režimu zahrnuje zejména:

- `result_manifest.json` — identita datasetu a běhu, stav, úplnost, vazba na výstup;
- `schedule.json` — potvrzená přiřazení eventů;
- `validation-report.json` — nezávislá kontrola;
- `quality-report.json` — metriky kvality, pokud jsou pro běh dostupné;
- `constraint-statistics.json` — statistiky od Update 1.5;
- `deferred-events.json` a informace o retained scope při vynechání.

Ne každý režim vytváří všechny soubory (např. validační běh není nové plánování). Statistiky jsou vázány na run ID, fingerprint a revizi datasetu, otisk scope a digest rozvrhu. Historický export nesmí být přepočten nad pozdější revizí dat.

## 36. API, monitoring a provozní bezpečnost

Backend poskytuje skutečné rozhraní REST, typované request/response DTO a OpenAPI. Následující tabulka uvádí hlavní skupiny cest podle OpenAPI 1.4 a doložených rozšíření 1.5, všechny pod `/api/v1`. Není to kompletní strojová specifikace; při implementaci klienta je závazný skutečný OpenAPI běžící verze.

| Oblast | Vybrané endpointy |
|---|---|
| Provoz | GET `/health`, `/ready`, `/capabilities` |
| Import | POST `/datasets/import`, GET `/imports/{import_id}`, GET `/datasets`, `/datasets/{snapshot_id}` |
| Lokální oprávnění | POST `/imports/{import_id}/local-simulation-grant` a `/local-simulation-grant/revoke` |
| Dataset editor | Koncepty a jejich změny, POST `/datasets/drafts/{draft_id}/save`, GET `/datasets/{snapshot_id}/competencies` |
| PDF příprava | GET/POST `/preparation/bulk`, `/preparation/bulk/{job_id}/...` (control, documents, review, build, use) |
| Tabulky | POST `/preparation/bulk/{job_id}/tables`, `/tables/remove`, GET `/supplementary`, `/supplementary/{name}`, šablony |
| Plánovací běhy | GET/POST `/runs`, GET `/runs/{run_id}`, POST `/runs/{run_id}/commands` |
| Události a rozvrh | GET `/runs/{run_id}/events`, `/events/stream`, `/schedule` |
| Konflikty | GET `/runs/{run_id}/cases/{case_id}`, POST `/decision`, `/work` v rámci případu |
| Preference | POST `/runs/{run_id}/feedback/preview`, `/feedback/approve` |
| Výstup | GET `/runs/{run_id}/result`, `/export` |
| LLM | GET/POST `/settings/config`, GET `/settings/models`, `/settings/providers`, POST `/settings/providers/{provider}/test` |

SSE stream přenáší skutečné pořadí událostí s možností navázat od kurzoru; při výpadku má klient stránkovaný HTTP fallback. UI zobrazuje aktuálně potvrzený Board, ne vymyšlený průběh. Stav běhu, výpočetní termination, validita, úplnost a účast modelů jsou oddělené atributy. Pause/cancel jsou kooperativní příkazy, které se uplatní v bezpečném bodě; neznamenají okamžité ukončení libovolného nativního volání.

Lokální bootstrap používá přístupový soubor pro autentizaci; rozlišují se role observer, operator a decision_maker. Rozhodovací akce a editor vyžadují odpovídající roli, server neverifikovanou klientskou deklaraci role neakceptuje. Loopback a kontrola origin omezují přístup. Token se necommitne, nevkládá do URL nebo frontendového buildu. Provider tajemství jsou soukromá; při ověřování se nemají vypisovat. Podepsané checkpointy, atomické uložení a command journal chrání konzistenci. Oprávnění jsou vázána na konkrétní vstup a transakci. Systém není víceuživatelské SSO ani cloudový multi-tenant server. Nejasný účinek příkazu po neočekávaném pádu může stále vyžadovat operátora.

## 37. Praktický uživatelský průchod

1. **Spuštění.** Závislosti Python 3.12 a Node podle projektu, spuštěná Ollama s potřebnými modely. Aplikace se startuje z kořene repozitáře.
2. **Přihlášení.** V prohlížeči načíst lokální `decision_maker.token` podle cesty vypsané startup skriptem. Soubor není součástí Gitu.
3. **Datasety.** Buď přímo importovat validovaný `campusflowai/1.0` ZIP, nebo rozbalit přípravu vlastního datasetu z PDF. Při hybridním vstupu potvrdit lokální zpracování konkrétního fingerprintu.
4. **Příprava.** Nahrát sylaby a vlastní tabulky, nebo zvolit automatické/doplňovací demo. Spustit živou extrakci, zkontrolovat výsledky, vytvořit a ověřit dataset, použít pro plánování.
5. **Editor (volitelné).** Aktivní dataset → Upravit dataset → Vyučující/Předměty a sekce/Učebny/Studenti a skupiny. Změnit podmínky a uložit novou revizi. Nový hybridní grant potvrdit znovu.
6. **Nastavení.** Vybrat dostupné modely a uložit role, pro první demonstraci ponechat lokální Qwen 4B a Qwen 9B.
7. **Plánování.** Spustit nový běh a sledovat reálný postup vlastníků, koalic a optimalizace.
8. **Konflikt (pokud nastane).** Automatická záchranná fáze se pokusí najít termín. Uživatel případně vybere ověřenou alternativu, schválí nové kolo nebo vynechá způsobilou výuku k ručnímu řešení.
9. **Výsledek.** Prohlédnout rozvrh, tvrdou validitu, původní/retained úplnost, měkké preference a detailní metriky. Stáhnout výstupní ZIP.
10. **Experiment.** Změnit další podmínku v nové revizi a porovnat výsledky. Historické běhy zůstávají dostupné pro kontrolu.

### 37.1 Spuštění na macOS

Ověřený Update 1.5 má vlastní větev `update/1.5-dataset-editor`; z evidence nelze určit současný stav lokálního `main`. Před přepnutím je nutné ukončit starou aplikaci, zkontrolovat čistý Git stav a zálohovat místní data. Není-li větev obsazená jiným worktree, lze použít `git switch`; pro přenesení do `main` použít fast-forward pouze tehdy, když jej Git dovolí. Nepoužívat nucený reset či odstranění worktree se změnami.

```bash
cd ~/campus-flow-ai
git status
git branch --show-current
git worktree list
# Pokud je to potřeba a bezpečné:
git switch update/1.5-dataset-editor
ollama list
# První instalace nebo chybějící závislosti:
PYTHON_BIN=python3.12 bash setup.sh
# Po změně zdrojů UI:
npm --prefix ui run build
bash start.sh
```

Výchozí adresy jsou frontend `http://127.0.0.1:5173`, backend `http://127.0.0.1:8000/api/v1`, Ollama `http://127.0.0.1:11434`. Přesné údaje i cesta k přístupovému souboru se řídí startup výpisem. `Ctrl+C` ukončuje procesy spuštěné skriptem. Lokální stav musí zůstat mimo Git. Pro souběžnou testovací instanci používat odlišné porty a oddělený state podle `QUICKSTART.md`, ne sdílet stejnou databázi ani bezdůvodně obcházet zámek.

Ověřovací příkazy Update 1.5:

```bash
.venv/bin/pytest -q tests/
(cd components/campusflow-data-prep && .venv/bin/pytest -q tests/)
npm --prefix ui test -- --run
npm --prefix ui run build
```

### 37.2 Doporučený demonstrační scénář

Pro rychlou prezentaci použít připravený SMALL k doložení celého toku bez čekání na čerstvou extrakci 25 PDF. Pro demonstraci extrakce spustit dva odpovídající dokumenty se správnými tabulkami. Následně ukázat editor pedagoga, změnu nedostupnosti a kompetence, přeřazení předmětu, novou revizi a její statistiky. Pro rozsáhlou demonstraci přímo importovat původní autorizovaný LARGE (268 událostí), který v Update 1.4 i 1.5 dosáhl úplného validního výsledku. Pro vysvětlení lidského zásahu lze použít samostatný skutečně konfliktní syntetický scénář, pokud LARGE žádný zásah nepotřebuje. Nevytvářet konflikt jen předstíráním modelového selhání.

## 38. Omezení a závěrečné vyhodnocení

### 38.1 Známé hranice

| Omezení | Důsledek |
|---|---|
| Lokální jediný hostitelský proces | Není dokázáno škálování na paralelní víceuživatelské nasazení ani distribuované transakce. |
| Simulovaná souhlasová politika | Není skutečným univerzitním schválením, právní ani organizační oprávnění nelze odvodit z experimentu. |
| Rozpočty hledání | Nedokončení může znamenat nedostatečný rozpočet, ne globální neřešitelnost. |
| Modelová kvalita | LLM mohou vracet nevhodné rozhodnutí, timeout nebo odmítnutou strukturu; silná baseline je často lepší. |
| Cloud | Dostupnost, nulové účtování a aktuální role všech providerů nejsou pro Update 1.5 živě doloženy. |
| Parser | Bez OCR, omezené podporované layouts, nutná kontrola nejasných údajů, relativně pomalá sekvenční inference. |
| Data | Sylaby a generované tabulky nenahrazují skutečnou evidenci účastníků, místností a dostupností. |
| Editor | Část strukturálních entit pouze pro čtení, kompetence v samostatné lokální evidenci, UI omezený seznam studentů. |
| Měkké preference | Statistiky přímo měří preferované periody pedagogů, nikoli všechny kvalitativní cíle. |
| Přirozený jazyk | Omezený podporovaný typ runtime preference skupiny. |
| Reprodukovatelnost | Seed a nízká teplota nezaručují identický výsledek při změně modelu, solveru či prostředí. |
| Testy | 8 volitelných testů 1.5 bylo přeskočeno; nová úplná extrakce LARGE nebyla provedena. |

### 38.2 Co lze obhájit jako přínos projektu

1. Modulární hybridní multiagentní architekturu s jasným oddělením modelové strategie, matematického výpočtu a autorizační/validační vrstvy.
2. Experimentálně doložené koaliční opravy, které řeší některé konflikty nedostupné izolovanému vlastníkovi.
3. Systematické srovnání LLM strategií s deterministickými baseline včetně zachovaných negativních výsledků; zvlášť prokázané zlepšení formální spolehlivosti protokolu R67.
4. Funkční mechanismus aktivní modelové účasti nad většími hybridními katalogy, doplněný deterministickou záchranou a nezávislým checkerem.
5. Praktickou integraci PDF přípravy dat, standardizovaného importu, editoru revizí, skutečných agentních událostí, řízeného lidského zásahu a měřitelných výsledků.
6. Opakovaně doložený úplný validní LARGE výsledek v posledních dvou verzích a reálný průchod aplikací v Chrome, včetně zachování historických výsledků po editaci a restartu.

Nelze obhajovat univerzální převahu LLM, garantovanou konvergenci, plnou přesnost automatického parseru, úsporu konkrétního množství času univerzitních rozvrhářů ani institucionální připravenost. Výsledky jsou přesto dostatečně přesvědčivé pro funkční výzkumné demo. Nejdůležitějším poznatkem je, že **jazykový model lze zapojit jako strategického účastníka a rozhraní mezi člověkem a formalizovaným plánováním, zatímco správnost konkrétního rozvrhu musí zůstat odpovědností kontrolovatelné matematické a transakční vrstvy**.

---

## 39. Přehled zdrojů a reprodukovatelnosti

Odkazy níže jsou identifikátory dostupných projektových podkladů, nikoli externí publikace. Cesta za znakem `::` je položka v ZIPu. Zdrojové reporty a manifesty obsahují detailní logy, testovací příkazy, run IDs a reprodukci, na které se tento souhrn odvolává. Historické hodnoty byly převzaty z příslušné fáze; nejde o dodatečné přepočty různých kohort do jedné metriky.

| ID | Podklad |
|---|---|
| E01 | `final (2).md` (původní motivace); `campusflow-report-evidence.zip` :: `report-evidence/reproduction/README.md`, `report-evidence/reproduction/docs/verification.md` (Phase 1). |
| E02 | `campusflow-report-evidence.zip` :: `report-evidence/summary.md`, `initial-audit.md`, `implementation-status.md`, `experimental-analysis.md` pod stejným prefixem. |
| E03 | `campusflow-report-evidence-phase2.2.zip` :: `report-evidence-phase2.2/summary.md`. |
| E04 | `campusflow-report-evidence-phase3.zip` :: `report-evidence-phase3/summary.md`. |
| E05 | `campusflow-report-evidence-phase4.zip` :: `report-evidence-phase4/summary.md`. |
| E06 | `campusflow-report-evidence-phase5.zip` :: `report-evidence-phase5/summary.md`. |
| E07 | `campusflow-report-evidence-phase5B.zip` :: `report-evidence-phase5B/summary.md`. |
| E08 | `campusflow-report-evidence-phase6.zip` :: `report-evidence-phase6/summary.md`. |
| E09 | `campusflow-report-evidence-phase6.1.zip` :: `report-evidence-phase6.1/summary.md`; `delivery-manifest-phase6.1.json`. |
| E10 | `campusflow-report-evidence-phase6.2.zip` :: `report-evidence-phase6.2/summary.md`. |
| E11 | `campusflow-report-evidence-phase6.3.zip` :: `report-evidence-phase6.3/summary.md`. |
| E12 | `campusflow-report-evidence-phase6.4.zip` :: `report-evidence-phase6.4/summary.md`; `delivery-manifest-phase6.4.json`. |
| E13 | `campusflow-report-evidence-phase6.5(1).zip` :: `report-evidence-phase6.5/summary.md`; odpovídající `delivery-manifest-phase6.5(1).json` (po udělení místních grantů). |
| E14 | `campusflow-report-evidence-phase6.6.zip` :: `report-evidence-phase6.6/summary-cs.md`; `delivery-manifest-phase6.6.json`. |
| E15 | `campusflow-report-evidence-phase6.7.zip` :: `report-evidence-phase6.7/summary-cs.md`; `delivery-manifest-phase6.7.json`. |
| E16 | `campusflow-report-evidence-phase6.8.zip` :: `report-evidence-phase6.8/summary-cs.md`; `delivery-manifest-phase6.8.json`. |
| E17 | `campusflow-backend-integration-evidence.zip` :: `report-evidence-backend-integration/summary-cs.md`; `delivery-manifest-backend-integration.json`. |
| E18 | `CF_DATA_PREP_INTEGRATION_HANDOFF(1).md`; `delivery-manifest.json`; `CampusFlowAI_UI_SPEC_v1.0.md` (návrh UI, ne automaticky důkaz implementace). |
| E19 | `campusflow-full-integration-evidence.zip` :: `docs/integration/INTEGRATION-REPORT.md`; `delivery-manifest-full-integration.json`. |
| E20 | `campusflow-update-1.1-prompt.md`, `campusflow-update-1.2-TASK.md` (zadání); pozdější skutečné rozhraní `campusflow-update-1.4-evidence.zip` :: `openapi-1.4.json` a evidence 1.3–1.5. Samostatné závěrečné archivy 1.1 a 1.2 nebyly k dispozici. |
| E21 | `REPORT.md` (Update 1.3); `campusflow-update-1.3-evidence.zip`. |
| E22 | `campusflow-update-1.4-evidence.zip` :: `REPORT.md`, `TEST-RESULTS.md`, `QUICKSTART.md`, `openapi-1.4.json`; `delivery-manifest-update-1.4.json`; `campusflow-update-1.4-walkthrough.zip`. |
| E23 | `campusflow-update-1.5-evidence.zip` :: `REPORT.md`, `PROGRESS.md`, `TEST-RESULTS.md`, `QUICKSTART.md`, `WALKTHROUGH.md`, `telemetry/large-constraint-statistics.json`, `telemetry/edited-rev3-constraint-statistics.json`; `campusflow-update-1.5-walkthrough.zip`. |
| E24 | `CampusFlowAI_DATASET_FORMAT_v1.0(2).md` — normativní kontrakt `campusflowai/1.0`. |

### 39.1 Rozsah tohoto závěrečného souhrnu

Byly přímo znovu otevřeny původní reporty experimentů, reprodukční dokumentace první fáze, manifesty, integrační reporty a technické podklady Update 1.5. Nejnovější popis UI a schopností je záměrně ukotven v Update 1.5, nikoli ve starších požadavcích, které mohly zůstat nesplněné. Některé mezikroky jsou rekonstruovány z návazných reportů (zejména 1.1 a 1.2); jejich přesné testovací počty a živé cloudové výsledky zde nejsou domýšleny. Aplikace ani experimenty nebyly při tvorbě tohoto dokumentu znovu spuštěny. Úplná kontrola soukromých rozvrhových výstupů, fakturace poskytovatelů a aktuálního lokálního Git stavu není součástí tohoto souhrnu. Dokument slouží jako závěrečná technická syntéza a podklad pro prezentaci či další odbornou dokumentaci.
