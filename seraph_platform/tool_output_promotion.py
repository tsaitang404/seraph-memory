"""Readiness is a scoped evidence snapshot, distinct from enabled execution or acceptance."""
from copy import deepcopy


def schemas(obj,outputs):
    key={'type':'string','minLength':1};count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1}
    boolean={'type':'boolean'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'};ids={'type':'array','items':key}
    reasons=['ENDPOINT_REVIEW_INACTIVE','REVIEW_REQUIRED','CONFIDENCE_BELOW_THRESHOLD','NOT_YET_VALID','EXPIRED',
        'STRUCTURE_REQUIRED','ENTITY_IDENTITY_UNVERIFIED','INDEPENDENT_EVIDENCE_REQUIRED',
        'CANONICAL_IDENTITY_REVIEW_REQUIRED','CONFLICT_CHECK_INCOMPLETE','STRUCTURAL_CONFLICT']
    endpoint=deepcopy(outputs['knowledge_detail']['properties']['endpoint_dependencies']['anyOf'][1])
    for name in ('schema','assertion_id','assertion_revision'):
        endpoint['properties'].pop(name);endpoint['required'].remove(name)
    span=obj({'contribution_id':key,'job_id':key,'ordinal':{'type':'integer','minimum':0,'maximum':99},
        'source_id':key,'source_revision':rev,'start':count,'end':rev,'quote_sha256':sha,
        'origin_source_id':key,'origin_source_revision':rev,'proof_digest':sha,
        'producer_kind':{'type':'string','enum':['extraction.auto','extraction.review_link']},
        'decision_revision':count},optional=('producer_kind','decision_revision'))
    candidate=obj({'source_id':key,'source_revision':rev,'attestation_revision':rev,'family':key,'origin_ref':key,
        'content_hash':sha,'roots':ids,'ancestor_families':ids,'span_proof':span},optional=('span_proof',))
    excluded=obj({'source_id':key,'reason':{'type':'string','enum':['NOT_REVIEWED_EVIDENCE','STALE_SOURCE',
        'SOURCE_UNVERIFIED','MIGRATION_SOURCE_WITHDRAWN','MODEL_DERIVED_SOURCE','INVALID_SOURCE_ANCESTRY','CACHE_SPAN_PROOF_UNPROVEN','CACHE_SPAN_PROOF_LIMIT']}})
    return {'promotion_check':obj({'assertion_id':key,'assertion_revision':rev,'current_revision':rev,
        'policy_revision':count,'engine':{'type':'string','enum':['guarded-promotion-v2']},'endpoint_reviews':endpoint,
        'structural_conflicts':deepcopy(outputs['memory_search']['properties']['items']['items']['properties']['structural_conflicts']),
        'policy_values':deepcopy(outputs['promotion_policy_get']['properties']['values']),'verification_policy_revision':count,
        'enabled':boolean,'ready':boolean,'reasons':{'type':'array','items':{'type':'string','enum':reasons}},
        'review_revision':count,'effective_min_confidence':{'type':'number','minimum':0,'maximum':1},
        'independent_sources':count,'groups':{'type':'array','items':{'type':'array','minItems':1,'items':key}},
        'eligible_sources':{'type':'array','items':candidate},'excluded_sources':{'type':'array','items':excluded},
        'identities':{'type':'array','maxItems':2,'items':obj({'entity_id':key,'attestation_revision':count,
            'status':{'type':'string','enum':['unverified','verified','disputed','retracted']}})}})}


def consistent(value,arguments):
    from .promotion import _independent_groups
    if value['assertion_revision']>value['current_revision']:return False
    if arguments is not None and (value['assertion_id']!=arguments['assertion_id'] or
        value['assertion_revision']!=(arguments.get('assertion_revision') or value['current_revision'])):return False
    rules=value['policy_values'];reasons=value['reasons'];report=value['structural_conflicts'];endpoint=value['endpoint_reviews']
    if reasons!=sorted(set(reasons)) or value['ready']!=(not reasons) or value['enabled']!=rules['enabled']:return False
    if value['effective_min_confidence']<rules['min_confidence']:return False
    if value['review_revision']==0 and not {'REVIEW_REQUIRED','CONFIDENCE_BELOW_THRESHOLD'}<=set(reasons):return False
    if value['verification_policy_revision']==0:
        from .automation import DEFAULTS
        if value['effective_min_confidence']!=max(rules['min_confidence'],DEFAULTS['verify_below'] if DEFAULTS['auto_verify'] else 0):return False
    candidates=value['eligible_sources'];keys=[r['source_id'] for r in candidates]
    if len(keys)!=len(set(keys)) or value['groups']!=_independent_groups(candidates):return False
    if value['independent_sources']!=len(value['groups']):return False
    for row in candidates:
        if not row['roots'] or row['roots']!=sorted(set(row['roots'])) or row['ancestor_families']!=sorted(set(row['ancestor_families'])):return False
        if 'span_proof' in row:
            proof=row['span_proof']
            if proof['source_id']!=row['source_id'] or proof['source_revision']!=row['source_revision'] or proof['start']>=proof['end']:return False
            if ('producer_kind' in proof)!=('decision_revision' in proof):return False
            if 'producer_kind' in proof and ((proof['producer_kind']=='extraction.auto')!=(proof['decision_revision']==0)):return False
    identities=value['identities'];ids=[r['entity_id'] for r in identities]
    if ids!=sorted(set(ids)) or any(r['status']=='verified' and not r['attestation_revision'] for r in identities):return False
    required=endpoint['required_revisions'];inactive=endpoint['inactive_revisions']
    if required!=sorted(set(required)) or inactive!=sorted(set(inactive)) or not set(inactive)<=set(required):return False
    if endpoint['bindings_checked']!=len(required) or endpoint['applicable']!=(not inactive):return False
    refs=[(r['source_id'],r['source_revision']) for r in endpoint['review_sources']]
    if refs!=sorted(set(refs)) or endpoint['review_entities']!=sorted(set(endpoint['review_entities'])):return False
    count=report['conflicting_counterpart_count'];conflicts=report['conflicts']
    if report['complete']!=('blocker' not in report) or count<len(conflicts) or report['checked_counterparts']<count:return False
    if report['truncated']!=(count>20) or report['complete'] and len(conflicts)!=min(count,20):return False
    pairs=[(r['assertion_id'],r['assertion_revision']) for r in conflicts]
    if pairs!=sorted(set(pairs)):return False
    if report['method']=='promotion-canonical-structural-hold/v1':
        if report.get('identity_projection') is not True:return False
    elif 'identity_projection' in report or 'endpoint_identity_review_required' in report:return False
    gates={'ENDPOINT_REVIEW_INACTIVE':not endpoint['applicable'],
        'ENTITY_IDENTITY_UNVERIFIED':any(r['status']!='verified' for r in identities),
        'INDEPENDENT_EVIDENCE_REQUIRED':value['independent_sources']<rules['min_independent_sources'],
        'CANONICAL_IDENTITY_REVIEW_REQUIRED':bool(report.get('endpoint_identity_review_required')),
        'CONFLICT_CHECK_INCOMPLETE':not report['complete'],
        'STRUCTURAL_CONFLICT':report['complete'] and bool(count)}
    return all((reason in reasons)==present for reason,present in gates.items())
