# Ověření Update 1.2 · 13. prosince 2026

Příkazy níže vyžadují pracovní strom Update 1.2 a připravené virtuální prostředí. Pro skutečný běh použijte samostatný privátní stav a volné porty. Adresy ověřovací instance byly `127.0.0.1:18083` pro API a `127.0.0.1:15174` pro produkční klient. Lokální Ollama běžela na `127.0.0.1:11434`.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q -rs tests
(cd components/campusflow-data-prep && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider)
npm --prefix ui test
npm --prefix ui run build
bash setup.sh
bash start.sh
```

| Sada | Výsledek |
| --- | --- |
| Engine a HTTP backend | 119 prošlo, 8 přeskočeno podle podmínek stávajících testů, žádné selhání. |
| Formát Prepper | 49 prošlo, žádné selhání při spuštění z kořene komponenty. První běh odhalil nedoplněné zápisy, když bylo více kohort než předmětů. Po opravě pokrývá generátor také tento případ. Při kontrolním spuštění z kořene hlavního repozitáře tři stávající testy nenačetly relativní soubory. |
| UI | 31 prošlo v 7 souborech. `tsc --noEmit` a Vite build prošly. Vite upozornil na velikost jednoho bloku a FastAPI na budoucí změnu testovacího klienta. |
| Chrome | Kontrola výběru SMALL, zadržení hybridního kandidáta, povinného potvrzení, udělení a odebrání oprávnění nad fiktivním testovacím katalogem, náhledu tabulky, OpenRouter a diagnostiky Groq. Nula výjimek JavaScriptu a dvě očekávané 401 před načtením přístupového souboru. |

`bash setup.sh` skončil s kódem 0. Z finálního nastavení aplikace byl ověřen restart a shoda odpovědi `/api/v1/openapi.json` se souborem v Gitu. Ruční nahrání všech 12 tabulek do stejné zkontrolované přípravné úlohy vrátilo stejný kanonický otisk i SHA-256 ZIPu jako automatický výstup. Cloudový inventář prošel po restartu znovu pouze jako GET. Trvalý auditní zápis potvrdil jeden pokus inference. Ověřovací úložiště následně neobsahovalo žádná platná hybridní oprávnění ani žádné kopie klíčů poskytovatelů.

## Vstupní soubory a kontrolní součty

| Soubor nalezený v Downloads | Bajty | Položky | SHA-256 |
| --- | ---: | ---: | --- |
| `MENDELU_LARGE_campusflow_v1.zip` | 27469 | 12 | `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d` |
| `MENDELU_LARGE_supplementary.zip` | 15978 | 12 | `169c2f309b3315068c3329eac060c62e341c6166a6c51114ca8ba5422e329b82` |
| `MENDELU_LARGE_syllabi.zip` | 4766838 | 113 | `ecc26175702dd64095c90051ce400c43ffc6fa42a1b037a00744c4d9b0b71591` |

CRC, bezpečné jedinečné názvy položek a jedenáct hashů v kanonickém manifestu vyšly správně. Kanonický otisk LARGE je `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`. Skutečný běh H68 zpracoval 262/268, 56 operací, 19 spotřebovaných strategií a žádný fallback zápis. Kontrola úplnosti hlásila pouze H01. Při nezávislé částečné validaci nevzniklo porušení.

## Výsledky menších běhů

Tři skutečné PDF byly zpracovány jednotlivě s `qwen3.5:9b` při požadované teplotě 0,01. Pozorované časy byly přibližně 77,6 s, 64,2 s a 56,8 s. Po opravách citací všechny tři záznamy prošly validací. Použitá místa původu byla jen vlastní zdrojová PDF, čísla položek 9, 10 a 34 z dodaného archivu. Přehled ověřených faktů, hashů a stavů je v důkazním archivu.

| Běh | Naplánováno | Nezávislá kontrola | Spotřebované strategie | Fallback zápisy |
| --- | ---: | --- | ---: | ---: |
| Vygenerovaný hybridní pilot | 9/9 | H01–H11 bez porušení | 3 | 0 |
| Původní připravený SMALL | 54/54 | H01–H11 bez porušení | 5 | 0 |

SHA-256 doplňkových tabulek `5e9c267f644a9572f8160a65fe4eee07928bd6e421319225bf0090dd56861dfb`. SHA-256 normalizovaného ZIPu `b01c32dd7ac93262eebad51c9867ca686286ffd03f7f9ea1973f0534e83de5d6`. SHA-256 manifestu pilotu `370d9bccdf3b922573fd161c6794a4c5684501f1483c0ee10abc1baf5cb372d5`. Oba autorizované hybridní ověřovací souhlasy a souhlas nad zkušebním katalogem v Chrome byly odebrány.

Root cause poskytovatelů byl ověřen v nástrojích Update 1.1 a reprodukován kontrolovaným transportem. Běžné spojení skutečně prošlo u OpenRouter jedním povoleným fiktivním požadavkem. Ověření Groq/Gemini zastavila podmínka tarifu po skutečném modelovém GETu. Chybná autentizace, nedostatek kvóty, přesměrování, přetížení, neověřený tarif, nenulová cena, změna vazby a vypršení se testují se simulovanými transporty. Živé soukromé vstupy cloudové služby nedostaly.
