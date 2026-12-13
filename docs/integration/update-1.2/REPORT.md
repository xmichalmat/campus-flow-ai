# CampusFlow AI Update 1.2

**Výsledek: READY_WITH_LIMITATIONS**

Verze vychází z integrovaného Update 1.1 na `9f066d8ce24f222470f09dbe75d17441e47af9df`. Plánovač H68 i původní data zůstaly zachované. Tři vstupní archivy získané od uživatele odpovídají kontrolním součtům ze zadání a zůstávají mimo Git i dodávku důkazů.

## Lokální souhlas s hybridní simulací

Původní MENDELU LARGE prošel kanonickým importem. HTTP plánování před souhlasem vrátilo `LOCAL_SIMULATION_GRANT_REQUIRED`. Rozhodovatel vidí před potvrzením název, druh dat, ID, revizi, otisk a rozsah. Potvrzení vyžaduje místní roli rozhodovatele a výslovné prohlášení o oprávnění. Přijatý kandidát při čekání zachovává aktivní dataset. Souhlas je privátní, podepsaný, vázaný na přesný snímek, opakovatelně ověřitelný a platí 24 hodin. Odebrání nebo vypršení vyžaduje nový import a nové potvrzení. Aplikace průběžně ověřuje oprávnění při práci se snímkem a před spuštěním či pokračováním.

Po výslovném povolení proběhl čerstvý lokální H68 nad původním ZIPem. Dataset má 113 předmětů, 132 komponent a 268 požadovaných událostí. Původní balíček nemá existující rozvrh ani zámky. H68 skončil `HUMAN_HANDOFF` s **262/268** událostmi a 6 zbývajícími. Spotřeboval 19 lokálních strategií od `qwen3.5:4b` pro 19 způsobilých vlastníků a vytvořil 51 zápisů ovlivněných modelem. Počet fallback zápisů byl nula. Nezávislá kontrola částečného výsledku neměla porušení. Úplná kontrola správně hlásila H01 kvůli neobsazeným událostem. Dočasný souhlas byl odebrán.

## Sylaby a doplnění tabulek

Do inventáře aplikace bylo přijato všech 113 PDF. Živý pilot zpracoval tři původní PDF lokálním `qwen3.5:9b`. Lokální kontrola zdrojové strany upravila 18 citací nebo výslovně doložených polí. Tři zkontrolované záznamy obsahovaly 3 předměty, 6 komponent, 7 paralelek a 9 událostí. Generátor bez dodaných tabulek vytvořil 12 souborů s profilem 42, 36 studentů, 3 skupiny a vlastníci, 8 místností, 2 budovy a 5 × 6 bloků po 75 minutách. Až po vytvoření výstupu porovnání s referencí potvrdilo shodu všech šesti klíčů komponent, vyučujících a počtů paralelek.

Samostatný parser i kanonický importer přijaly automatický balíček jako `hybrid`. Doplňková kontrola v parseru prokázala řešitelnost. Po vlastním dočasném souhlasu H68 dokončil **9/9** a nezávislý checker H01–H11 nevykázal porušení. Souhlas byl odebrán. Původní připravený SMALL dokončil **54/54** a prošel stejným checkerem. Oba výstupní ZIPy prošly kontrolou CRC a transportního SHA-256.

Smíšený režim zachovává dodané tabulky. Chybějící tabulky vyplňuje generátor, zatímco vynechané volitelné sloupce mají zdokumentované výchozí hodnoty. Konflikty odkazů, počtu paralelek, délky, vyučujícího a vybavení vyžadují opravu. Délka se nezaokrouhluje. Doklad o plném běhu extrakce existuje pro tři PDF. Rozsah LARGE byl testován samostatně na 113 ručně konstruovaných testovacích záznamech a ověřil strukturu, vazby a determinismus, bez tvrzení o řešitelnosti tohoto testovacího katalogu.

## Poskytovatelé

| Poskytovatel | Výsledek živého ověření 13. 12. 2026 | Závěr pro nulové výdaje |
| --- | --- | --- |
| OpenRouter `nvidia/nemotron-3.5-lightning:free` | Katalog, klíč i přesná bezplatná trasa potvrzeny. Počáteční kvóta 50 požadavků. Jediný povolený fiktivní test vrátil správné JSON, 34 tokenů a vykázanou cenu 0 USD. | Ověřená trasa pro fiktivní test, se stropem ceny 0 a bez náhradní trasy. |
| Groq `openai/gpt-oss-120b` | Autentizovaný inventář model potvrdil. Tarif organizace z dostupných metadat neplyne. | Inference zablokována stavem `GROQ_ORGANIZATION_TIER_UNVERIFIED`. |
| Google AI Studio `gemini-3.8-flash` | Autentizovaný modelový endpoint potvrdil podporu generování. Účtování konkrétního projektu z odpovědi neplyne. | Inference zablokována stavem `GEMINI_PROJECT_BILLING_UNVERIFIED`. |
| Cloudflare Workers AI | V době kontroly nebyl v privátním úložišti dostupný klíč a účet pro živé ověření. | `CREDENTIAL_FIELDS_MISSING`. Nastavení přijme účet a omezený klíč, živá inference vyžaduje potvrzený plán a bezplatnou dostupnost modelu. |

Důkaz způsobilosti platí deset minut a váže poskytovatele, klíč, účet a model. Testovací rozpočet rezervuje jediný pokus na poskytovatele před síťovým požadavkem a zachovává ho po restartu. Souhlas s lokální simulací se nevztahuje na cloud. Běžné plánování H68 a extrakce používají místní modely. Starší experimentální vstupy zůstávají pod vlastními historickými podmínkami. Aktuální ověřování patří do nastavení aplikace.

Podmínky ověřeny proti [směrování OpenRouter](https://openrouter.ai/docs/guides/routing/provider-selection), [informacím o klíči OpenRouter](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key), [tarifům Groq](https://console.groq.com/docs/billing-faqs), [cenám Gemini](https://ai.google.dev/gemini-api/docs/pricing), [účtování Gemini](https://ai.google.dev/gemini-api/docs/billing) a [cenám Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/).

## Přijetí

| Brána | Stav | Doklad |
| --- | --- | --- |
| U12-01 | PASS | Původní root cause ověřen v HTTP a zdroji, tři archivy mají správné kontrolní součty. |
| U12-02 | PASS | Reálný HTTP a Chrome souhlas, aktivace, předchozí výběr, odmítnutí a odebrání. |
| U12-03 | PARTIAL | Původní hybridní katalog importován, čerstvý H68 262/268. |
| U12-04 | PASS | Inventář 113 PDF, samostatný skutečný pilot 3 PDF bez tabulek při extrakci. |
| U12-05 | PASS | 12 deterministických souborů, původ polí, smíšený režim a kanonický import. |
| U12-06 | PASS | Pilot 9/9 s nezávislou kontrolou, samostatný test struktury profilu LARGE. |
| U12-07 | PASS | Živé ověření OpenRouter a specifická diagnostika všech poskytovatelů. Živé výsledky ostatních služeb zůstávají omezené podle tabulky. |
| U12-08 | PASS | Role, privátní úložiště, přesný rozsah, odmítnutí alternativních cest a nulová vykázaná cena živého fiktivního pokusu. |
| U12-09 | PASS | Produkční sestavení, loopback start, Chrome a původní SMALL 54/54. |
| U12-10 | PASS | Záznam pokračování, API kontrakt, reprodukovatelné výsledky, lokální Git a kontrolovaný archiv důkazů. |

Podrobnosti ověření jsou v [TEST-RESULTS.md](TEST-RESULTS.md), obsluha v [QUICKSTART.md](QUICKSTART.md) a pracovní stav v [PROGRESS.md](PROGRESS.md).
