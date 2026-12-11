"""Closed exact preview, approval and native atomic source-append contracts."""
READ='evidence_review_prepare'
WRITES=frozenset({'evidence_review_approve','evidence_review_apply'})

def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
 ids={'scope_id':key,'extension_id':key,'assertion_id':key,'assertion_revision':rev}
 return {READ:obj({**ids,'schema':{'type':'string','enum':['seraph.evidence-review-preparation/1']},'job_id':key,'source_id':key,'source_revision':rev,'adoption_id':key,'preparation_digest':sha,'approval_required':true,'evidence_appended':false,'source_truth_proven':false,'independence_proven':false,'read_only':true}),
 'evidence_review_approve':obj({**ids,'schema':{'type':'string','enum':['seraph.evidence-review-approval/1']},'source_id':key,'source_revision':rev,'approval_principal_id':key,'approval_operation_id':key,'approval_digest':sha,'preparation_digest':sha,'approval_recorded':true,'evidence_appended':false,'knowledge_accepted':false,'current_recheck_required':true}),
 'evidence_review_apply':obj({**ids,'schema':{'type':'string','enum':['seraph.coalescence-extension-apply/1']},'adoption_id':key,'adoption_state_revision':rev,'contribution_id':key,'registration_operation_id':key,'inventory_digest':sha,'evidence_appended':true,'routing_revalidated':true,'current_recheck_required':true,'knowledge_accepted':false,'confidence_transferred':false,'acceptance_transferred':false,'independent_support_created':false})}

def consistent(name,value,args):
 if args is None:return True
 if name==READ:return (value['extension_id'],value['job_id'])==(args['extension_id'],args['job_id']) and value['scope_id']==args['scope_id']
 if name=='evidence_review_approve':return args.get('confirm_approve') is True and value['scope_id']==args['scope_id'] and (value['extension_id'],value['preparation_digest'])==(args['extension_id'],args['preparation_digest'])
 return args.get('confirm_apply') is True and value['scope_id']==args['scope_id']
