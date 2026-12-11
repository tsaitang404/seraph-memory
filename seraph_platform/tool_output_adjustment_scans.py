"""Closed, scoped scan metadata packets cannot imply proven execution."""
from copy import deepcopy
from .adjustment_scan_views import PHASES
NAMES=frozenset({'adjustment_scan_list','adjustment_scan_get','adjustment_scan_report_get'})


def schemas(obj,planning_meta):
 key={'type':'string','minLength':1};boolean={'type':'boolean'};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]}
 const=lambda x:{'type':'string','enum':[x]}
 nullable=lambda x:{'anyOf':[{'type':'null'},x]}
 meta=deepcopy(planning_meta);meta['properties']['kind']={'type':'string','enum':[v[0] for v in PHASES.values()]};meta['properties']['format']=nullable({'type':'string','enum':[v[1] for v in PHASES.values()]})
 common=dict(scope_id=key,phase={'type':'string','enum':list(PHASES)},report_verified=false,complete_graph_proven=false,read_only=true,automatic_write_authorized=false)
 listing=obj(dict(common,schema=const('seraph.adjustment-scan-list/1'),items={'type':'array','maxItems':100,'items':meta},has_more=boolean,next_after=nullable(key),ordering=const('id_ascending'),current_inputs_checked=false))
 detail=obj(dict(common,schema=const('seraph.adjustment-scan-detail/1'),task=deepcopy(meta),input_status={'type':'string','enum':['current','stale','unavailable','unsupported']},reason=nullable({'type':'string','enum':['FORMAT_UNSUPPORTED','RECORD_BUDGET','SCAN_INTEGRITY','INPUT_STATUS_UNAVAILABLE','INPUTS_CHANGED']}),report_state={'type':'string','enum':['stored_unverified','not_saved']},model_called=false,knowledge_changed=false))
 count={'type':'integer','minimum':0,'maximum':25}
 summary=obj(dict(processed=count,task_count=count,held_count=count,has_next_reference=boolean))
 report=obj(dict(common,schema=const('seraph.adjustment-scan-report/1'),job_id=key,report_state={'type':'string','enum':['verified','not_saved','unsupported','unavailable','legacy_unverified']},report_verified=boolean,summary=nullable(summary),model_called=false,knowledge_changed=false))
 return dict(adjustment_scan_list=listing,adjustment_scan_get=detail,adjustment_scan_report_get=report)


def consistent(name,value,arguments):
 if name=='adjustment_scan_report_get':
  if arguments is not None and (value['scope_id']!=arguments['scope_id'].strip() or value['phase']!=arguments['phase'] or value['job_id']!=arguments['job_id'].strip()):return False
  verified=value['report_state']=='verified';summary=value['summary']
  if verified!=value['report_verified'] or verified!=(summary is not None):return False
  return not verified or summary['processed']==summary['task_count']+summary['held_count']
 kind,format_name,prefix=PHASES[value['phase']]
 rows=value['items'] if name=='adjustment_scan_list' else [value['task']]
 if any(r['scope_id']!=value['scope_id'] or r['kind']!=kind or r['format'] not in (None,format_name) for r in rows):return False
 if arguments is not None and (value['scope_id']!=arguments['scope_id'].strip() or value['phase']!=arguments['phase']):return False
 if name=='adjustment_scan_list':
  ids=[r['id'] for r in rows]
  if ids!=sorted(set(ids)) or value['has_more']!=(value['next_after'] is not None):return False
  if value['has_more'] and (not ids or value['next_after']!=ids[-1]):return False
  if arguments is not None:
   limit=arguments.get('limit',25)
   if len(rows)>limit or (value['has_more'] and len(rows)!=limit) or any(r['id']<=(arguments.get('after') or '').strip() or (arguments.get('state') is not None and r['state']!=arguments['state']) for r in rows):return False
  return True
 task=value['task']
 if value['input_status'] in ('current','stale') and task['format']!=format_name:return False
 if arguments is not None and task['id']!=arguments['job_id'].strip():return False
 if (value['report_state']=='stored_unverified')!=task['stored_result_present']:return False
 return value['reason'] in {'current':(None,),'stale':('INPUTS_CHANGED',),'unsupported':('FORMAT_UNSUPPORTED',),'unavailable':('RECORD_BUDGET','SCAN_INTEGRITY','INPUT_STATUS_UNAVAILABLE')}[value['input_status']]
