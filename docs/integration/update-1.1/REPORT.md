# CampusFlow AI Update 1.1 · integrační zpráva

**Klasifikace: READY_WITH_LIMITATIONS** pro místní přípravu a plánování.
Povinný místní postup prošel novými živými rozvrhy. Cloudová inference
zůstává v této verzi blokovaná. Cloudové profily lze uložit a výslovně
ověřovat metadata, když to dovoluje uložená politika.

## Výchozí stav a rozsah

Větev `update/1.1-user-data-llm` vznikla z ověřené lokální `main`
`444ffc8c3fd37565fb240d353631f29b478ba50c` v existujícím pracovním stromu
`/Users/xmatonoh/campus-flow-ai`. Původní index byl čistý. Dodané zadání
bylo nesledované a uložené v nezměněném znění. Původní běhový stav,
instalovaná prostředí, výstupy a uživatelův preview proces byly zachovány.
Nevznikl další pracovní strom. Checkpointy v `PROGRESS.md` jsou nezávislé
na historii konverzace.

| Referenční větev | Commit |
| --- | --- |
| `engine` | `a9510f6c3a90fb196172f57d0642b0179f8416f2` |
| `ui` | `564764a89a8cf6dc383206edf90cc55273e93e40` |
| `format-prepper` | `0406939566542f05e058850f1a20c9f1b420c6b8` |
| `integration/full-application` | `444ffc8c3fd37565fb240d353631f29b478ba50c` |
| Implementace a ověření 1.1 | `677dc2ed92351c9cada2f314447facb6379a6b5f` |

Předchozí historie komponent se nemergovala znovu. Konečný stav Git refs
a výsledné SHA jsou v delivery manifestu. Push se neprovádí.

## Aplikace a data

- **Vlastní ZIP.** Autentizovaný kanál přijímá omezený multipart přenos.
  Připravený soubor je soukromý, kontrolují se cesty, typy, kolize názvů,
  CRC, expanze a hlavičky PDF. Inventář rozeznává duplicitní a neplatné
  soubory. Test dodaného soukromého ZIPu prošel se 113 PDF a nulou
  neplatných dokumentů. Šlo o inventář a diagnostiku, bez inference nad
  soukromými dokumenty.
- **Příprava.** Trvalá úloha se spáruje s konkrétní rolí uživatele a
  neměnnou volbou modelu, otiskem vstupu a verzí zdrojů parseru. Každý
  dokument zpracovává samostatný proces původního CLI, s absolutními
  vstupy, pevným pracovním adresářem a omezeným prostředím. Výsledky se
  zapisují na disk po jednotlivých dokumentech. Pauza se uplatní na
  hranici dokumentu, zrušení ukončí vlastněný proces. Testy ověřily
  zachování hotového dokumentu a omezené pokusy.
- **Kontrola a sestavení.** Rozhraní poskytuje zjištěná pole, jejich
  evidenci, validaci a auditovatelnou úpravu nebo schválení. Tabulky
  musí odpovídat dvanácti skutečným souborům komponenty. Prázdné šablony
  lze stáhnout. Bez tabulek zůstává k dispozici výsledek extrakce a export
  plánovacího datasetu je blokovaný. Při stavbě datasetu se použije
  původní parserový adaptér a kanonický backendový importér. Aktuální
  výstup se ověřuje kontrolním součtem a aktivuje výslovnou volbou.
- **Živá validace.** Dvě syntetická PDF zpracoval místní Ollama
  `qwen3.5:9b`. Po schválení a doplnění odpovídajících syntetických tabulek
  vznikl platný kanonický ZIP. Místní H68 s `qwen3.5:4b` vytvořil 4/4
  přiřazení a použil dva modelové kroky. Nezávislá kontrola nenašla
  tvrdá porušení. Původní demo nezměnilo ZIP ani manifest. Znovu vytvořený
  původní rozvrh měl 54/54 přiřazení, nulu tvrdých porušení a pět použitých
  rozhodnutí pokrývajících pět vlastníků. Bez potvrzeného fallbacku.
- **UI.** Vlastní sestavení, import hotového datasetu a připravené syntetické
  demo jsou oddělené. Browser ověřil skutečný upload, uložené nastavení,
  aktivaci a export. Nový rozvrh a validace pocházejí ze skutečného
  backendu. Soubor předaný do nesprávného importu dostane konkrétní návod.
  Testovací adaptéry zůstávají dostupné interním testům.

Kontrolní součty původního vydaného datasetu byly ověřené:

- ZIP `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431`
- Manifest `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10`

Plánovací a validační algoritmus, vlastnictví, souhlas a tvrdá omezení
zůstaly zachované. Úprava H68 upřednostňuje výslovnou roli pro kvalitu a
vyjednávání před rolemi jednotlivých vlastníků. Dříve podepsané dokončené
výsledky lze číst. Rozpracovaný běh vyžadující jiné nastavení nebo zdrojový
otisk se odmítne obnovit, aby se nerozvázala jeho identita.

## Modely a ochrana

Uložené nastavení navazuje na hostitelský TOML, odděluje klíče a kontroluje
revizi. Uživatel s oprávněním může měnit roli, vlastníky, dostupnost,
preferovaný model a klíč. Nové místní běhy používají uložené volby. Pauza a
obnova kontrolují model, jeho dostupný otisk a konfigurační revizi.
Požadovaná teplota je `0.01`, skutečnou teplotu Ollama nehlásí. Místní H68
a živá extrakce sdílejí jeden slot. Klíče a soukromé soubory se nedostaly do
Gitu ani do důkazů.

| Poskytovatel | Nastavení | HTTP metadata | Živá inference / použité rozhodnutí |
| --- | --- | --- | --- |
| Ollama | Uložení a skutečné místní role | Živé, dostupné modely `qwen3.5:4b` a `qwen3.5:9b` | Ověřeno při extrakci i plánování |
| OpenRouter | Uložení klíče, povolení, model | Fixture, nulové ceny a metadatové ověření tarifu | Blokováno bez aktuálního oprávnění a prokázaného nulového tarifu |
| Cloudflare Workers AI | Uložení klíče, Account ID, model | Fixture pro skutečný metadata endpoint | Blokováno bez ověření tarifu účtu a zůstatku bezplatného režimu |
| Google AI Studio | Uložení klíče a modelu | Fixture pro modelová metadata Gemini | Blokováno bez ověření bezplatnosti konkrétního projektu a modelu |
| Groq | Uložení klíče a modelu | Fixture pro inventář a omezení požadavků | Blokováno bez ověření tarifu účtu a dostupné kvóty |

Cloudové metadata API bylo zapojeno přes existující adaptéry s pevnými
HTTPS hosty. Testy cloudových služeb používají řízené odpovědi. V práci
nebyly k dispozici provozní klíče ani doložená autorizace ke skutečným
cloudovým voláním. Cloudové poskytovatele lze nastavit, ale tato integrace
nedokončuje jejich povolenou cestu pro živou inferenci v H68 ani v parseru.
Cloud-only profil umožní spustit API a nastavení bez lokálního Ollama.
Plánování zůstane nepřipravené, pokud není zvolen oprávněný dostupný
poskytovatel. Vlastní dokumenty nemají cestu k externí inferenci. Ve
verifikaci nevznikly cloudové náklady.

Podmínky bezplatného nasazení se liší podle služby a účtu.
[OpenRouter](https://openrouter.ai/collections/free-models) ·
[Cloudflare](https://developers.cloudflare.com/workers-ai/platform/pricing/) ·
[Google AI Studio](https://ai.google.dev/gemini-api/docs/pricing) ·
[Groq](https://console.groq.com/docs/rate-limits)

## Akceptační brány

| ID | Stav | Důkaz |
| --- | --- | --- |
| U01 | PASS | Komponenty a build, původní dataset a nový nezávisle platný rozvrh 54/54. |
| U02 | PASS | Skutečný soukromý inventář 113 PDF a negativní testy ZIPu. |
| U03 | PASS | Dvě živé syntetické extrakce, průběh, schválení a tabulky ověřeny přes HTTP. |
| U04 | PASS | Fixture pauzy a restartu, zrušení a omezený opakovaný pokus. |
| U05 | PASS | Skutečný výstup parseru, kanonický import, živý H68 4/4, nezávislá kontrola. |
| U06 | PASS | Pět karet, perzistence, role, revize, odebrání a nahrazení klíče. |
| U07 | PARTIAL | Místní role včetně výběru vlastníka a extrakce. Živý cloudový routing neověřen a blokován. |
| U08 | PARTIAL | Metadata fixtures všech čtyř cloudových služeb, bez živých klíčů a cloudových rozhodnutí. |
| U09 | PASS | Žádná soukromá externí data ani náklady. Ochrana pro role, soubory, klíče a nedoložené poskytovatele. |
| U10 | PASS | Browser a doplňující živé HTTP ověření, diagnostika vlastního ZIPu, produkční skutečné API. |
| U11 | PASS | 106 engine/backend, 46 parser, 31 frontend, build/start/shutdown. |
| U12 | PASS | Checkpointy po milnících, kontroly Git indexu a důkazů, zachované uživatelské prostředí. |

Další omezení a skutečně spuštěné příkazy jsou v [TEST-RESULTS.md](TEST-RESULTS.md).
Postup pro vlastní data a nastavení je v [QUICKSTART.md](QUICKSTART.md).
