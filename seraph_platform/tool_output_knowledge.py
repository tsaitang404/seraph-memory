"""Finite knowledge envelopes; explicitly typed JSON remains user data."""


def schemas(obj):
    string={'type':'string'};key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    boolean={'type':'boolean'};null={'type':'null'};number={'type':'number'}
    false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]}
    def nullable(schema):return {'anyOf':[null,schema]}
    path={'type':'array','maxItems':32,'items':{'anyOf':[
        obj({'source_id':key,'target_id':key,'revision':rev,'state':{'type':'string','enum':['active']}}),
        obj({'source_id':key,'target_id':null,'revision':rev,'state':{'type':'string','enum':['released']}})]}}
    resolution=obj({'schema':{'type':'string','enum':['seraph.entity-resolution/1']},'requested_id':key,
        'canonical_id':key,'canonical_revision':rev,'redirected':boolean,'path':path,
        'identity_verification_transferred':false,'snapshot_only':true})
    entity=obj({'entity_id':key,'scope_id':key,'revision':rev,'name':key,'description':string,'reason':string,
        'operation_id':key,'recorded_at':number,'type_key':key,'current_revision':rev})
    json_ref={'$ref':'#/$defs/jsonValue'}
    json_schema={'anyOf':[null,boolean,string,number,{'type':'array','items':json_ref},
        {'type':'object','additionalProperties':json_ref}]}
    scalar={'anyOf':[null,boolean,string,number]}
    fields={'kind':{'type':'string','enum':['fact','preference','constraint','procedure','decision','hypothesis']},
        'text':key,'polarity':{'type':'string','enum':['positive','negative']},
        'qualifiers':{'type':'object','maxProperties':20,'additionalProperties':scalar},
        'episode_id':nullable(key),'valid_from':nullable(string),'valid_until':nullable(string)}
    typed={'anyOf':[obj({'type':{'type':'string','enum':[label]},'value':value}) for label,value in
        [('string',string),('number',number),('boolean',boolean),('json',json_ref)]]}
    body={'anyOf':[obj(fields),obj(dict(fields,subject_id=key,predicate=key,object_entity_id=key)),
        obj(dict(fields,subject_id=key,predicate=key,object_value=typed))]}
    pinned=obj({'original_id':key,'canonical_id':key,'canonical_revision':rev,
        'interpretation':{'type':'string','enum':['revision-bound/1']},'pinned':true,'live_canonical_id':key})
    redirected=obj({'original_id':key,'canonical_id':key,'canonical_revision':rev,'path':path})
    endpoint_names=('subject_id','object_entity_id')
    annotation=obj({'schema':{'type':'string','enum':['seraph.retrieval-identity/1']},
        'endpoints':obj({name:{'anyOf':[pinned,redirected]} for name in endpoint_names},optional=endpoint_names),
        'identity_verification_transferred':false,'assertion_body_rewritten':false})
    interpreted=obj({'stored_entity_id':key,'interpreted_entity_id':key,'pinned':boolean})
    interpretation=obj({'assertion_id':key,'assertion_revision':rev,
        'body_fingerprint':{'type':'string','pattern':'^[0-9a-f]{64}$'},
        'endpoints':obj({name:interpreted for name in endpoint_names},optional=endpoint_names),
        'grants_acceptance':false,'grants_independent_support':false})
    conflict=obj({'predicate_policy_revision':{'type':'integer','minimum':0},
        'predicate_cardinality':{'type':'string','enum':['unspecified','single','multiple']},
        'complete':boolean,'checked_counterparts':{'type':'integer','minimum':0},
        'conflicting_counterpart_count':{'type':'integer','minimum':0},
        'conflicts':{'type':'array','maxItems':20,'items':obj({'assertion_id':key,'assertion_revision':rev,
            'reason':{'type':'string','enum':['opposite_polarity_same_structured_claim','different_values_explicit_single_predicate']}})},
        'truncated':boolean,'verified_contradiction':false,
        'method':{'type':'string','enum':['promotion-structural-hold/v1','promotion-canonical-structural-hold/v1']},
        'blocker':{'type':'string','enum':['PROMOTION_CONFLICT_SCAN_LIMIT','ASSERTION_IDENTITY_LIMIT']},
        'identity_projection':true,'endpoint_identity_review_required':boolean},
        optional=('blocker','identity_projection','endpoint_identity_review_required'))
    item=obj({'assertion_id':key,'revision':rev,'current_revision':rev,'layer':{'type':'string','enum':['L2','L3']},
        'acceptance_revision':nullable(rev),'body':body,
        'evidence':{'type':'array','minItems':1,'items':obj({'source_id':key,'source_revision':rev})},
        'confidence':nullable({'type':'number','minimum':0,'maximum':1}),
        'review_status':{'type':'string','enum':['unassessed','needs_review','verified','rejected']},
        'score':{'type':'integer','minimum':0},'entity_resolution':annotation,'requires_identity_review':true,
        'identity_interpretation':interpretation,'requires_conflict_review':true,'structural_conflicts':conflict,
        'coalescence':obj({'omitted_alias_ids':{'type':'array','minItems':1,'maxItems':99,'items':key},'independent_support_created':false})},
        optional=('entity_resolution','requires_identity_review','identity_interpretation','requires_conflict_review','structural_conflicts','coalescence'))
    search=obj({'items':{'type':'array','maxItems':100,'items':item},'total':{'type':'integer','minimum':0},
        'next_cursor':nullable(key),'watermark':{'type':'integer','minimum':0},
        'method':{'type':'string','enum':['lexical']},'layer':{'type':'string','enum':['L2','L3']}})
    search['$defs']={'jsonValue':json_schema}
    return {'entity_get':entity,'entity_resolve':resolution,'memory_search':search}


def valid_path(requested,canonical,path):
    current=requested;seen=set()
    for index,hop in enumerate(path):
        if hop['source_id']!=current or current in seen:return False
        seen.add(current)
        if hop['state']=='released':
            if index!=len(path)-1:return False
        else:
            current=hop['target_id']
            if current in seen:return False
    return current==canonical


def consistent(name,value,arguments):
    if name=='entity_get':
        return value['revision']<=value['current_revision'] and (arguments is None or
            value['scope_id']==arguments['scope_id'] and value['entity_id']==arguments['entity_id'] and
            value['revision']==(arguments.get('entity_revision') or value['current_revision']))
    if name=='entity_resolve':
        return value['redirected']==(value['requested_id']!=value['canonical_id']) and valid_path(value['requested_id'],value['canonical_id'],value['path']) and (arguments is None or value['requested_id']==arguments['entity_id'].strip())
    items=value['items'];keys=[row['assertion_id'] for row in items]
    if (len(keys)!=len(set(keys)) or value['total']<len(items) or value['next_cursor'] is not None and
            (not items or value['total']<=len(items))):return False
    if arguments is not None and (value['layer']!=arguments.get('layer','L2') or len(items)>arguments.get('limit',20)):return False
    for row in items:
        if row['layer']!=value['layer'] or row['revision']>row['current_revision'] or row['layer']=='L3' and row['acceptance_revision'] is None:return False
        coalescence=row.get('coalescence')
        if coalescence is not None:
            aliases=coalescence['omitted_alias_ids']
            if row['layer']!='L2' or row['revision']!=row['current_revision'] or aliases!=sorted(set(aliases)) or any(alias in {item['assertion_id'] for item in items} for alias in aliases):return False
        report=row.get('structural_conflicts')
        if ('requires_conflict_review' in row)!=(report is not None):return False
        if report is not None:
            if row['layer']!='L3' or report['complete'] and not report['conflicting_counterpart_count']:return False
            if report['complete']!=('blocker' not in report):return False
            count=report['conflicting_counterpart_count']
            if count< len(report['conflicts']) or report['truncated']!=(count>20):return False
            if report['complete'] and len(report['conflicts'])!=min(count,20):return False
            if report['method']=='promotion-canonical-structural-hold/v1':
                if report.get('identity_projection') is not True:return False
            elif 'identity_projection' in report or 'endpoint_identity_review_required' in report:return False
        evidence=[(e['source_id'],e['source_revision']) for e in row['evidence']]
        if len(evidence)!=len(set(evidence)):return False
        annotations=row.get('entity_resolution');meaning=row.get('identity_interpretation')
        if annotations is None:
            if 'requires_identity_review' in row or meaning is not None:return False
        else:
            if row.get('requires_identity_review') is not True or not annotations['endpoints']:return False
            if any(endpoint.get('pinned') is True for endpoint in annotations['endpoints'].values()) and meaning is None:return False
            for field,endpoint in annotations['endpoints'].items():
                if endpoint['original_id']!=row['body'].get(field):return False
                if 'path' in endpoint and not valid_path(endpoint['original_id'],endpoint['canonical_id'],endpoint['path']):return False
            if meaning is not None:
                from .core import digest
                if meaning['body_fingerprint']!=digest(row['body']):return False
                if meaning['assertion_id']!=row['assertion_id'] or meaning['assertion_revision']!=row['revision']:return False
                for field,endpoint in meaning['endpoints'].items():
                    if endpoint['stored_entity_id']!=row['body'].get(field):return False
                    projected=annotations['endpoints'].get(field)
                    if endpoint['pinned']:
                        if projected is None or projected.get('pinned') is not True or projected['canonical_id']!=endpoint['interpreted_entity_id']:return False
                    elif endpoint['interpreted_entity_id']!=(projected['canonical_id'] if projected else endpoint['stored_entity_id']):return False
    return True
