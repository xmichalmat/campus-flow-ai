from threading import RLock
from campusflow.agents.messages import candidate_id
from campusflow.validation.validator import validate_complete

class Board:
    def __init__(self,campus,assignments,snapshot_path=None,*,acceptance_policy='STRICT'):
        if acceptance_policy not in ['STRICT','IMPROVING']: raise ValueError('unknown progress policy')
        self.campus=campus
        self.assignments=tuple(assignments)
        self.reference=tuple(assignments)
        self.revision=0
        self._lock=RLock()
        self._seen={}
        self.changes=[]
        self.snapshot_path=snapshot_path
        self.acceptance_policy=acceptance_policy
        self.prepared={}

    def simulate(self,candidates,consents=None,released=(),locked=()):
        c=self.campus
        state={a.event_id:a for a in self.assignments}
        if len(state)!=len(self.assignments) or set(state)!=set(c.events):
            return None,'incomplete or duplicate draft'
        touched=set()
        required=set()
        ids=[]
        for option in candidates:
            if option.base_revision!=self.revision: return None,'stale revision'
            if option.candidate_id!=candidate_id(option.owner_agent_id,option.base_revision,option.changes):
                return None,'invalid candidate hash'
            ids.append(option.candidate_id)
            required.add(option.owner_agent_id)
            for change in option.changes:
                old,new=change.old_assignment,change.new_assignment
                if new.event_id not in c.events: return None,'unknown event'
                if new.room_id not in c.rooms: return None,'unknown room'
                if new.day not in c.calendar.days or new.period not in range(len(c.calendar.periods)): return None,'invalid slot'
                if c.course(new.event_id).owner_agent_id!=option.owner_agent_id: return None,'foreign ownership'
                if new.event_id in touched: return None,'overlapping patches'
                if new.event_id in locked and new!=old: return None,'priority lock'
                if state.get(old.event_id)!=old: return None,'old assignment mismatch'
                touched.add(new.event_id)
                state[new.event_id]=new
                required.update(c.subscribers(new.event_id))
        if not set(released)<=touched: return None,'missing released replacement'
        if consents is not None and not required<=set(consents): return None,'missing explicit consent'
        trial=tuple(state[e] for e in sorted(state))
        before,after=validate_complete(c,self.assignments),validate_complete(c,trial)
        if not after.complete: return None,'incomplete result'
        if self.acceptance_policy=='STRICT' and not after.keys < before.keys: return None,'conflicts must strictly decrease without new violations'
        if self.acceptance_policy=='IMPROVING' and not len(after.keys)<len(before.keys): return None,'hard-conflict count must strictly decrease'
        return trial,''

    def commit(self,message_id,candidates,consents,released=(),locked=()):
        with self._lock:
            if message_id in self._seen: return self._seen[message_id]
            trial,reason=self.simulate(candidates,consents,released,locked)
            if trial is None:
                self._seen[message_id]=(False,reason)
                return False,reason
            change=dict(revision=self.revision+1,candidate_ids=[x.candidate_id for x in candidates],
                        changes=[ch.model_dump() for x in candidates for ch in x.changes])
            # Persist the full transaction before publishing its in-memory revision.
            # A failed atomic replacement leaves the previous revision untouched.
            if self.snapshot_path:
                from campusflow.audit import atomic_json
                atomic_json(self.snapshot_path,dict(revision=self.revision+1,transaction_id=message_id,
                    assignments=[a.model_dump() for a in trial],changes=[*self.changes,change],
                    accepted_message_ids=[*self._seen,message_id]))
            self.assignments=trial
            self.revision+=1
            self.changes.append(change)
            result=(True,'')
            self._seen[message_id]=result
            return result

    def prepare_transaction(self,tx,authorized_scopes,*,protected=(),priority_policy=False):
        from .transactions import valid_transaction_hash
        from .dependencies import state_hash,campus_hash
        with self._lock:
            if not valid_transaction_hash(tx): return False,'invalid transaction hash'
            if tx.base_revision!=self.revision: return False,'stale revision'
            if tx.preconditions!={'state_sha256':state_hash(self.assignments),'hard_constraints_sha256':campus_hash(self.campus)}: return False,'precondition changed'
            if any(a not in self.campus.agents for a in tx.coalition_members): return False,'unknown coalition member'
            if any(e not in self.campus.events for e in tx.affected_event_ids): return False,'unknown transaction event'
            events={ch.new_assignment.event_id for p in tx.candidates for ch in p.changes}
            if events!=set(tx.affected_event_ids): return False,'incomplete conditional trade'
            if set(tx.coalition_members)!=set(authorized_scopes): return False,'coalition scope authorization missing'
            if any(not set(es)<=set(self.campus.owned(aid)) for aid,es in authorized_scopes.items()): return False,'foreign authorized scope'
            for p in tx.candidates:
                if not {ch.new_assignment.event_id for ch in p.changes}<=set(authorized_scopes.get(p.owner_agent_id,())): return False,'unauthorized mutable event'
            required=set(tx.coalition_members)
            for e in events: required.update(self.campus.subscribers(e))
            if set(tx.required_approvals)!=required: return False,'approval set mismatch'
            exceptions=events&set(protected)
            if set(tx.priority_exception_events)!=exceptions: return False,'priority impact mismatch'
            if exceptions and not priority_policy: return False,'explicit priority permission required'
            trial,reason=self.simulate(tx.candidates,locked=set(protected)-exceptions)
            if trial is None: return False,reason
            from campusflow.validation.metrics import score
            effects={aid:score(self.campus,tuple(a for a in trial if a.event_id in self.campus.owned(aid)),self.reference) for aid in tx.coalition_members}
            if tx.per_agent_effects!=effects: return False,'utility impact mismatch'
            reduction=len(validate_complete(self.campus,self.assignments).keys)-len(validate_complete(self.campus,trial).keys)
            if reduction!=tx.expected_conflict_reduction: return False,'conflict reduction mismatch'
            if tx.transaction_id not in self.prepared:
                self.prepared[tx.transaction_id]={'transaction':tx,'scopes':authorized_scopes,'protected':tuple(protected),
                    'priority_policy':priority_policy,'consents':set(),'priority_consents':set(),'status':'PREPARED'}
            return True,''

    def consent_transaction(self,transaction_id,agent_id,accepted=True,approve_priority=False):
        with self._lock:
            entry=self.prepared.get(transaction_id)
            if not entry or entry['status']!='PREPARED': return False,'transaction not prepared'
            tx=entry['transaction']
            if tx.base_revision!=self.revision: return False,'stale revision'
            if agent_id not in tx.required_approvals: return False,'foreign consent'
            if not accepted:
                entry['status']='REJECTED';return False,'agent rejected conditional agreement'
            entry['consents'].add(agent_id)
            if approve_priority: entry['priority_consents'].add(agent_id)
            return True,''

    def commit_transaction(self,transaction_id):
        with self._lock:
            if transaction_id in self._seen: return self._seen[transaction_id]
            entry=self.prepared.get(transaction_id)
            if not entry or entry['status']!='PREPARED': return False,'transaction not prepared or rejected'
            tx=entry['transaction']
            ok,reason=self.prepare_transaction(tx,entry['scopes'],protected=entry['protected'],priority_policy=entry['priority_policy'])
            if not ok: return False,reason
            if not set(tx.required_approvals)<=entry['consents']: return False,'missing explicit consent'
            priority_owners={self.campus.course(e).owner_agent_id for e in tx.priority_exception_events}
            if not priority_owners<=entry['priority_consents']: return False,'priority owner approval missing'
            result=self.commit(transaction_id,tx.candidates,entry['consents'])
            if result[0]: entry['status']='COMMITTED'
            return result
