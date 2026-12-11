"""Typed source-decision queue envelopes and native receipts."""
from copy import deepcopy
PREFIX='evidence_source_adjudication_task_'
READS=frozenset(PREFIX+n for n in ('get','context'))
WRITES=frozenset(PREFIX+n for n in ('request','claim','heartbeat','retry','report'))
def schemas(obj,outputs):
 key={'type':'string','minLength':1};null={'type':'null'}
 status=deepcopy(outputs['evidence_source_review_get']);status['properties']['schema']['enum']=['seraph.source-adjudication-task-status/1'];status['properties'].update(source_review_job_id=key,decision_receipt={'anyOf':[null,deepcopy(outputs['evidence_source_adjudicate'])]});status['required']+=['source_review_job_id','decision_receipt']
 context=deepcopy(outputs['evidence_source_review_context']);context['properties']['schema']['enum']=['seraph.source-adjudication-context/1'];context['properties'].update(source_review_job_id=key,agent_observation=deepcopy(status['properties']['observation']['anyOf'][1]),decision_preview=deepcopy(outputs['evidence_source_adjudication_preview']));context['required']+=['source_review_job_id','agent_observation','decision_preview']
 request=deepcopy(outputs['evidence_source_review_request']);request['properties']['state']['enum'].append('already_decided');request['properties']['job_id']={'anyOf':[null,key]}
 return {PREFIX+'get':status,PREFIX+'context':context,PREFIX+'request':request,PREFIX+'claim':deepcopy(outputs['evidence_source_review_claim']),**{PREFIX+n:deepcopy(status) for n in ('heartbeat','retry','report')}}
def consistent(name,v,args):
 if v is None:return True
 if name==PREFIX+'request':return (v['state']=='already_decided')==(v['job_id'] is None) and (not v['created'] or v['job_id'] is not None)
 if args is not None and args.get('job_id') is not None and v['job_id']!=args['job_id']:return False
 if name==PREFIX+'context':return v['source_review_job_id']==v['decision_preview']['source_review_job_id'] and v['extension_id']==v['decision_preview']['extension_id']
 if name==PREFIX+'claim':return True
 from .core import digest
 return v['stored_result_present']==(v['completion_digest'] is not None) and (v['observation'] is None or v['state']=='succeeded' and v['inputs_current'] and v['completion_digest']==digest(v['observation'])) and ((v['decision_receipt'] is not None)==(v['state']=='succeeded'))
