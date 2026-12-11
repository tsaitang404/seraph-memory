"""Exact assessment operation proof and latest stored selection are separate."""
NAME='verification_assessment_get'
def schema(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]};confidence={'type':'number','minimum':0,'maximum':1};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
 snapshot=obj(dict(job_id=key,assertion_id=key,assertion_revision=rev,assessment_review_revision=rev,returned_review_revision=rev,assessment_status={'type':'string','enum':['verified','rejected','needs_review']},assessment_confidence=confidence,current_assertion_revision=rev,current_selected_review_revision={'type':'integer','minimum':0},current_review_status={'type':'string','enum':['unassessed','verified','rejected','needs_review']},current_review_confidence=nullable(confidence),assessment_is_latest={'type':'boolean'},assessment_operation_verified=true,current_source_validity_checked=false,acceptance_proven=false,factual_truth_proven=false))
 return obj(dict(schema={'type':'string','enum':['seraph.verification-assessment-detail/1']},scope_id=key,job_id=key,proof_state={'type':'string','enum':['verified','not_saved','not_applied','unbound','unavailable']},reason=nullable({'type':'string','enum':['LEGACY_UNBOUND','RECORD_INTEGRITY','RECORD_BUDGET']}),snapshot=nullable(snapshot),read_only=true,model_called=false,knowledge_changed=false,current_review_selection_only=true,acceptance_proven=false,factual_truth_proven=false))
def consistent(v,args):
 if args is not None and (v['scope_id']!=args['scope_id'].strip() or v['job_id']!=args['job_id'].strip()):return False
 state=v['proof_state'];s=v['snapshot']
 if state=='verified':
  if s is None or v['reason'] is not None or s['job_id']!=v['job_id'] or s['returned_review_revision']<s['assessment_review_revision']:return False
  if s['assessment_is_latest']!=(s['current_assertion_revision']==s['assertion_revision'] and s['current_selected_review_revision']==s['assessment_review_revision']):return False
  if s['current_selected_review_revision']==0 and (s['current_review_status']!='unassessed' or s['current_review_confidence'] is not None):return False
  if s['assessment_is_latest'] and (s['current_review_status']!=s['assessment_status'] or s['current_review_confidence']!=s['assessment_confidence']):return False
  return True
 if s is not None:return False
 if state in ('not_saved','not_applied'):return v['reason'] is None
 return v['reason']=='LEGACY_UNBOUND' if state=='unbound' else v['reason'] in ('RECORD_INTEGRITY','RECORD_BUDGET')
