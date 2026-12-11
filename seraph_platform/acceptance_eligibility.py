"""Read-only guarded promotion-policy check for the proven stored L3 version.

This does not redefine manual acceptance or prove retrieval, truth or causation.
"""
import math,re
from .core import text,PlatformError
from .acceptance_proof_views import AcceptanceProofViews
from .promotion import Promotion

class AcceptanceEligibility:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,assertion_id):
  aid=text(assertion_id,'assertion_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   proof=AcceptanceProofViews(self.store).get(session,scope_id,aid)
   out=dict(schema='seraph.acceptance-policy-eligibility/1',scope_id=scope_id,assertion_id=aid,state='not_checked',reason='ACCEPTANCE_NOT_PROVEN',acceptance_proof_state=proof['proof_state'],acceptance_revision=proof['acceptance_revision'],accepted_assertion_revision=proof['accepted_assertion_revision'],decision_status=proof['status'],current_assertion_revision=proof['current_assertion_revision'],policy_revision=None,verification_policy_revision=None,automatic_promotion_enabled=None,guarded_policy_ready=None,effective_min_confidence=None,independent_sources=None,reasons=[],eligibility_checked=False,checked_at=self.store.clock(),read_only=True,model_called=False,knowledge_changed=False,retrieval_acceptance_verified=False,promotion_cause_proven=False,factual_truth_proven=False)
   if proof['proof_state']!='verified':return out
   out.update(state='unavailable',reason='CHECK_UNAVAILABLE')
   try:
    report=Promotion(self.store).check(session,scope_id,aid,assertion_revision=proof['accepted_assertion_revision'])
    if (report['engine']!='guarded-promotion-v2' or report['assertion_id']!=aid or report['assertion_revision']!=proof['accepted_assertion_revision'] or report['current_revision']!=proof['current_assertion_revision'] or type(report['ready']) is not bool or type(report['enabled']) is not bool):raise ValueError()
    for k in ('policy_revision','verification_policy_revision','independent_sources'):
     if type(report[k]) is not int or report[k]<0:raise ValueError()
    threshold=report['effective_min_confidence']
    if type(threshold) not in (int,float) or not math.isfinite(threshold) or not 0<=threshold<=1:raise ValueError()
    reasons=report['reasons']
    if not isinstance(reasons,list) or len(reasons)>64 or any(not isinstance(r,str) or re.fullmatch('[A-Z0-9_]{1,80}',r) is None for r in reasons) or bool(reasons)==report['ready']:raise ValueError()
    reasons=set(reasons)
    if not report['enabled']:reasons.add('AUTOMATIC_PROMOTION_DISABLED')
    if proof['status']!='accepted':reasons.add('STORED_DECISION_NOT_ACCEPTED')
    out.update(state='blocked' if reasons else 'qualified',reason=None,policy_revision=report['policy_revision'],verification_policy_revision=report['verification_policy_revision'],automatic_promotion_enabled=report['enabled'],guarded_policy_ready=report['ready'],effective_min_confidence=threshold,independent_sources=report['independent_sources'],reasons=sorted(reasons),eligibility_checked=True)
   except (PlatformError,ValueError,KeyError,TypeError,RecursionError):pass
   return out
