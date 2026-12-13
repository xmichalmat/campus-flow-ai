"""Local Qwen strategic selections reuse the free-tier router's transport/accounting."""
import json
from campusflow.agents.strategic import StrategicDecision,PROMPT_VERSION
from campusflow.providers.router import LLMRouter


class LocalStrategicProvider:
    kind='ollama'
    def __init__(self,config):
        if config.llm.provider!='ollama' or config.agents: raise ValueError('strategic live experiments are local-only; heterogeneous cloud is optional and disabled')
        self.router=LLMRouter(config);self.log=[]

    def choose(self,agent,actions,context,deadline):
        schema=StrategicDecision.model_json_schema()
        schema['properties']['action_id']['enum']=[a.action_id for a in actions]
        payload={'task_kind':'strategic_negotiation_v1','prompt_version':PROMPT_VERSION,'agent_id':agent.agent_id,
            'preferences':agent.preferences,'goals':agent.memory.goals,'context':context,
            'admissible_actions':[a.model_dump() for a in actions]}
        try:
            response=self.router.decide('ollama',self.router.config.llm.model,payload,schema,deadline,'phase3-strategy')
            decision=StrategicDecision.model_validate_json(response.content)
            self.log.append({'context':payload,'decision':decision.model_dump(),'response':response.as_dict(),'prompt_version':PROMPT_VERSION})
            return decision.model_dump()
        finally:
            if self.router.calls_log and self.router.calls_log[-1].get('event_type')=='live_inference_error':
                self.log.append({'error':self.router.calls_log[-1],'prompt_version':PROMPT_VERSION})


class ScriptedStrategicProvider:
    kind='mock'
    def __init__(self,prefer='REQUEST_BLOCKERS'):
        self.prefer=prefer;self.log=[]
    def choose(self,agent,actions,context,deadline):
        selected=next((a for a in actions if a.action_type==self.prefer),actions[0])
        result={'action_id':selected.action_id,'rationale':'Scripted strategic control, not live LLM evidence.'}
        self.log.append({'agent':agent.agent_id,'action_type':selected.action_type,'decision':result,'provider_kind':'mock'})
        return result
