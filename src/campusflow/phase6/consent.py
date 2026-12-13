"""Shared immutable repair policy and exact final-state consent diagnostics."""
from collections import Counter
import time

from campusflow.domain.views import ProblemView
from campusflow.phase4.utility import Utilities
from campusflow.solver.cp_sat import Limits, candidates, solve
from campusflow.validation.validator import validate_complete


class Consent:
    def __init__(self, case, config):
        self.case = case
        self.utility = Utilities(case.campus, case.profiles, case.initial)
        self.terms = getattr(case,'terms',{})
        self.ceilings = {a:self.terms[a].max_concession if a in self.terms else p.concession_budget
                         for a,p in case.profiles.items()}
        self.protected = frozenset(e for e,a in self.utility.owner.items()
                                   if case.campus.priority(e)==case.profiles[a].must_not_move_priority)
        self.mutable = frozenset(getattr(case,'mutable',case.campus.events))
        self.exceptions = config.priority_exceptions and case.controls.allow_priority_exception
        if not self.exceptions:
            self.mutable -= self.protected
        self.protective = config.consent=='protective'

    def assess(self, schedule):
        impact = self.utility.evaluate(schedule)
        costs = {a:max(0,i.soft_cost-self.utility.start['local'][a].soft_cost) for a,i in impact['local'].items()}
        if self.terms:
            moves = Counter()
            for item in schedule:
                a = self.utility.owner[item.event_id]
                if a in self.terms and item!=self.utility.reference[item.event_id]:
                    moves[a] += self.terms[a].move_cost(item)
            costs.update({a:moves[a] for a in self.terms})
        return impact,costs

    def allows(self, agent, cost):
        return not self.protective or cost<=self.ceilings[agent]

    def constrain(self, model, choices, literals, slots):
        campus = self.case.campus
        attached = {a:{e for e,ps in self.utility.parties.items() if a in ps} for a in campus.agents}
        for agent,profile in self.case.profiles.items():
            cap=self.ceilings[agent]
            if agent in self.terms:
                term=self.terms[agent]
                model.add(sum(term.move_cost(p)*v for e in choices if self.utility.owner[e]==agent
                              for p,v in zip(choices[e],literals[e]) if p!=self.utility.reference[e])<=cap)
                continue
            cost = sum(sum(self.utility.preference(p,agent))*v for e in attached[agent]
                       for p,v in zip(choices[e],literals[e]))
            weight = profile.soft.gap_penalty
            if weight:
                members=[s for s in campus.students.values() if s.group_id==campus.agents[agent].group_id]
                signatures=Counter(tuple(sorted(s.enrolled_section_ids)) for s in members)
                group_gaps=[]
                periods=range(len(campus.calendar.periods))
                for i,(signature,multiplicity) in enumerate(sorted(signatures.items())):
                    events=[e for e in choices if campus.events[e].section_id in signature]
                    for day in campus.calendar.days:
                        occupied=[sum(slots.get((e,day,p),0) for e in events) for p in periods]
                        for p in periods[1:-1]:
                            left=model.new_bool_var(f'left:{agent}:{i}:{day}:{p}')
                            right=model.new_bool_var(f'right:{agent}:{i}:{day}:{p}')
                            for side,segment in ((left,occupied[:p]),(right,occupied[p+1:])):
                                model.add(sum(segment)>=side)
                                model.add(sum(segment)<=len(segment)*side)
                            gap=model.new_bool_var(f'gap:{agent}:{i}:{day}:{p}')
                            model.add(gap>=left+right-occupied[p]-1)
                            group_gaps.append(multiplicity*gap)
                average=model.new_int_var(0,len(campus.calendar.days)*len(periods),f'avg:{agent}')
                model.add(sum(group_gaps)<=max(1,len(members))*average)
                cost += weight*average
            model.add(cost<=self.utility.start['local'][agent].soft_cost+cap)


def diagnose(case, config, seconds=18):
    """C1 reads only the initial draft; no reference witness guides CP-SAT."""
    start=time.monotonic()
    c=case.campus
    rules=Consent(case,config)
    domains={e:candidates(c,e) for e in sorted(c.events)}
    empty=[e for e,values in domains.items() if not values]
    locked=tuple(a for a in case.initial if a.event_id not in rules.mutable)
    row={'scenario':case.scenario_id,'immutable':len(locked),'zero_domain_events':empty,
         'reachability':'NOT_PROVEN_BY_STATIC_MODEL','ceilings':rules.ceilings,'certificate':None,
         'solver_operations':0,'phases':[],'seconds_cap':seconds}
    if empty:
        return {**row,'status':'STRUCTURAL_INFEASIBLE','solver_status':'ZERO_DOMAIN','wall_s':time.monotonic()-start}
    result=solve(ProblemView.central(c),locks=locked,limits=Limits(start+seconds,case.seed,1),
                 placement_catalog=domains,hints=case.initial,phase_log=row['phases'],
                 optimize_travel=False,static_constraints=rules.constrain,feasibility_only=True)
    row.update(solver_status=result.status,solver_operations=1,wall_s=time.monotonic()-start)
    if result.assignments:
        checked=validate_complete(c,result.assignments)
        _,costs=rules.assess(result.assignments)
        assert checked.valid and set(locked)<=set(result.assignments)
        assert all(rules.allows(a,v) for a,v in costs.items()),(case.scenario_id,costs)
        row.update(status='STATIC_CONSENT_FEASIBLE',witness=[a.model_dump() for a in result.assignments],
                   concessions=costs,independent_valid=True)
    else:
        row['status']='STATIC_CONSENT_INFEASIBLE' if result.status=='INFEASIBLE' else 'UNKNOWN'
    return row
