READS={'evidence_source_compensation_preview','evidence_source_compensation_get'}
WRITE='evidence_source_compensate'
def schemas(obj,outputs):
 key={'type':'string','minLength':1};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1};zero={'type':'integer','enum':[0]};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};boolean={'type':'boolean'};null={'type':'null'}
 common={k:key for k in ('scope_id','source_review_job_id','extension_id','contribution_id')};base=outputs['evidence_source_adjudication_compensation_preview']['properties']
 adoption=obj({'adoption_id':key,'principal_id':key,'native_digest':sha,'lifecycle':base['adoption_lifecycle']})
 plan=obj({'schema':{'type':'string','enum':['seraph.source-compensation-execution-preview/1']},**common,'adjudication_digest':sha,'attribution_digest':sha,'impact':base['impact'],'targets':base['targets'],'adoptions':{'type':'array','minItems':1,'maxItems':1000,'items':adoption},'blockers':{'type':'array','uniqueItems':True,'items':{'type':'string','enum':['SOURCE_USE_BLOCKED','MIGRATION_REVIEW_REQUIRED','TARGET_WITHDRAWN','ADOPTION_OWNER_REQUIRED']}},'executable':boolean,'read_only':true,'withdrawal_authorized':false,'model_called':false,'physical_edges_deleted':zero,'preview_digest':sha})
 hold=obj({'assertion_id':key,'assertion_revision':rev,'feedback_id':key,'review_revision':rev,'status':{'type':'string','enum':['needs_review']},'confidence':null,'verification_job_id':{'anyOf':[null,key]},'historical_reconciliation_required':boolean})
 accepted=obj({'assertion_id':key,'accepted_revision':rev,'acceptance_revision':rev,'status':{'type':'string','enum':['disputed']}})
 receipt=obj({'schema':{'type':'string','enum':['seraph.source-compensation-receipt/1']},**common,'adjudication_digest':sha,'plan_digest':sha,'root_withdrawn':true,'holds':{'type':'array','minItems':1,'maxItems':1001,'items':hold},'acceptance_disputed':{'type':'array','maxItems':1001,'items':accepted},'adoptions_paused':{'type':'array','maxItems':1000,'items':obj({'adoption_id':key,'revision':rev,'state':{'type':'string','enum':['paused']}})},'fenced_jobs':count,'confidence_reassessment_required':true,'physical_edges_deleted':zero,'model_called':false,'current_recheck_required':true})
 return {'evidence_source_compensation_preview':plan,WRITE:receipt,'evidence_source_compensation_get':{'anyOf':[null,obj({'schema':{'type':'string','enum':['seraph.source-compensation-status/1']},'scope_id':key,'source_review_job_id':key,'record_digest':sha,'receipt':receipt,'read_only':true,'current_state_checked':false,'model_called':false})]}}
def consistent(name,v,args):
 if v is None:return True
 if args is not None and (v['scope_id'],v['source_review_job_id'])!=(args['scope_id'],args['source_review_job_id']):return False
 if name=='evidence_source_compensation_get':return (v['receipt']['scope_id'],v['receipt']['source_review_job_id'])==(v['scope_id'],v['source_review_job_id'])
 if name=='evidence_source_compensation_preview':return v['executable']==(not v['blockers']) and (v['impact']['scope_id'],v['impact']['contribution_id'])==(v['scope_id'],v['contribution_id']) and bool(v['targets'])
 return args is None or args.get('confirm_compensate') is True and v['plan_digest']==args.get('expected_digest')
