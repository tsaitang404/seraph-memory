"""Closed platform transaction causality, never a proof of factual correctness."""
NAME='promotion_cause_get'
def schema(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 link=obj(dict(job_id=key,assertion_id=key,assertion_revision=rev,review_revision=rev,acceptance_revision=rev,causal_binding_verified=true,current_eligibility_checked=false,factual_truth_proven=false))
 return obj(dict(schema={'type':'string','enum':['seraph.promotion-cause-detail/1']},scope_id=key,job_id=key,proof_state={'type':'string','enum':['verified','not_proven','not_saved','not_applied','unbound','unavailable']},reason=nullable({'type':'string','enum':['CURRENT_LINK_NOT_PROVEN','LEGACY_UNBOUND','RECORD_INTEGRITY','RECORD_BUDGET']}),link=nullable(link),current_eligibility_checked=false,complete_graph_proven=false,factual_truth_proven=false,read_only=true,model_called=false,knowledge_changed=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['job_id']!=args['job_id'].strip()):return False
 state=v['proof_state']
 if state=='verified':return v['reason'] is None and v['link'] is not None and v['link']['job_id']==v['job_id']
 if v['link'] is not None:return False
 if state in ('not_saved','not_applied'):return v['reason'] is None
 if state=='unbound':return v['reason']=='LEGACY_UNBOUND'
 if state=='not_proven':return v['reason']=='CURRENT_LINK_NOT_PROVEN'
 return v['reason'] in ('RECORD_INTEGRITY','RECORD_BUDGET')
