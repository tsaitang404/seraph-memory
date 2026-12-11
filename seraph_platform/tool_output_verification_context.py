"""A bounded direct verification snapshot does not attest truth or grant a lease."""
from copy import deepcopy
from .core import encode


def schemas(obj,outputs):
    key={'type':'string','minLength':1};boolean={'type':'boolean'};false={'type':'boolean','enum':[False]}
    search=outputs['memory_search']['properties']['items']['items']['properties']
    record=deepcopy(outputs['assertion_get'])
    for branch in record['anyOf']:
        for name in ('entity_resolution','requires_identity_review','identity_interpretation'):
            branch['properties'][name]=deepcopy(search[name])
    result=obj({'job_id':key,'state':deepcopy(outputs['verification_get']['properties']['state']),
        'task_versions_current':boolean,'assertion':record,'review':deepcopy(outputs['knowledge_review_get']['anyOf'][0]),
        'structural_conflicts':deepcopy(search['structural_conflicts']),
        'counterparts':{'type':'array','maxItems':20,'items':obj({'reason':deepcopy(search['structural_conflicts']['properties']['conflicts']['items']['properties']['reason']),'record':record})},
        'counterpart_snapshot_complete':boolean,'context_digest':{'type':'string','pattern':'^[0-9a-f]{64}$'},
        'context_digest_method':{'type':'string','enum':['visible-direct-heads/v1']},'context_binding_complete':boolean,
        'verified_contradiction':false,'guidance':key})
    result['$defs']=deepcopy(outputs['memory_search']['$defs'])
    return {'verification_context':result}


def consistent(value,arguments):
    from .tool_output_records import consistent as record_consistent,review_consistent
    from .tool_output_knowledge import consistent as search_consistent
    record=value['assertion'];review=value['review'];report=value['structural_conflicts'];others=value['counterparts']
    if arguments is not None and value['job_id']!=arguments['job_id']:return False
    if record['revision']!=record['current_revision']:return False
    if review['assertion_id']!=record['assertion_id'] or review['assertion_revision']!=record['revision'] or not review_consistent(review,None):return False
    if report['complete']!=('blocker' not in report):return False
    conflicts=report['conflicts'];count=report['conflicting_counterpart_count']
    if count<len(conflicts) or report['checked_counterparts']<count or report['truncated']!=(count>20):return False
    if report['complete'] and len(conflicts)!=min(count,20):return False
    if report['method']=='promotion-canonical-structural-hold/v1':
        if report.get('identity_projection') is not True:return False
    elif 'identity_projection' in report or 'endpoint_identity_review_required' in report:return False
    identities=[(r['assertion_id'],r['assertion_revision']) for r in conflicts]
    if identities!=sorted(set(identities)):return False
    expected=[(r['assertion_id'],r['assertion_revision'],r['reason']) for r in conflicts[:len(others)]]
    actual=[(r['record']['assertion_id'],r['record']['revision'],r['reason']) for r in others]
    if actual!=expected:return False
    size=sum(len(encode(r).encode()) for r in others)
    if size>524288:return False
    complete=report['complete'] and not report['truncated'] and len(others)==len(conflicts)
    if value['counterpart_snapshot_complete']!=complete:return False
    records=[record]+[r['record'] for r in others];refs=set()
    for item in records:
        if not record_consistent('assertion_get',item,None):return False
        if arguments is not None and item['scope_id']!=arguments['scope_id']:return False
        if item.get('content_suppressed') and any(k in item for k in ('entity_resolution','requires_identity_review','identity_interpretation')):return False
        projection=dict(item,layer='L2',acceptance_revision=None)
        if not search_consistent('memory_search',dict(items=[projection],total=1,next_cursor=None,layer='L2'),None):return False
        refs.update((r['source_id'],r['source_revision']) for r in item['evidence'])
    return value['context_binding_complete']==(len(refs)<=98)
