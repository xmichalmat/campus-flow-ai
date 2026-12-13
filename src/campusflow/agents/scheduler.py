import time
from campusflow.domain.views import ProblemView
from campusflow.solver.cp_sat import solve
from campusflow.solver.candidates import generate_options
from campusflow.validation.validator import validate_partial

class SchedulerAgent:
    def __init__(self,campus,agent_id,provider=None):
        self.agent_id=agent_id
        self.view=ProblemView.for_agent(campus,agent_id)
        self.provider=provider
        self.history=[]
        self.solver_calls=0
        self.solver_log=[]
        self.state=()
        self.initial_reference=()
        self.read_only=()

    def initial(self,limits,locks=()):
        self.solver_calls+=1
        # No unpublished external assignments enter this call.
        start=time.monotonic()
        result=solve(self.view,locks=locks,limits=limits)
        self.solver_log.append(dict(stage='initial',elapsed_s=time.monotonic()-start,status=result.status,phases=list(result.phases),lex_optimal=result.lex_optimal))
        self.state=result.assignments
        self.initial_reference=result.assignments
        return result

    def options(self,**kwargs):
        def called(): self.solver_calls+=1
        def record(result,elapsed_s):
            self.solver_log.append(dict(stage='repair',elapsed_s=elapsed_s,status=result.status,phases=list(result.phases),lex_optimal=result.lex_optimal))
        candidates=generate_options(self.view,on_solve=called,on_result=record,**kwargs)
        return candidates

    def consent(self,assignments,previous_keys):
        c=self.view.campus
        group=c.agents[self.agent_id].group_id
        own_students={s.student_id for s in c.students.values() if s.group_id==group}
        for conflict in validate_partial(c,assignments).conflicts:
            if conflict.key not in previous_keys and (
                    own_students.intersection(conflict.resources)
                    or any(c.course(e).owner_agent_id==self.agent_id for e in conflict.event_ids)):
                return False
        return True
