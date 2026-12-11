"""Closed original creation linkage contract, separate from child completion."""
NAME='verification_followup_get'
def schema(obj):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 return obj(dict(schema={'type':'string','enum':['seraph.verification-followup-detail/1']},scope_id=key,parent_job_id=key,proof_state={'type':'string','enum':['not_saved','unbound','not_applicable','verified','unavailable']},reason=nullable({'type':'string','enum':['LEGACY_UNBOUND','RECORD_BUDGET','RECORD_INTEGRITY']}),adjudication_job_id=nullable(key),adjudication_stored_state=nullable({'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']}),assertion_id=nullable(key),assertion_revision=nullable({'type':'integer','minimum':1}),review_revision=nullable({'type':'integer','minimum':0}),creation_link_verified={'type':'boolean'},adjudication_completion_verified=false,current_inputs_checked=false,factual_truth_proven=false,acceptance_proven=false,read_only={'type':'boolean','enum':[True]},model_called=false,knowledge_changed=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['parent_job_id']!=args['parent_job_id'].strip()):return False
 fields=('adjudication_job_id','adjudication_stored_state','assertion_id','assertion_revision','review_revision')
 state=v['proof_state']
 if state=='verified':return v['creation_link_verified'] and v['reason'] is None and all(v[k] is not None for k in fields)
 if v['creation_link_verified'] or any(v[k] is not None for k in fields):return False
 if state in ('not_saved','not_applicable'):return v['reason'] is None
 if state=='unbound':return v['reason']=='LEGACY_UNBOUND'
 return v['reason'] in ('RECORD_BUDGET','RECORD_INTEGRITY')
