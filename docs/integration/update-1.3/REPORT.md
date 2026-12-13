# CampusFlow AI Update 1.3

**Výsledek: READY_WITH_LIMITATIONS**

## Příčina a oprava

Původní běh z uživatelského snímku byl ověřen pouze čtením přes místní API. Jde o shodný normalizovaný katalog MENDELU LARGE s 268 událostmi a otiskem `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`. Ve verzi Update 1.2 při neúspěchu vlastníka následovaly čtyři neúspěšné koalice. Pozdější pokusy o `RESUME` znovu naplánovaly tutéž frontu s již vyčerpanou linií. Revize 51, 56 operací a 262 přiřazených událostí se při opakovaných pokusech nezměnily. Cílený test proti původnímu zdroji reprodukoval tuto chybu.

Aktualizace odmítá staré vyčerpané `RESUME` stavem `RECOVERY_ROUND_AUTHORIZATION_REQUIRED`. Nové kolo vyžaduje místního rozhodovatele, potvrzení konkrétního rozsahu, přesný otisk rozvrhu, revizi, sekvenci a identitu žádosti. Dosavadní linie a sdílené pokusy přetrvávají. První automatická fáze si ponechává stávající pravidlo nejvýše pěti neúspěchů. Nové kolo má samostatný příděl nejvýše pěti neúspěšných pokusů a běží jen v povolené skupině. Běžné přerušení příděl neobnovuje. Po přerušení už rezervovaný pokus zůstává započítán. Odmítnutí po skutečně provedeném pokusu se počítá, přesná duplicita bez nového řešení příděl neodečítá. Na jeden globální rozpočet navazují automatické operace, průzkum, další kola i panel.

## Diagnostika, souhlas a poradní role

Průzkum používá skutečné domény a CP-SAT. Označuje konkrétní místnost, účastníky či požadavek na různé dny jen při doložené potenciální kolizi s existujícím přiřazením. Další tvrdé podmínky včetně přesunů ověřuje nezávislý checker při kontrole svědka. Jeden stav dostane nejvýše osm diagnostických sond do 32 sekund ve stávajícím globálním limitu. Výstupy sond a odlišní ověření svědci se ukládají do podepsaného záznamu. Aplikace odděluje `INFEASIBLE`, `UNKNOWN`, provozní limity a odmítnutí souhlasu. Úspěch sondy pro jeden omezený rozsah má platnost pouze v uvedeném rozsahu.

Kandidát ukazuje přesuny, nová přiřazení, zbytek, dotčené osoby a potřebné souhlasy. Před zápisem se znovu ověří hash, přínos, tvrdá omezení a přesné souhlasy vlastníků a dotčených účastníků podle současné politiky. Při ručním dořešení vzniká podpisově svázaný čtecí výstup s původním datasetem, otiskem rozsahu, předchozím během, přesnými událostmi sekce a schválením dotčených stran. Původní rozvrh a jeho export jsou zachovány. Zámky, ochrana a veto se uplatňují i na tento krok.

Panel používá ověřené skutečnosti a validátor důkazů z Phase 6.3. Akademická, dopadová a spravedlnostní role dostávají stejný soubor návrhů, každá hodnotí samostatně. Většinové doporučení potřebuje alespoň dva platné shodné hlasy pro tutéž přípustnou možnost. Většina se ukazuje vedle deterministického porovnání a nikdy neprovádí změnu. V živé syntetické ověřovací úloze všechny tři role na `qwen3.5:4b` vydaly platný hlas a shodly se na návrhu bez přesunu. Jde o tři nezávislé vstupy do téhož modelu. Počáteční delší formát panelu vrátil dva timeouty a jednu odmítnutou odpověď. Zkrácený protokol zachoval přesné vazby a prošel skutečnou inferencí.

## Skutečné běhy

| Ověření | Naměřený výsledek |
| --- | --- |
| Původní MENDELU LARGE | 262/268 na revizi 51, 56 operací, 19 spotřebovaných místních strategií, žádný fallback zápis. Částečný checker bez porušení, úplný checker hlásil pouze H01. Vyčerpané `RESUME` bylo odmítnuto bez nového zápisu. |
| Diagnostika stejného snímku LARGE | Osm sond z ověřeného podepsaného záznamu na revizi 51 skončilo `INFEASIBLE` v 6–7 událostech. První projekce selhala po provedení sond a byla opravena. Opakované čtení podepsaného stavu mimo běžící aplikaci potvrdilo nezměněný rozvrh, další zákonný plán a 16 způsobilých náhledů pro ruční dořešení. Platný svědek pro LARGE nebyl získán. Oba dočasné granty byly odebrány. |
| Syntetická úloha v produkčním API | Úvod 3/5 a čtyři dotčené strany. Dvě nezávisle ověřené částečné alternativy, každá přidává jednu událost, jedna zavádí přesun. Explicitní kolo použilo jedinou novou operaci a posunulo revizi 1→2. Opakování žádosti vrátilo stejný doklad. Samostatný běh ověřil skutečný zápis kandidáta a odmítnutí zastaralé žádosti. |
| Výstup pro ruční dořešení | 4/4 platné v upraveném rozsahu a 1 z 5 původních událostí vyžaduje ruční dořešení. Úplnost původního katalogu zůstává `false`. Čtyři ponechané události projdou nezávislou kontrolou, ZIP prošel CRC a SHA-256. |
| Původní SMALL | 54/54, 5 spotřebovaných strategií místního modelu, nezávislá validace úspěšná. |
| Chrome | Skutečný import syntetické úlohy, předání, průzkum, zobrazení kandidátů, výslovné potvrzení nového kola a náhled i schválení upraveného rozsahu. Žádné výjimky JavaScriptu a očekávané 401 před načtením lokálního přístupového souboru. |

## Akceptační brány

| Brána | Stav | Doklad |
| --- | --- | --- |
| R01 | PASS | Reprodukce v původním HTTP stavu a regresním testu před opravou. |
| R02 | PASS | Sdílené limity, nové potvrzení, již zarezervovaný krok po restartu, důkaz stejné žádosti. |
| R03 | PASS | Změny ověřené skutečným řešičem, rozlišené nativní stavy a alternativy. |
| R04 | PASS | Nezávislá kontrola, zamítnutí zastaralé žádosti a přesný souhlas. |
| R05 | PASS | Přiřazené i nepřiřazené položky, zamčená a vetovaná oblast, původní jmenovatel v exportu. |
| R06 | PASS | Tři perspektivy, platnost odkazů a většiny, abstence a remízy v testech. |
| R07 | PASS | Skutečný český pracovní postup v aplikaci a typovaný HTTP kontrakt. |
| R08 | PASS | Tři platné živé místní hlasy oddělené od zápisů rozvrhu. |
| R09 | PASS | Engine, backend, UI, parser, autentizace, nastavení a SMALL 54/54. |
| R10 | PARTIAL | Přesný skutečný LARGE 262/268, omezené sondy a žádný ověřený rozvrh 268/268. |
| R11 | PASS | Produkční build, skutečný start na izolovaných portech a kontrola v Chrome. |
| R12 | PASS | Dohledatelný Git, sanitizované důkazy a kontrolní součty. |

Výchozí integrovaná revize `96be29d0cad4d27cd6c387ed7498b14425202ba4`. Poslední Git stav a přesný hash vydání jsou v samostatném dodacím manifestu. Globální limity zůstávají pevné pro identitu konkrétního běhu. Doklady o způsobilých alternativách a většině v syntetické úloze neznamenají, že je vyřešen původní LARGE. Další informace viz [TEST-RESULTS.md](TEST-RESULTS.md) a [QUICKSTART.md](QUICKSTART.md).

## Lokální Git

Vydání je ve větvi `update/1.3-conflict-resolution` v izolovaném pracovním stromu. Lokální `main` je na revizi `96be29d` v původním pracovním stromu a obsluhuje existující běžící CampusFlow. Aktualizaci tohoto checkoutu je vhodné provést až po zastavení jeho procesů. Novou verzi lze mezitím spustit souběžně na vlastních portech podle quickstartu. Důkazní archiv a přesný hash vydání jsou v samostatné dodávce.
