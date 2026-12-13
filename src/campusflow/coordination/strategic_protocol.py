"""Protocol v2 sidecar; v1 envelopes remain unchanged and readable."""
from typing import Literal
from campusflow.domain.models import StrictModel
from campusflow.agents.messages import Envelope

class StrategicEnvelope(StrictModel):
    schema_version:Literal['2']='2'
    run_id:str
    message_id:str
    correlation_id:str
    sender_id:str
    recipient_ids:tuple[str,...]
    round:int
    base_revision:int
    message_type:Literal['ACTION','TOOL_RESULT','COALITION_SCOPE','PREPARE','CONSENT','TRADE_REJECT','TRADE_COMMIT','ESCALATE']
    payload:dict

def read_envelope(data):
    model=Envelope if data.get('schema_version')=='1' else StrategicEnvelope
    return model.model_validate_json(__import__('json').dumps(data))


class ToolDispatcher:
    def __init__(self,c,board,agents,graph,solver,max_calls=100):
        self.c=c;self.board=board;self.agents=agents;self.graph=graph;self.solver=solver;self.max_calls=max_calls;self.calls=0;self.log=[]
        self.transactions={}

    def register_transaction(self,tx): self.transactions[tx.transaction_id]=tx

    def consume(self,agent_id,revision):
        if revision!=self.board.revision or agent_id not in self.agents: raise ValueError('invalid owner/revision')
        if self.calls>=self.max_calls: raise ValueError('tool budget exhausted')
        self.calls+=1;self.agents[agent_id].memory.requests+=1

    def get_owned_events(self,agent_id,revision):
        self.consume(agent_id,revision)
        return {'label':'independently_validated','events':[a.model_dump() for a in self.board.assignments if a.event_id in self.c.owned(agent_id)]}

    def get_agent_preferences(self,agent_id,revision):
        self.consume(agent_id,revision)
        return {'label':'estimated','preferences':self.agents[agent_id].preferences,'utility':self.agents[agent_id].utility(self.board.assignments,self.board.reference)}

    def estimate_move_impact(self,agent_id,revision,transaction_id):
        self.consume(agent_id,revision)
        tx=self.transactions.get(transaction_id)
        if tx is None or agent_id not in tx.required_approvals: raise ValueError('foreign/unknown transaction')
        trial,reason=self.board.simulate(tx.candidates)
        return {'label':'estimated','before':self.agents[agent_id].utility(self.board.assignments,self.board.reference),
            'after':self.agents[agent_id].utility(trial,self.board.reference) if trial else None,'admissible':trial is not None,'reason':reason}

    def dispatch(self,action,handlers=None):
        from campusflow.agents.strategic import ACTION_ADAPTER
        action=ACTION_ADAPTER.validate_python(action.model_dump() if hasattr(action,'model_dump') else action)
        if action.base_revision!=self.board.revision: raise ValueError('stale strategic action')
        if action.agent_id not in self.agents or not set(action.event_ids)<=set(self.c.events) or not set(action.target_agents)<=set(self.agents): raise ValueError('invalid strategic IDs')
        if not set(action.conflict_ids)<={str(v.key) for v in self.graph.check.conflicts}: raise ValueError('unknown strategic conflict ID')
        offered={p.candidate_id for t in self.transactions.values() for p in t.candidates}
        if not set(action.candidate_ids)<=offered: raise ValueError('unknown strategic candidate ID')
        # Foreign events may be requested through an owner, never modified by this dispatcher.
        if action.action_type=='REQUEST_LOCAL_OPTIONS' and any(self.c.course(e).owner_agent_id!=action.agent_id for e in action.event_ids): raise ValueError('foreign local scope')
        if action.action_type=='REQUEST_BLOCKERS' and any(self.c.course(e).owner_agent_id!=action.agent_id for e in action.event_ids): raise ValueError('foreign private blocker query')
        if self.calls>=self.max_calls: raise ValueError('tool budget exhausted')
        self.calls+=1;self.agents[action.agent_id].memory.requests+=1
        if action.action_type=='INSPECT_CONFLICT': result={'label':'independently_validated','components':[x.component_id for x in self.graph.components() if set(x.event_ids)&set(action.event_ids)]}
        elif action.action_type=='REQUEST_BLOCKERS': result={'label':'independently_validated','explanations':[self.graph.explain(e) for e in action.event_ids]}
        elif action.action_type=='REQUEST_COALITION':
            coalition=self.graph.expand(action.event_ids,self.solver.max_agents,self.solver.max_events)
            result={'label':'estimated','coalition':coalition,'requires_owner_authorization':True}
        elif action.action_type=='REQUEST_PRIORITY_EXCEPTION': result={'label':'unknown','permission_granted':False,'requires':'explicit configured policy and affected owner consent'}
        elif action.action_type in ['PROPOSE_CONDITIONAL_TRADE','COUNTER_PROPOSAL','ACCEPT_PROPOSAL','REJECT_PROPOSAL']:
            tx=self.transactions.get(action.transaction_id)
            if tx is None or action.agent_id not in tx.required_approvals: raise ValueError('unknown/foreign conditional offer')
            if set(action.candidate_ids) and set(action.candidate_ids)!={p.candidate_id for p in tx.candidates}: raise ValueError('partial conditional offer')
            if action.action_type in ['ACCEPT_PROPOSAL','REJECT_PROPOSAL']:
                accepted=action.action_type=='ACCEPT_PROPOSAL'
                ok,reason=self.board.consent_transaction(tx.transaction_id,action.agent_id,accepted)
                result={'label':'independently_validated','accepted':ok,'reason':reason}
            else:
                trial,reason=self.board.simulate(tx.candidates)
                result={'label':'independently_validated','admissible':trial is not None,'reason':reason,'transaction_id':tx.transaction_id}
        elif handlers and action.action_type in handlers: result=handlers[action.action_type](action)
        elif action.action_type=='REQUEST_ESCALATION': result={'label':'inconclusive','reason':action.rationale}
        else: raise ValueError('action unavailable in current negotiation state')
        self.log.append({'action':action.model_dump(),'result_label':result['label']})
        return result
