"""Closed current automatic-policy snapshot, not a retrieval/truth guarantee."""
NAME='acceptance_eligibility_get'
def schema(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0};false={'type':'boolean','enum':[False]};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 return obj(dict(schema={'type':'string','enum':['seraph.acceptance-policy-eligibility/1']},scope_id=key,assertion_id=key,state={'type':'string','enum':['qualified','blocked','not_checked','unavailable']},reason=nullable({'type':'string','enum':['ACCEPTANCE_NOT_PROVEN','CHECK_UNAVAILABLE']}),acceptance_proof_state={'type':'string','enum':['verified','not_recorded','unbound','unavailable']},acceptance_revision=nullable(rev),accepted_assertion_revision=nullable(rev),decision_status=nullable({'type':'string','enum':['accepted','disputed','retracted']}),current_assertion_revision=rev,policy_revision=nullable(count),verification_policy_revision=nullable(count),automatic_promotion_enabled=nullable({'type':'boolean'}),guarded_policy_ready=nullable({'type':'boolean'}),effective_min_confidence=nullable({'type':'number','minimum':0,'maximum':1}),independent_sources=nullable(count),reasons={'type':'array','maxItems':66,'items':{'type':'string','pattern':'^[A-Z0-9_]{1,80}$'}},eligibility_checked={'type':'boolean'},checked_at={'type':'number'},read_only={'type':'boolean','enum':[True]},model_called=false,knowledge_changed=false,retrieval_acceptance_verified=false,promotion_cause_proven=false,factual_truth_proven=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['assertion_id']!=args['assertion_id'].strip()):return False
 proven=v['acceptance_proof_state']=='verified';target=('acceptance_revision','accepted_assertion_revision','decision_status');fields=('policy_revision','verification_policy_revision','automatic_promotion_enabled','guarded_policy_ready','effective_min_confidence','independent_sources')
 if proven:
  if any(v[k] is None for k in target) or v['accepted_assertion_revision']>v['current_assertion_revision']:return False
 elif any(v[k] is not None for k in target):return False
 if v['state'] in ('qualified','blocked'):
  if not proven or not v['eligibility_checked'] or v['reason'] is not None or any(v[k] is None for k in fields) or v['reasons']!=sorted(set(v['reasons'])):return False
  expected=set()
  if not v['automatic_promotion_enabled']:expected.add('AUTOMATIC_PROMOTION_DISABLED')
  if v['decision_status']!='accepted':expected.add('STORED_DECISION_NOT_ACCEPTED')
  reasons=set(v['reasons']);reserved={'AUTOMATIC_PROMOTION_DISABLED','STORED_DECISION_NOT_ACCEPTED'}
  if reasons&reserved!=expected or bool(reasons-reserved)==v['guarded_policy_ready']:return False
  return (v['state']=='qualified')==(not reasons)
 if v['eligibility_checked'] or v['reasons'] or any(v[k] is not None for k in fields):return False
 return (not proven and v['reason']=='ACCEPTANCE_NOT_PROVEN') if v['state']=='not_checked' else proven and v['reason']=='CHECK_UNAVAILABLE'
