# Spuštění a obsluha Update 1.2

Použijte vlastní privátní stav nebo pro zkoušku nový adresář. Stávající provozní stav ponechte v jeho původním adresáři. Při prvním spuštění použijte `bash setup.sh`. Potom spusťte `bash start.sh`. Spouštěcí skript kontroluje porty a čeká na backend i frontend. Doporučené místní modely jsou `qwen3.5:4b` pro H68 a `qwen3.5:9b` pro dokumenty.

Otevřete místní adresu, kterou vypíše `start.sh`. Při ověření role načtěte v prohlížeči přístupový soubor `decision_maker.token` ze zvoleného soukromého stavu. Veřejný export Git nebo dokumentace neobsahují soubory s přístupem.

## Hybridní ZIP

1. V **Datasety** nahrajte ZIP normalizovaného katalogu. Počkejte na výsledek importu.
2. U přijatého hybridního kandidáta vyberte **Povolit lokální zpracování**. Zkontrolujte název, druh, ID, revizi a otisk.
3. Pouze pokud máte potřebné oprávnění, zaškrtněte potvrzení a autorizujte. Tento souhlas platí 24 hodin pro daný lokální snímek a účel.
4. V **Plánování** zkontrolujte G6 a spusťte vhodný režim. U výsledku sledujte počet přiřazených událostí a stav nezávislé validace. Běh s případem k řešení považujte za nedokončený.
5. V **Datasety** můžete oprávnění odebrat. Pro nový souhlas po vypršení či odebrání nahrajte ZIP znovu. Samostatné modely a služby v nastavení souhlas k hybridním datům nedostávají.

## PDF a rozvrhové tabulky

1. V **Vytvořit vlastní dataset** zvolte pouze PDF nebo jeden ZIP s PDF a spusťte živou extrakci. Pevný limit je 16 MiB a 256 dokumentů.
2. Prohlédněte zjištění a citované strany. Opravte či potvrďte záznamy vyžadující kontrolu. Zachovejte doloženou délku, frekvenci, paralelky, vyučující, typ prostoru a odlišné dny.
3. Pro manuální sestavení nahrajte všech 12 tabulek. Pro automatické sestavení povolte syntetické doplnění a vyberte nebo upravte profil. Lze přidat ZIP s částí vlastních tabulek. Syntetický původ všech PDF potvrďte jen u skutečně fiktivních zdrojů.
4. Stiskněte **Vytvořit a ověřit dataset**. V přehledu otevřete tabulky, ověřte původ a stav řešitelnosti. Stáhnout lze 12 tabulek i normalizovaný ZIP. Pokud má výsledek klasifikaci `hybrid`, **Použít pro plánování** otevře samostatnou autorizaci.

## Aktuální připojení poskytovatele

Uložte zvolený model a klíč v **Nastavení**. Cloudflare potřebuje také Account ID. Pro explicitní kontrolu metadat dočasně povolte poskytovatele a vypněte nastavení pouze místního režimu v odpovídajícím izolovaném stavu. Potom vyberte **Ověřit model a nulovou cenu**. Výsledek ukáže přesný model, dostupnost, typ důkazu, platnost a další krok.

Jedině u ověřené bezplatné trasy OpenRouter může rozhodovatel schválit a spustit jeden krátký test s fiktivním obsahem. U Groq, Gemini a Cloudflare kontrola inventáře sama nezpřístupní inference. Plánování a extrakci nastavte na místní model. Aktuální datové podmínky jsou v [INPUT-CONTRACT.md](INPUT-CONTRACT.md), HTTP rozhraní v [API.md](../../backend/API.md).
