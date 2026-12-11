"""Public bounded report-to-assessment attribution and stored review selection."""
from .core import text,PlatformError
from .queue import JobQueue
from .verification_report_views import VerificationReportViews
from .verification_assessment_binding import inspect

class VerificationAssessmentViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   report=VerificationReportViews(self.store).get(session,scope_id,key)
   out=dict(schema='seraph.verification-assessment-detail/1',scope_id=scope_id,job_id=key,proof_state='unavailable',reason='RECORD_INTEGRITY',snapshot=None,read_only=True,model_called=False,knowledge_changed=False,current_review_selection_only=True,acceptance_proven=False,factual_truth_proven=False)
   if report['proof_state'] in ('not_saved','unbound','unavailable'):
    out.update(proof_state=report['proof_state'],reason=report['reason']);return out
   if not report['recorded_assessment_applied']:out.update(proof_state='not_applied',reason=None);return out
   try:
    job=JobQueue(self.store).get(session,scope_id,key);snapshot=inspect(self.store,scope_id,job)
    if snapshot is None:out.update(proof_state='unbound',reason='LEGACY_UNBOUND');return out
    out.update(proof_state='verified',reason=None,snapshot=snapshot)
   except (PlatformError,ValueError,KeyError,TypeError,RecursionError):pass
   return out
