"""Typed semantic/fusion read envelopes; relevance never grants confidence."""
from copy import deepcopy


def schemas(obj,lexical):
    def literal(value):return {'type': 'boolean' if type(value) is bool else 'integer' if type(value) is int else 'string','enum':[value]}
    count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1};key={'type':'string','minLength':1}
    cosine={'type':'number','minimum':-1,'maximum':1};rrf={'type':'number','minimum':0,'maximum':2/61}
    layer=lexical['properties']['layer'];record=lexical['properties']['items']['items']
    semantic_record=deepcopy(record);semantic_record['properties']['score']=cosine
    semantic=obj({'items':{'type':'array','maxItems':100,'items':semantic_record},'total':count,'eligible':count,
        'unindexed':count,'method':literal('cosine'),'model_revision':rev,'embedding_generation':rev,'layer':layer,'coalesced':{'type':'integer','minimum':1}},optional=('coalesced',))
    semantic['$defs']=deepcopy(lexical['$defs'])
    lexical_branch=deepcopy(lexical)
    extra={'schema':literal('seraph.hybrid-search/1'),'scope_id':key,'model_called':literal(False),
        'score_type':literal('lexical_occurrences'),'score_is_confidence':literal(False),'total_kind':literal('lexical_matches'),
        'complete_recall':literal(False),'requires_refresh_before_reuse':literal(True),'read_only':literal(True),'pagination_tool':literal('memory_search')}
    lexical_branch['properties'].update(extra);lexical_branch['required']+=list(extra)
    component=lambda kind,score:obj({'rank':rev,'score':score,'score_type':literal(kind)})
    components=obj({'lexical':component('lexical_occurrences',count),'semantic':component('cosine',cosine)},optional=('lexical','semantic'))
    fused=deepcopy(record);fused['properties']['score']=rrf;fused['properties']['retrieval']=components;fused['required'].append('retrieval')
    fusion=obj({'schema':literal('seraph.hybrid-search/1'),'scope_id':key,'items':{'type':'array','maxItems':100,'items':fused},
        'total':count,'total_kind':literal('ranked_candidate_union'),'method':literal('reciprocal_rank_fusion'),
        'rrf_k':literal(60),'score_type':literal('reciprocal_rank'),'score_is_confidence':literal(False),
        'model_called':literal(True),'model_revision':rev,'embedding_generation':rev,'layer':layer,
        'eligible':count,'unindexed':count,'lexical_total':count,'semantic_total':count,
        'candidate_limit_per_method':{'type':'integer','minimum':1,'maximum':100},'candidates_truncated':{'type':'boolean'},
        'results_truncated':{'type':'boolean'},'complete_recall':literal(False),'requires_refresh_before_reuse':literal(True),'read_only':literal(True),'coalesced':{'type':'integer','minimum':1}},optional=('coalesced',))
    hybrid={'type':'object','anyOf':[lexical_branch,fusion],'$defs':deepcopy(lexical['$defs'])}
    heads=obj({'revision_heads':count,'stored_vectors':count,'missing_vectors':count})
    status=obj({'schema':literal('seraph.vector-index-status/1'),'scope_id':key,'read_only':literal(True),
        'model_called':literal(False),'coverage_kind':literal('stored_revision_heads'),
        'recall_eligibility_checked':literal(False),'vector_integrity_checked':literal(False),
        'configuration':obj({'configured':{'type':'boolean'},'model_revision':count,'embedding_generation':count,
            'dimensions':{'anyOf':[{'type':'null'},{'type':'integer','minimum':1,'maximum':65536}]}}),
        'storage':obj({'total_rows':count,'current_generation_rows':count,'other_generation_rows':count}),
        'layers':obj({'L2':heads,'L3':deepcopy(heads)})})
    return {'memory_semantic_search':semantic,'memory_hybrid_search':hybrid,'vector_index_status':status}


def consistent(name,value,arguments):
    if name=='vector_index_status':
        config=value['configuration'];storage=value['storage']
        if arguments is not None and value['scope_id']!=arguments['scope_id']:return False
        if config['configured']:
            if config['dimensions'] is None or not 1<=config['embedding_generation']<=config['model_revision']:return False
        elif config['dimensions'] is not None or config['model_revision']!=0 or config['embedding_generation']!=0:return False
        if storage['current_generation_rows']+storage['other_generation_rows']!=storage['total_rows']:return False
        if not config['configured'] and storage['current_generation_rows']!=0:return False
        return all(layer['stored_vectors']+layer['missing_vectors']==layer['revision_heads']
                   and layer['stored_vectors']<=storage['current_generation_rows'] for layer in value['layers'].values())
    from .tool_output_knowledge import consistent as knowledge_consistent
    if name=='memory_hybrid_search' and value['method']=='lexical':
        if arguments is not None and (arguments.get('use_semantic',False) or value['scope_id']!=arguments['scope_id']):return False
        return knowledge_consistent('memory_search',value,arguments)
    items=value['items'];total=value['total'];eligible=value['eligible'];unindexed=value['unindexed']
    # Reuse unchanged entity/evidence/acceptance checks, without inventing a cursor.
    if not knowledge_consistent('memory_search',dict(items=items,total=total,next_cursor=None,layer=value['layer']),arguments):return False
    coalesced=value.get('coalesced',0)
    if unindexed>eligible or coalesced and value['layer']!='L2':return False
    if name=='memory_semantic_search':return total+coalesced==eligible-unindexed
    cap=value['candidate_limit_per_method'];semantic=value['semantic_total'];lexical=value['lexical_total']
    if arguments is not None and (not arguments.get('use_semantic',False) or value['scope_id']!=arguments['scope_id'] or cap!=arguments.get('candidate_limit',50)):return False
    if semantic!=eligible-unindexed or lexical>eligible:return False
    if not max(min(cap,semantic),min(cap,lexical))<=total+coalesced<=min(cap,semantic)+min(cap,lexical):return False
    if value['candidates_truncated']!=(semantic>cap or lexical>cap):return False
    if value['results_truncated']!=(total>len(items)):return False
    for row in items:
        components=row['retrieval']
        if not components:return False
        for method,entry in components.items():
            if entry['rank']>min(cap,lexical if method=='lexical' else semantic):return False
        expected=sum(1./(60+entry['rank']) for entry in components.values())
        if row['score']!=expected:return False
    return True
