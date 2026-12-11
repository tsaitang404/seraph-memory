"""Closed Agent source inspection contracts; none can assert active support."""
from copy import deepcopy
READS=frozenset({'evidence_source_review_get','evidence_source_review_current','evidence_source_review_context'})
WRITES=frozenset({'evidence_source_review_request','evidence_source_review_claim','evidence_source_review_report','evidence_source_review_heartbeat','evidence_source_review_retry'})
def schemas(obj,outputs):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]};boolean={'type':'boolean'};null={'type':'null'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
 flags={k:false for k in ('evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called')}
 observation=obj({'verdict':{'type':'string','enum':['supports','contradicts','insufficient']},'quotes':{'type':'array','maxItems':10,'items':key},'reason':key})
 state={'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']}
 status=obj({'schema':{'type':'string','enum':['seraph.evidence-source-review-status/1']},'job_id':key,'extension_id':key,'assertion_id':key,'assertion_revision':rev,'source_id':key,'source_revision':rev,'state':state,'attempts':{'type':'integer','minimum':0},'fencing_token':{'type':'integer','minimum':0},'lease_until':{'anyOf':[null,{'type':'number'}]},'error_code':{'anyOf':[null,key]},'binding_digest':sha,'completion_digest':{'anyOf':[null,sha]},'reported_by':{'anyOf':[null,key]},'inputs_current':boolean,'stored_result_present':boolean,'observation':{'anyOf':[null,observation]},'read_only':true,**flags})
 body=deepcopy(outputs['memory_search']['properties']['items']['items']['properties']['body'])
 context=obj({'schema':{'type':'string','enum':['seraph.evidence-source-review-context/1']},'extension_id':key,'canonical':obj({'assertion_id':key,'assertion_revision':rev,'body':body}),'submitted_body':body,'source':obj({'source_id':key,'source_revision':rev,'content':{'type':'string'}}),'prior_observation':observation,'pending_source_accepted':false,'confidence_changed':false,'guidance':key,'job_id':key,'binding_digest':sha,'task_versions_current':true,'read_only':true})
 context['$defs']=deepcopy(outputs['memory_search']['$defs'])
 return {'evidence_source_review_request':obj({'job_id':key,'created':boolean,'state':state,**flags}),'evidence_source_review_current':{'anyOf':[null,status]},'evidence_source_review_get':status,'evidence_source_review_claim':{'anyOf':[null,obj({'job_id':key,'extension_id':key,'fencing_token':rev,'lease_until':{'type':'number'},**flags})]},'evidence_source_review_context':context,'evidence_source_review_report':status,'evidence_source_review_heartbeat':status,'evidence_source_review_retry':status}
def consistent(name,v,args):
 if v is None:return True
 if name in ('evidence_source_review_get','evidence_source_review_current','evidence_source_review_report','evidence_source_review_heartbeat','evidence_source_review_retry'):
  if args is not None and name=='evidence_source_review_current' and v['extension_id']!=args['extension_id']:return False
  if args is not None and name!='evidence_source_review_current' and v['job_id']!=args['job_id']:return False
  from .core import digest
  if v['stored_result_present']!=(v['completion_digest'] is not None):return False
  return v['observation'] is None or v['inputs_current'] and v['stored_result_present'] and v['state']=='succeeded' and v['completion_digest']==digest(v['observation'])
 if args is not None and name in ('evidence_source_review_context','evidence_source_review_claim') and args.get('job_id') is not None:return v['job_id']==args['job_id']
 return True
