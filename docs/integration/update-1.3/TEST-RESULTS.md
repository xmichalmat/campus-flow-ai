# Ověření Update 1.3 · 13. prosince 2026

| Ověření | Výsledek |
| --- | --- |
| Engine a HTTP backend | 125 prošlo, 8 přeskočeno kvůli nedodaným datům starého validátoru. Při skutečném HTTP testu byla ověřena nová typová projekce. |
| Format Prepper | 49 prošlo z kořene komponenty. Bez opětovné plné extrakce PDF. |
| Frontend | 31 prošlo. TypeScript a produkční Vite sestavení prošly s upozorněním na velikost bloku. |
| Regrese vyčerpaného kola | Před změnou očekávané selhání `DID NOT RAISE`. Po změně odmítnutí bez zápisu a opakování smyčky. |
| Prohlížeč | Skutečná aplikace. 0 výjimek. Dvě očekávané 401 před přihlášením. Tři sanitizované snímky. |

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q -rs tests
(cd components/campusflow-data-prep && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider)
npm --prefix ui test
npm --prefix ui run build
bash start.sh
```

Ověření používalo prostředí instalované pro Update 1.2 a vlastní produkční frontend. Backend a frontend poslouchaly na `127.0.0.1:18094` a `127.0.0.1:15184`. Pro původní LARGE byl samostatný server na `127.0.0.1:18093`. Qwen používal existující Ollama na `127.0.0.1:11434`. Přístupové soubory byly ve stavu mimo repozitář a mimo dodaný archiv.

## Vstup a živé důkazy

- Vstupní ZIP `MENDELU_LARGE_campusflow_v1.zip`, 27 469 bajtů, SHA-256 `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`. Katalogový otisk `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`. Výstup LARGE 262/268, H01 při úplné kontrole a žádné tvrdé porušení na potvrzené částečné desce.
- 8 nativních sond na revizi 51 mělo limit 4 s na žádost. Skutečné časy z podepsaného záznamu byly přibližně 0,043 až 0,069 s a všechny výsledky byly `INFEASIBLE`. Rozsahy měly 6 nebo 7 událostí. Účet operací postoupil z 56 na 64. Doplňková diagnostika na stejném podepsaném a autorizovaném snímku nezměnila stav, nepřidala nativní sondu a potvrdila dostupnost nového odlišného rozsahu.
- Skutečné syntetické H68 s `qwen3.5:4b` začalo odevzdáním 3/5. Osm sond našlo dva odlišné nezávisle platné částečné svědky. V opraveném protokolu tři hlasy Qwen 4B prošly schématem a kontrolou důkazů. Trvaly přibližně 7,71 s, 6,61 s a 6,58 s. Odůvodnění zůstala vázaná na doložené identifikátory faktů. Výsledek `UNANIMOUS` nebyl souhlasem vlastníků ani zápisem rozvrhu.
- Nové kolo v produkčním API zapsalo skutečnou změnu po jedné operaci, stav operací 11→12, revize 1→2. Testy pokrývají také přerušení bez zdvojení výdajů, kooperativní obnovení již schváleného kola a UNKNOWN bez tvrzení o neřešitelnosti.
- V samostatné syntetické úloze prošel zápis kandidáta s nezávislou částečnou kontrolou a nastal stav 4/5. Zastaralá žádost vrátila 409. Odložení přesného rozsahu vytvořilo samostatný výstup s 4/4 v upraveném rozsahu, odloženou jednou původní událostí a stejným rodičovským rozvrhem. Stejná žádost vrátila stejný doklad. Kontrola používala také případ již přiřazené pružné události, zámek a veto.
- Předpřipravený dataset SMALL šel připravit běžným API a dokončil 54/54. Kontrola připojení Ollama potvrdila lokální inventář. Žádný cloudový poskytovatel nedostal aplikační požadavek s daty ani pokyn k placené inferenci.

Po restartu na `127.0.0.1:18095` a `127.0.0.1:15185` finální živá odpověď OpenAPI 1.3 přesně odpovídala uloženému schématu. Restart obnovil již zapsané kolo, typovaný případ a jeho navázaný čtecí výstup. V místních ověřovacích stavech zůstalo nula platných dočasných grantů a nula uložených poskytovatelských klíčů. Ověření nepoužívalo provozní token ke změně původního běhu.
