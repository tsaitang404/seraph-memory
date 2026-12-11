"""Stored verification listings are not evidence of current validity or execution."""


def schemas(obj):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    item=obj({'id':key,'kind':{'type':'string','enum':['knowledge.verify','knowledge.adjudicate']},
        'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},
        'attempts':{'type':'integer','minimum':0},'created_at':{'type':'number'},'updated_at':{'type':'number'},
        'assertion_id':nullable(key),'assertion_revision':nullable(rev),'review_revision':nullable({'type':'integer','minimum':0}),
        'trigger':{'type':'string','enum':['structural_conflict/v1','initial_extraction_review/v1','pending_evidence_confirmation/v1','review_request']}})
    count={'type':'integer','minimum':0};number={'type':'number'}
    states=('queued','running','retry_wait','succeeded','failed','cancelled','superseded')
    stage=obj({'counts':obj({state:count for state in states}),'due_waiting':count,'expired_leases':count,'total':count,
        'oldest_due_at':nullable(number),'oldest_expired_lease_at':nullable(number),
        'oldest_due_age_seconds':nullable({'type':'number','minimum':0}),
        'oldest_expired_lease_age_seconds':nullable({'type':'number','minimum':0})})
    return {'verification_summary':obj({'observed_at':number,'stages':obj({'verify':stage,'adjudicate':stage}),
        'stored_counts_only':{'type':'boolean','enum':[True]},'current_inputs_checked':{'type':'boolean','enum':[False]},
        'executor_observed':{'type':'boolean','enum':[False]},'local_delivery_status':{'type':'string','enum':['not_observed']}}),
        'verification_list':obj({'items':{'type':'array','maxItems':100,'items':item},
        'has_more':{'type':'boolean'},'next_after':nullable(key),
        'ordering':{'type':'string','enum':['id_ascending']},'current_inputs_checked':{'type':'boolean','enum':[False]}})}


def consistent(value,arguments):
    items=value['items'];keys=[item['id'] for item in items]
    if keys!=sorted(set(keys)):return False
    if value['has_more']:
        if not keys or value['next_after']!=keys[-1]:return False
    elif value['next_after'] is not None:return False
    if arguments is None:return True
    if len(items)>arguments.get('limit',25):return False
    if value['has_more'] and len(items)!=arguments.get('limit',25):return False
    for item in items:
        if arguments.get('after') is not None and item['id']<=arguments['after'].strip():return False
        if arguments.get('stage') is not None and item['kind']!='knowledge.'+arguments['stage']:return False
        if arguments.get('state') is not None and item['state']!=arguments['state']:return False
        if arguments.get('assertion_id') is not None and item['assertion_id']!=arguments['assertion_id'].strip():return False
    return True


def summary_consistent(value):
    for stage in value['stages'].values():
        counts=stage['counts']
        if stage['total']!=sum(counts.values()):return False
        if stage['due_waiting']>counts['queued']+counts['retry_wait']:return False
        if stage['expired_leases']>counts['running']:return False
        for count,time,age in (('due_waiting','oldest_due_at','oldest_due_age_seconds'),
                ('expired_leases','oldest_expired_lease_at','oldest_expired_lease_age_seconds')):
            if stage[count]==0:
                if stage[time] is not None or stage[age] is not None:return False
            elif stage[time] is None or stage[age] is None or stage[age]!=value['observed_at']-stage[time]:return False
    return True
