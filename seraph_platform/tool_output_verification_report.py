"""Closed native report proof summary; no prompt, source text or operator reason."""
NAME='verification_report_get'
def schema(obj):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};nullable=lambda x:{'anyOf':[{'type':'null'},x]}
 return obj(dict(schema={'type':'string','enum':['seraph.verification-report-detail/1']},scope_id=key,job_id=key,kind={'type':'string','enum':['knowledge.verify','knowledge.adjudicate']},stored_state={'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},proof_state={'type':'string','enum':['not_saved','unbound','verified','unavailable']},reason=nullable({'type':'string','enum':['LEGACY_UNBOUND','RECORD_BUDGET','RECORD_INTEGRITY']}),assertion_id=nullable(key),assertion_revision=nullable({'type':'integer','minimum':1}),review_revision=nullable({'type':'integer','minimum':0}),outcome=nullable({'type':'string','enum':['verified','rejected','uncertain']}),reported_confidence=nullable({'type':'number','minimum':0,'maximum':1}),recorded_assessment_applied=nullable({'type':'boolean'}),adjudication_job_id=nullable(key),completion_verified={'type':'boolean'},adjudication_reference_verified=false,current_inputs_checked=false,factual_truth_proven=false,acceptance_proven=false,read_only={'type':'boolean','enum':[True]},model_called=false,knowledge_changed=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['job_id']!=args['job_id'].strip()):return False
 state=v['proof_state'];target=all(v[k] is not None for k in ('assertion_id','assertion_revision','review_revision'))
 if state=='verified':return v['completion_verified'] and target and v['stored_state']=='succeeded' and v['reason'] is None and v['outcome'] is not None and v['reported_confidence'] is not None and type(v['recorded_assessment_applied']) is bool and ((v['adjudication_job_id'] is None)==v['recorded_assessment_applied'])
 if v['completion_verified'] or any(v[k] is not None for k in ('outcome','reported_confidence','recorded_assessment_applied','adjudication_job_id')):return False
 if state=='not_saved':return target and v['stored_state']!='succeeded' and v['reason'] is None
 if state=='unbound':return target and v['stored_state']=='succeeded' and v['reason']=='LEGACY_UNBOUND'
 return v['reason'] in ('RECORD_BUDGET','RECORD_INTEGRITY')
