"""Explicit generation metadata: no observation, confidence or approval output."""
READ='evidence_source_review_reevaluation_preview'
WRITE='evidence_source_review_reevaluate'
def schemas(obj):
 key={'type':'string','minLength':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'}
 common={**{k:key for k in ('scope_id','source_review_job_id','extension_id')},**{k:false for k in ('evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called')}}
 return {READ:obj({'schema':{'type':'string','enum':['seraph.source-review-reevaluation-preview/1']},**common,**{k:sha for k in ('adjudication_digest','withdrawal_digest','source_binding_digest','preview_digest')},**{k:key for k in ('decision_actor','original_adoption_administrator')},'actor_is_original_owner':boolean,'current_job_id':{'anyOf':[null,key]},'rounds':{'type':'integer','minimum':0,'maximum':16},'maximum_rounds':{'type':'integer','enum':[16]},'executable':boolean,'read_only':true}),WRITE:obj({'schema':{'type':'string','enum':['seraph.source-review-reevaluation-receipt/1']},**common,'job_id':key,'generation_digest':sha,'state':{'type':'string','enum':['queued']},'created':true,'current_recheck_required':true})}
def consistent(name,v,args):
 if args is not None and (v['scope_id'],v['source_review_job_id'])!=(args['scope_id'],args['source_review_job_id']):return False
 if name==READ:return v['actor_is_original_owner']==(v['decision_actor']==v['original_adoption_administrator']) and v['executable']==(v['actor_is_original_owner'] and v['current_job_id']==v['source_review_job_id'] and v['rounds']<v['maximum_rounds'])
 return args is None or args.get('confirm_request') is True
