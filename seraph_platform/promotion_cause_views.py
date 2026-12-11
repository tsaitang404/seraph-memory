"""Read-only exact report-to-current-automatic-acceptance transaction proof."""
from .core import text,PlatformError
from .queue import JobQueue
from .verification_assessment_views import VerificationAssessmentViews
from .promotion_review_binding import for_report

class PromotionCauseViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,job_id):
  key=text(job_id,'job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   assessment=VerificationAssessmentViews(self.store).get(session,scope_id,key)
   out=dict(schema='seraph.promotion-cause-detail/1',scope_id=scope_id,job_id=key,proof_state='unavailable',reason='RECORD_INTEGRITY',link=None,current_eligibility_checked=False,complete_graph_proven=False,factual_truth_proven=False,read_only=True,model_called=False,knowledge_changed=False)
   if assessment['proof_state']!='verified':out.update(proof_state=assessment['proof_state'],reason=assessment['reason']);return out
   try:
    job=JobQueue(self.store).get(session,scope_id,key);link=for_report(self.store,scope_id,job)
    if link is None:out.update(proof_state='not_proven',reason='CURRENT_LINK_NOT_PROVEN');return out
    out.update(proof_state='verified',reason=None,link=link)
   except PlatformError as error:
    out['reason']='RECORD_BUDGET' if error.code in ('ACCEPTANCE_INPUT_LIMIT','ADJUSTMENT_INPUT_LIMIT') else 'RECORD_INTEGRITY'
   except (ValueError,TypeError,KeyError,RecursionError):pass
   return out
