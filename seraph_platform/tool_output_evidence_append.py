"""Closed policy and delegated execution contracts; settings never grant identity."""
READS=frozenset({'evidence_append_policy_get','evidence_append_preview'})
WRITES=frozenset({'evidence_append_policy_configure','evidence_append_execute'})

def schemas(obj,application):
 key={'type':'string','minLength':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'};score={'type':'number','minimum':0,'maximum':1}
 nullable=lambda item:{'anyOf':[null,item]}
 values=obj({'enabled':boolean,'append_at':score,'confirm_below':score})
 policy={'schema':{'type':'string','enum':['seraph.evidence-append-policy/1']},'revision':count,'source_id':nullable(key),'values':values,'reason':nullable(key)}
 return {'evidence_append_policy_get':obj({**policy,'read_only':true}),
 'evidence_append_policy_configure':obj({**policy,'read_only':false,'policy_recorded':true,'knowledge_changed':false,'model_called':false}),
 'evidence_append_preview':obj({'schema':{'type':'string','enum':['seraph.automatic-evidence-decision/1']},'scope_id':key,'extension_id':key,'policy_revision':count,'assertion_id':key,'assertion_revision':rev,'confidence':nullable(score),'eligible':boolean,'reasons':{'type':'array','maxItems':32,'items':key},'agent_confirmation_required':boolean,'assessment_job_id':nullable(key),'preparation_digest':nullable(sha),'binding_digest':sha,'input_digest':sha,'evidence_appended':false,'model_called':false,'read_only':true}),
 'evidence_append_execute':obj({'schema':{'type':'string','enum':['seraph.automatic-evidence-append/1']},'scope_id':key,'extension_id':key,'decision_digest':sha,'policy_revision':rev,'application':application,'policy_delegated':true,'model_called':false,'knowledge_accepted':false})}

def consistent(name,value,args):
 if name.startswith('evidence_append_policy_'):
  if value['values']['confirm_below']>value['values']['append_at'] or (value['revision']==0)!=(value['source_id'] is None):return False
  if name=='evidence_append_policy_configure' and args is not None:return value['revision']==args['expected_revision']+1 and value['values']==args['values']
  return args is None or args.get('policy_revision') is None or value['revision']==args['policy_revision']
 if args is not None and (value['scope_id']!=args['scope_id'] or value['extension_id']!=args['extension_id']):return False
 if name=='evidence_append_preview':return value['eligible']==(not value['reasons']) and len(set(value['reasons']))==len(value['reasons']) and (not value['eligible'] or value['preparation_digest'] is not None and value['assessment_job_id'] is not None and not value['agent_confirmation_required'])
 return value['application']['scope_id']==value['scope_id'] and value['application']['extension_id']==value['extension_id'] and (args is None or value['decision_digest']==args['expected_digest'])
