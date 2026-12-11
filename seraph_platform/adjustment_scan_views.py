"""Read-only scan metadata; queue reports never prove downstream execution."""
from .core import fail,text,digest,PlatformError
from .models import strict_json
from .queue import JobQueue
from .adjustment_views import META,STATES,SAFE_PAYLOAD

PHASES={
 'planning':('knowledge.adjust-scan','seraph.adjustment-scan/1','adjust-scan:'),
 'assessment':('knowledge.adjust-assessment-scan','seraph.adjustment-assessment-scan/2','adjust-assessment-scan:'),
 'execution':('knowledge.adjust-execution-scan','seraph.adjustment-execution-scan/1','adjust-execution-scan:'),
}


def phase_spec(phase):
 if not isinstance(phase,str) or phase not in PHASES:fail('INPUT_INVALID','Select planning, assessment or execution scans.')
 return PHASES[phase]


def metadata(row,format_name,expected):
 value={k:row[k] for k in META.split(',') if k!='completion_digest'}
 value.update(format=expected if format_name==expected else None,stored_result_present=bool(row['present']))
 return value


class AdjustmentScanViews:
 def __init__(self,store):self.store=store

 def list(self,session,scope_id,*,phase,state=None,after=None,limit=25):
  kind,expected,prefix=phase_spec(phase)
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List 1 to 100 scan tasks.')
  if state is not None and state not in STATES:fail('INPUT_INVALID','Unknown scan task state.')
  after=text(after,'after') if after is not None else ''
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   where='scope_id=? AND kind=? AND id>?';args=[scope_id,kind,after]
   if state is not None:where+=' AND state=?';args.append(state)
   rows=self.store.db.execute('SELECT '+META+',json_extract('+SAFE_PAYLOAD+",'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs WHERE "+where+' ORDER BY id LIMIT ?',(*args,limit+1)).fetchall()
   return dict(schema='seraph.adjustment-scan-list/1',scope_id=scope_id,phase=phase,items=[metadata(r,r['format_name'],expected) for r in rows[:limit]],has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None,ordering='id_ascending',current_inputs_checked=False,report_verified=False,complete_graph_proven=False,read_only=True,automatic_write_authorized=False)

 def get(self,session,scope_id,*,phase,job_id):
  kind,expected,prefix=phase_spec(phase);job_id=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute('SELECT '+META+",dedupe_key,input_digest,json_extract("+SAFE_PAYLOAD+",'$.schema') AS format_name,result_json IS NOT NULL AS present,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN payload_json END payload_json,CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json,(length(CAST(payload_json AS BLOB))>262144 OR length(CAST(input_versions_json AS BLOB))>32768) AS oversized FROM jobs WHERE scope_id=? AND kind=? AND id=?",(scope_id,kind,job_id)).fetchone()
   if row is None:fail('NOT_FOUND','Scan task is unavailable in this scope and phase.')
   out=dict(schema='seraph.adjustment-scan-detail/1',scope_id=scope_id,phase=phase,task=metadata(row,row['format_name'],expected),input_status='unsupported',reason='FORMAT_UNSUPPORTED',report_state='stored_unverified' if row['present'] else 'not_saved',report_verified=False,complete_graph_proven=False,read_only=True,model_called=False,knowledge_changed=False,automatic_write_authorized=False)
   if row['oversized']:out.update(input_status='unavailable',reason='RECORD_BUDGET');return out
   try:
    payload=strict_json(row['payload_json']);refs=strict_json(row['input_versions_json'])
    if not isinstance(payload,dict) or payload.get('schema')!=expected:return out
    if row['max_attempts']!=3 or row['dedupe_key']!=prefix+digest(payload) or row['input_digest']!=digest(dict(kind=kind,payload=payload,input_versions=refs,max_attempts=3,run_after=None)):raise ValueError()
    try:
     current=JobQueue(self.store)._input_current(scope_id,kind,payload,refs)
     out.update(input_status='current' if current else 'stale',reason=None if current else 'INPUTS_CHANGED')
    except PlatformError:out.update(input_status='unavailable',reason='INPUT_STATUS_UNAVAILABLE')
   except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):out.update(input_status='unavailable',reason='SCAN_INTEGRITY')
   return out

 def report_get(self,session,scope_id,*,phase,job_id):
  from .adjustment_scan_receipts import verified_summary
  phase_spec(phase);job_id=text(job_id,'job_id')
  value=verified_summary(self.store,session,scope_id,phase=phase,job_id=job_id)
  return dict(schema='seraph.adjustment-scan-report/1',scope_id=scope_id,phase=phase,job_id=job_id,report_state=value['state'],report_verified=value['state']=='verified',summary=value['summary'],complete_graph_proven=False,read_only=True,model_called=False,knowledge_changed=False,automatic_write_authorized=False)
