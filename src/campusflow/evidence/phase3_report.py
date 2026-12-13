"""Revalidate every observed success; document and package honest Phase 3 evidence."""
from collections import Counter,defaultdict
from datetime import datetime
from dataclasses import asdict
import csv,hashlib,importlib.metadata,json,platform,shutil,statistics,zipfile
from pathlib import Path
from zoneinfo import ZoneInfo
from campusflow.audit import atomic_json
from campusflow.domain.loader import load,schedule,source_integrity
from campusflow.validation.validator import validate_complete
from campusflow.coordination.dependencies import DependencyGraph,campus_hash
from campusflow.benchmark.phase3_synthetic import chain,deserialize
from campusflow.agents.strategic import SYSTEM_PROMPT,PROMPT_VERSION
from campusflow.solver.cp_sat import candidates
from campusflow.evidence.archive import scan_files

PROJECT=Path(__file__).resolve().parents[3]
ROOT=PROJECT/'report-evidence-phase3'
def read(p): return json.loads(Path(p).read_text())
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(name,text): (ROOT/name).write_text(text.strip()+'\n')


def preserve():
    before=read(ROOT/'preserved-hashes.json')
    bad=[n for n,h in before.items() if not (PROJECT/n).exists() or sha(PROJECT/n)!=h]
    assert not bad,'previous sources/evidence/archive changed'
    for directory in ['report-evidence','report-evidence-phase2.2']:
        expected={n for n in before if n.startswith(directory+'/')}
        actual={str(p.relative_to(PROJECT)) for p in (PROJECT/directory).rglob('*') if p.is_file()}
        assert expected==actual,'previous evidence inventory changed'
    assert source_integrity()
    return {'passed':True,'checked_files':len(before),'changed':[],'canonical_sources_unchanged':True}


def all_rows():
    result=[]
    for name in ['benchmark-results.json','ablation-results.json','scaling-factor-results.json']:
        value=read(ROOT/name);assert value.get('complete',True)
        result.extend(value['rows'])
    for name in ['local-qwen-results.json','local-original-results.json','strategic-controls.json','development-local-qwen-results.json','development-unpadded-qwen-results.json','development-unpadded-strategic-controls.json']:
        result.extend(read(ROOT/name))
    return result


def revalidate(rows):
    canonical=load();campuses={campus_hash(canonical):canonical};paths={}
    for p in (ROOT/'datasets').glob('*/campus.json'):
        c=deserialize(read(p));campuses[campus_hash(c)]=c
    for r in rows:
        if r.get('dataset_hash') in campuses: paths[Path(r['path']).resolve()]=campuses[r['dataset_hash']]
        elif str(r.get('case','')).startswith('chain') or '/local-qwen' in r['path'] or '/strategic-controls/' in r['path']: paths[Path(r['path']).resolve()]=chain(5)[0]
    records=[]
    for meta_path in ROOT.rglob('metadata.json'):
        if 'reproduction' in meta_path.parts: continue
        meta=read(meta_path);path=meta_path.parent
        c=paths.get(path.resolve(),campuses.get(meta.get('dataset_sha256'),canonical))
        final=schedule(path/'final_draft.json');check=validate_complete(c,final)
        if meta['status']=='COMMITTED':
            assert check.valid and len(final)==len(c.events)
            assert sorted(schedule(path/'schedule.json'),key=lambda a:a.event_id)==sorted(final,key=lambda a:a.event_id)
        else: assert not (path/'schedule.json').exists()
        if meta['status']=='INFEASIBLE_PROVEN':
            empty=sorted(e for e in c.events if not candidates(c,e))
            proof={'kind':'zero_compatible_placements','event_ids':empty,'independently_rechecked':True} if empty else meta.get('infeasibility_proof')
            assert proof, 'missing global infeasibility evidence'
            atomic_json(path/'infeasibility-proof.json',proof)
        records.append({'path':str(path.relative_to(ROOT)),'status':meta['status'],'valid':check.valid,
                        'events':len(final),'expected':len(c.events),'final_conflicts':len(check.keys)})
    assert all(r['valid'] for r in records if r['status']=='COMMITTED')
    result={'all_committed_valid':True,'committed_count':sum(r['status']=='COMMITTED' for r in records),'total_runs':len(records),'runs':records}
    atomic_json(ROOT/'validation-manifest.json',result)
    return result


def distributions(rows):
    groups=defaultdict(list)
    for r in rows: groups[r.get('case','unknown'),r.get('method',r.get('mode','unknown')),r.get('cohort','live')].append(r)
    result=[]
    for (case,method,cohort),rs in sorted(groups.items()):
        times=[r['elapsed_s'] for r in rs]
        result.append({'case':case,'method':method,'cohort':cohort,'n':len(rs),'outcomes':dict(Counter(r['status'] for r in rs)),
            'final_conflicts':[r['final_conflicts'] for r in rs],'runtime_s':{'median':statistics.median(times),'min':min(times),'max':max(times)},
            'moves':[sum(r['score'][:3]) for r in rs if r.get('score')]})
    atomic_json(ROOT/'distributions.json',result)
    return result


def artifacts(rows):
    c,a,_=chain(3);g=DependencyGraph(c,a);explanation=g.explain('X1-01-E1',100)
    explanation['placements']=[{**asdict(b),'placement':b.placement.model_dump()} for b in explanation['placements']]
    atomic_json(ROOT/'demonstrations/blocker-outside-component.json',explanation)
    atomic_json(ROOT/'demonstrations/dependency-graph.json',g.as_dict())
    reps=[r for r in rows if r.get('case') in ['original','chain-3-2-owners','chain-3-3-owners','chain-5-5-owners'] and r.get('method')=='B2' and r.get('repeat')==0]
    reps+=read(ROOT/'local-qwen-results.json')
    for i,r in enumerate(reps):
        source=Path(r['path']);name=r.get('case','local-qwen')+'-'+str(i)
        for file,dest in [('strategic-messages.jsonl','communication-logs'),('solver-traces.json','solver-logs'),('coalition-transactions.json','demonstrations'),('strategic-decisions.json','demonstrations')]:
            if (source/file).exists():
                target=ROOT/dest/(name+'-'+file);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/file,target)


def documentation(rows,verification,dist):
    main=read(ROOT/'benchmark-results.json')['rows'];ablations=read(ROOT/'ablation-results.json')['rows']
    original=[x for x in dist if x['case']=='original' and x['cohort']=='original']
    tests=(ROOT/'test-results.txt').read_text().splitlines()[-1]
    portable_tests=(ROOT/'portable-tests-after.txt').read_text().splitlines()[-1]
    table=['| Metoda | n | Výsledky | Konečné konflikty | Medián času s (min–max) |','|---|---:|---|---|---|']
    for x in original:
        t=x['runtime_s'];table.append(f"| {x['method']} | {x['n']} | {x['outcomes']} | {x['final_conflicts']} | {t['median']:.3f} ({t['min']:.3f}–{t['max']:.3f}) |")
    write('summary.md',f'''# CampusFlow Phase 3 — souhrn

Původní nezměněný 52-eventový draft s hashem 9051b6a942255d9aa12b1157d82dfe4e74e979847666e82fccaaf0bedfc1c678 byl vyřešen **15 → 0**.
Zlepšení na tomto vstupu přinesla už B1: přesnější malé opravné scope, které nevyžadují současně
opravit nesouvisející zamčené konflikty téhož vlastníka. B2 zde žádnou víceagentní dohodu nepotřebovala.
Proto tento výsledek nepřipisujeme samotným koalicím ani LLM.

{chr(10).join(table)}

Společné nové limity: 180 s, 20 kol, K=2, seed42, jeden worker; B2/B3 default nejvýše 3 agenti a 16 mutable eventů.
Nový B0 s K=2 končí na čtyřech konfliktech. Původní Phase 2.2 K=3/6 kol byl zvlášť reprodukován 15 → 7;
jde o rozdíl parametrů, nikoli změněná data nebo přepsaná baseline. Časy jsou pozorované distribuce,
desktop měl proměnlivou zátěž a některé vývojové ověřovací úlohy se překrývaly. Nejde o statistický důkaz rychlostní převahy.

Koalice mají samostatný prokázaný přínos na syntetických řetězcích: B0/B1 uváznou, B2 uzavře validní
atomické dohody mezi **2, 3 a 5 agenty**. Pětiagentové testy používají explicitní limit5; default zůstává3.
Nejde o central solve celého kampusu: každý joint solve obsahuje jen schválený eventový podmnožinový scope,
ostatní rezervace jsou pevné a všichni vlastníci/odběratelé musí souhlasit.

Lokální Qwen ve dvou závěrečných opakováních vybral REQUEST_BLOCKERS, deterministický dispatcher rozšířil
scope a přijal dohodu při pěti solverových operacích. Stejný B2 limit5 selže, limit6 uspěje.
Závěrečný test má 10 agentů/20 událostí: 5 koaličních vlastníků, 10 mutable a 10 pevně ponechaných
nesouvisejících událostí. Předchozí izolované 5-agentové/10-eventové testy mají celý toy scope a nejsou
započteny jako důkaz omezeného podproblému. Celkem proběhlo šest skutečných lokálních requestů.
To je omezený doklad vlivu strategické akce na konkrétní řetězec, nikoli obecná výhoda LLM.
Na originálním kampusu gate přeskočil všech devět voleb; skutečných LLM requestů bylo nula.
Mock B3 v hlavní matici je výslovně označen a nesmí být vydáván za živé modelové výsledky.

Veškeré potvrzené výstupy byly znovu nezávisle validovány: {verification['committed_count']}/{verification['committed_count']}.
Neúspěšné a UNKNOWN výsledky zůstaly zachované. Cloud API nebyla v této fázi volána; účetní historie,
staré archivy, původní evidence a zdrojové dokumenty zůstávají beze změny.
Testy CampusFlow: {tests}. Přenositelná knihovna: {portable_tests}.
Reprodukce: next-steps.md.
''')
    write('implementation-report.md','''# Implementation report

- Reused the original CP-SAT constraints and independent validator. B0/legacy orchestrator remains
  separately selectable. B1 is bounded single-owner repair, B2 owner-authorized partial joint repair,
  B3 the same infrastructure with structured strategy selection, B4 the explicit central reference.
- coordination/dependencies.py: sparse direct/resource/ownership/travel edges and lazy placement
  blockers, multiple causes, owner recruitment reasons, semantic hard-data hashes and placement cache.
- solver/coalition.py: selected multi-owner ProblemView, fixed unrelated assignments, hints/no-goods,
  finite alternative budget, statuses/provenance and revision/reference-sensitive result cache.
- coordination/transactions.py and board.py: complete hashed conditional trades, owner scopes,
  immutable preconditions, priority policy + owner permission, prepare/consent/commit, duplicate/stale
  prevention, final revision recheck and atomic snapshot rollback. STRICT is the unchanged default;
  IMPROVING uses strict global hard-conflict count descent, with the final validator unchanged.
- coordination/adaptive.py: focused/local/coalition/expanded/escalation levels, explicit budgets,
  proposal memory, counteroffers after refusal, owner/subscriber consent and fairness accounting.
- agents/strategic.py and strategic_protocol.py: strict discriminated action schemas, isolated memory,
  deterministic utility, permitted dispatcher, v2 sidecar messages and backward-readable v1 logs.
- providers/strategic.py: bounded local Qwen through existing policy/router/portable HTTP client;
  scripted provider is labeled mock. Controlled live strategic cloud is deliberately disabled (optional B5).
- benchmark/phase3.py, phase3_synthetic.py, tools/phase3_evidence.py: exact shared inputs, new frozen
  fixtures/witnesses, repeated original/dependency trials, old holdout cases, scaling and ablations.
- CLI: campusflow negotiate --method B0/B1/B2/B3/B4 --initial ... --config ... .
  Configuration defaults deny priority exceptions; phase3 experiment configs explicitly preapprove
  them and still require owner consent. No changes to canonical catalogs or source documents.
''')
    write('dependency-analysis.md','''# Dependency analysis

The graph indexes room/slot reservations and teacher/student/section day reservations. It links
events to owners, rooms, teaching slots, equipment type and enrollment groups. Pairwise candidate
blockers are derived by the independent domain validator; all contributing event IDs/kinds/resources
are retained. Equipment/capacity/availability exclusions are distinct from movable reservations.
An event with no compatible placement has structural evidence; a blocked placement is not global
infeasibility. Recruitment is stable, bounded by depth/members/events, with a reason per added event.

demonstrations/blocker-outside-component.json shows X2 blocking X1's alternative while X2 is not
in the direct X0/X1 conflict component. dependency-graph.json includes discovered blocking edges.
Potential placements are cached by hard-data version; explanations/results do not survive an
unmatched revision/state/constraint hash. This is sparse/lazy analysis, not a full event Cartesian graph.
''')
    write('coalition-solver.md','''# Coalition solver and atomic agreements

A joint ProblemView has only owner-authorized mutable events. Its external complement stays fixed.
The existing CP-SAT formulation enforces exactly-one, room/teacher/student conflicts, availability,
types/capacity, distinct section days and travel. It uses the immutable original movement reference.
No ProblemView.central is called by B1–B3; a regression test makes that call fail if attempted.
Each transaction binds revision, state/hard-data SHA256, coalition members, exact owner candidate
hashes, full changes, per-owner utility, required approvals, priority impacts and solver provenance.
prepare validates all conditions, consent accumulates explicit actor decisions, commit repeats checks
under the same lock and persists before exposing the new revision. Any rejection leaves every change
uncommitted. A counteroffer is a different complete verified alternative, never a partial trade.

Priorities are lexicographic disruption costs and progressive locks. Moving a protected higher
priority requires explicit configured permission and the affected owner's priority consent; a model
cannot grant it. Default deny is tested end-to-end. External unrelated conflicts do not make a
selected repair mathematically infeasible, and scoped INFEASIBLE never proves the whole campus impossible.

STRICT commits only a strict conflict-key subset. IMPROVING requires fewer global hard-conflict
keys, permitting replacement in an atomic DRAFT. No neutral/worse public commit is accepted.
Integer progress is bounded below by0: at most the initial violation count successful commits.
Independent finite limits also bound calls, stages, rounds, neighborhoods and repeated states.
A nonzero-conflict snapshot remains DRAFT. Only complete, globally valid output is COMMITTED.
''')
    write('strategic-agent-protocol.md',f'''# Strategic agent protocol

Prompt version: {PROMPT_VERSION}

```
{SYSTEM_PROMPT}
```

Action union: INSPECT_CONFLICT, REQUEST_BLOCKERS, REQUEST_LOCAL_OPTIONS, REQUEST_COALITION,
REQUEST_COALITION_SOLVE, PROPOSE_CONDITIONAL_TRADE, COUNTER_PROPOSAL, REQUEST_PRIORITY_EXCEPTION,
ACCEPT_PROPOSAL, REJECT_PROPOSAL, REQUEST_ESCALATION. Unknown fields/actions/IDs, foreign local scopes,
stale revisions, partial offers and exhausted budgets are rejected. Not every action is available in
every state. There is no filesystem/shell/unrestricted Python tool. Tools return independent/solver
verification labels or explicitly estimated/unknown/inconclusive scoped results.

Actual live model decisions select an offered strategic action ID and short rationale; they do not
manufacture action parameters or assignments. A blocker request causes bounded deterministic scope
expansion and another owner authorization step. The solver produces the trade; independent local
agent review supplies consent. The current local experiment did not ask an LLM to interpret the
entire blocker graph or override a rejecting owner. Counteroffers are structured verified alternatives.

Each owner maintains separate schedule, reference, assigned identities, preferences, goals, history,
offers/refusals and conditional commitments. Utility is inspectable local moved P/PV/V, preferences
and travel, not a fabricated LLM value. Read-only shared projections and final global validation remain.
One admissible or preference-equivalent choice is gated deterministically. No LLM is called to add
an explanation with no strategic ambiguity. B3 mock outcomes are distinct from live Qwen evidence.
Communication v2 is a separate sidecar; v1 Envelope and historical logs remain readable.
''')
    write('optimization-findings.md','''# Optimization findings

The original deadlock was partly a scope problem: an owner-wide model with unrelated locked
invalid events can be infeasible while a small repair is useful. B1 isolates the mutable neighborhood,
fixes external events and permits independent progress. Coalition benefits must be assessed on the
separate blocked-chain cases; they are not needed for the original 15→0 result.

Placement caching is keyed by complete semantic catalog version. Result caching additionally binds
state/reference/revision, members, mutable events, protection and solver settings. Proposal memory
prevents unchanged-state repeats, so result-cache hit counts can remain zero even when useful.
Hints are advisory. No persistent solver state, cloned incremental constraint engine or objective
solution enumeration is claimed. Alternatives use bounded fresh models and no-goods; duplicate
patch hashes are eliminated. INFEASIBLE after a no-good may mean no further alternative, not no
first solution. Logs preserve each native phase; feasible does not mean lexicographically optimal.

ablation-results.csv/json varies one factor against each declared case reference: coalition size,
dependency depth, candidate budget, cache, hints, STRICT/IMPROVING, priority approval and stage time.
The two B3 mock gate trials measure gating; changing the gate in deterministic B2 is an intentionally
uninformative control. Short stage budgets can yield SOLVER_UNKNOWN and must not become proofs.
Report all observations and distributions, not best-only runtime. Status/call-count differences are
more robust than small desktop timing differences; no statistical speedup claim is made.
''')
    write('development-findings.md','''# Development findings and retained failures

- Initial suite: 76 CampusFlow +34 portable passed. Early targeted tests exposed an invalid test
  construction using an unknown room before utility computation, and a replacement-policy fixture
  that reused the same availability conflict key. Both fixtures were corrected to test the intended
  validator behavior; final targeted logs record the executed results.
- Original deadlock reached0 without joint owners; B1 is the required ablation and prevents
  falsely crediting coalitions for all improvements. B0 K=2 and historical K=3 differ measurably;
  both controls/results are retained with exact configuration.
- Initial Qwen in-memory usage logs shared a list across runs. During correction the first original
  usage details were lost; development-local-qwen-results.json records them as unknown. Its real
  successful schedule/actions remain evidence, but no token counts were invented. Corrected final
  second paired local runs have independent response/usage slices; both pairs are retained.
- The first two local pairs used the whole small toy instance. A final padded pair includes five
  unrelated owners/ten fixed events and proves the accepted scope is partial. Earlier unpadded
  outputs remain separately labeled, not presented as restricted decentralized success. Actual
  local requests across all three pairs total six; the original campus B3 request count is zero.
- Scaling-factor reporting initially overwrote the run path with the dataset path. The pointer was
  corrected using the existing immutable run ID; assignments/results were not changed.
- During matrix execution, instrumentation, extra error guards and tests were completed. The main
  matrix uses the already-loaded core; later traces distinguish no-good exhaustion from first-solve
  infeasibility. Solver constraints, requested scopes and input assignments were not altered by those
  reporting corrections. Final source/regression checks are packaged separately.
- Final status-aware escalation now skips widening a timed-out UNKNOWN component and tries other
  components; scoped INFEASIBLE instead triggers blocker expansion. Paired reference/short-budget
  follow-ups are appended under explicit status-aware variant names; original observations remain.
- No cloud retries, provider switches, model downloads or central rescue were used. Failed and
  inconclusive runs remain in the CSV/JSON and full audit. B4 alone uses the full central model.
''')
    write('limitations.md','''# Limitations

This is bounded cooperative partial centralization with owner consent, not a complete distributed
DCOP algorithm or a privacy/security isolation boundary between OS processes. Catalogs are shared;
LLM contexts are minimal and separate. The coalition service delegates joint subproblems explicitly.
No global convergence guarantee, global optimality proof from coalition failure or D-LNS bound guarantee.
IMPROVING is implemented/tested but the hard-feasible coalition generator normally yields STRICT
improvements already. Local consent may additionally reject a replacement affecting that owner.
Neutral/worse commits are forbidden; beneficial paths outside one bounded transaction can remain unresolved.

Only local qwen3.5:9b was tested for live strategy. B5 cloud heterogeneity is optional and not run.
Model choices affect scope on a constructed chain; no broad LLM advantage is established. Owner
accept/reject remains deterministic in the current live integration; structured bargaining is bounded,
not open-ended natural-language negotiation. No model changes hard rules, utility or approvals.

Development chain cases were used to build/test the algorithm and are labeled overlap. Frozen new
scaling seeds and the old untouched final suite are separately marked. The generated scaling data
is simpler than a university timetable and grows mainly events/agents/resource sharing; it is not ITC.
Some factor labels denote requested generation settings; actual room utilization and teacher sharing
are recorded. Repeated samples are small. Host background load was not experimentally controlled;
CPU-heavy development runs sometimes overlapped. Timing is descriptive, without statistical superiority.
API billing, electricity/hardware cost and user time savings were not measured.
''')
    write('next-steps.md','''# Reproduction and next steps

In the existing checkout:
```bash
cd /Users/xmatonoh/campusflow-v2
source .venv/bin/activate
python -m campusflow negotiate --method B2 --initial report-evidence-phase3/original-initial.json --config config/phase3.toml
python -m campusflow negotiate --method B0 --initial report-evidence-phase3/original-initial.json --config config/phase3.toml
python -m campusflow negotiate --method B4 --initial report-evidence-phase3/original-initial.json --config config/phase3.toml
pytest -q tests integrations/llm_http_templates/tests
```

Portable archive reproduction (after unzip, from report-evidence-phase3/reproduction):
```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e integrations/llm_http_templates
python -m pip install -e '.[dev]'
python -m campusflow validate-data
python -m campusflow negotiate --method B2 --initial ../original-initial.json --config config/phase3.toml --output ../../phase3-reproduction-runs
```
Synthetic inputs are saved as datasets/*/campus.json, initial.json, and validated witness.json.
Use benchmark.phase3_synthetic.deserialize(json.load(...)) and benchmark.phase3.execute to rerun
them without canonical count restrictions. Configurations and seeds are in each metadata/manifest.
The CLI also supports --data-json datasets/.../campus.json as an explicit separate synthetic profile.
tools/phase3_evidence.py exposes matrix, ablations, controls, scaling and package stages. Matrix
uses the existing checkout's preserved inputs. Avoid overwriting frozen evidence during reproduction.

Local strategy requires the already installed qwen3.5:9b and a running loopback Ollama; no pull.
CLI --method B3 --strategy ollama --config config/phase3-local.toml uses real local strategy, which
can legitimately make zero calls when gated. --strategy mock is a separate scripted experiment.
No cloud configuration is silently selected. Recheck eligibility/cumulative history before any future B5.

Next research: harder heldout dependencies and real university data under a separate profile;
measure hints/cache with controlled CPU load; evaluate alternate scoped strategies and negotiated
utility tradeoffs under fixed request/solver budgets; retain full negative/UNKNOWN evidence.
''')
    baseline=ROOT/'baseline.md'
    text=baseline.read_text().split('\n## Reproduced measurements')[0]
    b=read(ROOT/'baseline-results.json')['rows']
    baseline.write_text(text+'\n## Reproduced measurements\n\n'+'\n'.join(f"- {r['mode']}: {r['status']}, {r['initial_conflicts']} → {r['final_conflicts']}, {r['elapsed_s']:.3f}s, moved vector {r['score'][:3]}." for r in b)+'\n\nNew common matrix changes K from3 to2 and max rounds6 to20 explicitly; see configurations.\n')
    ablation_table=['| Case | Factor | n | Outcomes | Median seconds | Solver operations |','|---|---|---:|---|---:|---|']
    for case in ['original','chain-5']:
        for factor in sorted({r['variant'] for r in ablations if r['case']==case}):
            rs=[r for r in ablations if r['case']==case and r['variant']==factor]
            ablation_table.append(f"| {case} | {factor} | {len(rs)} | {dict(Counter(r['status'] for r in rs))} | {statistics.median(r['elapsed_s'] for r in rs):.4f} | {[r['solver_calls'] for r in rs]} |")
    write('ablation-analysis.md','\n'.join(ablation_table)+'\n\nHints/cache did not consistently improve these small examples. The original case uses18 selected solve operations versus37 legacy owner-wide operations at K=2; native CP-SAT phase counts are separate. Coalition/dependency restrictions fail on the constructed chain. STRICT/IMPROVING did not differ on these hard-feasible generated patches. Short time budgets can remain inconclusive. No timing significance claim.\n')
    model=read(ROOT/'local-qwen-results.json');controls=read(ROOT/'strategic-controls.json')
    assert len({r['dataset_hash'] for r in [*model,*controls]})==1
    assert len({r['initial_hash'] for r in [*model,*controls]})==1
    comparison=['| Strategy | Solver operation budget | Result | Runtime s | Model calls | Input/output tokens |','|---|---:|---|---:|---:|---|']
    for r in controls:
        comparison.append(f"| B2 deterministic | {r['solver_operation_budget']} | {r['status']} | {r['elapsed_s']:.3f} | 0 | — |")
    for r in model:
        comparison.append(f"| B3 local Qwen | 5 | {r['status']} | {r['elapsed_s']:.3f} | {r['calls']} | {r['llm_input_tokens']}/{r['llm_output_tokens']} |")
    write('strategic-comparison.md','\n'.join(comparison)+'''\n\nIdentical saved 10-agent/20-event input, five coalition owners, ten unrelated fixed events.
The strategy request changed the permitted search scope; it saved one selected solve operation
under a tight operation cap. This does not imply a time benefit: local inference is much slower
than permitting the extra deterministic operation in this small example. The original campus
had zero actual LLM requests under gating. Earlier unpadded toy pairs are development evidence.
''')


def source_files(root):
    for p in sorted(root.rglob('*')):
        if not p.is_file(): continue
        if p.is_symlink(): raise ValueError('archive symlink forbidden')
        if any(x in ['.venv','__pycache__','.pytest_cache','build','dist'] or x.endswith('.egg-info') for x in p.relative_to(root).parts): continue
        if p.name=='.env' or p.name=='authorization.local.json' or p.suffix in ['.pyc','.lock','.zip','.gguf','.safetensors']: continue
        yield p


def package():
    preservation=preserve();rows=all_rows();verification=revalidate(rows);dist=distributions(read(ROOT/'benchmark-results.json')['rows'])
    artifacts(rows);documentation(rows,verification,dist)
    environment={'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat(),'python':platform.python_version(),'platform':platform.platform(),
        'versions':{p:importlib.metadata.version(p) for p in ['ortools','pydantic','httpx','pytest','llm-http-templates']},'git_commit':None,'git_reason':'no Git repository','cloud_inference_requests':0}
    atomic_json(ROOT/'environment.json',environment);atomic_json(ROOT/'preservation-verification.json',preservation)
    reproduction=ROOT/'reproduction';reproduction.mkdir(exist_ok=True)
    for name in ['src','tests','config','tools','data','docs','integrations/llm_http_templates']:
        for p in source_files(PROJECT/name):
            target=reproduction/p.relative_to(PROJECT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
    for name in ['README.md','pyproject.toml','requirements-lock.txt','.env.example','.gitignore','final.md','planner-prompt.md','buildings.md','subject-sets.md']:
        shutil.copy2(PROJECT/name,reproduction/name)
    atomic_json(ROOT/'source-manifest.json',{str(p.relative_to(reproduction)):sha(p) for p in source_files(reproduction)})
    files=list(source_files(ROOT));findings=scan_files([(str(p.relative_to(ROOT)),p.read_bytes()) for p in files])
    atomic_json(ROOT/'secret-scan.json',{'passed':not findings,'findings':findings,'method':'exact local private credentials/account values + key/auth/credential-URL patterns; ZIP members rescanned'})
    if findings: raise ValueError('secret scan failed; archive not created')
    files=[p for p in source_files(ROOT) if p.name!='file-manifest.json']
    atomic_json(ROOT/'file-manifest.json',{'files':[{'path':str(p.relative_to(ROOT)),'sha256':sha(p),'bytes':p.stat().st_size} for p in files]})
    files.append(ROOT/'file-manifest.json');output=PROJECT/'campusflow-report-evidence-phase3.zip';temp=output.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
            for p in files: z.write(p,'report-evidence-phase3/'+str(p.relative_to(ROOT)))
        with zipfile.ZipFile(temp) as z:
            assert z.testzip() is None
            assert not scan_files([(n,z.read(n)) for n in z.namelist()])
        temp.replace(output)
    finally: temp.unlink(missing_ok=True)
    assert preserve()==preservation
    atomic_json(PROJECT/'delivery-manifest-phase3.json',{'archive':output.name,'sha256':sha(output),'bytes':output.stat().st_size,'crc_valid':True,'secret_scan_passed':True,'verification':verification,'preservation':preservation})
    print(json.dumps({'archive':str(output),'bytes':output.stat().st_size,'validated_committed':verification['committed_count'],'preserved':True},indent=2))

if __name__=='__main__': package()
