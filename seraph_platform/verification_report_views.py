"""Bounded read-only native report attribution; never current truth or acceptance."""
import math
from .core import text,fail,PlatformError
from .models import strict_json
from .queue import JobQueue
from .verification_report_binding import inspect

class VerificationReportViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute("SELECT id,scope_id,kind,state,length(CAST(payload_json AS BLOB)) p,length(CAST(input_versions_json AS BLOB)) v,length(CAST(result_json AS BLOB)) r FROM jobs WHERE scope_id=? AND id=? AND kind IN ('knowledge.verify','knowledge.adjudicate')",(scope_id,key)).fetchone()
   if not row:fail('NOT_FOUND','Verification report is unavailable in this scope.')
   out=dict(schema='seraph.verification-report-detail/1',scope_id=scope_id,job_id=key,kind=row['kind'],stored_state=row['state'],proof_state='unavailable',reason='RECORD_INTEGRITY',assertion_id=None,assertion_revision=None,review_revision=None,outcome=None,reported_confidence=None,recorded_assessment_applied=None,adjudication_job_id=None,completion_verified=False,adjudication_reference_verified=False,current_inputs_checked=False,factual_truth_proven=False,acceptance_proven=False,read_only=True,model_called=False,knowledge_changed=False)
   if row['p']>262144 or row['v']>32768 or row['r'] is not None and row['r']>262144:out['reason']='RECORD_BUDGET';return out
   try:
    job=JobQueue(self.store).get(session,scope_id,key);p=job['payload']
    aid=text(p['assertion_id'],'assertion_id')
    if type(p['assertion_revision']) is not int or p['assertion_revision']<1 or type(p['review_revision']) is not int or p['review_revision']<0:raise ValueError()
    out.update(assertion_id=aid,assertion_revision=p['assertion_revision'],review_revision=p['review_revision'])
    if job['state']!='succeeded':
     if job['result'] is not None:raise ValueError()
     out.update(proof_state='not_saved',reason=None);return out
    proof=inspect(self.store,scope_id,job)
    if proof is None:out.update(proof_state='unbound',reason='LEGACY_UNBOUND');return out
    result=job['result'];s=result['submission'];applied=result['applied'];confidence=s['confidence'];followup=result.get('adjudication_job_id')
    if s['outcome'] not in ('verified','rejected','uncertain') or type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1 or type(applied) is not bool or s['apply_assessment'] is not applied:raise ValueError()
    if not applied:
     followup=text(followup,'adjudication_job_id')
    elif followup is not None:raise ValueError()
    out.update(proof_state='verified',reason=None,completion_verified=True,outcome=s['outcome'],reported_confidence=confidence,recorded_assessment_applied=applied,adjudication_job_id=followup)
   except (PlatformError,ValueError,TypeError,KeyError,RecursionError):
    out.update(proof_state='unavailable',reason='RECORD_INTEGRITY',assertion_id=None,assertion_revision=None,review_revision=None)
   return out
