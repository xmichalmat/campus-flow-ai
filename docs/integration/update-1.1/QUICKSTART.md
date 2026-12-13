# CampusFlow AI Update 1.1 · rychlý start

## Spuštění na macOS

Z kořene repozitáře spusťte `bash setup.sh`, pokud ještě nemáte lokální Python
3.12, nainstalovaný backend a Format Prepper a sestavený frontend podle
[původní příručky](../QUICKSTART.md). Pro aktualizaci UI ve stávající instalaci
spusťte `npm --prefix ui run build`. Poté spusťte `bash start.sh`. Výchozí
adresa je `http://127.0.0.1:5173`. Vyberte vytištěný místní přístupový soubor
`decision_maker.token`. Obsah souboru zůstává v paměti karty.

Start hlásí stav API, plánování a extrakce zvlášť. Nastavení je dostupné, i
když není žádný model připravený. Pro místní plánování a extrakci musí být v Ollama dostupné
modely přiřazené těmto rolím. Ve výchozím nastavení jde o `qwen3.5:4b`
a `qwen3.5:9b`. Aplikace sama modely nestahuje. Připravené demo model pro extrakci
nepotřebuje. Ctrl+C ukončí služby spuštěné tímto startem. Obsazený port
oznamuje jako chybu a jiný proces ponechá běžet.

Pro vlastní stav a porty zadejte `CAMPUSFLOW_STATE`,
`CAMPUSFLOW_BACKEND_PORT` a `CAMPUSFLOW_FRONTEND_PORT`. Pro frontendový
port upravte přesný loopback origin v kopii ukázkového TOML předané přes
`CAMPUSFLOW_CONFIG`. Pro nezávislé ověření lze použít samostatný
`CAMPUSFLOW_UI_ROOT` a sestavení v `CAMPUSFLOW_UI_DIST`.

## Vlastní sylaby a rozvrhové tabulky

1. V **Datasety** vyberte **Vytvořit vlastní dataset** a nahrajte ZIP
   s PDF, případně ve vnořených složkách. Limit je 16 MiB komprimovaných
   dat, 256 PDF a 25 MiB na dokument. Aplikace ukáže kontrolní součty SHA-256, duplikáty,
   počet souborů a neplatné položky. Hotový kanonický ZIP patří do
   **Import hotového datasetu**.
2. V Nastavení zkontrolujte roli **Extrakce PDF**. Zpět v Datasetu spusťte
   živou extrakci. Rozpracovanou úlohu může převzít stejná role. Pauza se
   provede na hranici dokumentu. Zrušení ukončí vlastněný proces a ponechá
   dokončené záznamy. Obnova používá původní konfiguraci a shodnou verzi
   podkladů. Po změně založte novou úlohu.
3. Zobrazte zjištění konkrétního dokumentu a zkontrolujte chybějící údaje,
   klasifikaci a dohledatelné výňatky. Potvrďte kontrolu s odůvodněním nebo
   přidejte strukturované úpravy z existujícího kontraktu. Například
   `[{"field_path":"credits","value":4,"evidence_page":1,"evidence_excerpt":"…"}]`
   musí odkazovat na skutečný obsah stránky. Pro komponenty se rozlišuje
   `component_activity_type`. Dokument bez textové vrstvy vyžaduje OCR,
   které aplikace neposkytuje.
4. Nahrajte ZIP doplňkových tabulek. **Stáhnout šablony** poskytne prázdné
   hlavičky a výchozí tvar JSON souborů. Formát dostupnosti je
   `den:perioda;den:perioda`; vazby musí směřovat na skutečně deklarované
   záznamy. Uvedené příklady jsou k dispozici v samostatné komponentě.
5. Zvolte **Vytvořit a ověřit dataset**. Po ověření kanonickým importérem
   můžete stáhnout aktuální ZIP nebo kliknout na **Použít pro plánování**.
   Přijetí datasetu potvrzuje formát a vazby. Proveditelnost určuje až
   nezávislá kontrola rozvrhu nebo samostatný běh. Označení skutečných
   institucionálních dat neuděluje oprávnění k plánování.

Povinné soubory v kořeni doplňkového ZIPu:

| Soubory | Obsah |
| --- | --- |
| `dataset_meta.json`, `academic_calendar.json` | Identita, revize, klasifikace dat, dny a periody |
| `buildings.csv`, `building_travel.csv`, `rooms.csv` | Budovy, přechody, místnosti, vybavení a dostupnost |
| `teachers.csv`, `groups.csv`, `agents.csv` | Vyučující, skupiny, vlastníci a role |
| `students.csv`, `study_plans.csv` | Zápisy, dostupnost a priority komponent |
| `sections.csv`, `planning_ownership.csv` | Sekce, povolené místnosti, mapování vlastníků a vyučujících |

Když tabulky chybí, můžete zpracovat a zkontrolovat PDF a stáhnout jejich
zjištění. Dataset se vytvoří až po dodání tabulek. Aplikace automaticky
nerozmnožuje demo záznamy do vašich dat. Pro test lze dodat odpovídající
tabulky výslovně označené `synthetic`. Vymazání neaktivní úlohy v UI odstraní
její lokální PDF a výstupy; samostatný importovaný snímek zůstane.

## Nastavení modelů

V **Nastavení** lze uložit model, povolení a přístupové údaje u Ollama,
OpenRouter, Cloudflare Workers AI, Google AI Studio a Groq, a vybrat modely
jednotlivých rolí. Po aktivaci datasetu lze upravit jeho vlastníky; aliasy
platí pouze pro daný otisk. Výběr modelu nepřidává agenty ani nemění vlastníky
rozvrhu. Teplota je požadovaná `0.01`.

Hostitelský TOML se použije pro počáteční nastavení, uložený profil má poté
přednost. Prázdné pole s klíčem zachová uloženou hodnotu; odebrání je výslovné.
Přístupové údaje ukládá pouze místní backend do oddělených souborů s právy
0600 v soukromé složce 0700. Běžící úlohy blokují konfliktní změny a obnova
nepřebírá nové nastavení automaticky.

Místní režim je výchozí. Vzdálený test profilu vyžaduje uložené povolení,
vypnutý režim pouze místního zpracování a výslovné tlačítko testu. Test ověřuje metadata
a neposílá sylaby ani požadavek na generování. Vzdálená inference je blokována
bez doloženého nulového tarifu a povolení pro konkrétní použití. Při blokaci
zvolte místní roli nebo ponechte plánování nepřipravené; volba nezmění
poskytovatele potají. Přečtěte si [zprávu a omezení](REPORT.md).

## Reprodukce regresí

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python -P -m pytest -q -p no:cacheprovider
(cd components/campusflow-data-prep && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -o addopts= -q -p no:cacheprovider)
npm --prefix ui test
npm --prefix ui run build
```

Živé ověření provádějte s odděleným `CAMPUSFLOW_STATE`. U velké dávky nejprve
ověřte inventář. Plný průchod přes 113 dokumentů může běžet desítky minut
a vyžadovat ruční opravy.
