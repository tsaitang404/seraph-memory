"""Closed independent source-decision metadata, never append approval."""
READS=frozenset({'evidence_source_adjudication_preview','evidence_source_adjudication_get'})
WRITE='evidence_source_adjudicate'
def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
 flags={k:false for k in ('evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called')}
 verdict={'type':'string','enum':['supports','contradicts','insufficient']};observation=obj({'verdict':verdict,'quotes':{'type':'array','maxItems':10,'items':key},'reason':key})
 ids={k:key for k in ('scope_id','source_review_job_id','extension_id')};receipt={**ids,'adjudication_principal_id':key,'adjudication_operation_id':key,'adjudication_digest':sha,'adjudication_recorded':true,**flags}
 preview={**ids,**{k:key for k in ('assertion_id','source_id','adoption_id','decision_actor','original_adoption_administrator')},'assertion_revision':rev,'source_revision':rev,'reported_by':{'anyOf':[null,key]},**{k:sha for k in ('binding_digest','completion_digest','prior_observation_digest','agent_observation_digest','context_digest','preview_digest')},**{k:boolean for k in ('reporter_known','actor_distinct','actor_is_original_owner')},'read_only':true,'source_truth_proven':false,'independence_proven':false,**{k:v for k,v in flags.items() if k!='model_called'}}
 return {'evidence_source_adjudication_preview':obj({'schema':{'type':'string','enum':['seraph.source-adjudication-preview/1']},**preview}),'evidence_source_adjudicate':obj({'schema':{'type':'string','enum':['seraph.source-adjudication-receipt/1']},**receipt,'verdict':verdict,'current_recheck_required':true}),'evidence_source_adjudication_get':{'anyOf':[null,obj({'schema':{'type':'string','enum':['seraph.source-adjudication-status/1']},**receipt,'inputs_current':boolean,'issuer_authority_current':boolean,'eligible_for_preparation':boolean,'observation':{'anyOf':[null,observation]},'read_only':true})]}}
def consistent(name,v,args):
 if v is None:return True
 if args is not None and (v['scope_id'],v['source_review_job_id'])!=(args['scope_id'],args['source_review_job_id']):return False
 if name.endswith('_preview'):return v['reporter_known']==(v['reported_by'] is not None) and v['actor_distinct']==(v['reported_by'] is not None and v['reported_by']!=v['decision_actor']) and v['actor_is_original_owner']==(v['decision_actor']==v['original_adoption_administrator'])
 if name.endswith('_get'):return (v['observation'] is None or v['inputs_current'] and v['issuer_authority_current']) and v['eligible_for_preparation']==(v['inputs_current'] and v['issuer_authority_current'] and v['observation'] is not None and v['observation']['verdict']=='supports')
 return args is None or args.get('confirm_decide') is True and v['verdict']==args['verdict']
