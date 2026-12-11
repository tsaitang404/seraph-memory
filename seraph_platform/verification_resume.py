"""Explicit bounded resumption of unchanged failed verification work, not new truth."""
import re
from .core import fail,revision,text
from .privacy import credential_like
from .verification import Verification

def bound_task(job):
 p=job.get('payload');versions=job.get('input_versions')
 if not isinstance(p,dict) or not isinstance(versions,list):return False
 key=p.get('assertion_id');version=p.get('assertion_revision');review=p.get('review_revision');epoch=p.get('evidence_epoch');endpoint=p.get('endpoint_review_digest')
 if (not isinstance(key,str) or not key or type(version) is not int or version<1 or type(review) is not int or review<0
     or type(epoch) is not int or epoch<0 or not isinstance(endpoint,str) or re.fullmatch('[0-9a-f]{64}',endpoint) is None):return False
 if review==0 and p.get('trigger') not in ('initial_extraction_review/v1','structural_conflict/v1','pending_evidence_confirmation/v1'):return False
 if job['kind']=='knowledge.adjudicate' and (not isinstance(p.get('report_job_id'),str) or not p['report_job_id']):return False
 def ref(kind,rev):return any(isinstance(r,dict) and r.get('type')==kind and r.get('id')==key and type(r.get('revision')) is int and r['revision']==rev for r in versions)
 return ref('assertion',version) and (review==0 or ref('review',review))


class VerificationResume:
 def __init__(self,store):self.store=store
 def apply(self,session,scope_id,job_id,*,expected_fencing_token,expected_input_digest,reason,operation_id,additional_attempts=3,confirm_resume=False):
  revision(expected_fencing_token);job_id=text(job_id,'job_id');reason=text(reason,'reason',1500)
  expected_input_digest=text(expected_input_digest,'expected_input_digest',64)
  if confirm_resume is not True:fail('CONFIRMATION_REQUIRED','Explicitly confirm this bounded task resumption.')
  if type(additional_attempts) is not int or not 1<=additional_attempts<=10 or re.fullmatch('[0-9a-f]{64}',expected_input_digest) is None:
   fail('INPUT_INVALID','Use one to ten additional attempts and the exact native task input digest.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in a resumption reason.')
  payload=dict(job_id=job_id,expected_fencing_token=expected_fencing_token,expected_input_digest=expected_input_digest,reason=reason,additional_attempts=additional_attempts,confirm_resume=True)
  with self.store.transaction():
   for permission in ('read','write','work','accept'):self.store._authorize(session,scope_id,permission)
   def action():
    api=Verification(self.store);job=api.get(session,scope_id,job_id)
    if job['fencing_token']!=expected_fencing_token or job['input_digest']!=expected_input_digest:
     fail('REVISION_CONFLICT','Task generation or original input identity changed.')
    if job['state']!='failed' or job['result'] is not None or job['completion_digest'] is not None or job['lease_until'] is not None:
     fail('VERIFICATION_RESUME_BLOCKED','Only failed native tasks without recorded effects may resume.')
    if not bound_task(job):fail('VERIFICATION_RESUME_BLOCKED','An exact native version and evidence binding is required; legacy unbound tasks cannot be adopted.')
    if not api.queue._input_current(scope_id,job['kind'],job['payload'],job['input_versions']):
     fail('REVISION_CONFLICT','Task inputs or policy changed; inspect the current knowledge instead.')
    if not 0<=job['attempts']<=job['max_attempts']<=100 or job['fencing_token']<job['attempts']:
     fail('MAPPING_INTEGRITY','Native task counters are inconsistent.')
    maximum=job['max_attempts']+additional_attempts
    if maximum>100:fail('VERIFICATION_BUDGET_LIMIT','The native cumulative task attempt ceiling is 100.')
    now=self.store.clock();fence=expected_fencing_token+1
    # Original payload, input digest and attempt count remain intact. The
    # command ledger below records the approved budget extension separately.
    self.store.db.execute("UPDATE jobs SET state='queued',max_attempts=?,run_after=?,lease_owner=NULL,lease_until=NULL,fencing_token=?,retry_digest=NULL,updated_at=? WHERE id=? AND scope_id=?",(maximum,now,fence,now,job_id,scope_id))
    self.store._event(scope_id,'verification',job_id,fence,'verification.resumed',operation_id)
    return dict(schema='seraph.verification-resume/1',job_id=job_id,kind=job['kind'],state='queued',input_digest=job['input_digest'],
      attempts=job['attempts'],previous_max_attempts=job['max_attempts'],max_attempts=maximum,previous_fencing_token=expected_fencing_token,
      fencing_token=fence,run_after=now,previous_error_code=job['error_code'],previous_retry_digest=job['retry_digest'],previous_updated_at=job['updated_at'],reason=reason,resumed=True,attempts_preserved=True,knowledge_changed=False,model_called=False)
   return self.store._command(session,scope_id,'accept',operation_id,'verification.resume',payload,action)
