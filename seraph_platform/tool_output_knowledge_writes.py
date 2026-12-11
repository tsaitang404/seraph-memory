"""Corrections and guarded promotion retain exact native transaction receipts."""
from copy import deepcopy

NAMES=frozenset({'knowledge_edit','knowledge_promote'})


def schemas(obj,outputs):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0}
    sha={'type':'string','pattern':'^[0-9a-f]{64}$'};const=lambda s:{'type':'string','enum':[s]}
    nullable=lambda v:{'anyOf':[{'type':'null'},v]}
    not_requested=obj({'state':const('not_requested'),'reason':{'type':'string','enum':['PROMOTION_DISABLED','MANUAL_HOLD',
        'AUTO_VERIFY_DISABLED','CONFLICT_CHECK_INCOMPLETE','CONFLICT_SNAPSHOT_TRUNCATED','NO_STRUCTURAL_CONFLICT']}})
    budget=obj({'state':const('not_requested'),'reason':const('INPUT_VERSION_BUDGET'),'limit':{'type':'integer','enum':[98]},
        'observed_at_least':{'type':'integer','minimum':99}})
    task=obj({'state':const('task'),'job_id':key,'reason':const('STRUCTURAL_CONFLICT'),
        'job_state':deepcopy(outputs['verification_get']['properties']['state'])})
    verification={'anyOf':[not_requested,budget,task]}
    request=obj({'assertion_id':key,'assertion_revision':rev,'review_revision':rev,
        'automatic_binding':{'type':'object','additionalProperties':{'$ref':'#/$defs/jsonValue'}},
        'endpoint_review_digest':sha,'pause_cause':const('MIGRATION_QUARANTINE_REVIEW'),'quarantine_operation_id':key},
        optional=('pause_cause','quarantine_operation_id'))
    hold=obj({'assertion_revision':rev,'review_revision':rev,'confidence':{'type':'null'},'fenced_jobs':count,
        'hold_review_digest':sha,'request':request,'job_id':nullable(key),'reason':key,
        'scheduling_state':{'type':'string','enum':['disabled','blocked','queued','running','retry_wait','awaiting_resolution']},
        'scheduling_fenced_jobs':count},optional=('hold_review_digest','request','scheduling_fenced_jobs'))
    endpoint=obj({'items':{'type':'array','minItems':1,'maxItems':2,'items':hold},
        'original_reviews_retained':{'type':'boolean','enum':[True]},'manual_assessments_changed':{'type':'boolean','enum':[False]}})
    base={'report':deepcopy(outputs['promotion_check']),'verification':verification,'endpoint_revalidation':endpoint}
    acceptance=obj({'assertion_id':key,'accepted_revision':rev,'acceptance_revision':rev,
        'status':{'type':'string','enum':['accepted','disputed']}})
    branches=[obj(dict(base,action=const(action)),optional=('endpoint_revalidation',)) for action in ('disabled','manual_hold','blocked','unchanged')]
    branches += [obj(dict(base,action=const(action),acceptance=acceptance),optional=('endpoint_revalidation',)) for action in ('accepted','disputed')]
    promotion={'type':'object','anyOf':branches,'$defs':deepcopy(outputs['memory_search']['$defs'])}
    return {'knowledge_edit':obj({'assertion_id':key,'revision':rev,'layer':{'type':'string','enum':['L2','L3']}}),
        'knowledge_promote':promotion}


def consistent(name,value,arguments):
    if name=='knowledge_edit':
        return arguments is None or (value['assertion_id']==arguments['assertion_id'] and value['layer']==arguments['layer']
            and value['revision']==arguments['expected_assertion_revision']+1)
    from .tool_output_promotion import consistent as report_consistent
    report=value['report'];action=value['action'];verification=value['verification']
    args=None if arguments is None else dict(assertion_id=arguments['assertion_id'],assertion_revision=report['assertion_revision'])
    if not report_consistent(report,args):return False
    if arguments is not None and report['current_revision']!=arguments['expected_assertion_revision']:return False
    if action=='disabled' and (report['enabled'] or verification!=dict(state='not_requested',reason='PROMOTION_DISABLED')):return False
    if action=='manual_hold' and (not report['enabled'] or verification!=dict(state='not_requested',reason='MANUAL_HOLD')):return False
    if action not in ('disabled','manual_hold') and not report['enabled']:return False
    if 'acceptance' in value:
        accepted=value['acceptance']
        if accepted['assertion_id']!=report['assertion_id'] or accepted['accepted_revision']!=report['assertion_revision'] or accepted['status']!=action:return False
        if arguments is not None and accepted['acceptance_revision']!=arguments['expected_acceptance_revision']+1:return False
    lifecycle=value.get('endpoint_revalidation')
    if lifecycle is not None:
        versions=[r['assertion_revision'] for r in lifecycle['items']]
        if versions!=sorted(set(versions)) or any(v>report['current_revision'] for v in versions):return False
        for row in lifecycle['items']:
            if ('hold_review_digest' in row)!=('request' in row):return False
            if row['scheduling_state']=='disabled' and row['job_id'] is not None:return False
            if row['scheduling_state'] in ('queued','running','retry_wait','awaiting_resolution') and row['job_id'] is None:return False
            request=row.get('request')
            if request is not None and (request['assertion_id']!=report['assertion_id'] or request['assertion_revision']!=row['assertion_revision']
                or request['review_revision']>=row['review_revision']):return False
    return True
