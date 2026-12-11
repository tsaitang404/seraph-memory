"""Closed decision cancellation metadata; no source content or evidence effect."""
READ='evidence_source_adjudication_withdrawal_preview'
WRITE='evidence_source_adjudication_withdraw'
def schemas(obj):
 key={'type':'string','minLength':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
 common={**{k:key for k in ('scope_id','source_review_job_id','extension_id')},'adjudication_digest':sha,**{k:false for k in ('evidence_appended','confidence_changed','knowledge_accepted','model_called')}}
 return {READ:obj({'schema':{'type':'string','enum':['seraph.source-adjudication-withdrawal-preview/1']},**common,'adjudication_principal_id':key,'decision_actor':key,'actor_is_original_owner':boolean,'withdrawn':boolean,'compensation_required':boolean,'executable':boolean,'read_only':true,'preview_digest':sha}),WRITE:obj({'schema':{'type':'string','enum':['seraph.source-adjudication-withdrawal-receipt/1']},**common,'withdrawal_digest':sha,'withdrawn':true})}
def consistent(name,v,args):
 if args is not None and (v['scope_id'],v['source_review_job_id'])!=(args['scope_id'],args['source_review_job_id']):return False
 if name==READ:return v['actor_is_original_owner']==(v['decision_actor']==v['adjudication_principal_id']) and v['executable']==(v['actor_is_original_owner'] and not v['withdrawn'] and not v['compensation_required'])
 return args is None or args.get('confirm_withdraw') is True
