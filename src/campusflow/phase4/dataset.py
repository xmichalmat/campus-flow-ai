"""Strict scenario inputs. Only verify() reads feasibility witnesses."""
from dataclasses import dataclass, replace
from functools import cached_property
from hashlib import sha256
import json
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter
from campusflow.benchmark.phase3_synthetic import deserialize
from campusflow.domain.models import Assignment, Campus, Priority, RoomType, Slot, StrictModel
from campusflow.domain.loader import schedule
from campusflow.solver.cp_sat import candidates
from campusflow.validation.validator import validate_complete, validate_partial

ROOT = Path('experimental/phase4')
VERSION = 'campus-v4.0-experimental'
COUNTS = dict(agents=12, buildings=6, rooms=21, courses=50, teachers=27, students=120, sections=66, events=132)
PARTS = (*COUNTS, 'calendar')
CATALOG_FILES = {f'{k}.json' for k in PARTS} | {'campus.json', 'reference_schedule.json', 'negotiation_profiles.json'}


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Soft(StrictModel):
    preferred_buildings: tuple[str, ...]
    preferred_periods: tuple[int, ...]
    avoid_days: tuple[int, ...]
    gap_penalty: int = Field(ge=0, le=10)


class Profile(StrictModel):
    must_not_move_priority: Priority
    soft: Soft
    concession_budget: int = Field(ge=0, le=50)


class RoomClosure(Slot):
    type: Literal['room_unavailable']
    room_id: str


class TeacherClosure(Slot):
    type: Literal['teacher_unavailable']
    teacher_id: str


class RoomTypeClosure(StrictModel):
    type: Literal['room_type_unavailable_all_week']
    room_type: RoomType


class TeacherWeek(StrictModel):
    type: Literal['teacher_unavailable_all_week']
    teacher_id: str


HardChange = Annotated[RoomClosure | TeacherClosure | RoomTypeClosure | TeacherWeek, Field(discriminator='type')]


class BudgetVariants(StrictModel):
    solver_calls: tuple[int, ...]
    wall_seconds: tuple[int, ...]


class Controls(StrictModel):
    max_rounds: int = Field(ge=1, le=24)
    max_coalition_agents: int = Field(ge=1, le=6)
    max_mutable_events: int = Field(ge=1, le=28)
    initial_candidate_count: int = Field(ge=1, le=3)
    allow_priority_exception: bool
    require_owner_consent: Literal[True]
    require_subscriber_consent: Literal[True]
    enable_counteroffers: bool
    enable_conditional_transactions: bool
    disabled_paid_api: Literal[True]
    priority_exception_requires_explicit_approval: Literal[True] = True
    compare_fairness_penalty: tuple[int, ...] = ()
    two_independent_chains_requested: bool = False
    ablation_coalition_caps: tuple[int, ...] = ()
    inject_mock_invalid_llm_action: bool = False
    ablation_budgets: BudgetVariants | None = None
    inject_stale_second_offer: bool = False
    inject_mock_rejection_then_counteroffer: bool = False


class Injection(StrictModel):
    source_event: str
    target_event: str
    source_owner: str
    target_owner: str
    reason: str
    injected_slot: Slot
    room_id: str


class Calibration(StrictModel):
    initial_violations_count: int
    initial_violation_types: dict[str, int]
    owner_local_valid_before_hard_changes: bool
    feasibility_evidence: Literal['reference_witness_checked', 'witness_checked_after_change', 'structural_proof']
    expected_solution_status: Literal['COMMITTED', 'INFEASIBLE_PROVEN']
    reference_witness_file: str | None
    strict_local_validation_required: bool


class Scenario(StrictModel):
    schema_version: Literal['campusflow-phase4-scenario/1']
    scenario_id: str
    suite: Literal['dev', 'holdout']
    title: str
    category: str
    profile: Literal['campus-v4.0-experimental']
    seed: int = Field(ge=0, le=2147483647)
    base_campus_sha256: str
    baseline_reference_sha256: str
    description: str
    participants: tuple[str, ...]
    scenario_kind: Literal['cross_agent_drafts', 'dynamic_replanning', 'structural_infeasible']
    hard_changes: tuple[HardChange, ...]
    soft_preference_profile: Literal['../../campus-v4/negotiation_profiles.json']
    preference_focus: dict[str, Profile]
    negotiation_config: Controls
    initial_draft: tuple[Assignment, ...]
    committed_before_change: tuple[Assignment, ...] | None = None
    injected_conflicts: tuple[Injection, ...]
    calibration: Calibration
    expected_properties: tuple[str, ...]
    research_hypothesis: str
    research_note: str
    proof_of_infeasibility: dict | None


@dataclass(frozen=True)
class ExperimentInput:
    scenario_id: str
    seed: int
    campus: Campus
    initial: tuple[Assignment, ...]
    profiles: dict[str, Profile]
    controls: Controls
    scenario_sha: str
    campus_sha: str


class IndexedCampus(Campus):
    """Same immutable domain semantics with indexes for repeated solver/validator lookups."""

    @cached_property
    def enrollment(self):
        return MappingProxyType({
            event: super(IndexedCampus, self).students_for(event) for event in self.events
        })

    @cached_property
    def priorities(self):
        return MappingProxyType({
            event: super(IndexedCampus, self).priority(event) for event in self.events
        })

    def students_for(self, event_id):
        return self.enrollment[event_id]

    def priority(self, event_id):
        return self.priorities[event_id]


def _manifest_files(directory, entries, expected):
    require(len(entries) == len(expected) and {entry['file'] for entry in entries} == expected,
            'unexpected manifest file set')
    for entry in entries:
        require(digest(directory / entry['file']) == entry['sha256'],
                'file hash mismatch: ' + entry['file'])


def _profile_refs(campus, profiles):
    for agent, profile in profiles.items():
        soft = profile.soft
        require(agent in campus.agents and set(soft.preferred_buildings) <= campus.buildings.keys()
                and set(soft.preferred_periods) <= set(range(6))
                and set(soft.avoid_days) <= set(campus.calendar.days), 'invalid preference reference')


def load_profile(root=ROOT):
    directory = root / 'data/campus-v4'
    manifest = json.loads((directory / 'catalog_manifest.json').read_text())
    require(manifest['version'] == VERSION, 'unknown campus profile')
    # The reference certificate bytes are read only by the offline evaluator.
    runtime_files = CATALOG_FILES - {'reference_schedule.json'}
    require(len(manifest['files']) == len(CATALOG_FILES) and
            {e['file'] for e in manifest['files']} == CATALOG_FILES, 'invalid catalog manifest')
    _manifest_files(directory, [e for e in manifest['files'] if e['file'] in runtime_files], runtime_files)
    data = json.loads((directory / 'campus.json').read_text())
    require(set(data) == set(PARTS), 'unexpected campus catalog')
    for key in PARTS:
        require(data[key] == json.loads((directory / f'{key}.json').read_text()), 'catalog mismatch: ' + key)
    base = deserialize(data)
    c = IndexedCampus(**{key: MappingProxyType(dict(getattr(base, key))) for key in COUNTS},
                      calendar=base.calendar)
    require(all(len(getattr(c, name)) == count for name, count in COUNTS.items()), 'wrong catalog counts')
    require(len({a.group_id for a in c.agents.values()}) == 12
            and all(len(a.memberships) == len({m.course_id for m in a.memberships}) == 6 for a in c.agents.values())
            and all(len(s.enrolled_section_ids) == 6 for s in c.students.values()), 'invalid membership counts')
    require(all(sum(s.group_id == a.group_id for s in c.students.values()) == 10 for a in c.agents.values()),
            'invalid group population')
    inventory = {
        'COMPUTER': (7, 20, 20, 0, 0, False, 'SMART'),
        'BASIC': (7, 30, 0, 0, 0, False, 'WHITEBOARD'),
        'CHEMISTRY': (4, 10, 0, 10, 0, False, 'WHITEBOARD'),
        'ELECTRO': (3, 10, 10, 0, 10, True, 'SMART'),
    }
    for kind, (count, *traits) in inventory.items():
        rooms = [r for r in c.rooms.values() if r.room_type == kind]
        require(len(rooms) == count and all([r.capacity, *r.equipment.model_dump().values()] == traits
                                            for r in rooms), 'invalid room equipment/capacity')
    for b in c.buildings.values():
        require(b.travel_minutes[b.building_id] == 0 and all(
            c.buildings[o].travel_minutes[b.building_id] == n for o,n in b.travel_minutes.items()),
            'invalid travel matrix')
    for s in c.sections.values():
        require(len(s.group_ids) == len(set(s.group_ids)) and all(
            s.course_id in {m.course_id for m in a.memberships}
            for a in c.agents.values() if a.group_id in s.group_ids), 'invalid section membership')
    profiles = TypeAdapter(dict[str, Profile]).validate_json((directory / 'negotiation_profiles.json').read_bytes())
    require(profiles.keys() == c.agents.keys(), 'missing agent profile')
    _profile_refs(c, profiles)
    hashes = {entry['file']: entry['sha256'] for entry in manifest['files']}
    return c, profiles, hashes


def perturb(campus, changes):
    rooms, teachers = dict(campus.rooms), dict(campus.teachers)
    week = {Slot(day=d, period=p) for d in campus.calendar.days for p in range(len(campus.calendar.periods))}
    for change in changes:
        if isinstance(change, RoomTypeClosure):
            table, ids, slots = rooms, [r.room_id for r in rooms.values() if r.room_type == change.room_type], week
        elif isinstance(change, RoomClosure):
            table, ids, slots = rooms, [change.room_id], {Slot(day=change.day, period=change.period)}
        else:
            table, ids = teachers, [change.teacher_id]
            slots = week if isinstance(change, TeacherWeek) else {Slot(day=change.day, period=change.period)}
        require(bool(ids) and all(key in table for key in ids), 'unknown hard-change resource')
        for key in ids:
            unavailable = set(table[key].unavailable_slots) | slots
            table[key] = table[key].model_copy(update={'unavailable_slots': tuple(sorted(unavailable, key=lambda s: (s.day, s.period)))})
    return replace(campus, rooms=MappingProxyType(rooms), teachers=MappingProxyType(teachers))


def load_case(path, profile):
    campus, defaults, hashes = profile
    s = Scenario.model_validate_json(path.read_bytes())
    require(path.stem == s.scenario_id and path.parent.name == s.suite, 'scenario identity mismatch')
    require(s.base_campus_sha256 == hashes['campus.json'] and
            s.baseline_reference_sha256 == hashes['reference_schedule.json'], 'scenario catalog hash mismatch')
    require(set(s.participants) <= campus.agents.keys(), 'unknown scenario participant')
    for entry in s.injected_conflicts:
        for event, owner in [(entry.source_event, entry.source_owner), (entry.target_event, entry.target_owner)]:
            require(event in campus.events and campus.course(event).owner_agent_id == owner, 'invalid injected event owner')
        require(entry.room_id in campus.rooms, 'invalid injected room')
    _profile_refs(campus, s.preference_focus)
    initial = s.initial_draft
    require(len(initial) == len(campus.events) and {a.event_id for a in initial} == campus.events.keys()
            and all(a.room_id in campus.rooms for a in initial), 'invalid initial identities or rooms')
    if s.scenario_kind == 'dynamic_replanning':
        require(s.committed_before_change == initial and validate_complete(campus, initial).valid, 'invalid pre-change schedule')
    case = ExperimentInput(s.scenario_id, s.seed, perturb(campus, s.hard_changes), initial,
                           MappingProxyType({**defaults, **s.preference_focus}), s.negotiation_config,
                           digest(path), hashes['campus.json'])
    return case, s


def suite_paths(root, suite):
    require(suite in ('dev','holdout'),'unknown suite')
    directory = root / 'data/scenarios'
    path = directory / f'{suite}-manifest.json'
    data = json.loads(path.read_text())
    require(data['schema_version'] == 'campusflow-phase4-manifest/1' and data['suite'] == suite
            and data['frozen'] is (suite == 'holdout'), 'invalid scenario manifest')
    require(data['catalog_sha256'] == digest(root / 'data/campus-v4/campus.json'), 'suite catalog mismatch')
    identifiers = range(1,11) if suite == 'dev' else range(11,31)
    letter = 'D' if suite == 'dev' else 'H'
    expected = {f'CF4-{letter}{i:02}.json' for i in identifiers}
    _manifest_files(directory / suite, data['cases'], expected)
    return tuple(directory / suite / n for n in sorted(expected))


def verify_package_hashes(root):
    entries = [line.split('  ',1) for line in (root/'checksums.sha256').read_text().splitlines()]
    require(len(entries)==len({name for _,name in entries}),'duplicate package checksum')
    for expected,name in entries:
        path = root/name
        require(path.resolve().is_relative_to(root.resolve()) and digest(path)==expected,
                'package checksum mismatch: '+name)
    return len(entries)


def verify(root=ROOT):
    package_files = verify_package_hashes(root)
    profile = load_profile(root)
    campus, _, hashes = profile
    ref = root / 'data/campus-v4/reference_schedule.json'
    require(digest(ref) == hashes[ref.name] and validate_complete(campus, schedule(ref)).valid,
            'invalid evaluator reference')
    cases = []
    for suite in ['dev','holdout']:
        for path in suite_paths(root,suite):
            case, s = load_case(path,profile)
            initial = validate_complete(case.campus,case.initial)
            if s.calibration.strict_local_validation_required:
                for agent in campus.agents:
                    owned = set(campus.owned(agent))
                    require(validate_partial(campus,(a for a in case.initial if a.event_id in owned), owned).valid,
                            'invalid owner-local draft')
            witness = s.calibration.reference_witness_file
            if witness:
                target = (path.parent / witness).resolve()
                require(target == ref.resolve() or target == path.with_name(path.stem+'-witness.json').resolve(),
                        'invalid certificate path')
                require(validate_complete(case.campus,schedule(target)).valid, 'invalid scenario witness')
                proof = None
            else:
                proof = [e for e in campus.events if not candidates(case.campus,e)]
                require(bool(proof) and len(proof)==s.proof_of_infeasibility['required_event_count'], 'invalid structural proof')
            cases.append({'id':case.scenario_id,'sha256':case.scenario_sha,'witness_verified':bool(witness),
                          'zero_domain_events':proof,'initial_conflicts':len(initial.keys),
                          'supplied_conflicts':s.calibration.initial_violations_count,
                          'witness_sha256':digest(target) if witness else None})
    return {'profile':VERSION,'counts':COUNTS,'catalog_hashes':hashes,'reference_valid':True,'cases':cases,
            'package_files_verified':package_files,
            'manifests':{s:digest(root/f'data/scenarios/{s}-manifest.json') for s in ['dev','holdout']}}
