"""Bounded public owner planning. Every state change uses the Phase 6.4 Board."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations
from time import monotonic

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Result, Terms, fixed_conflicts, solve_scope
from .quality import FairBoard

STOPS = {"CANCELLED","WALL_LIMIT","OPERATION_LIMIT","NATIVE_LIMIT"}
DENIALS = {"CONSENT_DENIED","SCOPE_DENIED"}
RECOVERABLE = {"INFEASIBLE","INDEPENDENT_REJECTION","RESOURCE_LIMIT","MODEL_BUILD_LIMIT","UNKNOWN"}


@dataclass(frozen=True)
class RecoveryLimits:
    owners: int = 3
    extras: int = 8
    attempts: int = 10
    native: int = 64

    def __post_init__(self):
        if not (1 <= self.owners <= 3 and 0 <= self.extras <= 8 and 0 <= self.attempts <= 16 and self.native >= 1):
            raise ValueError("invalid coalition limits")


class ScopedRun:
    def __init__(self, problem, board, agents, options, limits, cancelled, started):
        self.p, self.board, self.agents = problem, board, agents
        self.options, self.limits, self.cancelled = options, limits, cancelled
        self.started, self.deadline = started, started + options.seconds
        self.domains = Domains(problem,options.indexed)
        self.rows, self.seen = [], set()
        self.native = 0
        self.first_valid_s = 0. if board.quality else None

    def guard(self):
        if self.cancelled():
            return "CANCELLED"
        if monotonic() >= self.deadline:
            return "WALL_LIMIT"
        if len(self.rows) >= self.options.operations:
            return "OPERATION_LIMIT"
        if self.native >= self.limits.native:
            return "NATIVE_LIMIT"
        return None

    def attempt(self, actor, scope, *, stage, blockers=()):
        if stop := self.guard():
            return stop
        board, problem = self.board, self.p
        base = board.state
        scope = tuple(sorted(scope))
        identity = (board.revision,fingerprint(base),scope)
        if identity in self.seen:
            return "REPEATED_REQUEST"
        self.seen.add(identity)
        owners = {problem.facts[e].course.owner_agent_id for e in scope}
        row = {"stage":stage,"source":"DETERMINISTIC","actor":actor,"scope":list(scope),
               "base_hash":identity[1],"base_revision":board.revision,"scope_owners":sorted(owners),
               "blockers":list(blockers),"missing_before":len(problem.facts)-len(base),"native_calls":0}
        self.rows.append(row)
        consents = {a:self.agents[a].scope_consent(scope,board) for a in owners}
        row["scope_consents"] = {a:sorted(v) for a,v in consents.items()}
        if actor not in owners or any(e not in consents[problem.facts[e].course.owner_agent_id] for e in scope):
            row["transaction"] = "SCOPE_DENIED"
            return "SCOPE_DENIED"
        queue_result = solve_scope(problem,scope,(a for a in base if a.event_id not in scope),
            options=self.options,domains=self.domains,deadline=self.deadline,
            terms=Terms(max_mandatory_moves=0) if board.quality else Terms(),
            reference=base if board.quality else (),
            quality_target=measure(problem,base)["potential"] if board.quality else None,
            pareto=bool(board.quality and board.quality.mode=="pareto"),cancelled=self.cancelled)
        row.update(queue_result.metrics,solver_status=queue_result.status)
        self.native += queue_result.metrics.get("native_calls",0)
        if not queue_result.assignments:
            return queue_result.status
        if not board.quality and len(queue_result.assignments) <= len(base):
            row["transaction"] = "NO_PROGRESS"
            return "NO_PROGRESS"
        proposal = board.offer(actor,scope,queue_result.assignments)
        old = {a.event_id:a for a in base}
        changed = {a.event_id for a in proposal.assignments if old.get(a.event_id)!=a}
        required = board.affected(changed) | owners
        approvals = {a:self.agents[a].approve(proposal,board) for a in required}
        row["final_consents"] = {a:v is not None for a,v in sorted(approvals.items())}
        row["offer"] = proposal.offer_id
        status = board.commit(proposal,approvals,scoped_consents=consents,
                              cancelled=lambda:self.cancelled() or monotonic()>=self.deadline)
        row.update(transaction=status,last_hash=fingerprint(board.state),missing_after=len(problem.facts)-len(board.state))
        if status=="COMMITTED" and len(board.state)==len(problem.facts) and self.first_valid_s is None:
            self.first_valid_s = monotonic()-self.started
        return status

    def result(self,status):
        final = validate_schedule(self.p,self.board.state)
        metrics = {"operations":self.rows,"logical_requests":len(self.rows),"native_calls":self.native,
            "revisions":self.board.history,"first_valid_s":self.first_valid_s,
            "wall_s":monotonic()-self.started,"missing":list(final.missing)}
        if self.board.quality:
            metrics.update(effective_policy=asdict(self.board.quality) | {"effective_distinct":self.board.quality.distinct},
                           per_owner_caps=self.board.owner_limits, travel_harm=self.board.profile.travel_harm)
        return Result(status,self.board.state,metrics,final)


def dependencies(problem):
    by_person = defaultdict(set)
    by_room = defaultdict(set)
    by_section = defaultdict(set)
    for signature in problem.signatures:
        for e in signature:
            by_person[e].update(signature)
    for e,f in problem.facts.items():
        by_section[f.section.section_id].add(e)
        for room in f.section.allowed_room_ids:
            by_room[room].add(e)
    return by_person,by_room,by_section


def recovery_scopes(run, missing, indexes):
    """Prioritize realized collisions, then add a small set of possible bridges."""
    if not run.limits.extras or not run.limits.attempts:
        return
    p, board = run.p, run.board
    people, rooms, sections = indexes
    fixed = {a.event_id:a for a in board.state}
    forbidden = p.locks.keys() | board.protected | missing
    score = Counter()
    categories = defaultdict(set)
    for e in sorted(missing):
        if run.guard():
            return
        f = p.facts[e]
        available = run.domains.get(e)
        occupied_cells = {(a.room_id,a.day,a.period) for a in available}
        slots = {a.key for a in available}
        days = {a.day for a in available}
        room_peers = set().union(*(rooms[r] for r in f.section.allowed_room_ids))
        participant_peers = people[e]
        section_peers = sections[f.section.section_id] if f.course.distinct_days else set()
        for other in (room_peers|participant_peers|section_peers)-forbidden:
            previous = fixed.get(other)
            if previous is None and other in participant_peers:
                score[other] += 1
                categories[other].add("POTENTIAL_ATTENDANCE_BRIDGE")
            elif previous is not None:
                if other in room_peers and (previous.room_id,previous.day,previous.period) in occupied_cells:
                    score[other] += 3
                    categories[other].add("ROOM_SLOT")
                if other in participant_peers and previous.day in days:
                    score[other] += 6 if previous.key in slots else 2
                    categories[other].add("PARTICIPANT_OR_TRAVEL")
                if other in section_peers and previous.day in days:
                    score[other] += 4
                    categories[other].add("DISTINCT_DAY")
    ranked = sorted(score,key=lambda e:(-score[e],e))[:run.limits.extras]
    seeds = [(e,) for e in ranked[:4]]
    seeds.extend(tuple(ranked[:n]) for n in range(2,len(ranked)+1))
    seeds.extend(combinations(ranked,2))
    emitted = set()
    for additions in seeds:
        scope = tuple(sorted(missing|set(additions)))
        actors = {p.facts[e].course.owner_agent_id for e in scope}
        if scope in emitted or len(actors)>run.limits.owners:
            continue
        emitted.add(scope)
        yield scope,tuple({"event":e,"categories":sorted(categories[e])} for e in additions)
        if len(emitted)>=run.limits.attempts:
            break


def feasible(problem, *, mode, agents=None, options=Options(), recovery=RecoveryLimits(),
             protected=(), reverse=False, cancelled=lambda:False):
    start = monotonic()
    if agents is None or set(agents) != set(problem.by_owner):
        return Result("BLOCKED_CONSENT_POLICY")
    if mode=="fresh" and problem.locks:
        return Result("FRESH_BLOCKED_BY_LOCKS")
    if mode not in ("fresh","replan") or mode=="replan" and problem.existing is None:
        return Result("UNSUPPORTED_MODE_OR_MISSING_SCHEDULE")
    if fixed_conflicts(problem,problem.locks):
        return Result("LOCK_CONFLICT")
    board = Board(problem,tuple(problem.locks.values()),protected=protected)
    run = ScopedRun(problem,board,agents,options,recovery,cancelled,start)
    indexes = None
    first_failed = None
    status = "FEASIBLE"
    for actor in sorted(problem.by_owner,reverse=reverse):
        if status := run.guard():
            break
        missing = set(problem.by_owner[actor]) - {a.event_id for a in board.state}
        if not missing:
            continue
        status = run.attempt(actor,missing,stage="OWNER")
        if status in RECOVERABLE:
            first_failed = first_failed or actor
            if indexes is None:
                indexes = dependencies(problem)
            for scope, blockers in recovery_scopes(run,missing,indexes):
                status = run.attempt(actor,scope,stage="COALITION",blockers=blockers)
                if status in {"COMMITTED"} | STOPS | DENIALS:
                    break
        if status != "COMMITTED":
            if status in RECOVERABLE | {"REPEATED_REQUEST","NO_PROGRESS"}:
                status = run.guard() or "LOCAL_STAGNATION"
            break
        status = "FEASIBLE"
    final = run.result(status or "FEASIBLE")
    if final.valid and final.status not in {"CANCELLED"}:
        final.status = "FEASIBLE"
    final.metrics["first_failed_owner"] = first_failed
    return final


def optimize(problem, initial, *, agents=None, profile, options=Options(), protected=(), cancelled=lambda:False):
    start = monotonic()
    if not validate_schedule(problem,initial).valid:
        return Result("NO_VALID_START")
    if agents is None or set(agents) != set(problem.by_owner):
        return Result("BLOCKED_CONSENT_POLICY")
    board = FairBoard(problem,initial,profile,protected=protected)
    run = ScopedRun(problem,board,agents,options,RecoveryLimits(native=options.operations),cancelled,start)
    people,rooms,_ = dependencies(problem)
    status = None
    for actor, owned in problem.by_owner.items():
        own = set(owned) - (problem.locks.keys() | board.protected)
        for e in sorted(own):
            if status:=run.guard():
                break
            before = len(board.history)
            run.attempt(actor,{e},stage="QUALITY_LOCAL")
            if len(board.history)>before:
                continue
            nearby = people[e] | set().union(*(rooms[r] for r in problem.facts[e].section.allowed_room_ids))
            peers = nearby - (set(owned) | problem.locks.keys() | board.protected)
            for peer in sorted(peers,key=lambda x:(x not in people[e],x))[:3]:
                if status:=run.guard():
                    break
                if run.attempt(actor,{e,peer},stage="QUALITY_COALITION")=="COMMITTED":
                    break
        if status:
            break
    return run.result(status or "LOCAL_STAGNATION")
