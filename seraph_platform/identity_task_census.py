"""Bounded recoverable-task inventory and write-snapshot recheck, never an exemption."""
import hashlib,math,re
from .core import fail,digest,text
from .models import strict_json
from .privacy import credential_like

STATES=('queued','running','retry_wait','failed')
JOB_COLUMNS='id scope_id kind dedupe_key input_digest payload_json input_versions_json state attempts max_attempts run_after lease_owner lease_until fencing_token result_json completion_digest retry_digest error_code created_at updated_at'.split()
REFERENCES=frozenset(('source','entity','assertion','acceptance','review','model_configuration','cache','source_attestation','identity_attestation','promotion_policy','profile_preset','plugin_document'))
TEXT_LIMITS={'id':800,'scope_id':800,'kind':800,'dedupe_key':800,'input_digest':64,'payload_json':262144,'input_versions_json':32768,'lease_owner':800,'result_json':262144,'completion_digest':64,'retry_digest':64,'error_code':320}


def _hash_row(row):
 # Hash raw text fields separately: JSON escaping must not double an otherwise
 # in-budget payload beyond the core command envelope limit.
 return digest({k:dict(bytes=len(v.encode()),sha256=hashlib.sha256(v.encode()).hexdigest()) if isinstance(v,str) else v for k,v in dict(row).items()})


class IdentityTaskCensus:
 def __init__(self,store):self.store=store

 def _capture(self,session,scope,ids):
  self.store._admin(session)
  for permission in ('read','work'):self.store._authorize(session,scope,permission,_fresh=True)
  if not isinstance(ids,list) or not 1<=len(ids)<=1000 or any(not isinstance(i,str) or i!=text(i,'entity_id') for i in ids) or len(set(ids))!=len(ids):fail('INPUT_INVALID','Use 1 to 1000 distinct exact existing entity IDs.')
  entities={i:self.store.get_entity(session,scope,i)['current_revision'] for i in sorted(ids)}
  def unavailable(reason):return dict(schema='seraph.identity-task-census/1',scope_id=scope,complete=False,reason=reason,input_digest=None,task_inventory_digest=None,entities=[dict(entity_id=i,revision=v) for i,v in entities.items()],tasks=[],recoverable_count=None,quiescent=False,read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False,task_exemptions_granted=False,absence_of_impact_proven=False)
  invalid_schema=[r[1] for r in self.store.db.execute('PRAGMA table_info(jobs)')]!=JOB_COLUMNS
  if invalid_schema:return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
  invalid_state=self.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND (state IS NULL OR state NOT IN ('queued','running','retry_wait','failed','succeeded','cancelled','superseded')) LIMIT 1",(scope,)).fetchone() is not None
  columns=[f'length(CAST({name} AS BLOB)) n_{name}' for name in TEXT_LIMITS]
  sizes=self.store.db.execute('SELECT '+','.join(columns)+" FROM jobs WHERE scope_id=? AND state IN ('queued','running','retry_wait','failed') ORDER BY id LIMIT 1001",(scope,)).fetchall()
  if invalid_state:return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
  if len(sizes)>1000:return unavailable('TASK_ROW_BUDGET')
  used=0
  for row in sizes:
   for name,maximum in TEXT_LIMITS.items():
    length=row['n_'+name]
    if length is not None:
     if type(length) is not int or length>maximum:return unavailable('TASK_BYTE_BUDGET')
     used+=length
   if used>1000000:return unavailable('TASK_BYTE_BUDGET')
  rows=self.store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND state IN ('queued','running','retry_wait','failed') ORDER BY id",(scope,)).fetchall()
  now=self.store.clock();tasks=[];bindings=[]
  for row in rows:
   if any(not isinstance(row[k],str) or not row[k] for k in ('id','scope_id','kind','dedupe_key','input_digest','payload_json','input_versions_json')) or not re.fullmatch('[a-f0-9]{64}',row['input_digest']):return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   if credential_like(row['kind']) or credential_like(row['id']):return unavailable('TASK_METADATA_PROTECTED')
   for name in TEXT_LIMITS:
    if row[name] is not None and not isinstance(row[name],str):return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   if any(type(row[k]) is not int for k in ('attempts','max_attempts','fencing_token')) or not 1<=row['max_attempts']<=100 or not 0<=row['attempts']<=row['max_attempts'] or row['fencing_token']<0:return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) for k in ('run_after','created_at','updated_at')):return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   running=row['state']=='running'
   if running and (not row['lease_owner'] or type(row['lease_until']) not in (int,float) or not math.isfinite(row['lease_until']) or row['attempts']<1 or row['fencing_token']<1):return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   if not running and row['lease_until'] is not None:return unavailable('TASK_FORMAT_REVIEW_REQUIRED')
   refs_state='valid';mentions=[];seen=set()
   try:
    refs=strict_json(row['input_versions_json'])
    if not isinstance(refs,list) or len(refs)>100:raise ValueError()
    for ref in refs:
     if not isinstance(ref,dict) or set(ref)!={'type','id','revision'} or ref['type'] not in REFERENCES or not isinstance(ref['id'],str) or not ref['id'] or len(ref['id'])>200 or type(ref['revision']) is not int or ref['revision']<1 or (ref['type'],ref['id']) in seen:raise ValueError()
     seen.add((ref['type'],ref['id']))
     if ref['type']=='entity' and ref['id'] in entities:mentions.append(dict(entity_id=ref['id'],expected_revision=ref['revision'],current_revision=entities[ref['id']]))
   except (ValueError,TypeError,KeyError,RecursionError):refs_state='unreviewed';mentions=[]
   lease_state='active' if running and row['lease_until']>now else 'expired' if running else 'not_running'
   tasks.append(dict(job_id=row['id'],kind=row['kind'],state=row['state'],attempts=row['attempts'],max_attempts=row['max_attempts'],fencing_token=row['fencing_token'],lease_state=lease_state,version_reference_format=refs_state,direct_component_references=mentions,native_input_currentness_proven=False,absence_of_impact_proven=False))
   bindings.append(dict(row_fingerprint=_hash_row(row),lease_state=lease_state))
  fingerprint=digest(dict(schema='seraph.identity-task-binding/1',scope_id=scope,entities=entities,tasks=bindings))
  return dict(schema='seraph.identity-task-census/1',scope_id=scope,complete=True,reason=None,input_digest=fingerprint,task_inventory_digest=digest(dict(scope_id=scope,tasks=bindings)),entities=[dict(entity_id=i,revision=v) for i,v in entities.items()],tasks=tasks,recoverable_count=len(tasks),quiescent=not tasks,read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False,task_exemptions_granted=False,absence_of_impact_proven=False)

 def inspect(self,session,scope_id,*,entity_ids):
  with self.store.transaction(read_only=True):return self._capture(session,scope_id,entity_ids)

 def verify(self,session,scope_id,*,entity_ids,expected_digest):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('IDENTITY_CENSUS_CONTEXT','Recheck the task inventory inside the owning write transaction.')
  if not isinstance(expected_digest,str) or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the exact complete task inventory digest.')
  value=self._capture(session,scope_id,entity_ids)
  if not value['complete'] or value['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Recoverable tasks, leases or entity versions changed; inspect again.')
  return value

 def verify_executor(self,session,scope_id,*,entity_ids,expected_digest,job_id,fencing_token):
  """Bind an exact live executor; never waive the native migration scope gate.

  The caller must recapture after claim/heartbeat. Other recoverable jobs are
  blocking even when their payload has no direct component reference.
  """
  from .queue import JobQueue
  snapshot=self.verify(session,scope_id,entity_ids=entity_ids,expected_digest=expected_digest)
  queue=JobQueue(self.store)
  row=queue._owned(session,scope_id,job_id,fencing_token)
  queue._running(row)
  own=[t for t in snapshot['tasks'] if t['job_id']==job_id]
  if len(own)!=1 or own[0]['state']!='running' or own[0]['fencing_token']!=fencing_token or own[0]['lease_state']!='active':
   fail('REVISION_CONFLICT','Executor does not match the complete live task inventory.')
  others=[t['job_id'] for t in snapshot['tasks'] if t['job_id']!=job_id]
  return dict(schema='seraph.identity-task-executor/1',scope_id=scope_id,
   input_digest=snapshot['input_digest'],job_id=job_id,fencing_token=fencing_token,
   other_recoverable_job_ids=others,exclusive_executor=not others,
   task_exemptions_granted=False,automatic_write_authorized=False,
   native_scope_gate_still_required=True)

 def complete_executor(self,session,scope_id,*,entity_ids,expected_digest,job_id,fencing_token,result,effect):
  """Atomic internal completion with an unchanged recoverable-task inventory.

  This closes the local execution envelope, not the native identity scope gate.
  Effects are trusted local authorized commands, as for JobQueue.complete.
  No callback can add/remove/change other work to manufacture quiescence.
  """
  from .queue import JobQueue
  if not callable(effect):fail('INPUT_INVALID','Use a trusted local completion effect.')
  marker=dict(schema='seraph.identity-executor-completion/1',entity_ids=entity_ids,
   expected_digest=expected_digest,result=result)
  def guarded():
   executor=self.verify_executor(session,scope_id,entity_ids=entity_ids,
    expected_digest=expected_digest,job_id=job_id,fencing_token=fencing_token)
   if not executor['exclusive_executor']:
    fail('IDENTITY_TASKS_IN_FLIGHT','Resolve other recoverable tasks before identity execution.')
   before=self._capture(session,scope_id,entity_ids)
   outcome=effect()
   after=self._capture(session,scope_id,entity_ids)
   if not after['complete'] or after['task_inventory_digest']!=before['task_inventory_digest']:
    fail('IDENTITY_TASK_INVENTORY_CHANGED','Local execution changed its recoverable-task inventory.')
   return outcome
  return JobQueue(self.store).complete(session,scope_id,job_id,fencing_token,result=marker,effect=guarded)

 def complete_merge(self,session,scope_id,*,entity_ids,expected_digest,job_id,fencing_token,merge,confirm_merge=False):
  """Internal explicit native merge and queue completion in one transaction."""
  if self.store.db.in_transaction:fail('IDENTITY_EXECUTOR_CONTEXT','Start native task migration as an independent top-level completion.')
  if confirm_merge is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm the native identity migration.')
  if type(merge) is not dict or '_executor' in merge:fail('INPUT_INVALID','Use native merge fields without an executor override.')
  from .entity_merge_core import CoreEntityMerge
  def effect():
   guard=_IdentityExecutorGuard(self,session,scope_id,entity_ids,expected_digest,job_id,fencing_token)
   return CoreEntityMerge(self.store)._apply_local(session,scope_id,**merge,_executor=guard)
  return self.complete_executor(session,scope_id,entity_ids=entity_ids,expected_digest=expected_digest,
   job_id=job_id,fencing_token=fencing_token,result=dict(native_merge=merge,confirm_merge=True),effect=effect)


class _IdentityExecutorGuard:
 """Volatile same-store/same-transaction authority, never a serialized permit."""
 def __init__(self,api,session,scope,ids,expected_digest,job,token):
  bound=api.verify_executor(session,scope,entity_ids=ids,expected_digest=expected_digest,job_id=job,fencing_token=token)
  if not bound['exclusive_executor']:fail('IDENTITY_TASKS_IN_FLIGHT','Other recoverable work blocks native identity migration.')
  snapshot=api._capture(session,scope,ids)
  self.api=api;self.session=session;self.scope=scope;self.ids=tuple(ids)
  self.job=job;self.token=token;self.transaction=api.store._transaction_token
  self.inventory=snapshot['task_inventory_digest']

 def verify(self,store,scope,required_ids=()):
  if store is not self.api.store or scope!=self.scope or store._transaction_token is not self.transaction or self.transaction is None or not store.db.in_transaction or store.db.execute('PRAGMA query_only').fetchone()[0]:
   fail('IDENTITY_EXECUTOR_CONTEXT','Use the exact owning executor write transaction.')
  if not set(required_ids)<=set(self.ids):fail('IDENTITY_EXECUTOR_CONTEXT','Bind every affected identity component before migration.')
  snapshot=self.api._capture(self.session,scope,list(self.ids))
  if not snapshot['complete'] or snapshot['task_inventory_digest']!=self.inventory:
   fail('REVISION_CONFLICT','Executor task inventory changed during identity migration.')
  from .queue import JobQueue
  queue=JobQueue(store);queue._running(queue._owned(self.session,scope,self.job,self.token))
  return dict(schema='seraph.identity-executor-binding/1',job_id=self.job,fencing_token=self.token,task_inventory_digest=self.inventory)


def verify_executor_guard(guard,store,scope,required_ids=()):
 if type(guard) is not _IdentityExecutorGuard:fail('IDENTITY_EXECUTOR_CONTEXT','Use a native transaction-bound executor guard.')
 return guard.verify(store,scope,required_ids)
