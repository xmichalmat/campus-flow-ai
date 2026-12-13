import inspect
from pathlib import Path
import pytest
from pydantic import ValidationError
from campusflow.domain.loader import load, schedule, DEFAULT_DATA, source_integrity
from campusflow.domain.models import Assignment
from campusflow.validation import validator

pytestmark = pytest.mark.skipif(
    not DEFAULT_DATA.is_dir(),
    reason="The legacy validator suite requires the catalog and reference schedule excluded from this distribution.",
)

@pytest.fixture(scope='session')
def campus(): return load()

@pytest.fixture(scope='session')
def reference(): return schedule(DEFAULT_DATA/'reference_schedule.json')

def test_counts_reference(campus,reference):
    assert len(reference)==52
    assert source_integrity()
    assert validator.validate_complete(campus,reference).valid
    assert campus.priority('CHEM-02-E1')=='PV'
    assert len(campus.students_for('MAT-01-E1'))==30
    assert not validator.validate_partial(campus,reference[:2]).complete
    assert not validator.validate_complete(campus,reference[:2]).valid
    assert 'solver' not in inspect.getsource(validator).replace('solver imports','')

def a(e,r,d=1,p=1): return Assignment(event_id=e,room_id=r,day=d,period=p)

def kinds(c,*assignments): return {x.kind for x in validator.validate_partial(c,assignments).conflicts}

def test_hard_constraints(campus):
    assert 'teacher_overlap' in kinds(campus,a('PROG-01-E1','A101'),a('GIS-01-E1','A102'))
    assert 'student_overlap' in kinds(campus,a('PROG-01-E1','A101'),a('CIR-01-E1','D101'))
    assert 'room_overlap' in kinds(campus,a('PROG-01-E1','A101'),a('GIS-01-E1','A101'))
    assert {'room_type','capacity'} <= kinds(campus,a('MAT-01-E1','D101'))
    assert 'teacher_unavailable' in kinds(campus,a('MAT-01-E1','A103',4,1))
    assert 'section_days' in kinds(campus,a('PROG-01-E1','A101'),a('PROG-01-E2','A101',1,3))
    assert 'duplicate_event' in kinds(campus,a('PROG-01-E1','A101'),a('PROG-01-E1','A102'))
    assert 'teacher_overlap' in kinds(campus,a('CHEM-01-E1','C101'),a('CHEM-02-E1','C102'))

@pytest.mark.parametrize('room',['A103','C103'])
def test_travel_and_lunch(campus,room):
    x=a('LOG-01-E1',room,0,1)
    y=a('DB-01-E1','D103',0,2)
    assert 'teacher_travel' in kinds(campus,x,y)
    assert 'teacher_travel' not in kinds(campus,x.model_copy(update={'period':2}),y.model_copy(update={'period':3}))

def test_strict_and_keys(campus):
    with pytest.raises(ValidationError): Assignment(event_id='x',room_id='A101',day='1',period=1)
    with pytest.raises(ValidationError): Assignment(event_id='x',room_id='A101',day=1,period=1,teacher_id='T01')
    xs=[a('PROG-01-E1','A101'),a('GIS-01-E1','A102')]
    assert validator.validate_partial(campus,xs).keys==validator.validate_partial(campus,[x.model_copy(update={'day':3}) for x in xs]).keys


def test_availability_room_and_students(campus):
    from dataclasses import replace
    from campusflow.domain.models import Slot
    from campusflow.benchmark.scenarios import close_rooms
    c=close_rooms(campus,['A101'],[Slot(day=1,period=1)])
    assert 'room_unavailable' in kinds(c,a('PROG-01-E1','A101'))
    student=campus.students['G1-01'].model_copy(update={'unavailable_slots':(Slot(day=1,period=1),)})
    c=replace(campus,students={**campus.students,student.student_id:student})
    assert 'student_unavailable' in kinds(c,a('PROG-01-E1','A101'))
    assert 'student_travel' in kinds(campus,a('DB-01-E1','A101',0,1),a('NET-01-E1','D103',0,2))
    assert 'unknown_event' in kinds(campus,a('NOT-AN-EVENT','A101'))
    assert 'unknown_room' in kinds(campus,a('PROG-01-E1','NOT-A-ROOM'))


def test_catalog_integrity_rejects_mutation(tmp_path):
    import shutil
    import json
    shutil.copytree(DEFAULT_DATA,tmp_path/'data')
    path=tmp_path/'data/events.json'
    items=json.loads(path.read_text())
    items[-1]=items[0]
    path.write_text(json.dumps(items))
    with pytest.raises(ValueError,match='integrity mismatch'): load(tmp_path/'data')


def test_partial_collisions_differ_from_missing(campus):
    result=validator.validate_partial(campus,[a('PROG-01-E1','A101')])
    assert len(result.missing_events)==51 and not result.conflicts and not result.valid
    result=validator.validate_partial(campus,[a('PROG-01-E1','A101'),a('GIS-01-E1','A102')])
    assert len(result.missing_events)==50 and len(result.conflicts)==1
