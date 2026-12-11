"""Atomic exact consumed-source compensation, preserving roots and all history."""
from .core import digest,encode,text,fail
from .privacy import credential_like
from .models import strict_json
from .source_adjudication_compensation import SourceAdjudicationCompensation
from .source_review_adjudication import SourceAdjudication
from .coalescence_adoptions import CoalescenceAdoptions
from .coalescence_adoption_states import effective,CoalescenceAdoptionStates
from .coalescence_read_proof import issue
from .evidence_propagation import EvidencePropagation
from .knowledge_lifecycle import supersede_revision_jobs
from .knowledge_views import KnowledgeViews
from .split_preparation_checkpoint import receipt_ledger_intact
KIND='evidence.source_compensation_record'
SCHEMA='seraph.source-compensation-record/1'
MAX_RECEIPT_BYTES=524288
MAX_PLAN_BYTES=262144

def record_key(scope,decision):return 'source-compensation:'+digest([scope,digest(decision)])
def leaf(prefix,slot):return 'source-compensation-effect:'+digest([prefix,slot])

def native_record(store,session,scope,decision):
 p=store._authorize(session,scope,'read',_fresh=True)
 if not receipt_ledger_intact(store):fail('SOURCE_COMPENSATION_UNPROVEN','Immutable compensation receipts are required.')
 key=record_key(scope,decision);owner=decision['principal_id'];args=(p['workspace_id'],owner,key);size=store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
 if size is None:return None
 if size[0]>MAX_RECEIPT_BYTES:fail('SOURCE_COMPENSATION_LIMIT','Complete compensation receipt exceeds its byte budget.')
 row=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
 try:
  v=strict_json(row['result_json']);r=v['request'];receipt=v['receipt'];b=decision['basis']
  if set(v)!={'schema','scope_id','principal_id','operation_id','request','receipt'} or v['schema']!=SCHEMA or (v['scope_id'],v['principal_id'],v['operation_id'])!=(scope,owner,key):raise ValueError()
  if set(r)!={'source_review_job_id','expected_digest','reason','confirm_compensate'} or r['source_review_job_id']!=b['source_review_job_id'] or r['confirm_compensate'] is not True or type(r['expected_digest']) is not str or len(r['expected_digest'])!=64 or text(r['reason'],'reason',1500)!=r['reason'] or credential_like(r['reason']) or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=r)):raise ValueError()
  if receipt['schema']!='seraph.source-compensation-receipt/1' or (receipt['scope_id'],receipt['source_review_job_id'],receipt['extension_id'],receipt['adjudication_digest'],receipt['plan_digest'])!=(scope,b['source_review_job_id'],b['extension_id'],digest(decision),r['expected_digest']):raise ValueError()
  w=store.db.execute('SELECT workspace_id,scope_id,principal_id,operation_id,preview_digest,reason FROM evidence_contribution_withdrawals WHERE contribution_id=?',(receipt['contribution_id'],)).fetchone()
  if w is None or tuple(w)!=(p['workspace_id'],scope,owner,key,r['expected_digest'],r['reason']):raise ValueError()
  if receipt['root_withdrawn'] is not True or receipt['confidence_reassessment_required'] is not True or receipt['physical_edges_deleted']!=0 or receipt['model_called'] is not False or receipt['current_recheck_required'] is not True or not receipt['holds']:raise ValueError()
  from .tool_outputs import validate
  validate('evidence_source_compensate',receipt,arguments=dict(scope_id=scope,**r))
 except (ValueError,TypeError,KeyError,RecursionError):fail('SOURCE_COMPENSATION_UNPROVEN','Compensation differs from its exact immutable decision, request or contribution withdrawal.')
 return v

class SourceCompensationExecution:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope):
  self.store._admin(session)
  for permission in ('read','write','accept','work'):self.store._authorize(session,scope,permission,_fresh=True)
 def _plan(self,session,scope,parent):
  inventory=SourceAdjudicationCompensation(self.store).preview(session,scope,source_review_job_id=parent)
  if not inventory['actor_is_original_owner']:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption owner may compensate its consumed decision.')
  blockers=[];targets=[];adoptions={inventory['adoption_id']};views=KnowledgeViews(self.store)
  for t,edge in zip(inventory['targets'],inventory['impact']['edges']):
   if edge['active_original_roots_before']<=edge['active_original_roots_after']:continue
   key=t['assertion_id'];version=t['assertion_revision'];record=self.store.get_assertion(session,scope,key,version)
   if record.get('content_suppressed'):blockers.append('SOURCE_USE_BLOCKED')
   if views._held(scope,record):blockers.append('MIGRATION_REVIEW_REQUIRED')
   if t['acceptance'] is not None and t['acceptance']['status']=='retracted':blockers.append('TARGET_WITHDRAWN')
   targets.append(t)
   rows=self.store.db.execute('SELECT id FROM coalescence_adoptions WHERE scope_id=? AND canonical_id=? AND canonical_revision=? ORDER BY id LIMIT 101',(scope,key,version)).fetchall()
   if len(rows)>100:fail('SOURCE_COMPENSATION_LIMIT','Affected native adoptions exceed their complete budget.')
   adoptions.update(r[0] for r in rows)
  if not targets:fail('SOURCE_COMPENSATION_UNPROVEN','Exact root withdrawal must affect at least one native version.')
  if len(adoptions)>1000:fail('SOURCE_COMPENSATION_LIMIT','Complete affected-adoption inventory exceeds its budget.')
  states=[]
  for key in sorted(adoptions):
   proof=issue(self.store,session,scope,key);a=CoalescenceAdoptions(self.store)._native(session,scope,key,_read_proof=proof);state=effective(self.store,session,scope,a,_read_proof=proof)
   row=self.store.db.execute('SELECT principal_id FROM coalescence_adoptions WHERE scope_id=? AND id=?',(scope,key)).fetchone()
   if row[0]!=session.principal_id and state['state']=='active':blockers.append('ADOPTION_OWNER_REQUIRED')
   states.append(dict(adoption_id=key,principal_id=row[0],native_digest=digest(a),lifecycle=state))
  value=dict(schema='seraph.source-compensation-execution-preview/1',scope_id=scope,source_review_job_id=parent,extension_id=inventory['extension_id'],contribution_id=inventory['contribution_id'],adjudication_digest=inventory['adjudication_digest'],attribution_digest=inventory['preview_digest'],impact=inventory['impact'],targets=targets,adoptions=states,blockers=sorted(set(blockers)),executable=not blockers,read_only=True,withdrawal_authorized=False,model_called=False,physical_edges_deleted=0)
  if len(encode(value).encode())>MAX_PLAN_BYTES:fail('SOURCE_COMPENSATION_LIMIT','Complete compensation execution plan exceeds its byte budget.')
  return {**value,'preview_digest':digest(value)}
 def _snapshot(self,session,scope,parent):
  with self.store.transaction(read_only=True):
   previous=self.store.db.execute('PRAGMA query_only').fetchone()[0]
   if not previous:
    if self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('SOURCE_COMPENSATION_CONTEXT','Use an owning native read or write transaction.')
    self.store.db.execute('PRAGMA query_only=ON')
   try:return self._plan(session,scope,parent)
   finally:
    if not previous:self.store.db.execute('PRAGMA query_only=OFF')
 def preview(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);return self._snapshot(session,scope_id,source_review_job_id)
 def get(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):
   decision=SourceAdjudication(self.store)._native(session,scope_id,source_review_job_id)
   if decision is None:return None
   v=native_record(self.store,session,scope_id,decision)
   if v is None:return None
   from .source_adjudication_withdrawal import native
   if native(self.store,session,scope_id,decision) is None:fail('SOURCE_COMPENSATION_UNPROVEN','Completed compensation has no decision withdrawal marker.')
   return dict(schema='seraph.source-compensation-status/1',scope_id=scope_id,source_review_job_id=source_review_job_id,record_digest=digest(v),receipt=v['receipt'],read_only=True,current_state_checked=False,model_called=False)
 def apply(self,session,scope_id,*,source_review_job_id,expected_digest,reason,operation_id,confirm_compensate=False):
  if confirm_compensate is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm the complete contribution, knowledge and adoption compensation plan.')
  reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in compensation reasons.')
  if type(expected_digest) is not str or len(expected_digest)!=64 or any(c not in '0123456789abcdef' for c in expected_digest):fail('INPUT_INVALID','Use the complete compensation execution preview digest.')
  request=dict(source_review_job_id=source_review_job_id,expected_digest=expected_digest,reason=reason,confirm_compensate=True)
  with self.store.transaction():
   self._authority(session,scope_id);decision=SourceAdjudication(self.store)._native(session,scope_id,source_review_job_id)
   if decision is None or decision['principal_id']!=session.principal_id:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption owner may compensate its consumed decision.')
   if not receipt_ledger_intact(self.store):fail('SOURCE_COMPENSATION_UNPROVEN','Immutable native receipts are required.')
   def action():
    plan=self._snapshot(session,scope_id,source_review_job_id)
    if plan['preview_digest']!=expected_digest:fail('REVISION_CONFLICT','Complete compensation inputs changed; obtain a fresh preview.')
    if not plan['executable']:fail('REVIEW_REQUIRED','Resolve all complete-plan compensation blockers first.')
    key=record_key(scope_id,decision);principal=self.store._principal(session)
    from .source_adjudication_withdrawal import identity,compensated_marker
    marker=identity(decision);slots=[leaf(key,['hold',t['assertion_id'],t['assertion_revision']]) for t in plan['targets']]+[leaf(key,['acceptance',t['assertion_id']]) for t in plan['targets'] if t['accepted_version_affected']]+[leaf(key,['adoption',a['adoption_id']]) for a in plan['adoptions'] if a['lifecycle']['state']=='active']+[key,marker]
    for op in slots:
     if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],session.principal_id,op)).fetchone():fail('SOURCE_COMPENSATION_REUSED','A previous internal command cannot be adopted as a new compensation effect.')
    def effects():
     self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(plan['contribution_id'],principal['workspace_id'],scope_id,session.principal_id,key,expected_digest,reason,self.store.clock()))
     fenced=0
     for t in plan['targets']:
      fenced+=supersede_revision_jobs(self.store,scope_id,t['assertion_id'],t['assertion_revision'])
      self.store._event(scope_id,'assertion',t['assertion_id'],t['assertion_revision'],'evidence.contribution_withdrawn',key)
     holds=[];propagation=EvidencePropagation(self.store)
     for t in plan['targets']:
      hold=propagation._hold(session,scope_id,t['assertion_id'],t['assertion_revision'],reason,plan['contribution_id'],leaf(key,['hold',t['assertion_id'],t['assertion_revision']]))
      holds.append(dict(assertion_id=t['assertion_id'],**hold))
     disputed=[];seen=set()
     for t in plan['targets']:
      if t['accepted_version_affected'] and t['assertion_id'] not in seen:
       a=t['acceptance'];disputed.append(self.store.accept(session,scope_id,t['assertion_id'],assertion_revision=a['accepted_revision'],expected_assertion_revision=t['current_assertion_revision'],expected_acceptance_revision=a['revision'],status='disputed',reason=reason,operation_id=leaf(key,['acceptance',t['assertion_id']])));seen.add(t['assertion_id'])
     paused=[]
     for a in plan['adoptions']:
      if a['lifecycle']['state']=='active':
       state=CoalescenceAdoptionStates(self.store).set(session,scope_id,adoption_id=a['adoption_id'],expected_revision=a['lifecycle']['revision'],state='paused',reason=reason,operation_id=leaf(key,['adoption',a['adoption_id']]),confirm_state=True);paused.append(dict(adoption_id=a['adoption_id'],revision=state['revision'],state='paused'))
     receipt=dict(schema='seraph.source-compensation-receipt/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=plan['extension_id'],adjudication_digest=digest(decision),contribution_id=plan['contribution_id'],plan_digest=expected_digest,root_withdrawn=True,holds=holds,acceptance_disputed=disputed,adoptions_paused=paused,fenced_jobs=fenced,confidence_reassessment_required=True,physical_edges_deleted=0,model_called=False,current_recheck_required=True)
     return dict(schema=SCHEMA,scope_id=scope_id,principal_id=session.principal_id,operation_id=key,request=request,receipt=receipt)
    saved=self.store._command(session,scope_id,'accept',key,KIND,request,effects)
    compensated_marker(self.store,session,scope_id,decision,saved)
    self.store._event(scope_id,'coalescence_extension',plan['extension_id'],decision['basis']['source_revision'],'assertion.evidence_source_compensated',key)
    return saved['receipt']
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.source_compensate',request,action)
