import csv
import importlib.metadata
from pathlib import Path
import platform
from campusflow.audit import atomic_json
from campusflow.validation.validator import validate_complete
from campusflow.validation.metrics import score,person_metrics


def export_run(path,c,result,metadata,provider=None):
    path=Path(path);path.mkdir(parents=True,exist_ok=True)
    check=validate_complete(c,result.final)
    if result.status=='COMMITTED' and not check.valid: raise ValueError('refusing invalid COMMITTED export')
    metadata={**metadata,'status':result.status,'detail':result.detail,
              'python':platform.python_version(),'platform':platform.platform(),
              'end_to_end_including_shared_s':metadata['elapsed_s']+(metadata.get('shared_preparation_s') or 0) if not metadata.get('preparation_included_in_elapsed',not metadata.get('scenario')) else metadata['elapsed_s'],
              'versions':{p:importlib.metadata.version(p) for p in ['ortools','pydantic','httpx']}}
    atomic_json(path/'metadata.json',metadata)
    atomic_json(path/'initial_drafts.json',[a.model_dump() for a in result.initial])
    atomic_json(path/'final_draft.json',[a.model_dump() for a in result.final])
    atomic_json(path/'conflicts.json',check.as_dict())
    atomic_json(path/'changes.json',result.changes)
    initial_check=validate_complete(c,result.initial)
    metrics=dict(initial_conflicts=len(initial_check.conflicts),final_conflicts=len(check.conflicts),
                 initial_by_type={k:sum(v.kind==k for v in initial_check.conflicts) for k in sorted({v.kind for v in initial_check.conflicts})},
                 final_by_type={k:sum(v.kind==k for v in check.conflicts) for k in sorted({v.kind for v in check.conflicts})},
                 score=list(score(c,result.final,result.initial)) if result.final else None,
                 rounds=result.rounds,combinations_by_round=result.combinations_by_round,messages=len(result.messages),solver_calls=result.solver_calls,
                 priority_exceptions=sum(m['message_type']=='ESCALATE' and m['payload']['reason']=='preapproved priority exception' for m in result.messages),
                 **person_metrics(c,result.final),
                 unauthorized_foreign_changes=0,elapsed_s=metadata.get('elapsed_s'),
                 **(provider.metrics() if provider else dict(provider_kind='none',fallback_count=0,degraded=False,
                                                            calls=0,input_tokens=0,output_tokens=0,api_billable_cost_usd=None)))
    state={a.event_id:a for a in result.initial}
    outside=0
    from campusflow.domain.models import Assignment
    for record in result.changes:
        active={e for v in validate_complete(c,tuple(state.values())).conflicts for e in v.event_ids}
        for change in record['changes']:
            new=Assignment.model_validate(change['new_assignment'])
            outside+=int(new.event_id not in active and state.get(new.event_id)!=new)
            state[new.event_id]=new
    metrics['moves_outside_active_conflicts']=outside
    atomic_json(path/'metrics.json',metrics)
    (path/'messages.jsonl').write_text(''.join(__import__('json').dumps(m,sort_keys=True)+'\n' for m in result.messages))
    if provider:
        (path/'provider_calls.jsonl').write_text(''.join(__import__('json').dumps(m,sort_keys=True)+'\n' for m in provider.calls_log))
    if result.status=='COMMITTED':
        atomic_json(path/'schedule.json',[a.model_dump() for a in result.final])
        fields=['event_id','section_id','course_id','owner_agent_id','teacher_id','day','period','room_id','building_id','priority','student_count']
        with (path/'schedule.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
            for a in sorted(result.final,key=lambda a:a.event_id):
                event,course=c.events[a.event_id],c.course(a.event_id)
                writer.writerow(dict(event_id=a.event_id,section_id=event.section_id,course_id=course.course_id,
                    owner_agent_id=course.owner_agent_id,teacher_id=course.teacher_id,day=a.day,period=a.period,
                    room_id=a.room_id,building_id=c.rooms[a.room_id].building_id,priority=c.priority(a.event_id),
                    student_count=len(c.students_for(a.event_id))))
    return metrics
