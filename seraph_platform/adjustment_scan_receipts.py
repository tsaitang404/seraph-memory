"""Atomic scan report receipts using the existing immutable command ledger."""
from .core import digest,fail,encode
from .queue import JobQueue

KINDS=frozenset({'knowledge.adjust-scan','knowledge.adjust-assessment-scan','knowledge.adjust-execution-scan'})
COMMAND='adjustment.scan-report'


def operation(job_id):return 'adjustment-scan-job:'+job_id


def binding(job):
 return dict(job_id=job['id'],job_kind=job['kind'],payload_digest=digest(job['payload']),input_digest=job['input_digest'])


def record(store,session,scope_id,job,action):
 # Called only inside JobQueue.complete's owned, current, fenced transaction.
 if not store.db.in_transaction or job['kind'] not in KINDS or job['scope_id']!=scope_id:
  fail('ADJUSTMENT_CONTEXT','Record scan reports only inside their native completion transaction.')
 queue=JobQueue(store);row=queue._owned(session,scope_id,job['id'],job['fencing_token']);queue._running(row)
 if row['kind']!=job['kind'] or row['input_digest']!=job['input_digest'] or row['payload_json']!=encode(job['payload']):
  fail('ADJUSTMENT_CONTEXT','Scan report must match its active native task input.')
 return store._command(session,scope_id,'work',operation(job['id']),COMMAND,binding(job),action)


def verified_summary(store,session,scope_id,*,phase,job_id):
 """Authenticate one saved scan report, not its current eligibility or descendants."""
 from .adjustment_scan_views import phase_spec
 from .adjustment_views import STATES
 from .models import strict_json
 from .split_preparation_checkpoint import receipt_ledger_intact
 import re
 kind,schema,prefix=phase_spec(phase)
 from .core import text
 job_id=text(job_id,'job_id')
 with store.transaction(read_only=True):
  store._authorize(session,scope_id,'read')
  row=store.db.execute("SELECT id,scope_id,kind,state,max_attempts,dedupe_key,input_digest,lease_owner,completion_digest,result_json IS NOT NULL present,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN payload_json END payload_json,CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json,CASE WHEN length(CAST(result_json AS BLOB))<=262144 THEN result_json END result_json FROM jobs WHERE scope_id=? AND kind=? AND id=?",(scope_id,kind,job_id)).fetchone()
  if row is None:fail('NOT_FOUND','Scan report is unavailable in this scope and phase.')
  out=dict(state='not_saved' if not row['present'] else 'unavailable',summary=None)
  if not row['present']:return out
  try:
   if row['state']!='succeeded' or row['payload_json'] is None or row['input_versions_json'] is None or row['result_json'] is None:return out
   payload=strict_json(row['payload_json']);refs=strict_json(row['input_versions_json'])
   if not isinstance(payload,dict) or payload.get('schema')!=schema:return dict(state='unsupported',summary=None)
   if row['max_attempts']!=3 or row['dedupe_key']!=prefix+digest(payload) or row['input_digest']!=digest(dict(kind=kind,payload=payload,input_versions=refs,max_attempts=3,run_after=None)):return out
   if not receipt_ledger_intact(store):return out
   receipt=store.db.execute('SELECT input_digest,CASE WHEN length(CAST(result_json AS BLOB))<=262144 THEN result_json END result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope_id,row['lease_owner'],operation(job_id))).fetchone()
   if receipt is None:return dict(state='legacy_unverified',summary=None)
   native=dict(row);native['payload']=payload
   if receipt['input_digest']!=digest(dict(kind=COMMAND,scope_id=scope_id,payload=binding(native))) or receipt['result_json']!=row['result_json']:return out
   if phase=='planning':
    markers=[dict(epoch=payload['epoch'],after=payload['after'],limit=n) for n in range(1,26)]
   else:
    markers=[dict(schema='seraph.adjustment-'+phase+'-scan-completion/1',job_id=job_id,payload_digest=digest(payload))]
   if not any(row['completion_digest']==digest(marker) for marker in markers):return out
   result=strict_json(row['result_json'])
   expected={'schema','items','next_job_id','knowledge_changed','model_called'} if phase=='planning' else {'state','processed','items','next_job_id','knowledge_changed'}
   if not isinstance(result,dict) or set(result)!=expected or result['knowledge_changed'] is not False:return out
   if phase=='planning':
    if result['schema']!='seraph.adjustment-scan-result/1' or result['model_called'] is not False:return out
   elif result['state']!='scanned':return out
   items=result['items']
   if not isinstance(items,list) or len(items)>25:return out
   if phase!='planning' and (type(result['processed']) is not int or result['processed']!=len(items)):return out
   valid_id=lambda v:isinstance(v,str) and bool(v.strip()) and len(v)<=200
   next_id=result['next_job_id']
   if next_id is not None and not valid_id(next_id):return out
   counts={'task':0,'held':0}
   for item in items:
    if not isinstance(item,dict) or item.get('state') not in counts:return out
    state=item['state'];parent={'assertion_id' if phase=='planning' else 'plan_job_id' if phase=='assessment' else 'assessment_job_id'}
    fields={'state','job_id','job_state'} if state=='task' else {'state','reason'}
    if set(item)!=fields|set(parent):return out
    if any(not valid_id(item[k]) for k in parent):return out
    if state=='task':
     if not valid_id(item['job_id']) or item['job_state'] not in STATES:return out
    elif not isinstance(item['reason'],str) or not re.fullmatch('[A-Z][A-Z0-9_]{0,79}',item['reason']):return out
    counts[state]+=1
   return dict(state='verified',summary=dict(processed=len(items),task_count=counts['task'],held_count=counts['held'],has_next_reference=next_id is not None))
  except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):return out
