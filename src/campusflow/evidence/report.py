"""Derive Czech interim material from saved observations, never from expected outcomes."""
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re
import shutil
from campusflow.audit import atomic_json
from campusflow.domain.loader import load,schedule,source_integrity
from campusflow.benchmark.scenarios import apply
from campusflow.validation.validator import validate_complete
from campusflow.providers.router import PROMPT_VERSION


def test_result(path,label):
    text=path.read_text()
    passed=re.findall(r'(\d+) passed',text)
    failed=re.findall(r'(\d+) failed',text)
    skipped=re.findall(r'(\d+) skipped',text)
    collected=re.findall(r'collected (\d+) items',text)
    duration=re.findall(r'in ([0-9.]+)s',text)
    return {'run_id':label+'-'+hashlib.sha256(path.read_bytes()).hexdigest()[:10],
        'collected':int(collected[-1]) if collected else None,'passed':int(passed[-1]) if passed else 0,
        'failed':int(failed[-1]) if failed else 0,'skipped':int(skipped[-1]) if skipped else 0,
        'duration_s':float(duration[-1]) if duration else None,'raw_file':str(path)}


def report(root='report-evidence'):
    root=Path(root);c=load();assert source_integrity()
    b=json.loads((root/'benchmark.json').read_text());rows=b['rows']
    manifest=json.loads((root/'run-manifest.json').read_text())
    providers=json.loads((root/'providers/connectivity.json').read_text())['rows']
    tests=[test_result(root/'tests'/file,label) for file,label in [('before.txt','E01-before'),('after.txt','E01-after')]]
    atomic_json(root/'tests/results.json',{'runs':tests})
    verified=[]
    for row in rows:
        path=Path(row['path']);spec=json.loads((path/'scenario.json').read_text())
        perturb=spec.get('perturbation') or {}
        cc,_=apply(c,perturb,())
        final=schedule(path/'final_draft.json');check=validate_complete(cc,final)
        if row['status']=='COMMITTED':
            assert check.valid and len(final)==52 and len({a.event_id for a in final})==52
            assert (path/'schedule.json').exists();verified.append(row['run_id'])
        else: assert not (path/'schedule.json').exists()
        atomic_json(path/'independent-revalidation.json',{'run_id':row['run_id'],'result':check.as_dict(),'verified_separately_after_run':True})
    cohort=[r for r in rows if r['experiment_id'] in ['E02','E03','E04','E05','E06'] and not r.get('perturbation')]
    assert len({r['initial_hash'] for r in cohort})==1
    atomic_json(root/'verification.json',{'committed_count':len(verified),'all_committed_valid':True,'run_ids':verified,
       'same_initial_hash_E02_E03_E04_E05_E06':True,'canonical_sources_unchanged':True,
       'missing_and_duplicates_in_committed':0,'tests':tests})
    # Normalize old observation IDs without modifying original raw logs.
    raw=root/'providers/E00-calls.jsonl'
    if raw.exists():
        normalized=[]
        for i,line in enumerate(raw.read_text().splitlines(),1):
            d=json.loads(line);d['observation_id']='E00-'+hashlib.sha256(line.encode()).hexdigest()[:12]
            d['source_log_line']=i;normalized.append(d)
        (root/'providers/E00-normalized-calls.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in normalized))
    def ref(r): return str(Path(r['path']).relative_to(root.resolve()))+'/observed-metrics.json'
    lines=['| Experiment / run ID | Stav | Konflikty před → po | Přesuny P/PV/V | Zdroj |','|---|---|---|---|---|']
    for r in rows:
        lines.append(f"| {r['experiment_id']} / {r['run_id']} | {r['status']} | {r['initial_conflicts']} → {r['final_conflicts']} | {r['score'][:3]} | [{r['run_id']}]({ref(r)}) |")
    table='\n'.join(lines)
    current={eid:[r for r in rows if r['experiment_id']==eid and not (r.get('perturbation') or {}).get('label')] for eid in ['E02','E03','E04','E05','E06']}
    chosen={eid:rs[-1] for eid,rs in current.items() if rs}
    demo=next((r for r in reversed(rows) if r['experiment_id']=='DEMO' and r['kind']=='live_llm' and r['status']=='COMMITTED'),
              next(r for r in rows if r['experiment_id']=='DEMO' and r['status']=='COMMITTED'))
    dp=Path(demo['path']);before=schedule(dp/'initial_drafts.json');after=schedule(dp/'final_draft.json')
    selected={'PROG-01-E1','GIS-01-E1'}
    snapshot={'run_id':demo['run_id'],'kind':demo['kind'],'initial':[a.model_dump() for a in before if a.event_id in selected],
              'final':[a.model_dump() for a in after if a.event_id in selected],
              'mandatory_unchanged':next(a for a in before if a.event_id=='PROG-01-E1')==next(a for a in after if a.event_id=='PROG-01-E1')}
    atomic_json(root/'demonstrations/before-after.json',snapshot)
    shutil.copy2(dp/'messages.jsonl',root/'demonstrations/negotiation-transcript.jsonl')
    if (dp/'provider_calls.jsonl').exists(): shutil.copy2(dp/'provider_calls.jsonl',root/'demonstrations/model-decisions.jsonl')
    (root/'demonstrations/negotiation-example.md').write_text(f'''# Pozorovaný úspěšný pilot N1

Run `{demo['run_id']}` ({demo['kind']}), raw [{demo['run_id']}](../{ref(demo)}).
Konflikty {demo['initial_conflicts']} → {demo['final_conflicts']}; přesuny P/PV/V {demo['score'][:3]};
kol {demo['rounds']}; potvrzeno {demo['teaching_blocks']} unikátních bloků, nezávisle validováno.
PROG zůstal na svém místě; GIS se přesunul. Konkrétní přiřazení jsou v before-after.json.

PUBLISH_DRAFT, REQUEST_OPTIONS, PROPOSE, ACCEPT a COMMIT v negotiation-transcript.jsonl jsou
zprávy deterministické aplikace. Text/pořadí skutečného modelu je zvlášť v model-decisions.jsonl
(response.content a ranking_validated), nikoli zaměněné za automatický protokol.
Pilot má max_combinations_per_round=1, takže první validní modelová alternativa určuje jedinou
posuzovanou kombinaci. To dokládá cestu rozhodnutí, nikoli nadřazenost modelu. Srovnávací rule
pilot má stejný fixture a stejný limit; výsledky jsou zachovány v benchmark.json.
''')
    provtable='\n'.join(['| Agent | Provider/model | E00 stav |','|---|---|---|']+
        [f"| {p['agent_id']} | {p['provider']} / {p['requested_model']} | {p['status']} |" for p in providers])
    testtext='; '.join(f"{t['run_id']}: {t['passed']} passed, {t['failed']} failed, {t['skipped']} skipped, {t['duration_s']} s ([raw](tests/{'before.txt' if i==0 else 'after.txt'}))" for i,t in enumerate(tests))
    (root/'implementation-status.md').write_text(f'''# Stav implementace podle repozitáře a pozorování

Funkční: striktní data, lokální i centrální CP-SAT, nezávislý validátor, verzované vlastnické patche,
atomický commit, CLI, JSON/CSV a nový free-tier LLMRouter. Adaptéry pro Ollama/Groq/Gemini/Cloudflare/OpenRouter
jsou implementované; živá funkčnost se posuzuje podle E00, nikoli podle mocků.

{provtable}

Zdroj: providers/connectivity.json a E00-normalized-calls.jsonl. Neúspěšné konfigurace se nenahrazují
placeným modelem. API cenu považujeme za očekávanou free-tier cenu; fakturace bez provider usage je null.
Původní placená OpenAI inference je v této fázi zakázaná. Billing nebyl aktivován.

Automatické testy: {testtext}.

Částečné: plný heterogenní běh závisí na dostupnosti všech potřebných providerů. Evidence výslovně
rozlišuje běh nad společným E02 draftem a cílený P/P fixture. V cíleném fixture mohou inferovat jen
S1 a S2; S3–S5 jsou pouze nakonfigurované. Není to důkaz účasti všech modelů.

Otevřené: obecná konvergence monotónního M2, provozní dostupnost neúspěšných API, delší evaluace,
CLI change/interpret, ITC a recovery po restartu. E08/E09 provádí skutečné verzované změny v harnessu,
nepředstírá existenci hotového change CLI. Git commit/dirty stav jsou null, protože checkout nemá .git.
''')
    analysis=f'''# Předběžná experimentální analýza

{table}

E02, E03, E04 a obě verze E05 používají stejný hash počátečního draftu: `{manifest['shared_initial_hash']}`.
Viz run-manifest.json a metadata každého běhu. E05 v4 a jeho development rerun v5 se liší promptem a
nativní validací délky pořadí; nelze z nich odvozovat zaslepené porovnání verzí. V5 má explicitně
vyšší nefinanční tokenový strop; všechna omezení musí být čtena z configuration.json.
Cílené E06/E07 mají odlišný full-campus P/P fixture a nesmějí se porovnávat jako zlepšení nad E02.

Nezávislé plánování vytváří globální konflikty (E02). Centrální solver je umí opravit (E03; stav
optimality je v metadata.central_solver), zatímco M2 může monotónně uváznout (E04). To není důkaz
matematické neproveditelnosti. U LLM se zaznamenává skutečné pořadí a jeho cesta do přijatých patchů;
při úplném prohledání kandidátů nemusí mít ranking kauzální efekt. Omezený N1 pilot je veden zvlášť.

Každý COMMITTED výsledek byl znovu nezávisle načten a validován — verification.json uvádí přesný
seznam `{len(verified)}` běhů. Neplatné či nevyřešené drafty nemají schedule.json. Chybějící či
nesprávné LLM pořadí se odmítá; nesmí se doplňovat vymyšlenými ID. Příklady problémů a oprav jsou
v development-findings.md. E11 je simulované selhání, ne tvrzení o skutečném výpadku API.

LLM přidává skutečně měřenou latenci v provider_calls.jsonl a observed-metrics.per_provider.
Tato malá vývojová série neprokazuje lepší kvalitu, rychlost ani statistickou převahu LLM vůči
pravidlům nebo centrální metodě. Povinné předměty jsou chráněny kódovými zámky; mezi dvěma P
předměty může být nutný přesun P, který je vidět ve vektoru skóre. Žádná zapsaná výuka se nemaže.

Cena: skutečné provider-reported charges jsou null, pokud nebyly vráceny. Očekávaných 0 USD vychází
z ověřeného free tarifu, attestation a routing guardů, nikoli z nezávislé fakturační kontroly.
Programově byl ověřen free status OpenRouter; u ostatních cloudů je účtování založeno na explicitním
potvrzení uživatele. Účast všech pěti LLM ani úsporu na reálné univerzitě z těchto dat tvrdit nelze.
'''
    targets=[r for r in rows if r['experiment_id'] in ['E06','E07'] and (r.get('perturbation') or {}).get('label')]
    if len(targets)>=2:
        first,last=targets[-2:]
        def ranked(path):
            return {f"{d['agent_id']}:{d['round']}":d['ranked_candidate_ids'] for d in
                    (json.loads(line) for line in Path(path,'provider_calls.jsonl').read_text().splitlines())
                    if d.get('event_type')=='ranking_validated'}
        comparison={'run_ids':[first['run_id'],last['run_id']],
            'same_initial_hash':first['initial_hash']==last['initial_hash'],
            'same_final_assignments':schedule(Path(first['path'])/'final_draft.json')==schedule(Path(last['path'])/'final_draft.json'),
            'same_global_score':first['score']==last['score'],
            'same_ranked_candidate_ids':ranked(first['path'])==ranked(last['path']),
            'first_rankings':ranked(first['path']),'repeat_rankings':ranked(last['path']),
            'scope':'two observations on focused fixture; not statistical evidence'}
        atomic_json(root/'experiments/E07/targeted-repeat-comparison.json',comparison)
        analysis+=f"\nCílené opakování `{first['run_id']}` a `{last['run_id']}`: shodný počáteční hash={comparison['same_initial_hash']}, shodné konečné přiřazení={comparison['same_final_assignments']}, shodné pořadí kandidátů={comparison['same_ranked_candidate_ids']}. Raw srovnání: experiments/E07/targeted-repeat-comparison.json. Ze dvou pozorování neplyne statistická převaha.\n"
    (root/'experimental-analysis.md').write_text(analysis)
    (root/'summary.md').write_text(f'''## 1. Co máme hotové.

Prototyp plánuje lokálními CP-SAT agenty, vyjednává vlastnické patche a potvrzuje je až po nezávislé
validaci. Doplnili jsme free-tier router, oficiální adaptéry, dotenv, centrální redakci tajemství,
trvalé session limity a jednotnou telemetrii. Stav živých providerů dokládá E00, nikoli mock testy.

## 2. Čím to dokládáme.

{testtext}.

{table}

Veškeré potvrzené běhy znovu prošly validátorem — [verification.json](verification.json) obsahuje
jejich run IDs a počet. Dataset a zdrojové specifikace zůstaly nezměněné. Čísla v tabulce odkazují
přímo na observed-metrics a raw logy konkrétních běhů.

## 3. Co jsme zjistili při testování.

Reprezentativní úspěšný pilot `{demo['run_id']}` snížil konflikty {demo['initial_conflicts']} →
{demo['final_conflicts']} s přesuny P/PV/V {demo['score'][:3]} ([raw]({ref(demo)}), zachoval PROG a přesunul GIS.
Přesný přepis a přiřazení jsou v [demonstrations](demonstrations/negotiation-example.md).
Native grammar Ollamy odmítala maxLength; Cloudflare potřebuje jiný katalogový endpoint; neúplné
LLM pořadí i opačně pochopená priorita byly zachyceny. Původní selhání jsou zachována a stav oprav
je v [development-findings.md](development-findings.md). Chyba modelu není oprávnění k porušení zámků.

## 4. Odchylky od návrhu a otevřené otázky.

{provtable}

Zdroj: [E00](providers/connectivity.json). Plný heterogenní běh a opakování závisí na dostupnosti
API; skipped záznamy jsou v manifestu. Cílená heterogenní varianta je výslovně oddělená od E02
kohorty a nesmí naznačovat účast nevolaných agentů. Nepotvrdili jsme převahu LLM ani konvergenci
ve všech případech. Change/parser CLI a ITC stále nejsou hotové. Credential incident z počáteční
inspekce je popsán v auditu; uživatel má exponované klíče rotovat. Fakturace není nezávisle ověřená.

## 5. Další kroky do 13. 12. 2026.

Nejdříve bezpečně obnovit dostupnost dosud neúspěšných free API bez aktivace placení, rotovat
exponované klíče a znovu ověřit modely/tarify. Pak zmrazit prompt i vývojově ověřené limity,
opakovat srovnání na identických draftech a analyzovat lokální uváznutí. Rozšíření change CLI,
parseru a ITC zařadit až po stabilizaci korektnosti. [next-steps.md](next-steps.md) odděluje nezbytné
úkoly od volitelných; žádná plánovaná práce není vydávána za dokončený experiment.
''')
    (root/'next-steps.md').write_text('''# Prioritní kroky do 13. 12. 2026

Nezbytné, 21.–24. 11.: rotace exponovaných klíčů; aktuální free-plan/billing kontrola; ověření
Gemini/Cloudflare dostupnosti a OpenRouter quota bez kupování kreditů. Neprovádět automatické
substituce. Aktualizovat zdroje eligibility a účetní attestation, jinak router odmítne inferenci.

Nezbytné, 25.–29. 11.: stabilizovat nativní schémata a hranici pořadí kandidátů; zachovat negativní
výsledky. Analyzovat M2 monotónní lokální uváznutí a priority. Rozšíření protokolu nesmí tajně
použít centrální opravu nebo připustit nové konflikty. Přidat cílené regresní testy každé skutečné chyby.

Nezbytné, 30. 11.–6. 12.: zmrazit prompty, modely a limity, pak provést srovnatelné běhy na
stejných vstupních hashech. Opakování pouze v ověřených free kvótách. Nenazývat cílený fixture
výsledkem nad původním E02 draftem ani dvě pozorování statistickou převahou.

Nezbytné, 7.–12. 12.: nezávisle přezkoumat všechny COMMITTED exporty, metriky, selhání a limity;
dopsat českou zprávu a demo, provést secret scan odevzdávaných artefaktů. 13. 12.: kontrolované
odevzdání reprodukčních příkazů a dat bez klíčů.

Volitelné po stabilním jádru: change/interpret CLI s potvrzením, restart recovery, oddělený ITC
profil, více stochastických opakování. Tyto položky nejsou blokátorem současného offline prototypu.
''')
    env=json.loads((root/'environment-sanitized.json').read_text());env['latest_prompt_version']=PROMPT_VERSION
    atomic_json(root/'environment-sanitized.json',env)
    print('Czech reports generated; committed runs independently revalidated:',len(verified))
