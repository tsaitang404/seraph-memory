"""Closed provenance-inspection output, without a truth or evidence grant."""
NAME='cache_evidence_span_get'


def schemas(obj):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};flag={'type':'boolean'}
    return {NAME:obj({'schema':{'type':'string','enum':['seraph.cache-evidence-span/1']},
        'source_id':key,'source_revision':rev,'start':{'type':'integer','minimum':0},'end':rev,'characters':rev,
        'quote_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'source_model_derived':flag,'source_lineage_valid':flag,
        'append_boundary_verified':flag,'span_origin':{'type':'string','enum':['agent_append','source_text','model_derived','mixed','unresolved']},
        'span_model_derived':{'anyOf':[flag,{'type':'null'}]},'origin_source_id':key,'origin_source_revision':rev,
        'read_only':{'type':'boolean','enum':[True]},'model_called':{'type':'boolean','enum':[False]},
        'verification_performed':{'type':'boolean','enum':[False]},'promotion_performed':{'type':'boolean','enum':[False]}})}


def consistent(value,arguments):
    if value['end']<=value['start'] or value['characters']!=value['end']-value['start']:return False
    origin=value['span_origin'];derived=value['span_model_derived'];boundary=value['append_boundary_verified']
    if (origin=='unresolved')==value['source_lineage_valid']:return False
    if origin=='agent_append' and (derived is not False or not boundary):return False
    if origin=='source_text' and derived is not False:return False
    if origin=='model_derived' and (derived is not True or not value['source_model_derived']):return False
    if origin in ('mixed','unresolved') and derived is not None:return False
    if origin=='mixed' and not boundary:return False
    return arguments is None or (value['source_id']==arguments['source_id'].strip()
        and all(value[key]==arguments[key] for key in ('source_revision','start','end')))
