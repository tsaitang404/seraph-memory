"""Scoped onboarding metadata, with schema documents retained as inert JSON data."""
from copy import deepcopy
from .core import digest
from .automation import DEFAULTS as VERIFICATION_DEFAULTS
from .promotion import DEFAULTS as PROMOTION_DEFAULTS


def schemas(obj,search):
    key={'type':'string','minLength':1};count={'type':'integer','minimum':0};boolean={'type':'boolean'}
    true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};const=lambda v:{'type':'string','enum':[v]}
    score={'type':'number','minimum':0,'maximum':1}
    verification=obj({'revision':count,'origin':{'type':'string','enum':['defaults-v1','configured']},
        'values':obj({'auto_verify':boolean,'verify_below':score})})
    promotion=obj({'revision':count,'values':obj({'enabled':boolean,'min_confidence':score,
        'min_independent_sources':{'type':'integer','minimum':1,'maximum':10},'require_structured':boolean})})
    # The embedded input/output schema documents are data, not references for
    # this checker to resolve. Preserve all their supported JSON vocabulary.
    document={'type':'object','additionalProperties':{'$ref':'#/$defs/jsonValue'}}
    descriptor=obj({'name':key,'description':key,
        'inputSchema':obj({'type':const('object'),'properties':{'type':'object','additionalProperties':document},
            'required':{'type':'array','items':key},'additionalProperties':false}),
        'outputSchema':document,'annotations':obj({name:boolean for name in
            ('readOnlyHint','destructiveHint','idempotentHint','openWorldHint')})},optional=('outputSchema','annotations'))
    groups=('context','L1','L2','L3','maintenance','identity','verification')
    cap=obj({'schema':const('seraph.memory-capabilities/1'),'scope_id':key,
        'core_schema_version':{'type':'string','pattern':'^[1-9][0-9]*$'},
        'context_output_contracts':{'type':'array','items':key},'read_only':true,
        'retrieval_runtime':obj({'lexical_candidates_enabled':boolean,'fallback':const('canonical_scan'),'does_not_grant_authority':true}),
        'read_runtime':obj({'connection_limit':{'type':'integer','minimum':0,'maximum':10},
            'execution_limit':{'type':'integer','minimum':0,'maximum':10},'explicit_opt_in':boolean,'network_tools_pooled':false,
            'prepared_bodies':boolean,'l2_source_refresh':boolean}),
        'permissions_authorized_now':obj({name:boolean for name in ('read','write','work','accept')}),
        'permissions_rechecked_per_call':true,'observed_at':{'type':'number'},
        'policies':obj({'verification':verification,'promotion':promotion}),'catalog_complete':false,
        'groups':obj({group:{'type':'array','maxItems':300,'items':descriptor} for group in groups}),
        'groups_filtered_by_scope_permissions':true,
        'semantics':obj({name:key for name in ('L1','L2','L3','context')}),
        'limits':obj({name:{'type':'integer','enum':[value]} for name,value in
            [('context_cache_ids',20),('context_budget_chars_min',64),('context_budget_chars_max',100000),('context_knowledge_limit_max',50)]}),
        'worker_observed':false,'model_availability_checked':false,'agent_load_confirmed':false,'tool_visibility_grants_permission':false})
    cap['$defs']=deepcopy(search['$defs'])
    return {'memory_capabilities':cap,'automation_policy_get':verification,'promotion_policy_get':promotion}


POLICY_WRITES={'automation_policy_configure':'automation_policy_get','promotion_policy_configure':'promotion_policy_get'}


def policy_write_consistent(name,value,arguments):
    if value['revision']<1 or not policy_consistent(POLICY_WRITES[name],value):return False
    if arguments is None:return True
    from .core import encode
    return value['revision']==arguments['expected_revision']+1 and encode(value['values'])==encode(arguments['values'])


def policy_consistent(name,value):
    if name=='automation_policy_get':
        return value['origin']==('defaults-v1' if value['revision']==0 else 'configured') and (
            value['revision']!=0 or value['values']==VERIFICATION_DEFAULTS)
    return value['revision']!=0 or value['values']==PROMOTION_DEFAULTS


def consistent(name,value,arguments):
    if name!='memory_capabilities':return policy_consistent(name,value)
    if arguments is not None and value['scope_id']!=arguments['scope_id']:return False
    if value['context_output_contracts']!=['seraph.memory-context/1','seraph.memory-context/2']:return False
    runtime=value['read_runtime'];connections=runtime['connection_limit'];execution=runtime['execution_limit']
    if runtime['explicit_opt_in']!=(connections>0) or execution>connections:return False
    if (connections==0)!=(execution==0):return False
    if not value['permissions_authorized_now']['read']:return False
    if not all(policy_consistent(name,policy) for name,policy in
            [('automation_policy_get',value['policies']['verification']),('promotion_policy_get',value['policies']['promotion'])]):return False
    seen={}
    for group in value['groups'].values():
        names=[tool['name'] for tool in group]
        if len(names)!=len(set(names)):return False
        for tool in group:
            name=tool['name'];schema=tool['inputSchema'];required=schema['required']
            if len(required)!=len(set(required)) or not set(required)<=set(schema['properties']):return False
            fingerprint=digest(tool)
            if name in seen and seen[name]!=fingerprint:return False
            seen[name]=fingerprint
    return True
