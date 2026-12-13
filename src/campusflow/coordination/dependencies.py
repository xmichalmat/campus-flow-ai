"""Sparse reservation graph; explanations come from the independent domain validator."""
from collections import defaultdict,Counter
from dataclasses import dataclass,asdict
import hashlib,json
from campusflow.solver.cp_sat import candidates
from campusflow.validation.validator import validate_partial,validate_complete
from .negotiation import components


def campus_hash(c):
    data={k:{i:v.model_dump() for i,v in sorted(getattr(c,k).items())} for k in ['buildings','rooms','agents','courses','teachers','students','sections','events']}
    data['calendar']=c.calendar.model_dump()
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

def state_hash(assignments):
    return hashlib.sha256(json.dumps([a.model_dump() for a in sorted(assignments,key=lambda a:a.event_id)],sort_keys=True).encode()).hexdigest()


class PlacementCache:
    def __init__(self,enabled=True): self.enabled=enabled;self.data={};self.hits=0;self.misses=0
    def get(self,c,event,version=None):
        key=(version or campus_hash(c),event)
        if self.enabled and key in self.data:
            self.hits+=1;return self.data[key]
        self.misses+=1;result=candidates(c,event)
        if self.enabled: self.data[key]=result
        return result


@dataclass(frozen=True)
class ConflictComponent:
    component_id:str
    event_ids:tuple
    owner_ids:tuple
    conflict_keys:tuple

@dataclass(frozen=True)
class PlacementBlocker:
    placement:object
    event_ids:tuple
    owner_ids:tuple
    kinds:tuple
    resources:tuple
    relaxation_may_enable:bool
    label:str='independently_validated'

@dataclass(frozen=True)
class BlockingDependency:
    event_id:str
    blocking_event_id:str
    owner_id:str
    kind:str

@dataclass(frozen=True)
class NegotiationCoalition:
    member_ids:tuple
    mutable_events:tuple
    depth:int
    reasons:tuple


class DependencyGraph:
    def __init__(self,c,current,cache=None):
        self.c=c;self.current=tuple(current);self.cache=cache or PlacementCache();self.version=campus_hash(c)
        self.by_id={a.event_id:a for a in current};self.index=defaultdict(set);self.nodes={};self.edges=[]
        for e,a in self.by_id.items():
            co=c.course(e);owner=co.owner_agent_id
            resources=[('owner',owner),('room',a.room_id),('teacher',co.teacher_id),('slot',f'{a.day}:{a.period}'),('equipment',co.room_type)]
            groups=c.sections[c.events[e].section_id].group_ids
            resources.extend(('group',g) for g in groups)
            self.nodes['event:'+e]={'kind':'event','owner':owner}
            for kind,r in resources:
                node=kind+':'+r;self.nodes[node]={'kind':kind};self.edges.append(('event:'+e,node,'ownership' if kind=='owner' else 'resource_contention'))
            self.index['room',a.room_id,a.day,a.period].add(e)
            self.index['teacher',co.teacher_id,a.day].add(e)
            self.index['section',c.events[e].section_id,a.day].add(e)
            for s in c.students_for(e): self.index['student',s,a.day].add(e)
        self.check=validate_complete(c,current)
        self.explanation_cache={}
        self.dependencies=set()
        for v in self.check.conflicts:
            for a in v.event_ids:
                for b in v.event_ids:
                    if a<b: self.edges.append(('event:'+a,'event:'+b,'travel' if 'travel' in v.kind else 'direct_conflict'))

    def components(self):
        result=[]
        for es in components(self.check.conflicts):
            keys=tuple(str(v.key) for v in self.check.conflicts if set(v.event_ids)&es)
            result.append(ConflictComponent('component-'+hashlib.sha256('|'.join(sorted(es)).encode()).hexdigest()[:12],tuple(sorted(es)),tuple(sorted({self.c.course(e).owner_agent_id for e in es})),keys))
        return tuple(sorted(result,key=lambda x:x.event_ids))

    def blockers(self,a):
        c=self.c;e=a.event_id;co=c.course(e)
        relevant=set(self.index['room',a.room_id,a.day,a.period])|self.index['teacher',co.teacher_id,a.day]|self.index['section',c.events[e].section_id,a.day]
        for s in c.students_for(e): relevant.update(self.index['student',s,a.day])
        events=set();kinds=set();resources=set()
        for b in sorted(relevant-{e}):
            for v in validate_partial(c,(a,self.by_id[b]),expected={e,b}).conflicts:
                if e in v.event_ids:
                    events.add(b);kinds.add(v.kind);resources.update(v.resources)
                    self.dependencies.add(BlockingDependency(e,b,c.course(b).owner_agent_id,v.kind))
                    self.edges.append(('event:'+e,'event:'+b,'travel' if 'travel' in v.kind else 'candidate_blocking'))
        return PlacementBlocker(a,tuple(sorted(events)),tuple(sorted({c.course(x).owner_agent_id for x in events})),tuple(sorted(kinds)),tuple(sorted(resources)),bool(events))

    def explain(self,event,limit=32):
        if event not in self.c.events: raise ValueError('unknown event')
        placements=self.cache.get(self.c,event,self.version)
        if event not in self.explanation_cache:
            self.explanation_cache[event]=[self.blockers(a) for a in placements]
        explanations=self.explanation_cache[event]
        # Fewer blockers first, stable placements. Multiple blockers are preserved together.
        explanations.sort(key=lambda b:(len(b.event_ids),b.placement.day,b.placement.period,b.placement.room_id))
        return {'event_id':event,'compatible_placement_count':len(placements),
                'incompatible_reasons':['room_type/equipment','capacity','room/teacher/student availability'],
                'incompatible_rooms':[{'room_id':r.room_id,'reasons':(['equipment/room_type'] if r.room_type!=self.c.course(event).room_type else [])+
                    (['capacity'] if r.capacity<len(self.c.students_for(event)) else [])} for r in self.c.rooms.values()
                    if r.room_type!=self.c.course(event).room_type or r.capacity<len(self.c.students_for(event))],
                'teacher_unavailable_slots':[s.model_dump() for s in self.c.teachers[self.c.course(event).teacher_id].unavailable_slots],
                'placements':explanations[:limit],'truncated':len(explanations)>limit,
                'relaxation_note':'removing all listed reservations makes this placement pairwise feasible; replacements still need joint solve'}

    def expand(self,seed,max_agents=3,max_events=16,depth=2):
        scope=set(seed);members={self.c.course(e).owner_agent_id for e in scope};reasons=[]
        if len(members)>max_agents or len(scope)>max_events: return None
        reached=0
        for d in range(1,depth+1):
            counts=Counter()
            for e in sorted(scope):
                for b in self.explain(e,limit=16)['placements']:
                    for blocker in b.event_ids:
                        if blocker not in scope: counts[blocker]+=1
            added=False
            for e,count in sorted(counts.items(),key=lambda x:(-x[1],x[0])):
                owner=self.c.course(e).owner_agent_id
                if len(scope)>=max_events: break
                if owner not in members and len(members)>=max_agents: continue
                scope.add(e);members.add(owner);reasons.append((e,owner,f'blocks {count} candidate placements at dependency depth {d}'));added=True
            if not added: break
            reached=d
        return NegotiationCoalition(tuple(sorted(members)),tuple(sorted(scope)),reached,tuple(reasons))

    def as_dict(self):
        return {'nodes':self.nodes,'edges':sorted(set(self.edges)),'components':[asdict(c) for c in self.components()],
                'blocking_dependencies':[asdict(d) for d in sorted(self.dependencies,key=lambda d:(d.event_id,d.blocking_event_id,d.kind))]}
