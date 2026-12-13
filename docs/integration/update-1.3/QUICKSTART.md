# Spuštění a řešení konfliktů v Update 1.3

V pracovním stromu s Update 1.3 spusťte `bash setup.sh` a poté `bash start.sh`. Spouštěcí skript vypíše místní adresu klienta. V **Nastavení** vyberte vlastní lokální `decision_maker.token`. Pro běžný běh a poradní panel je v příkladové konfiguraci místní `qwen3.5:4b`.

1. V **Datasety** importujte normalizovaný ZIP. U hybridního katalogu případně udělte výslovný souhlas k místní simulaci pro ověřený otisk. Potom spusťte vhodný režim v **Plánování**.
2. Při předání člověku otevřete **Řešení konfliktu** z monitoru. Čekající běh lze otevřít také v **Historii**. Vyberte **Prozkoumat alternativy**. Průzkum ukáže skutečně zkoušené rozsahy, nativní stavy, platné návrhy a důvody, proč některé události nelze zahrnout. Probíhající průzkum lze kooperativně zastavit.
3. U ověřeného návrhu si prohlédněte změny času a místnosti, přidané události a dotčené strany. Po výslovném potvrzení nad stejnou revizí hostitel znovu ověří návrh i souhlasy a případně zapíše změnu.
4. Zobrazený nový plán lze potvrdit tlačítkem **Povolit dalších nejvýše 5 neúspěšných pokusů**. Pod tlačítkem je přesný rozsah, závazná omezení hledání a čas jednotlivých pokusů. Po přerušení použijte **Pokračovat ve schváleném kole**, pokud ještě zbývají jeho pokusy.
5. Ve složitém případu lze vyžádat **Nestranný poradní panel**. Čtěte jeho individuální hlasování a deterministické porovnání. I při většině potvrzuje změnu člověk a dotčené strany.
6. Pro ruční dořešení vyberte konkrétní sekci, ověřte celý sdružený seznam událostí a uveďte důvod. Výsledkem je navázaný výstup s původním počtem událostí, upraveným rozsahem a samostatným seznamem odložených položek. Zamčené a chráněné události tuto cestu nemají.

Jakmile se otisk rozvrhu nebo revize změní, obnovte průzkum a potvrďte znovu. Když nové kolo nemá legální odlišný plán v rámci zbývajícího rozpočtu, prohlédněte si existující návrhy nebo odložte případ. Starší podpůrné snímky jsou dostupné pro čtení, nový typ rozhodnutí se provádí v novém běhu.

## Souběžné ověření vedle běžící instalace

V pracovním stromu 1.3 po dokončeném `setup.sh` použijte jiné porty a vlastní lokální stav:

```sh
mkdir -p .local
sed 's/:5173/:5183/g' integration/backend/config.example.toml > .local/update13-config.toml
CAMPUSFLOW_BACKEND_PORT=8013 CAMPUSFLOW_FRONTEND_PORT=5183 \
  CAMPUSFLOW_STATE="$PWD/.local/app-1.3" CAMPUSFLOW_CONFIG="$PWD/.local/update13-config.toml" bash start.sh
```

Otevřete `http://127.0.0.1:5183/#/settings` a vyberte přístupový soubor z `.local/app-1.3`. Hybridní dataset v tomto samostatném stavu vyžaduje vlastní informovaný lokální souhlas.
