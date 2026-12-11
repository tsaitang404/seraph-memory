"""Finite context packets keep configuration, working memory and knowledge separate."""
from copy import deepcopy
from .core import digest


def schemas(obj,search):
    key={'type':'string','minLength':1};string={'type':'string'};rev={'type':'integer','minimum':1}
    count={'type':'integer','minimum':0};boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
    sha={'type':'string','pattern':'^[0-9a-f]{64}$'};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
    const=lambda v:{'type':'string','enum':[v]}
    knowledge_ref=obj({'assertion_id':key,'revision':rev});profile_ref=obj({'file_id':key,'revision':rev})
    cache_ref=obj({'cache_id':key,'revision':rev,'source_id':key,'source_revision':rev})
    citation=obj({'assertion_id':key,'assertion_revision':rev,'acceptance_revision':rev})
    annotation=deepcopy(search['properties']['items']['items']['properties']['entity_resolution'])
    common={'content':string,'characters':count,'credential_lines_masked':boolean,'untrusted_content':true}
    profile=obj(dict(common,section=const('profile'),ref=profile_ref,path=key,authority=const('user_configuration'),truth_assessed=false))
    cache=obj(dict(common,section=const('L1'),ref=cache_ref,name=key,authority=const('working_memory'),truth_assessed=false,
        content_origin={'type':'string','enum':['agent_cache','manual_summary','model_candidate','restored_summary']}))
    item_props=search['properties']['items']['items']['properties']
    knowledge=dict(common,ref=knowledge_ref,pinned=boolean,current_revision=rev,
        review_status=deepcopy(item_props['review_status']),confidence=deepcopy(item_props['confidence']),
        evidence={'type':'array','maxItems':20,'minItems':1,'items':deepcopy(item_props['evidence']['items'])},
        evidence_count={'type':'integer','minimum':1},evidence_refs_truncated=boolean,needs_verification=boolean,
        entity_resolution=annotation,requires_identity_review=true)
    optional=('entity_resolution','requires_identity_review')
    l3=obj(dict(knowledge,section=const('L3'),authority=const('accepted_knowledge'),acceptance_revision=rev),optional=optional)
    l2=obj(dict(knowledge,section=const('L2'),authority=const('candidate_knowledge'),acceptance_revision={'type':'null'}),optional=optional)
    draft=obj(dict(common,section=const('resident_summary'),ref=obj({'job_id':key,'revision':rev}),authority=const('model_candidate'),
        origin=const('model_candidate'),independent_evidence=false,truth_assessed=false,
        knowledge_references={'type':'array','minItems':1,'maxItems':20,'items':citation},input_reference_count={'type':'integer','minimum':1},
        semantic_coverage_verified=false,model_revision=rev,
        skill=obj({'skill_id':key,'revision':count,'release_version':key,'content_digest':sha}),
        identity_reviews={'type':'array','minItems':1,'items':obj({'knowledge_reference':citation,'entity_resolution':annotation})},
        requires_identity_review=true,needs_verification=true),optional=('identity_reviews','requires_identity_review','needs_verification'))
    omitted={'anyOf':[obj({'section':const(section),'ref':ref,'reason':{'type':'string','enum':reasons}}) for section,ref,reasons in
        [('profile',profile_ref,['CHARACTER_BUDGET']),('L1',cache_ref,['CHARACTER_BUDGET','PROFILE_CONFIGURATION']),
         ('L2',knowledge_ref,['CHARACTER_BUDGET']),('L3',knowledge_ref,['CHARACTER_BUDGET','PIN_STALE_OR_UNAVAILABLE'])]]}
    fields={'schema':const('seraph.memory-context/1'),'scope_id':key,'task_digest':sha,
        'budget':obj({'unit':const('unicode_characters'),'limit':{'type':'integer','minimum':64,'maximum':100000},'used':count,'content_only':true}),
        'profile':nullable(obj({'selection':obj({'preset_id':nullable(key),'revision':count}),
            'preset':nullable(obj({'preset_id':key,'revision':rev}))})),
        'pins':nullable(obj({'revision':count,'current_eligibility_checked':true})),
        'items':{'type':'array','items':{'anyOf':[profile,cache,l3,l2,draft]}},'omitted':{'type':'array','items':omitted},
        'searches':{'type':'array','minItems':1,'maxItems':2,'items':obj({'layer':{'type':'string','enum':['L3','L2']},
            'method':const('lexical'),'total':count,'selected_candidates':count,'more_available':boolean})},
        'read_only':true,'model_called':false,'agent_load_confirmed':false,'host_files_changed':false,'generated_summary':false,
        'budget_selection_complete':boolean,'selection_order':{'type':'array','items':string},'valid_at':{'type':'number'},
        'requires_refresh_before_reuse':true,'context_digest':sha}
    resident=obj({'state':{'type':'string','enum':['disabled','missing','pending','failed','superseded','cancelled','stale','ready']},
        'used':false,'reason':const('CHARACTER_BUDGET')},optional=('reason',))
    used=obj({'state':const('ready'),'used':true,'cited_reference_count':{'type':'integer','minimum':1},
        'input_reference_count':{'type':'integer','minimum':1},'semantic_coverage_verified':false})
    newer=dict(fields,schema=const('seraph.memory-context/2'),resident_summary={'anyOf':[resident,used]})
    return {'memory_context_build':{'type':'object','anyOf':[obj(fields),obj(newer)]}}


def consistent(value,arguments):
    snapshot={k:v for k,v in value.items() if k!='context_digest'}
    if value['context_digest']!=digest(snapshot):return False
    items=value['items'];budget=value['budget'];newer=value['schema']=='seraph.memory-context/2'
    if budget['used']!=sum(len(item['content']) for item in items) or budget['used']>budget['limit']:return False
    if any(item['characters']!=len(item['content']) for item in items):return False
    order=['profile']+(['resident_summary'] if newer else [])+['pinned_L3','L1','L3','L2']
    if value['selection_order']!=order:return False
    rank=[];knowledge=set();cache=set();profiles=set();drafts=[]
    for item in items:
        section=item['section'];ref=item['ref']
        position='pinned_L3' if section=='L3' and item['pinned'] else section
        if position not in order:return False
        rank.append(order.index(position))
        if section in ('L2','L3'):
            identity=(ref['assertion_id'],ref['revision'])
            if identity in knowledge or ref['revision']>item['current_revision']:return False
            knowledge.add(identity)
            if item['review_status']=='unassessed' and item['confidence'] is not None:return False
            if item['review_status'] in ('verified','rejected') and item['confidence'] is None:return False
            evidence=[(r['source_id'],r['source_revision']) for r in item['evidence']]
            if len(evidence)!=len(set(evidence)) or len(evidence)!=min(item['evidence_count'],20):return False
            if item['evidence_refs_truncated']!=(item['evidence_count']>20):return False
            warning='entity_resolution' in item
            if warning!=('requires_identity_review' in item):return False
            if warning and not identity_consistent(item['entity_resolution']):return False
            if item['needs_verification']!=(section=='L2' or warning):return False
            if section=='L2' and item['pinned']:return False
        elif section=='L1':
            if ref['cache_id'] in cache:return False
            cache.add(ref['cache_id'])
        elif section=='profile':
            if ref['file_id'] in profiles:return False
            profiles.add(ref['file_id'])
        else:
            drafts.append(item)
            refs=[(r['assertion_id'],r['assertion_revision'],r['acceptance_revision']) for r in item['knowledge_references']]
            if len(refs)!=len(set(refs)) or len(refs)>item['input_reference_count']:return False
            reviews=item.get('identity_reviews')
            if (reviews is not None)!=('requires_identity_review' in item) or (reviews is not None)!=('needs_verification' in item):return False
            if reviews is not None:
                reviewed=[(r['knowledge_reference']['assertion_id'],r['knowledge_reference']['assertion_revision'],r['knowledge_reference']['acceptance_revision']) for r in reviews]
                if len(reviewed)!=len(set(reviewed)) or not set(reviewed)<=set(refs):return False
                if any(not identity_consistent(r['entity_resolution']) for r in reviews):return False
    if rank!=sorted(rank) or len(drafts)>1:return False
    if value['budget_selection_complete']!=(not value['omitted'] and not any(s['more_available'] for s in value['searches'])):return False
    if newer:
        state=value['resident_summary']
        if state['used']!=bool(drafts):return False
        if drafts:
            draft=drafts[0]
            if state['cited_reference_count']!=len(draft['knowledge_references']) or state['input_reference_count']!=draft['input_reference_count']:return False
            if any((r['assertion_id'],r['assertion_revision']) in knowledge for r in draft['knowledge_references']):return False
        elif ('reason' in state)!=(state['state']=='ready'):return False
        if (state['state']=='disabled')!=(value['pins'] is None):return False
    elif drafts:return False
    profile=value['profile']
    if profile is None:
        if profiles:return False
    elif profile['preset'] is None:
        if profile['selection']['preset_id'] is not None or profiles:return False
    elif profile['preset']['preset_id']!=profile['selection']['preset_id']:return False
    layers=[s['layer'] for s in value['searches']]
    if layers not in (['L3'],['L3','L2']):return False
    if 'L2' not in layers and any(i['section']=='L2' for i in items):return False
    omitted_cache=set()
    for omitted in value['omitted']:
        section=omitted['section']
        if section=='profile' and profile is None:return False
        if section=='L2' and 'L2' not in layers:return False
        if omitted['reason']=='PIN_STALE_OR_UNAVAILABLE' and value['pins'] is None:return False
        if section=='L1':
            key=omitted['ref']['cache_id']
            if key in cache or key in omitted_cache:return False
            omitted_cache.add(key)
    if value['pins'] is None and (drafts or any(item.get('pinned') for item in items)):return False
    if arguments is not None:
        if value['scope_id']!=arguments['scope_id'] or value['task_digest']!=digest(arguments['task'].strip()):return False
        if budget['limit']!=arguments.get('budget_chars',8000) or newer!=arguments.get('include_resident_summary',False):return False
        if (profile is not None)!=arguments.get('include_profile',True) or (value['pins'] is not None)!=arguments.get('include_pins',True):return False
        if [s['layer'] for s in value['searches']]!=(['L3','L2'] if arguments.get('include_l2',False) else ['L3']):return False
        if not arguments.get('include_l2',False) and any(i['section']=='L2' for i in items):return False
        if not (cache|omitted_cache)<=set(k.strip() for k in (arguments.get('cache_ids') or [])):return False
        if any(s['selected_candidates']>arguments.get('knowledge_limit',20) or s['selected_candidates']>s['total'] for s in value['searches']):return False
    return True


def identity_consistent(annotation):
    from .tool_output_knowledge import valid_path
    if not annotation['endpoints']:return False
    for endpoint in annotation['endpoints'].values():
        if 'path' in endpoint and not valid_path(endpoint['original_id'],endpoint['canonical_id'],endpoint['path']):return False
    return True
