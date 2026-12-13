"""Public directory and ZIP import, byte integrity and relational validation."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import time
from types import MappingProxyType
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from pydantic import ValidationError

from .domain import ADAPTERS,ENTITIES,FORMAT,ID_FIELDS,REQUIRED,Problem,Snapshot

MAX_FILE=8_000_000
MAX_PACKAGE=32_000_000
MAX_RATIO=250


@dataclass(frozen=True)
class Issue:
    gate:str
    code:str
    file:str|None=None
    pointer:str=""
    entity_id:str|None=None
    severity:str="ERROR"


class Rejected(ValueError):
    def __init__(self,issue):
        self.issue=issue
        super().__init__(issue.code)


@dataclass(frozen=True)
class ImportReport:
    import_status:str
    feasibility_status:str
    issues:tuple
    snapshot:Snapshot|None=None

    def as_dict(self):
        return {"import_status":self.import_status,"feasibility_status":self.feasibility_status,
                "fingerprint":self.snapshot.fingerprint if self.snapshot else None,
                "issues":[asdict(i) for i in self.issues]}


def reject(gate,code,file=None,pointer="",entity=None):
    raise Rejected(Issue(gate,code,file,pointer,entity))


def tick(deadline):
    if time.monotonic()>=deadline:
        reject("G0","IMPORT_LIMIT")


def valid_inventory(names):
    if len(names)!=len(set(names)) or len(names)>len(ADAPTERS) or any(n not in ADAPTERS for n in names):
        reject("G0","PACKAGE_INVENTORY")
    if not REQUIRED<=set(names):
        reject("G0","MISSING_FILE")


def read_bounded(stream,limit,deadline):
    chunks=[]
    size=0
    while True:
        tick(deadline)
        value=stream.read(min(65536,limit-size+1))
        if not value:
            return b"".join(chunks)
        size+=len(value)
        if size>limit:
            reject("G0","PACKAGE_SIZE")
        chunks.append(value)


def transport(package,deadline):
    path=Path(package)
    flags=os.O_RDONLY|os.O_NOFOLLOW
    if path.is_dir():
        directory=os.open(path,flags|os.O_DIRECTORY)
        try:
            names=os.listdir(directory)
            valid_inventory(names)
            data={}
            identities={}
            for name in sorted(names):
                with os.fdopen(os.open(name,flags|os.O_NONBLOCK,dir_fd=directory),"rb") as stream:
                    before=os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode):
                        reject("G0","UNSAFE_FILE",name)
                    data[name]=read_bounded(stream,min(MAX_FILE,MAX_PACKAGE-sum(map(len,data.values()))),deadline)
                    identities[name]=(before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)
            if set(os.listdir(directory))!=set(names):
                reject("G0","INPUT_CHANGED")
            for name,expected in identities.items():
                current=os.stat(name,dir_fd=directory,follow_symlinks=False)
                if (current.st_dev,current.st_ino,current.st_size,current.st_mtime_ns,current.st_ctime_ns)!=expected:
                    reject("G0","INPUT_CHANGED",name)
            return data
        finally:
            os.close(directory)
    with os.fdopen(os.open(path,flags|os.O_NONBLOCK),"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_PACKAGE:
            reject("G0","UNSAFE_ARCHIVE")
        with ZipFile(stream) as archive:
            entries=archive.infolist()
            valid_inventory([x.filename for x in entries])
            if sum(x.file_size for x in entries)>MAX_PACKAGE:
                reject("G0","PACKAGE_SIZE")
            result={}
            for entry in entries:
                tick(deadline)
                mode=stat.S_IFMT(entry.external_attr>>16)
                if (entry.orig_filename!=entry.filename or mode not in (0,stat.S_IFREG)
                        or entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED,ZIP_DEFLATED)
                        or entry.file_size>MAX_FILE or entry.file_size>MAX_RATIO*max(1,entry.compress_size)):
                    reject("G0","UNSAFE_ARCHIVE",entry.filename)
                with archive.open(entry) as item:
                    result[entry.filename]=read_bounded(item,entry.file_size,deadline)
            after=os.fstat(stream.fileno())
            if (info.st_size,info.st_mtime_ns,info.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                reject("G0","INPUT_CHANGED")
            return result


def pointer(items):
    return "".join("/"+str(x).replace("~","~0").replace("/","~1") for x in items)


def decode(name,data):
    def unique(entries):
        result={}
        for key,value in entries:
            if key in result:
                reject("G1","DUPLICATE_JSON_KEY",name)
            result[key]=value
        return result

    def constant(_):
        reject("G1","NON_JSON_NUMBER",name)
    try:
        if data.startswith(b"\xef\xbb\xbf"):
            reject("G1","UTF8_BOM",name)
        return json.loads(data.decode("utf-8"),object_pairs_hook=unique,parse_constant=constant)
    except (UnicodeError,json.JSONDecodeError,RecursionError,ValueError) as error:
        if isinstance(error,Rejected):
            raise
        reject("G1","INVALID_JSON",name)


def typed(name,data):
    try:
        return ADAPTERS[name].validate_json(data)
    except ValidationError as error:
        detail=error.errors(include_input=False,include_url=False)[0]
        reject("G2","SCHEMA_ERROR",name,pointer(detail["loc"]))


def unique(values,file,field,entity=None):
    if len(values)!=len(set(values)):
        reject("G3","DUPLICATE_ID_OR_REFERENCE",file,field,entity)


def relationships(parsed,plain,deadline):
    tables={}
    for name in ENTITIES:
        file=name+".json"
        data=parsed[file]
        keys=[getattr(x,ID_FIELDS[name]) for x in data]
        unique(keys,file,"")
        tables[name]=dict(zip(keys,data))
    b,r,t,g,s,a,c,sections,e=(tables[k] for k in ENTITIES)
    calendar=parsed["calendar.json"]
    unique(calendar.days,"calendar.json","/days")
    ids=[p.period for p in calendar.periods]
    unique(ids,"calendar.json","/periods")
    chronological=sorted(calendar.periods,key=lambda p:p.start_minute)
    lengths={p.end_minute-p.start_minute for p in chronological}
    if len(lengths)!=1 or min(lengths)<=0 or any(x.end_minute>y.start_minute for x,y in zip(chronological,chronological[1:])):
        reject("G4","INVALID_TIME_GRID","calendar.json","/periods")
    slots={(d,p) for d in calendar.days for p in ids}
    def references(values,valid,file,index,field,entity):
        path=pointer((index,field))
        unique(values,file,path,entity)
        for position,value in enumerate(values):
            if value not in valid:
                reject("G3","UNKNOWN_REFERENCE",file,pointer((index,field,position)),entity)
    for i,x in enumerate(b.values()):
        if x.travel_minutes.keys()!=b.keys() or x.travel_minutes[x.building_id]!=0:
            reject("G3","INVALID_TRAVEL_MATRIX","buildings.json",pointer((i,"travel_minutes")),x.building_id)
    for table in ("rooms","students","teachers"):
        for i,x in enumerate(tables[table].values()):
            tick(deadline)
            references([v.key for v in x.unavailable_slots],slots,table+".json",i,"unavailable_slots",getattr(x,ID_FIELDS[table]))
    for i,x in enumerate(r.values()):
        if x.building_id not in b:
            reject("G3","UNKNOWN_REFERENCE","rooms.json",pointer((i,"building_id")),x.room_id)
    groups={}
    memberships={}
    for i,x in enumerate(a.values()):
        refs=[m.course_id for m in x.memberships]
        references(refs,c,"agents.json",i,"memberships",x.agent_id)
        if x.group_id not in g or x.group_id in groups or x.home_building_id not in b:
            reject("G3","INVALID_AGENT_GROUP_OR_BUILDING","agents.json",pointer((i,)),x.agent_id)
        groups[x.group_id]=x.agent_id
        memberships[x.agent_id]=set(refs)
    if groups.keys()!=g.keys():
        reject("G3","GROUP_WITHOUT_AGENT","groups.json")
    inverse={x:set() for x in t}
    for i,x in enumerate(c.values()):
        if x.teacher_id not in t or x.owner_agent_id not in a:
            reject("G3","UNKNOWN_REFERENCE","courses.json",pointer((i,)),x.course_id)
        if x.course_id not in memberships[x.owner_agent_id]:
            reject("G3","MISSING_OWNER_MEMBERSHIP","courses.json",pointer((i,"owner_agent_id")),x.course_id)
        inverse[x.teacher_id].add(x.course_id)
    for i,x in enumerate(t.values()):
        references(x.course_ids,c,"teachers.json",i,"course_ids",x.teacher_id)
        references(x.preferred_periods,set(ids),"teachers.json",i,"preferred_periods",x.teacher_id)
        if set(x.course_ids)!=inverse[x.teacher_id]:
            reject("G3","TEACHER_INVERSE_MISMATCH","teachers.json",pointer((i,"course_ids")),x.teacher_id)
    represented={x:set() for x in sections}
    enrolled_groups=set()
    for i,x in enumerate(s.values()):
        tick(deadline)
        references(x.enrolled_section_ids,sections,"students.json",i,"enrolled_section_ids",x.student_id)
        if x.group_id not in g:
            reject("G3","UNKNOWN_REFERENCE","students.json",pointer((i,"group_id")),x.student_id)
        enrolled_groups.add(x.group_id)
        components=[]
        for ref in x.enrolled_section_ids:
            represented[ref].add(x.group_id)
            components.append(sections[ref].course_id)
        unique(components,"students.json",pointer((i,"enrolled_section_ids")),x.student_id)
        if not set(components)<=memberships[groups[x.group_id]]:
            reject("G3","INCONSISTENT_ENROLMENT","students.json",pointer((i,"enrolled_section_ids")),x.student_id)
    if enrolled_groups!=g.keys():
        reject("G3","GROUP_WITHOUT_STUDENT","groups.json")
    components_with_section=set()
    for i,x in enumerate(sections.values()):
        if x.course_id not in c:
            reject("G3","UNKNOWN_REFERENCE","sections.json",pointer((i,"course_id")),x.section_id)
        components_with_section.add(x.course_id)
        references(x.group_ids,g,"sections.json",i,"group_ids",x.section_id)
        references(x.allowed_room_ids,r,"sections.json",i,"allowed_room_ids",x.section_id)
        if any(c[x.course_id].room_type!=r[y].room_type for y in x.allowed_room_ids):
            reject("G3","INCOMPATIBLE_ROOM_TYPE","sections.json",pointer((i,"allowed_room_ids")),x.section_id)
        if represented[x.section_id]!=set(x.group_ids):
            reject("G3","INCONSISTENT_ENROLMENT","sections.json",pointer((i,"group_ids")),x.section_id)
    if components_with_section!=c.keys():
        reject("G3","COURSE_WITHOUT_SECTION","courses.json")
    ordinals={x:[] for x in sections}
    for i,x in enumerate(e.values()):
        if x.section_id not in sections:
            reject("G3","UNKNOWN_REFERENCE","events.json",pointer((i,"section_id")),x.event_id)
        ordinals[x.section_id].append(x.ordinal)
    for i,x in enumerate(sections.values()):
        expected=c[x.course_id].blocks_per_section
        values=sorted(ordinals[x.section_id])
        if len(values)!=expected or any(v!=i for i,v in enumerate(values,1)):
            reject("G3","INVALID_EVENT_COUNT","sections.json",pointer((i,)),x.section_id)
    existing=parsed.get("existing_schedule.json",())
    unique([x.event_id for x in existing],"existing_schedule.json","")
    for i,x in enumerate(existing):
        if x.event_id not in e or x.room_id not in r or x.key not in slots:
            reject("G3","UNKNOWN_ASSIGNMENT_REFERENCE","existing_schedule.json",pointer((i,)),x.event_id)
    provenance=parsed.get("provenance.json")
    if provenance:
        check_provenance(provenance,plain)


def check_provenance(provenance,plain):
    file="provenance.json"
    sources=[x.source_id for x in provenance.sources]
    unique(sources,file,"/sources")
    unique([(x.file,x.pointer) for x in provenance.assumptions],file,"/assumptions")
    for i,row in enumerate(provenance.assumptions):
        unique(row.source_ids,file,pointer(("assumptions",i,"source_ids")))
        if not set(row.source_ids)<=set(sources):
            reject("G3","UNKNOWN_PROVENANCE_SOURCE",file,pointer(("assumptions",i,"source_ids")))
        try:
            value=plain[row.file]
            if row.pointer and (not row.pointer.startswith("/") or re.search(r"~(?![01])",row.pointer)):
                raise KeyError()
            for item in row.pointer.split("/")[1:]:
                token=item.replace("~1","/").replace("~0","~")
                if isinstance(value,list):
                    if not re.fullmatch(r"0|[1-9][0-9]*",token):
                        raise KeyError()
                    value=value[int(token)]
                elif isinstance(value,dict):
                    value=value[token]
                else:
                    raise KeyError()
        except (KeyError,IndexError,ValueError):
            reject("G3","INVALID_PROVENANCE_POINTER",file,pointer(("assumptions",i,"pointer")))


def parse(files,deadline):
    name="catalog_manifest.json"
    proposed=decode(name,files[name])
    if not isinstance(proposed,dict) or proposed.get("format_version")!=FORMAT:
        reject("G1","UNSUPPORTED_VERSION",name,"/format_version")
    manifest=typed(name,files[name])
    listed={entry.file:entry.sha256 for entry in manifest.files}
    if len(listed)!=len(manifest.files) or listed.keys()!=files.keys()-{name}:
        reject("G1","MANIFEST_INVENTORY",name,"/files")
    for filename,expected in listed.items():
        tick(deadline)
        if sha256(files[filename]).hexdigest()!=expected:
            reject("G1","HASH_MISMATCH",filename)
    plain={key:decode(key,value) for key,value in files.items() if key!=name}|{name:proposed}
    parsed={key:typed(key,value) for key,value in files.items() if key!=name}
    relationships(parsed,plain,deadline)
    return Problem(Snapshot(manifest,sha256(files[name]).hexdigest(),MappingProxyType(dict(files))),parsed)


def validate(package,*,seconds=5,diagnose=True):
    deadline=time.monotonic()+seconds
    try:
        problem=parse(transport(package,deadline),deadline)
        if not diagnose:
            return ImportReport("ACCEPTED","NOT_TESTED",(),problem.snapshot)
        from .solver import diagnose_domains
        diagnostics,status=diagnose_domains(problem,deadline)
        return ImportReport("ACCEPTED",status,tuple(diagnostics),problem.snapshot)
    except Rejected as error:
        return ImportReport("REJECTED","NOT_TESTED",(error.issue,))
    except (OSError,BadZipFile,RuntimeError,NotImplementedError,EOFError):
        return ImportReport("REJECTED","NOT_TESTED",(Issue("G0","TRANSPORT_ERROR"),))


def load(snapshot,*,seconds=5):
    """Revalidate immutable bytes and their identity before constructing runtime indexes."""
    if not isinstance(snapshot,Snapshot):
        raise TypeError("validated Snapshot required")
    valid_inventory(list(snapshot.files))
    problem=parse(snapshot.files,time.monotonic()+seconds)
    if problem.snapshot.fingerprint!=snapshot.fingerprint or problem.snapshot.manifest!=snapshot.manifest:
        reject("G1","SNAPSHOT_IDENTITY")
    return problem
