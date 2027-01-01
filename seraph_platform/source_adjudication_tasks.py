"""Owner-bound independent source decision jobs on the existing native queue."""
from .core import digest,encode,fail,PlatformError
from .queue import JobQueue
from .source_review_adjudication import SourceAdjudication
from .evidence_source_reviews import EvidenceSourceReviews,FLAGS
from .coalescence_extension_assessment import validate
KIND='knowledge.evidence-source-adjudicate'
SCHEMA='seraph.source-adjudication-task/1'

def basis(store,session,scope,parent):
 api=SourceAdjudication(store);p,context=api._preview(session,scope,parent);owner=p['original_adoption_administrator'];normalized={**p,'decision_actor':owner,'actor_is_original_owner':True,'actor_distinct':p['reported_by'] is not None and p['reported_by']!=owner};normalized.pop('preview_digest');normalized['preview_digest']=digest(normalized)
 if not normalized['reporter_known'] or not normalized['actor_distinct']:fail('SOURCE_ADJUDICATION_INDEPENDENCE_REQUIRED','A distinct known report author is required.')
 return dict(schema=SCHEMA,principal_id=owner,source_review_job_id=parent,preview=normalized),context

def _current_basis(store,session,scope,payload,refs,*,pending=True):
 # Return the checked basis within the caller's transaction, never cache it
 # across requests or skip the parent/reference/native-decision checks.
 if session is None or type(payload) is not dict or set(payload)!={'schema','principal_id','source_review_job_id','preview'} or payload['schema']!=SCHEMA:return None
 try:
  expected,context=basis(store,session,scope,payload['source_review_job_id']);parent=EvidenceSourceReviews(store)._job(session,scope,payload['source_review_job_id'])
  if payload!=expected or refs!=parent['input_versions']:return None
  if pending and SourceAdjudication(store)._native(session,scope,payload['source_review_job_id']) is not None:return None
  return expected,context
 except PlatformError as e:
  if e.code in ('INSUFFICIENT_SCOPE','UNAUTHENTICATED','SCOPE_RECOVERY_REQUIRED','SCOPE_ROLLED_BACK'):raise
  return None

def inputs_current(store,session,scope,payload,refs,*,pending=True):
 return _current_basis(store,session,scope,payload,refs,pending=pending) is not None

class SourceAdjudicationTasks:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store)
 def _authority(self,session,scope):
  self.store._admin(session)
  for permission in ('read','write','accept','work'):self.store._authorize(session,scope,permission,_fresh=True)
 def _job(self,session,scope,key):
  self.store._authorize(session,scope,'read',_fresh=True)
  row=self.store.db.execute('SELECT length(CAST(payload_json AS BLOB)),length(CAST(input_versions_json AS BLOB)),coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs WHERE scope_id=? AND id=?',(scope,key)).fetchone()
  if row is None:fail('NOT_FOUND','Source decision task is unavailable.')
  if any(v>cap for v,cap in zip(row,(262144,32768,65536))):fail('SOURCE_ADJUDICATION_LIMIT','Complete decision task exceeds its budget.')
  job=self.queue._read(scope,key)
  if job['kind']!=KIND:fail('NOT_FOUND','This is not a source decision task.')
  return job
 def enqueue(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction():
   self._authority(session,scope_id)
   if SourceAdjudication(self.store)._identity(session,scope_id,source_review_job_id)[2]!=session.principal_id:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the original adoption owner may explicitly request this work.')
   return self._enqueue(session,scope_id,source_review_job_id)
 def _enqueue(self,session,scope,parent):
  # Trusted completion/catch-up only: storing the owner as input grants no rights.
  self.store._authorize(session,scope,'read',_fresh=True)
  payload,_=basis(self.store,session,scope,parent)
  if SourceAdjudication(self.store)._native(session,scope,parent) is not None:return dict(state='already_decided',job_id=None,created=False,**FLAGS)
  original=EvidenceSourceReviews(self.store)._job(session,scope,parent);key='source-adjudication-task:'+digest(payload);exists=self.store.db.execute('SELECT 1 FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope,key)).fetchone()
  job=self.queue._enqueue(scope,kind=KIND,dedupe_key=key,payload=payload,input_versions=original['input_versions'],_session=session)
  if exists is None:self.store._event(scope,'coalescence_extension',payload['preview']['extension_id'],payload['preview']['source_revision'],'assertion.evidence_source_adjudication_requested',job['id'])
  return dict(state=job['state'],job_id=job['id'],created=exists is None,**FLAGS)
 def claim(self,session,scope_id,*,job_id=None,lease_seconds=120):
  with self.store.transaction():
   self._authority(session,scope_id)
   if job_id is not None:self._job(session,scope_id,job_id)
   job=self.queue.claim(session,scope_id,kinds=[KIND],job_id=job_id,lease_seconds=lease_seconds)
   return None if job is None else dict(job_id=job['id'],extension_id=job['payload']['preview']['extension_id'],fencing_token=job['fencing_token'],lease_until=job['lease_until'],**FLAGS)
 def get(self,session,scope_id,*,job_id):
  with self.store.transaction(read_only=True):
   job=self._job(session,scope_id,job_id);p=job['payload'];current=inputs_current(self.store,session,scope_id,p,job['input_versions'],pending=job['state']!='succeeded');obs=None;receipt=None
   if job['state']=='succeeded':
    value=job['result']
    try:
     if type(value) is not dict or set(value)!={'schema','request','binding_digest','decision_receipt'} or value['schema']!='seraph.source-adjudication-task-result/1' or value['binding_digest']!=digest(p) or job['completion_digest']!=digest(value['request']):raise ValueError()
     native=SourceAdjudication(self.store)._native(session,scope_id,p['source_review_job_id']);receipt=value['decision_receipt']
     if native is None:raise ValueError()
     expected=dict(schema='seraph.source-adjudication-receipt/1',scope_id=scope_id,source_review_job_id=p['source_review_job_id'],extension_id=p['preview']['extension_id'],adjudication_principal_id=p['principal_id'],adjudication_operation_id=native['operation_id'],adjudication_digest=digest(native),verdict=native['observation']['verdict'],adjudication_recorded=True,current_recheck_required=True,**FLAGS)
     if receipt!=expected or native['observation']!=value['request']:raise ValueError()
     decision=SourceAdjudication(self.store).get(session,scope_id,source_review_job_id=p['source_review_job_id'])
     current=current and decision['inputs_current'] and decision['issuer_authority_current']
     if current:obs=value['request']
    except (KeyError,ValueError,TypeError):fail('SOURCE_ADJUDICATION_UNPROVEN','Saved task result differs from its exact native decision.')
   v=p['preview']
   return dict(schema='seraph.source-adjudication-task-status/1',job_id=job_id,source_review_job_id=p['source_review_job_id'],extension_id=v['extension_id'],assertion_id=v['assertion_id'],assertion_revision=v['assertion_revision'],source_id=v['source_id'],source_revision=v['source_revision'],state=job['state'],attempts=job['attempts'],fencing_token=job['fencing_token'],lease_until=job['lease_until'],error_code=job['error_code'],binding_digest=digest(p),completion_digest=job['completion_digest'],reported_by=job['lease_owner'] if job['result'] is not None else None,inputs_current=bool(current),stored_result_present=job['result'] is not None,observation=obs,decision_receipt=receipt,read_only=True,**FLAGS)
 def context(self,session,scope_id,*,job_id):
  with self.store.transaction(read_only=True):
   job=self._job(session,scope_id,job_id);p=job['payload']
   checked=_current_basis(self.store,session,scope_id,p,job['input_versions'])
   if checked is None:fail('REVISION_CONFLICT','Source decision inputs or prior decision changed.')
   expected,context=checked;agent=EvidenceSourceReviews(self.store).get(session,scope_id,job_id=p['source_review_job_id'])
   result={**context,'schema':'seraph.source-adjudication-context/1','job_id':job_id,'source_review_job_id':p['source_review_job_id'],'binding_digest':digest(p),'agent_observation':agent['observation'],'decision_preview':expected['preview'],'task_versions_current':True,'read_only':True,'guidance':'Independently inspect the exact source and both preserved opinions under the actual owner lease. Opinions are not votes or proof. This context grants no truth, evidence approval, confidence or L3 authority.'}
   if len(encode(result).encode())>262144:fail('SOURCE_ADJUDICATION_LIMIT','Complete independent context exceeds its budget.')
   return result
 def heartbeat(self,session,scope_id,*,job_id,fencing_token,lease_seconds=120):
  with self.store.transaction():
   self._authority(session,scope_id);self._job(session,scope_id,job_id);self.queue.heartbeat(session,scope_id,job_id,fencing_token,lease_seconds=lease_seconds);return self.get(session,scope_id,job_id=job_id)
 def retry(self,session,scope_id,*,job_id,fencing_token,error_code,retryable=True):
  with self.store.transaction():
   self._authority(session,scope_id);self._job(session,scope_id,job_id);self.queue.retry(session,scope_id,job_id,fencing_token,error_code=error_code,retryable=retryable);return self.get(session,scope_id,job_id=job_id)
 def report(self,session,scope_id,*,job_id,fencing_token,verdict,quotes,reason):
  from .source_review_delivery import SourceReviewDelivery
  submission=dict(verdict=verdict,quotes=quotes,reason=reason)
  # Reuse exact bounded report shape, excluding transport-only identity metadata.
  from .client import ClientError
  try:SourceReviewDelivery._payload(dict(job_id=job_id,fencing_token=fencing_token,binding_digest='0'*64,**submission))
  except ClientError:fail('INPUT_INVALID','Use an exact bounded source decision observation.')
  with self.store.transaction():
   self._authority(session,scope_id);job=self._job(session,scope_id,job_id);p=job['payload']
   if p['principal_id']!=session.principal_id:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption owner may submit this task.')
   context={};completed_value={}
   def prepare():context.update(self.context(session,scope_id,job_id=job_id))
   def effect():
    raw=dict(schema='seraph.extension-assessment-response/1',extension_id=context['extension_id'],source_id=context['source']['source_id'],source_revision=context['source']['source_revision'],**submission);observation=validate(encode(raw),context)
    receipt=SourceAdjudication(self.store).decide(session,scope_id,source_review_job_id=p['source_review_job_id'],expected_digest=p['preview']['preview_digest'],**observation,operation_id='source-adjudication-task:'+job_id+':'+str(fencing_token),confirm_decide=True,_prepared_preview=p['preview'],_prepared_context=context)
    completed_value.update(dict(schema='seraph.source-adjudication-task-result/1',request=observation,binding_digest=digest(p),decision_receipt=receipt))
    return completed_value
   completed=self.queue.complete(session,scope_id,job_id,fencing_token,result=submission,effect=effect,prepare=prepare)
   if completed['state']=='succeeded' and completed_value:
    v=p['preview'];return dict(schema='seraph.source-adjudication-task-status/1',job_id=job_id,source_review_job_id=p['source_review_job_id'],extension_id=v['extension_id'],assertion_id=v['assertion_id'],assertion_revision=v['assertion_revision'],source_id=v['source_id'],source_revision=v['source_revision'],state=completed['state'],attempts=completed['attempts'],fencing_token=completed['fencing_token'],lease_until=completed['lease_until'],error_code=completed['error_code'],binding_digest=digest(p),completion_digest=completed['completion_digest'],reported_by=completed['lease_owner'],inputs_current=True,stored_result_present=True,observation=completed_value['request'],decision_receipt=completed_value['decision_receipt'],read_only=True,**FLAGS)
   return self.get(session,scope_id,job_id=job_id)
