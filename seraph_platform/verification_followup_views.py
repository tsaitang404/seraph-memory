"""Bounded native report-to-adjudication creation proof; no truth promotion."""
from .core import text,fail,PlatformError
from .queue import JobQueue
from .verification_report_views import VerificationReportViews
from .verification_followup_binding import inspect

class VerificationFollowupViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,parent_job_id):
  key=text(parent_job_id,'parent_job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   parent_view=VerificationReportViews(self.store).get(session,scope_id,key)
   if parent_view['kind']!='knowledge.verify':fail('NOT_FOUND','A verification parent is required.')
   out=dict(schema='seraph.verification-followup-detail/1',scope_id=scope_id,parent_job_id=key,proof_state='unavailable',reason='RECORD_INTEGRITY',adjudication_job_id=None,adjudication_stored_state=None,assertion_id=None,assertion_revision=None,review_revision=None,creation_link_verified=False,adjudication_completion_verified=False,current_inputs_checked=False,factual_truth_proven=False,acceptance_proven=False,read_only=True,model_called=False,knowledge_changed=False)
   if parent_view['proof_state']=='not_saved':out.update(proof_state='not_saved',reason=None);return out
   if parent_view['proof_state']=='unbound':out.update(proof_state='unbound',reason='LEGACY_UNBOUND');return out
   if parent_view['proof_state']=='unavailable':out['reason']=parent_view['reason'];return out
   if parent_view['recorded_assessment_applied']:out.update(proof_state='not_applicable',reason=None);return out
   child_id=parent_view['adjudication_job_id']
   row=self.store.db.execute("SELECT length(CAST(payload_json AS BLOB)) p,length(CAST(input_versions_json AS BLOB)) v,length(CAST(result_json AS BLOB)) r FROM jobs WHERE scope_id=? AND id=? AND kind='knowledge.adjudicate'",(scope_id,child_id)).fetchone()
   if not row:return out
   if row['p']>262144 or row['v']>32768 or row['r'] is not None and row['r']>262144:out['reason']='RECORD_BUDGET';return out
   try:
    queue=JobQueue(self.store);parent=queue.get(session,scope_id,key);child=queue.get(session,scope_id,child_id)
    proof=inspect(self.store,scope_id,parent,child)
    if proof is None:out.update(proof_state='unbound',reason='LEGACY_UNBOUND');return out
    p=child['payload']
    if any(p[k]!=parent_view[k] for k in ('assertion_id','assertion_revision','review_revision')):raise ValueError()
    out.update(proof_state='verified',reason=None,creation_link_verified=True,adjudication_job_id=child_id,adjudication_stored_state=child['state'],**{k:p[k] for k in ('assertion_id','assertion_revision','review_revision')})
   except (PlatformError,ValueError,TypeError,KeyError,RecursionError):pass
   return out
