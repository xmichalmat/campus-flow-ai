# Spuštění CampusFlow AI na macOS

## Příprava

Potřebujete Python 3.12, Node.js 22.12+ nebo 24, npm a běžící lokální aplikaci Ollama.
V Ollama musí být dostupný `qwen3.5:4b`. Samostatná živá ukázka extrakce PDF používá
`qwen3.5:9b`. Připravené demo používá uložené extrakce, takže druhý model nepotřebuje.

```sh
ollama list
PYTHON_BIN=python3.12 bash setup.sh
bash start.sh
```

Instalace vytvoří `.venv/` pro backend a vlastní prostředí ve
`components/campusflow-data-prep/.venv/`. Nainstaluje závislosti UI z
`ui/package-lock.json` a sestaví frontend. Balíčky se instalují do lokálních
prostředí. Start nic nestahuje z Ollama a nepřepisuje existující nastavení.

Otevřete `http://127.0.0.1:5173`. V úvodní obrazovce zvolte soubor
`.local/app/decision_maker.token` z kořene repozitáře. Ve Finderu lze skryté soubory
zobrazit pomocí Cmd+Shift+tečka. Token se načte pouze do paměti karty a po obnově
stránky se vybírá znovu. Prohlížeč posílá požadavky na stejný origin. Lokální proxy
předává `/api/v1/` backendu na portu 8000.

## Průchod

1. V **Nastavení** ověřte dostupnost modelů a přiřazení rolí.
2. V **Datasety** spusťte **Připravit syntetické demo**. Znovu použije ověřené extrakce
   a tři auditované opravy. Alternativně nahrajte původní soubor
   `components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`.
3. Otevřete **Plánování**, vyberte tvorbu nového rozvrhu, přečtěte oznámení o místní
   simulaci a spusťte běh. Sledujte rozvrh, rozhodnutí a zdroje událostí.
4. Ve **Výsledku** zkontrolujte nezávislou validaci a metriky a stáhněte ZIP.
   Náhled měkké preference vyžaduje samostatné schválení, pokud backend vrátí
   platný návrh.

Tlačítko **Živá extrakce jednoho PDF** je samostatná krátká ukázka. Výstup vyžaduje
kontrolu a nepřechází do plánování.

Ukončete aplikaci pomocí Ctrl+C v terminálu, ze kterého jste ji spustili. Trvalý stav
a přístupové soubory zůstanou v `.local/app/`.

## Konfigurace

Změňte role v soukromé kopii `integration/backend/config.example.toml`, například
v `.local/app-config.toml`. Načtěte ji pomocí
`CAMPUSFLOW_CONFIG=.local/app-config.toml bash start.sh`. Pro vlastní porty nastavte
`CAMPUSFLOW_BACKEND_PORT` a `CAMPUSFLOW_FRONTEND_PORT` a ve své kopii TOML
přidejte přesný origin frontendu do `origins`. Start u obsazeného portu skončí
s diagnostikou. Existující lokální data lze přesměrovat pomocí `CAMPUSFLOW_STATE`.

UI zobrazuje stav modelů. Přiřazení se mění v nastavení hostitele a načítá se při
startu. Požadovaná teplota je `0.01`. Aplikace nepoužívá placené poskytovatele.
Explicitní vývojový simulátor je dostupný pouze v dev režimu s `?mock=1`.
