"""Closed native acceptance operation summary with no effective-truth claim."""
NAME='acceptance_proof_get'
def schema(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 return obj(dict(schema={'type':'string','enum':['seraph.acceptance-operation-detail/1']},scope_id=key,assertion_id=key,proof_state={'type':'string','enum':['verified','not_recorded','unbound','unavailable']},reason=nullable({'type':'string','enum':['RECORD_INTEGRITY','RECORD_BUDGET']}),acceptance_revision=nullable(rev),accepted_assertion_revision=nullable(rev),status=nullable({'type':'string','enum':['accepted','disputed','retracted']}),current_assertion_revision=rev,accepted_version_is_current={'type':'boolean'},acceptance_operation_verified={'type':'boolean'},effective_acceptance_checked=false,factual_truth_proven=false,stored_operation_only=true,read_only=true,model_called=false,knowledge_changed=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['assertion_id']!=args['assertion_id'].strip()):return False
 if v['proof_state']=='verified':return v['reason'] is None and v['acceptance_operation_verified'] and v['acceptance_revision'] is not None and v['status'] is not None and v['accepted_assertion_revision'] is not None and v['accepted_assertion_revision']<=v['current_assertion_revision'] and v['accepted_version_is_current']==(v['accepted_assertion_revision']==v['current_assertion_revision'])
 if v['acceptance_operation_verified'] or v['accepted_version_is_current'] or any(v[k] is not None for k in ('acceptance_revision','accepted_assertion_revision','status')):return False
 return v['reason'] in ('RECORD_INTEGRITY','RECORD_BUDGET') if v['proof_state']=='unavailable' else v['reason'] is None
