"""Independent advisory policy and bounded protected-reservation repair."""
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
import time
from typing import Literal

from pydantic import Field, TypeAdapter

from campusflow.audit import atomic_json
from campusflow.coordination.dependencies import state_hash
from campusflow.domain.models import StrictModel
from campusflow.phase5.proof import digest
from campusflow.phase6.runtime import Work

from .actions import Dispute, Search
from .runtime import TypedAutonomous

PRIORITY={'P':0,'PV':1,'V':2}


class Resolution(StrictModel):
    decision: Literal['RELEASE_A','RELEASE_B','REQUEST_DIAGNOSTIC','NO_AUTHORIZED_RELEASE','ESCALATE']
    evidence_ids: tuple[str,...] = Field(max_length=8)
    reason_codes: tuple[Literal['ACADEMIC_PRIORITY','EQUAL_PRIORITY','LOWER_IMPACT','SINGLE_ELIGIBLE',
                              'INSUFFICIENT_EVIDENCE','NO_SCOPE'],...] = Field(max_length=4)
    rationale: str = Field(max_length=180)

RESOLUTION = TypeAdapter(Resolution)


@dataclass
class Episode:
    key: str
    rounds: list = field(default_factory=list)
    signatures: set = field(default_factory=set)
    failures: int = 0
    state: str = 'OPEN'
    escalation: str | None = None

    def begin(self,signature,revision,events):
        if self.state=='ESCALATED' or self.failures>=5 or signature in self.signatures or (
                self.rounds and self.rounds[-1]['state'] in ('DECIDED','REPAIR_PENDING')):
            return None
        self.signatures.add(signature)
        self.state='DECIDED'
        n=len(self.rounds)+1
        self.rounds.append({'round':n,'signature':signature,'revision':revision,'events':events,'state':'DECIDED'})
        return n

    def pending(self,n):
        if self.rounds[-1]['round']!=n or self.state!='DECIDED':
            raise ValueError('round not ready')
        self.state='REPAIR_PENDING'
        self.rounds[-1]['state']=self.state

    def finish(self,n,success,outcome):
        if not self.rounds or self.rounds[-1]['round']!=n or self.state not in ('DECIDED','REPAIR_PENDING'):
            return False
        self.state='RESOLVED' if success else 'FAILED'
        self.rounds[-1].update(state=self.state,outcome=outcome)
        if not success:
            self.failures+=1
        if self.failures>=5:
            self.escalate('FIVE_UNSUCCESSFUL_OR_RECURRENT')
        return True

    def recur(self):
        if self.state!='RESOLVED':
            return False
        self.rounds[-1]['reopened']=True
        self.state='OPEN'
        self.failures+=1
        if self.failures>=5:
            self.escalate('FIVE_UNSUCCESSFUL_OR_RECURRENT')
        return True

    def escalate(self,reason):
        if not self.escalation:
            self.escalation=reason
        self.state='ESCALATED'


def subject_key(campus,events,kind):
    subjects=[campus.course(e).course_id for e in events]
    return '|'.join(sorted(subjects)) if len(subjects)==2 else f'{subjects[0]}|single:{kind}'


def conflict_pairs(g):
    grouped={}
    for v in g.graph.check.conflicts:
        es=tuple(sorted(e for e in v.event_ids if e in g.campus.events))
        for pair in combinations(es,2) if len(es)>1 else (es,) if es else ():
            s=subject_key(g.campus,pair,v.kind)
            grouped.setdefault((s,pair),set()).add(v.kind)
    return grouped


class ArbitrationAgent:
    """A distinct actor. Its inputs and output contain no Board or grant authority."""
    def __init__(self,inference=None,*,first_eligible=False):
        self.inference=inference
        self.first_eligible=first_eligible
        self.inbox=[]
        self.history=[]

    @staticmethod
    def deterministic(sides,possible,first_eligible):
        def order(s):
            sim=s.get('simulation') or {}
            impact=tuple(sim.get('moves',(0,0,0)))
            if first_eligible:
                return (-PRIORITY[s['priority']],s['event'])
            return (-PRIORITY[s['priority']],impact,sim.get('total_concessions',0),sim.get('disruption',0),
                    s['direct_students'],s['dependent_events'],s['event'])
        allowed=[s for s in sides if s['label'] in possible]
        return min(allowed,key=order)['label'] if allowed else None

    def decide(self,packet,possible,deadline):
        self.inbox.append(packet)
        best=self.deterministic(packet['sides'],possible,self.first_eligible)
        selection=best
        source='ARBITRATION_POLICY'
        error=None
        proposed=None
        if self.inference and len(possible)>1:
            raw,error=self.inference.request('ARBITRATOR',packet['case_id'],{**packet,'allowed_release_labels':sorted(possible)},
                deadline,'arbitration',schema=RESOLUTION,
                system=('Compare the anonymous scheduling sides using only supplied academic priorities, permissions and verified facts. '
                        'Choose a permitted RELEASE_A or RELEASE_B, or ESCALATE. Cite fact IDs. Return structured JSON only.'))
            if raw:
                proposed=raw.model_dump(mode='json')
                facts={s['fact_id'] for s in packet['sides']}|{s['simulation_id'] for s in packet['sides'] if s.get('simulation_id')}
                label=raw.decision.removeprefix('RELEASE_')
                same=len({s['priority'] for s in packet['sides']})==1
                codes=set(raw.reason_codes)
                factual=(not (('EQUAL_PRIORITY' in codes and not same) or ('ACADEMIC_PRIORITY' in codes and same))
                          and ('SINGLE_ELIGIBLE' not in codes or len(possible)==1)
                          and ('LOWER_IMPACT' not in codes or any(s.get('simulation') for s in packet['sides'])))
                if not raw.evidence_ids or not set(raw.evidence_ids)<=facts or not factual:
                    error='UNVERIFIED_FACT_REFERENCE'
                elif label in possible:
                    chosen=next(s for s in packet['sides'] if s['label']==label)
                    if chosen['fact_id'] in raw.evidence_ids:
                        selection=label
                    else:
                        error='MISSING_SELECTED_SIDE_EVIDENCE'
                elif raw.decision in ('ESCALATE','REQUEST_DIAGNOSTIC','NO_AUTHORIZED_RELEASE'):
                    selection=None
                else:
                    error='INELIGIBLE_RELEASE'
            if error:
                source='ARBITRATION_FALLBACK'
            else:
                source='MOCK' if self.inference.transport else 'LLM_LIVE'
        row={'case_id':packet['case_id'],'revision':packet['revision'],'source':source,'eligible':sorted(possible),
             'deterministic_label':best,'selected_label':selection,'model_decision':proposed,'error':error,'packet':packet}
        self.history.append(row)
        return selection,row


class ArbitrationRuntime(TypedAutonomous):
    def __init__(self,*args,arbitrator=None,diagnostics=False,reverse=False,enable=True,max_simulations=6,journal=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.arbitrator=arbitrator or ArbitrationAgent()
        self.diagnostics=diagnostics
        self.reverse=reverse
        self.enable=enable
        self.max_simulations=max_simulations
        self.simulations=0
        self.episodes={}
        self.dossiers=[]
        self.exhausted_scopes=set()
        self.run_key=f'{self.case.scenario_id}/{self.case.seed}'
        self.component_rounds=0
        self.journal=journal
        if journal is not None and journal.exists():
            raise ValueError('existing arbitration journal requires explicit handoff or a new run identity')

    def checkpoint(self):
        if self.journal:
            atomic_json(self.journal,{'run':self.run_key,'revision':self.gateway.board.revision,
                'state':state_hash(self.gateway.board.assignments),'rounds':self.component_rounds,
                'episodes':{k:{**vars(e),'signatures':sorted(e.signatures)} for k,e in self.episodes.items()}})

    def fact(self,e,label,kinds):
        g=self.gateway
        campus=g.campus
        course=campus.course(e)
        section=campus.sections[campus.events[e].section_id]
        owner=course.owner_agent_id
        dependent=[other for other in campus.events if other!=e and (
            campus.course(other).teacher_id==course.teacher_id or campus.students_for(e)&campus.students_for(other))]
        allowed=tuple(k for k in sorted(kinds) if g.lock_policy.permits(e,k))
        assignment=g.graph.by_id[e]
        return {'label':label,'fact_id':f'facts-{label}','event':e,'course':course.course_id,'section':section.section_id,
                'priority':campus.priority(e),'group_priorities':sorted(
                    m.priority for a in campus.agents.values() if a.group_id in section.group_ids
                    for m in a.memberships if m.course_id==course.course_id),
                'direct_students':len(campus.students_for(e)),'direct_teachers':1,'dependent_events':len(dependent),
                'credits_ects':None,'study_programs':None,'program_student_count':None,'program_teacher_count':None,
                'source':'validated_snapshot_and_synthetic_catalog','assignment':assignment.model_dump(),
                'locked':g.lock_policy.classes[e],'delegated_for':allowed,'consent_ceiling':g.rules.ceilings[owner],
                'verified_argument':'No authenticated optional owner statement supplied.',
                'room_type':course.room_type,'compatible_placements':len(g.cache.get(campus,e,g.graph.version)),
                'prior_relocations':sum(e in t['tx']['affected_event_ids'] for t in g.commits)}

    def dossier(self,episode,pair,kinds,reason,packet=None):
        episode.escalate(reason)
        g=self.gateway
        for grant in g.unlocks.grants.values():
            if grant.arbitration_case==episode.key:
                g.unlocks.retire(grant,'REVOKED_ESCALATION')
        if any(d['episode']==episode.key for d in self.dossiers):
            return
        self.dossiers.append({'episode':episode.key,'events':pair,'conflict_types':sorted(kinds),
             'state':'HUMAN_INTERVENTION_REQUIRED','reason':episode.escalation,'revision':g.board.revision,
             'attempts':len(episode.rounds),'failed_or_recurrent':episode.failures,'ledger':episode.rounds.copy(),
             'current_facts':packet['sides'] if packet else [self.fact(e,label,kinds) for label,e in zip('AB',pair)],
             'original_assignments':[a.model_dump() for a in self.case.initial if a.event_id in pair],
             'grants':[x for x in g.unlocks.log if x['arbitration_case']==episode.key],
             'decisions':[x for x in self.arbitrator.history if x['packet']['episode']==episode.key],
             'remaining_hard_conflicts':len(g.graph.check.keys),
             'requested_human_decision':'Review the policy and permissible alternatives at this exact revision.'})
        self.checkpoint()

    def packet(self,episode,pair,kinds):
        g=self.gateway
        order=tuple(reversed(pair)) if self.reverse else pair
        sides=[self.fact(e,label,kinds) for label,e in zip('AB',order)]
        releasable=set()
        for side in sides:
            d=g.lock_policy.delegations.get(side['event'])
            higher=any(PRIORITY[side['priority']]<PRIORITY[s['priority']] for s in sides)
            inverted=higher and d and d.allow_priority_inversion
            if (side['delegated_for'] and (not higher or inverted and self.diagnostics)
                    and (g.board.revision,episode.key,side['event']) not in self.exhausted_scopes):
                releasable.add(side['label'])
        packet={'episode':episode.key,'case_id':f'arb-{len(self.arbitrator.history)+1}','revision':g.board.revision,
                'sides':sides,'conflict_types':sorted(kinds),'prior_attempts':len(episode.rounds)}
        if self.diagnostics:
            for side in sides:
                if side['label'] not in releasable:
                    continue
                e=side['event']
                if self.simulations>=self.max_simulations:
                    continue
                self.simulations+=1
                actor=g.rules.utility.owner[e]
                s=g.search(actor,f'{packet["case_id"]}-sim-{side["label"]}',
                    Search(kind='REQUEST_LOCAL_OPTIONS',events=(e,)),simulation=True,simulate_scope=(e,))
                side.update(simulation=s,simulation_id=f'simulation-{side["label"]}')
                if not s.get('verified_candidate_hash') or s.get('consent_blockers'):
                    releasable.discard(side['label'])
            for side in sides:
                if any(PRIORITY[side['priority']]<PRIORITY[other['priority']] for other in sides):
                    lower=[other for other in sides if PRIORITY[other['priority']]>PRIORITY[side['priority']]]
                    if not (side.get('simulation',{}).get('verified_candidate_hash')
                            and lower and all(o.get('simulation',{}).get('status')=='INFEASIBLE' for o in lower)):
                        releasable.discard(side['label'])
        return packet,releasable

    def owner_round(self,owner,event):
        g=self.gateway
        revision=g.board.revision
        for a in self.agents.values():
            a.job=None
        self.agents[owner].job=Work((event,),(event,))
        for _ in range(24):
            worked=False
            for actor in self.agents.values():
                if self.used_steps>=self.max_steps or time.monotonic()>=self.deadline or self.abort:
                    return False
                msg=g.bus.deliver(actor.agent_id,revision)
                worked |= self.step(actor,msg) or msg is not None
                if g.board.revision!=revision:
                    return True
                owner_job=self.agents[owner].job
                if owner_job and owner_job.previous:
                    return False  # a veto finalizes this token; a new round requires a new token
            if not worked:
                break
        return False

    def run(self):
        status=super().run()
        if not self.enable or status=='COMMITTED' or self.abort:
            return status
        g=self.gateway
        self.refresh()
        while self.component_rounds<min(40,self.max_steps) and self.used_steps<self.max_steps:
            pairs=conflict_pairs(g)
            now=time.monotonic()
            if now>=self.deadline:
                for (key,pair),kinds in pairs.items():
                    if key in self.episodes:
                        self.dossier(self.episodes[key],pair,kinds,'BUDGET_EXHAUSTED')
                break
            progressed=False
            for (key,pair),kinds in sorted(pairs.items()):
                if not (any(g.lock_policy.classes[e]=='PROTECTED' for e in pair) or
                        all(g.lock_policy.classes[e]=='IMMUTABLE' for e in pair)):
                    continue
                episode=self.episodes.setdefault(key,Episode(f'{self.run_key}/{key}'))
                if episode.state=='RESOLVED':
                    episode.recur()
                if episode.state=='ESCALATED':
                    self.dossier(episode,pair,kinds,episode.escalation)
                    continue
                if len(g.solver_log)>=self.config.solver_operations:
                    self.dossier(episode,pair,kinds,'BUDGET_EXHAUSTED')
                    continue
                # A scheduling actor with standing in this verified conflict opens the request.
                requester=g.rules.utility.owner[pair[0]]
                requested=Dispute(kind='REQUEST_ARBITRATION',events=pair)
                self.actions.append({'action_id':f'arb-request-{len(self.actions)+1}','revision':g.board.revision,
                    'initiator_agent':requester,'parent_action_id':None,'source':'DETERMINISTIC',
                    'executed':requested.model_dump(mode='json'),'result':{'status':'ROUTED','episode':episode.key}})
                packet,allowed=self.packet(episode,pair,kinds)
                label,record=self.arbitrator.decide(packet,allowed,self.deadline)
                if label is None:
                    reason='NO_AUTHORIZED_RELEASE' if not any(s['delegated_for'] for s in packet['sides']) else 'NO_NEW_ADMISSIBLE_REPAIR'
                    self.dossier(episode,pair,kinds,reason,packet)
                    continue
                selected=next(s for s in packet['sides'] if s['label']==label)
                event=selected['event']
                denied=self.arb_exclusions(episode,event)
                signature=digest({'state':state_hash(g.board.assignments),'event':event,
                                  'exclusions':[[a.model_dump() for a in s] for s in denied]})
                n=episode.begin(signature,g.board.revision,pair)
                if n is None:
                    self.dossier(episode,pair,kinds,'NO_NEW_ADMISSIBLE_REPAIR',packet)
                    continue
                if self.deadline<=time.monotonic():
                    episode.finish(n,False,'DEADLINE_BEFORE_GRANT')
                    self.dossier(episode,pair,kinds,'BUDGET_EXHAUSTED',packet)
                    continue
                self.component_rounds+=1
                grant_id=g.unlocks.issue(episode.key,event,selected['delegated_for'][0],g.board.revision,self.deadline,n)
                record.update(issued_grant=grant_id,round=n)
                episode.pending(n)
                self.checkpoint()
                before=len(g.solver_log)
                succeeded=self.owner_round(g.rules.utility.owner[event],event)
                grant=g.unlocks.grants[grant_id]
                latest=g.solver_log[before:]
                if not succeeded:
                    g.unlocks.retire(grant,'REVOKED_FAILURE')
                    if grant.bound_offer:
                        option=g.options[grant.bound_offer]
                        denied.append(tuple(a for a in option.schedule if a.event_id==event))
                    else:
                        self.exhausted_scopes.add((g.board.revision,episode.key,event))
                self.refresh()
                remains=(key,pair) in conflict_pairs(g)
                outcome='COMMITTED' if succeeded else latest[-1]['status'] if latest else 'NO_SOLVER_REQUEST'
                if grant.bound_offer in g.rejected:
                    outcome='VETO'
                episode.finish(n,succeeded and not remains,outcome)
                self.checkpoint()
                if episode.state=='ESCALATED':
                    self.dossier(episode,pair,kinds,episode.escalation,packet)
                if g.graph.check.valid:
                    return 'COMMITTED'
                progressed=True
                break
            if not progressed or self.abort:
                break
        return self.abort or ('HUMAN_INTERVENTION_REQUIRED' if self.dossiers else status)

    def arb_exclusions(self,episode,event):
        return self.gateway.arb_forbidden.setdefault((episode.key,event),[])
