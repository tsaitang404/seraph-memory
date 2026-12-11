"""Closed metadata-only discovery and current approval status."""
NAMES=frozenset({'evidence_review_approval_list','evidence_review_approval_get'})
def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
 cursor=obj({'approval_principal_id':key,'approval_operation_id':key});item=obj({'approval_principal_id':key,'approval_operation_id':key,'assertion_id':key,'assertion_revision':rev})
 status={**{k:key for k in ('scope_id','extension_id','approval_principal_id','approval_operation_id','assertion_id','source_id','adoption_id','job_id')},'assertion_revision':rev,'source_revision':rev,'preparation_digest':sha,'approval_digest':{'anyOf':[null,sha]},**{k:boolean for k in ('inputs_current','issuer_authority_current','content_suppressed','source_support_active','actual_adoption_administrator','eligible_for_apply')},'apply_recheck_required':true,'knowledge_accepted':false,'read_only':true}
 return {'evidence_review_approval_list':obj({'schema':{'type':'string','enum':['seraph.evidence-approval-list/1']},'scope_id':key,'extension_id':key,'items':{'type':'array','maxItems':25,'items':item},'has_more':boolean,'next_after':{'anyOf':[null,cursor]},'read_only':true,'current_state_checked':false}),'evidence_review_approval_get':obj({'schema':{'type':'string','enum':['seraph.evidence-approval-status/1']},**status})}
def consistent(name,v,args):
 if args is not None and (v['scope_id'],v['extension_id'])!=(args['scope_id'],args['extension_id']):return False
 if name.endswith('_list'):
  keys=[(r['approval_principal_id'],r['approval_operation_id']) for r in v['items']]
  if keys!=sorted(set(keys)) or v['has_more']!=(v['next_after'] is not None):return False
  if args is not None and keys and args.get('after_principal_id') is not None and keys[0]<=(args['after_principal_id'],args['after_operation_id']):return False
  return not v['has_more'] or bool(keys) and (v['next_after']['approval_principal_id'],v['next_after']['approval_operation_id'])==keys[-1]
 if args is not None and (v['approval_principal_id'],v['approval_operation_id'])!=(args['approval_principal_id'],args['approval_operation_id']):return False
 return (not v['content_suppressed'] or v['approval_digest'] is None) and (not v['eligible_for_apply'] or v['inputs_current'] and v['issuer_authority_current'] and v['actual_adoption_administrator'] and not v['content_suppressed'] and not v['source_support_active'] and v['approval_digest'] is not None)
