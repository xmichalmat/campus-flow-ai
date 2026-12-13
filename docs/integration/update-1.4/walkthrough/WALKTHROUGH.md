# CampusFlow AI Update 1.4 — Dokumentovaný průchod aplikací

Tento dokument zachycuje skutečný end-to-end průchod aktualizovanou aplikací **CampusFlow AI (Update 1.4)** v reálném prohlížeči **Google Chrome** nad produkčním sestavením uživatelského rozhraní a lokálním serverem se skutečnou inferencí přes **Ollama (`qwen3.5:4b`)**.

## Parametry ověření

| Položka | Skutečná hodnota |
| --- | --- |
| Datum a čas průchodu | 13. prosince 2026, 19:21–19:26 CET |
| Větev a revize kódu | `update/1.4-simple-ux` (vývojové checkpointy `3dcc8b3`, `a6f20fe`, `1f61052` nad `7d53d6b`) |
| Prohlížeč a rozlišení | Google Chrome (headless CDP), `1440×960` (+ responzivní kontrola `768×960`: bez horizontálního přetečení) |
| Primární dataset | `MENDELU_LARGE_campusflow_v1.zip` (`MENDELU:LARGE:SEED42:EXPANDED-LECTURE`, revize `1`, `hybrid`, 268 událostí, 132 předmětů, 194 sekcí, 40 učeben, 36 vyučujících, 1 000 studentů, 20 skupin/agentů) |
| Otisk a SHA-256 datasetu | Fingerprint `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`, ZIP SHA-256 `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d` |
| Doplňková konfliktní úloha | `SYN:UPDATE14:CONFLICT-DEMO` (syntetický dataset s 5 událostmi a záměrně neřešitelným předmětem `Algoritmy` pro demonstraci akce `Vynechat a pokračovat`, protože MENDELU LARGE doběhl bez zbývajících konfliktů `268/268`) |
| Lokální modely (Ollama) | Inventář: `deepseek-r1:8b`, `qwen3-embedding:8b`, `qwen3.5:4b`, `qwen3.5:9b`, `qwen3:4b`, `sem3-qwen3:4b`; uložený plánovací model: `qwen3.5:4b` (teplota `0.01`, režim `local_only: true`, žádné externí volání) |
| Výsledek MENDELU LARGE | **`268/268` přiřazeno, `valid: true`, `complete: true`, `0` tvrdých porušení, `PRODUCT_HYBRID_COMPLETE`** (20 použitých rozhodnutí LLM, 24 kroků optimalizace kvality, 5 automatických náhradních zápisů pro zbývajících 6 událostí, z toho 2 mimo měkké preference vyučujících, 0 fallback zápisů) |
| Výsledek syntetického konfliktu | Původní běh `4/5` (`HUMAN_HANDOFF`) → vynechání 1 události (`event:Algoritmy:1`) kliknutím bez psaní textu → upravený výstup **`4/4` v upraveném rozsahu, `4/5` původně, `1` k ručnímu dořešení** (`original complete = false`, nezávislá kontrola ponechaného rozvrhu `0` tvrdých porušení) |
| Konzole a síťové chyby | `0` JavaScriptových výjimek; před přihlášením pouze očekávané `401` na chráněné endpointy; po opravě přechodu na potomka `0` neočekávaných chyb |

---

## Část A — Hlavní průchod na datasetu MENDELU LARGE

### Krok 01 — Otevření aplikace a lokální přihlášení

**Co dělá uživatel:** Otevře aplikaci na lokální adrese. Bez načteného přístupového souboru vidí čistou přihlašovací obrazovku s jediným krokem.  
**Co dělá aplikace:** Chráněné endpointy bez tokenu odmítá kódem `401` a zobrazí formulář pro výběr lokálního přístupového souboru `decision_maker.token`. Obsah tokenu ani soukromá cesta se nikdy nezobrazují.  
**Pozorovaný stav:** `Přihlášení do CampusFlow`, pole pro výběr souboru `decision_maker.token`.

![Přihlášení do aplikace](screenshots/01-login.png)

---

### Krok 02 — Přihlášení pomocí lokálního přístupového souboru

**Co dělá uživatel:** Vybere soubor `decision_maker.token` z lokálního adresáře stavu aplikace.  
**Co dělá aplikace:** Ověří formát tokenu v paměti prohlížeče, načte schopnosti serveru (`/api/v1/capabilities`) a otevře úvodní obrazovku `Datasety` s horní navigací v přirozeném pořadí kroků (`Datasety → Nastavení → Plánování → Rozvrh → Výsledek`).  
**Pozorovaný stav:** Přihlášeno, připraveno k importu datasetu.

![Přihlášená aplikace](screenshots/02-authenticated.png)

---

### Krok 03 — Import datasetu MENDELU LARGE (ZIP)

**Co dělá uživatel:** V horní kartě `Import hotového datasetu (ZIP)` nahraje normalizovaný archiv `MENDELU_LARGE_campusflow_v1.zip`.  
**Co dělá aplikace:** Ověří integritu archivu, formát `campusflowai/1.0`, kontrolní součty a vztahy entit (brány G0–G3). Protože jde o hybridní dataset (`data_kind: hybrid`), před aktivací vyžaduje výslovné lokální oprávnění místního rozhodovatele. Technický rozpis bran je skrytý ve sbalitelné sekci `Podrobnosti kontroly datasetu`.  
**Pozorovaný stav:** `Přijato`, hybridní dataset čeká na potvrzení lokálního zpracování.

![Import datasetu MENDELU LARGE](screenshots/03-dataset-import.png)

---

### Krok 04 — Výslovná autorizace lokálního zpracování hybridního datasetu

**Co dělá uživatel:** Klikne na `Povolit lokální zpracování`, zkontroluje identifikátor datasetu, revizi, otisk (`ed857063...`) a účel lokální výzkumné simulace a zaškrtne potvrzení oprávnění.  
**Co dělá aplikace:** Otevře přehledný modální dialog vázaný přesně na ověřený otisk souboru. Nevyžaduje opisování žádných frází ani kódů; externí zpracování zůstává vypnuté.  
**Pozorovaný stav:** Otevřený dialog `Povolit lokální zpracování` připravený k potvrzení.

![Autorizace lokálního zpracování](screenshots/04-local-consent.png)

---

### Krok 05 — Přijatý a aktivní dataset MENDELU LARGE

**Co dělá uživatel:** Potvrdí dialog kliknutím na `Potvrdit lokální oprávnění`.  
**Co dělá aplikace:** Vydá časově omezený lokální grant (24 hodin) vázaný na přesný otisk datasetu, aktivuje dataset a zobrazí srozumitelný přehled počtů: **268 výukových událostí, 132 komponent, 194 sekcí, 20 skupin, 1 000 studentů, 36 učitelů, 20 agentů, 4 budovy, 40 místností**. Prohlížeč entit i technické hashe zůstávají dostupné ve sbalitelných sekcích.  
**Pozorovaný stav:** Dataset aktivní a připravený, jasná další akce `Nastavení modelů` / `Pokračovat k plánování`.

![Aktivní dataset MENDELU LARGE](screenshots/05-dataset-ready.png)

---

### Krok 06 — Nastavení modelů a kontrola inventáře Ollama

**Co dělá uživatel:** Přejde do záložky `Nastavení` a klikne na `Otestovat připojení Ollama`.  
**Co dělá aplikace:** Načte skutečný lokální inventář z `http://127.0.0.1:11434` (`6 modelů`: `deepseek-r1:8b`, `qwen3-embedding:8b`, `qwen3.5:4b`, `qwen3.5:9b`, `qwen3:4b`, `sem3-qwen3:4b`), zobrazí výběrové pole hlavního modelu a potvrdí dostupnost. Podrobné role a externí poskytovatelé (OpenRouter, Cloudflare, Google AI Studio, Groq) jsou sbalení níže bez zásahu do cloudových klíčů.  
**Pozorovaný stav:** `Ollama: 6 modelů`, test úspěšný (`Ollama běží a zvolený model je dostupný v místním inventáři.`).

![Inventář Ollama v nastavení](screenshots/06-ollama-inventory.png)

---

### Krok 07 — Výběr a uložení konfigurace modelu

**Co dělá uživatel:** Ověří výběr jiného dostupného modelu v seznamu (`deepseek-r1:8b`), poté zvolí lokální model `qwen3.5:4b` pro plánování a klikne na `Uložit nastavení`.  
**Co dělá aplikace:** Uloží konfiguraci na backend (`POST /api/v1/settings/config`, revize `1`, teplota `0.01`, `local_only: true`) a vrátí potvrzený stav z disku.  
**Pozorovaný stav:** `Nastavení modelů bylo uloženo (revize 1).`

![Uložená konfigurace modelu](screenshots/07-model-saved.png)

---

### Krok 08 — Spuštění plánování (zjednodušená obrazovka)

**Co dělá uživatel:** Přejde do záložky `Plánování`. Zkontroluje přehled datasetu (`MENDELU LARGE`, 268 událostí, 40 učeben, 36 vyučujících), aktivní místní model `qwen3.5:4b` (`Připraveno`) a stav připravenosti (`Připraveno ke spuštění`). Pokročilé parametry zůstávají sbalené s bezpečnými výchozími hodnotami.  
**Co dělá aplikace:** Automaticky předvybere platný režim (`Nový rozvrh`), ověří bránu G6 a zpřístupní jediné hlavní tlačítko **`Spustit plánování`**.  
**Pozorovaný stav:** Připraveno ke spuštění.

![Obrazovka před spuštěním plánování](screenshots/08-planning-start.png)

---

### Krok 09 — Živý průběh plánování a aktivita LLM agentů

**Co dělá uživatel:** Klikne na `Spustit plánování` a sleduje průběh na obrazovce `Plánování`.  
**Co dělá aplikace:** Spustí lokální víceagentní plánování `H68_ACTIVE` s modelem `qwen3.5:4b` (teplota `0.01`). Během živého běhu (`Běží`) postupně přibývají potvrzené události na rozvrhové desce (`Přiřazeno 6/268`, `Zbývá naplánovat 262`, `Volání LLM 2`, `Operace solveru 1`).  
**Pozorovaný stav:** Aktivní živý běh `436357d652f044d393277f8e31cfed9f`, skutečná aktivita místního modelu a solveru.

![Živý průběh plánování](screenshots/09-running.png)

---

### Krok 10 — Automatické hledání volných termínů (last-chance fáze) i mimo měkké preference

**Co dělá uživatel:** Sleduje dokončení běhu na obrazovce průběhu.  
**Co dělá aplikace:** Po standardní fázi vlastníků (kde bylo přiřazeno `262/268` událostí stejně jako ve verzi 1.3) se automaticky před předáním člověku spustila nová fáze **`LAST_CHANCE_SEARCH`** (celkem 12 deterministických sond, 5 potvrzených zápisů):
1. **Průchod `FREE_SLOT` (volné tvrdě přípustné termíny bez přesunu):** Automaticky našel volné termíny a učebny pro 4 ze 6 zbývajících událostí (`262 → 266/268`).
2. **Průchod `CONFLICT_CLOSURE` (cílený přesun jedné blokující učebnové události se souhlasy vlastníků):**
   - Sekvence #86 (`revize 55`): přesunul `E:S:MOCK-119581:LECTURE:1:1` a umístil 267. událost (`266 → 267/268`).
   - Sekvence #88 (`revize 56`): přesunul `E:S:MOCK-117559:LECTURE:1:1` a umístil 268. událost (`E:S:MOCK-45511:LECTURE:1:2`), přičemž **obě umístění byla mimo měkké preference vyučujících** (`outside_teacher_preferred: 2`) při 100% zachování všech tvrdých omezení H01–H11 (`267 → 268/268`)!
3. Následně proběhla optimalizace kvality rozvrhu s 24 modelově vedenými sondami (`qwen3.5:4b`).

**Pozorovaný stav:** `Dokončeno`, `Přiřazeno 268/268`, `Otevřené případy 0`, `Volání LLM 20`, zelený banner `Automatické hledání volných termínů umístilo 6 zbývajících událostí (z toho 2 mimo měkké preference vyučujících) při zachování všech tvrdých omezení.`

![Automatická last-chance fáze a dokončení LARGE](screenshots/10-last-chance.png)

---

### Krok 11 — Finální výsledek a nezávislá validace (MENDELU LARGE)

**Co dělá uživatel:** Klikne na `Zobrazit výsledek`.  
**Co dělá aplikace:** Zobrazí zelený verdikt **`Platný úplný rozvrh`**, nezávislou validaci (`268/268`, `0` tvrdých porušení, nezávislé přehrání `Prošlo`), skutečnou účast modelu (`20` rozhodnutí lokálního LLM, `5` automatických náhradních zápisů, `24` kroků optimalizace kvality, `0` fallback kroků), obsazenost učeben (`268/1200`, `22.3 %`) a přehled podle agentů.  
**Pozorovaný stav:** Kompletní validní výsledek `268/268` bez vynechaných událostí.

![Finální výsledek MENDELU LARGE](screenshots/11-large-result.png)

---

### Krok 12 — Prohlížení finálního rozvrhu MENDELU LARGE

**Co dělá uživatel:** Klikne na `Otevřít v samostatném Rozvrhu`.  
**Co dělá aplikace:** Otevře interaktivní týdenní rozvrh s filtry podle pohledu, budovy, vyučujícího, agenta a fulltextového vyhledávání. Všech 268 událostí je přehledně seskupeno po blocích (`Nepřiřazené události (0)`).  
**Pozorovaný stav:** Reprezentativní týdenní pohled na kompletní rozvrh `268/268`.

![Rozvrh MENDELU LARGE](screenshots/12-large-timetable.png)

---

### Krok 13 — Stažení a ověření exportu MENDELU LARGE

**Co dělá uživatel:** Na obrazovce `Výsledek` klikne na `Stáhnout export (ZIP)`.  
**Co dělá aplikace:** Vygeneruje archiv `campusflow-result.zip`, ověří kontrolní součet v hlavičce `X-Content-SHA256` a spustí stažení.  
**Ověření staženého exportu:**
- Velikost: `3 439` bajtů, `unzip -t`: **OK (bez chyb CRC)**
- SHA-256: `393d20ad43da5bb0da0b05c147206a6665b22b44ee1372975aeef22ba1cf698c`
- Obsah archivu: `quality-report.json`, `result_manifest.json` (`valid: true, complete: true`), `schedule.json` (268 událostí), `validation-report.json` (`violations: []`).

![Stažení a ověření exportu MENDELU LARGE](screenshots/13-large-export.png)

---

## Část B — Demonstrace vynechání konfliktní události (`Vynechat a pokračovat`) na samostatné syntetické úloze

Protože dataset **MENDELU LARGE** díky nové automatické fázi `LAST_CHANCE_SEARCH` doběhl kompletně **`268/268` bez zbývajících konfliktů**, byl lidský zásah vynecháním konfliktní události demonstrován samostatně přes stejné produkční UI na zřetelně označeném syntetickém datasetu **`SYN:UPDATE14:CONFLICT-DEMO`** (5 událostí, 2 tvrdě zamčené události `ZAM1`/`ZAM2` blokující jediné dostupné termíny předmětu `Algoritmy`, plus řešitelné předměty `Databaze` a `Statistika`).

### Krok 14 — Zjednodušená obrazovka konfliktu bez textového potvrzování

**Co dělá uživatel:** Po spuštění `SYN:UPDATE14:CONFLICT-DEMO` (s lokálním `qwen3.5:4b`) dojde běh do stavu `Čeká na rozhodnutí` (`4/5` — automatická last-chance fáze umístila řešitelný předmět `Databaze`, neřešitelný zůstal pouze předmět `Algoritmy`). Uživatel klikne na `Vyřešit konflikt`.  
**Co dělá aplikace:** Automaticky načte možnosti řešení a zobrazí přehlednou obrazovku `Konflikt v rozvrhu`: jasný český důvod (`V dostupných učebnách a termínech se nepodařilo najít řešení`), dotčenou výuku (`Algoritmy`, `1` student), jedinou hlavní kontextovou akci **`Vynechat a pokračovat`** a druhotné akce `Pozastavit` / `Ukončit plánování`. Technické detaily (revize, hashe, sondy, rozpočet) jsou sbalené v sekci `Podrobnosti`. Žádná povinná textová fráze ani zaškrtávací pole.  
**Pozorovaný stav:** Přehledná konfliktní obrazovka pro `Algoritmy`.

![Zjednodušená obrazovka konfliktu](screenshots/14-synth-conflict.png)

---

### Krok 15 — Potvrzovací dialog pro vynechání události (bez psaní textu)

**Co dělá uživatel:** Klikne na `Vynechat a pokračovat`.  
**Co dělá aplikace:** Otevře jediný krátký dialog s názvem dotčené sekce (`Algoritmy (section:Algoritmy)`), počtem vynechaných událostí (`1`), upraveným rozsahem (`4/4 v upraveném rozsahu (1 z 5 k ručnímu dořešení)`) a **nepovinnou** poznámkou. Uživatel nemusí psát žádný text a klikne přímo na **`Vynechat a pokračovat`**.  
**Pozorovaný stav:** Otevřený potvrzovací dialog bez povinného textového vstupu.

![Potvrzovací dialog Vynechat a pokračovat](screenshots/15-synth-defer-dialog.png)

---

### Krok 16 — Upravený výsledek po vynechání a samostatná validace

**Co dělá uživatel:** Potvrdí vynechání události; aplikace jej automaticky přesměruje na navázaný výsledek potomka (`5a2721eee2e191e475ffe86cae80f7ed`).  
**Co dělá aplikace:** Vytvoří samostatného potomka při neměnném zachování původního běhu (`286594fb7cbd471885b1837bbc4f51d7`) a jasně oddělí:
- **Upravený rozsah:** `4/4 v upraveném rozsahu · 4/5 původně · 1 k ručnímu dořešení`
- **Nezávislá kontrola upraveného rozsahu:** `Platné bez tvrdých porušení` (`0` tvrdých porušení H02–H11)
- **Úplnost původního katalogu:** `Neúplné (vynechané události)` (`original complete = false` — vynechaná událost není nikdy hlášena jako naplánovaná!)
- **Stažení a ověření exportu:** Stažený ZIP (`3 431` bajtů, SHA-256 `506e6a2f447bc5e6a482e271a737d9386cf8c4eac46bd80b2b2f03b731aaf12b`, CRC OK) obsahuje `deferred-events.json` (`deferred_events: ["event:Algoritmy:1"]`, `original_total: 5`, `adjusted_total: 4`), `result_manifest.json` (`complete: false`, `retained_scope_validation.valid: true`), `schedule.json` a `validation-report.json`.

![Výsledek v upraveném rozsahu](screenshots/16-synth-scoped-result.png)

---

### Krok 17 — Rozvrh výsledku v upraveném rozsahu

**Co dělá uživatel:** Klikne na `Otevřít v samostatném Rozvrhu`.  
**Co dělá aplikace:** Zobrazí týdenní rozvrh 4 zachovaných a ověřených událostí (`ZAM1`, `ZAM2`, `Databaze`, `Statistika`) s pravdivým označením `Zobrazeno 4 z 4 přiřazených položek · Přiřazeno 4/5 událostí`.  
**Pozorovaný stav:** Platný přehledný rozvrh zachovaného rozsahu.

![Rozvrh upraveného rozsahu](screenshots/17-synth-timetable.png)

---

## Shrnutí výsledků a zbývající omezení

- **MENDELU LARGE (268 událostí):** Poprvé dosáhl **`268/268` (`valid: true, complete: true`)** při reálné lokální inferenci `qwen3.5:4b` bez vynechání jediné události a bez oslabení jediného tvrdého omezení, a to díky nové automatické fázi `LAST_CHANCE_SEARCH` (4 události přímo ve volných slotech, 2 události cíleným 2-událostním přesunem blokující události se souhlasy vlastníků, 2 umístění mimo měkké preference vyučujících).
- **Vynechání a pokračování:** Ověřeno v reálném prohlížeči na syntetickém konfliktu (`Algoritmy`) i v automatizovaných regresních testech na vícekonfliktní úloze, kde vynechání 1. konfliktu skutečně naplánuje další zbývající událost v potomkovi a podporuje řetězené vynechání.
- **Zbývající omezení:**
  - Lokální souhlasy agentů jsou v tomto prostředí simulované podle výzkumné politiky (`phase65-local-research-simulation`); výstup není institucionálně schváleným univerzitním rozvrhem.
  - Automatická `CONFLICT_CLOSURE` fáze je záměrně omezena (max. 3 vlastníci, max. 12 událostí v rozsahu, max. 12 sond za průchod v rámci globálního rozpočtu operací), aby nenahrazovala víceagentní koordinaci neomezeným centrálním řešičem.
  - Externí poskytovatelé zůstávají při výchozím nastavení `local_only: true` zablokováni; v tomto průchodu nebyla odeslána žádná data mimo lokální počítač.
