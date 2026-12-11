"""Exact audit detail, including protected bodies and independent approval metadata."""
from copy import deepcopy
from .core import digest


def schemas(obj,outputs):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};string={'type':'string'}
    boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
    number={'type':'number'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    array=lambda value:{'type':'array','items':value}
    record=deepcopy(outputs['assertion_get'])
    ordinary=deepcopy(record['anyOf'][0]);protected=deepcopy(ordinary)
    protected['properties']['body']=obj({'kind':deepcopy(ordinary['properties']['body']['anyOf'][0]['properties']['kind']),
        'text':{'type':'string','enum':['[凭据规则命中，内容已隐藏]']}})
    record['anyOf'].append(protected)
    search=outputs['memory_search']['properties']['items']['items']['properties']
    interpretation=deepcopy(search['identity_interpretation'])
    absent=obj({'recorded':false,'assertion_id':key,'assertion_revision':rev})
    audit=obj({'schema':{'type':'string','enum':['seraph.current-endpoint-review-audit/1']},'recorded':true,
        'assertion_id':key,'assertion_revision':rev,'source_id':key,'source_revision':rev,
        'fields':{'type':'array','minItems':1,'maxItems':2,'items':{'type':'string','enum':['subject_id','object_entity_id']}},
        'native_binding_verified':true,'input_digest':sha,'review_entity_ids':array(key),
        'source_currently_matches':boolean,'target_context_currently_matches':boolean,'meaning_currently_matches':boolean,
        'current_applicability_proven':boolean,'metadata_only':true,'knowledge_accepted':false,'identity_merge_authorized':false})
    dependencies=obj({'schema':{'type':'string','enum':['seraph.endpoint-review-dependencies/1']},
        'assertion_id':key,'assertion_revision':rev,'applicable':boolean,'bindings_checked':{'type':'integer','minimum':0},
        'required_revisions':array(rev),'inactive_revisions':array(rev),
        'review_sources':array(obj({'source_id':key,'source_revision':rev})),'review_entities':array(key),'input_digest':sha,'metadata_only':true})
    status={'type':'string','enum':['accepted','disputed','retracted']}
    acceptance=obj({'accepted_revision':rev,'revision':rev,'status':status})
    history=obj({'revision':rev,'reason':string,'recorded_at':number})
    acceptance_history=obj({'revision':rev,'accepted_revision':rev,'status':status,'reason':string,'recorded_at':number})
    result=obj({'identity_interpretation':nullable(interpretation),'endpoint_review':nullable({'anyOf':[absent,audit]}),
        'endpoint_dependencies':nullable(dependencies),'record':record,'protected_content':boolean,
        'review':deepcopy(outputs['knowledge_review_get']['anyOf'][1]),'acceptance':nullable(acceptance),
        'evidence':array(obj({'source_id':key,'source_revision':rev,'system':key,'current_revision':rev,'preview':string})),
        'history':{'type':'array','maxItems':30,'items':history},
        'acceptance_history':{'type':'array','maxItems':30,'items':acceptance_history},'held':boolean})
    result['$defs']=deepcopy(outputs['memory_search']['$defs'])
    return {'knowledge_detail':result}


def consistent(value,arguments):
    from .tool_output_records import consistent as record_consistent,review_consistent
    record=value['record'];key=record['assertion_id'];version=record['revision'];review=value['review']
    # Credential-redacted bodies have a deliberately narrower display shape.
    protected=value['protected_content']
    if not record_consistent('assertion_get',record,arguments):return False
    if not review_consistent(review,dict(assertion_id=key,assertion_revision=version)):return False
    if review['current_assertion_revision']!=record['current_revision']:return False
    audits=[value[k] for k in ('identity_interpretation','endpoint_review','endpoint_dependencies')]
    if protected:
        if any(audit is not None for audit in audits):return False
        if set(record['body'])!={'kind','text'}:return False
        if record['body']['text'] not in ('[来源已停止使用]','[凭据规则命中，内容已隐藏]'):return False
    else:
        if record.get('content_suppressed') or any(audit is None for audit in audits):return False
        for audit in audits:
            if audit['assertion_id']!=key or audit['assertion_revision']!=version:return False
        meaning,endpoint,dependencies=audits
        if meaning['body_fingerprint']!=digest(record['body']):return False
        expected={field for field in ('subject_id','object_entity_id') if field in record['body']}
        if set(meaning['endpoints'])!=expected:return False
        for field,item in meaning['endpoints'].items():
            if item['stored_entity_id']!=record['body'][field]:return False
        if endpoint['recorded']:
            if len(endpoint['fields'])!=len(set(endpoint['fields'])):return False
            if endpoint['current_applicability_proven']!=all(endpoint[k] for k in
                    ('source_currently_matches','target_context_currently_matches','meaning_currently_matches')):return False
        required=dependencies['required_revisions'];inactive=dependencies['inactive_revisions']
        if required!=sorted(set(required)) or inactive!=sorted(set(inactive)) or not set(inactive)<=set(required):return False
        pairs=[(r['source_id'],r['source_revision']) for r in dependencies['review_sources']]
        if len(pairs)!=len(set(pairs)) or len(dependencies['review_entities'])!=len(set(dependencies['review_entities'])):return False
        if any(revision>version for revision in required):return False
        if dependencies['bindings_checked']!=len(required) or dependencies['applicable']!=(not bool(inactive)):return False
    refs=[(item['source_id'],item['source_revision']) for item in value['evidence']]
    if refs!=[(item['source_id'],item['source_revision']) for item in record['evidence']]:return False
    if any(item['source_revision']>item['current_revision'] or len(item['preview'])>1200 for item in value['evidence']):return False
    for field in ('history','acceptance_history'):
        versions=[item['revision'] for item in value[field]]
        if versions!=sorted(set(versions),reverse=True):return False
    if value['history'] and value['history'][0]['revision']!=record['current_revision']:return False
    acceptance=value['acceptance'];history=value['acceptance_history']
    if (acceptance is None)!= (not history):return False
    if acceptance and any(acceptance[k]!=history[0][k] for k in ('revision','accepted_revision','status')):return False
    return True
