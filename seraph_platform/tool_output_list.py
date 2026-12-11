"""L2 audit previews are distinct from recall eligibility and accepted bodies."""
from copy import deepcopy


def schemas(obj,outputs):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};boolean={'type':'boolean'}
    count={'type':'integer','minimum':0};nullable=lambda v:{'anyOf':[{'type':'null'},v]}
    body=deepcopy(outputs['memory_search']['properties']['items']['items']['properties']['body'])
    kind=deepcopy(body['anyOf'][0]['properties']['kind'])
    body['anyOf'].append(obj({'kind':kind,'text':{'type':'string','enum':['[来源已停止使用]','[凭据规则命中，内容已隐藏]']}}))
    item=obj({'assertion_id':key,'revision':rev,'body':body,'protected_content':boolean,'text_truncated':boolean,
        'review':deepcopy(outputs['knowledge_review_get']['anyOf'][0]),'evidence_count':count,'held':boolean,'indexed':boolean,
        'acceptance_status':nullable({'type':'string','enum':['accepted','disputed','retracted']}),
        'accepted_revision':nullable(rev),'acceptance_revision':count,
        'endpoint_dependencies':deepcopy(outputs['knowledge_detail']['properties']['endpoint_dependencies'])})
    result=obj({'items':{'type':'array','maxItems':100,'items':item},'total':count,'next_after':nullable(key),
        'vectors':count,'audit_view':{'type':'boolean','enum':[True]}})
    result['$defs']=deepcopy(outputs['memory_search']['$defs'])
    return {'knowledge_list':result}


def consistent(value,arguments):
    from .tool_output_records import review_consistent
    items=value['items'];keys=[r['assertion_id'] for r in items]
    if keys!=sorted(set(keys)) or value['total']<len(items):return False
    if value['next_after'] is not None and (not keys or value['next_after']!=keys[-1] or value['total']<=len(items)):return False
    if arguments is not None:
        limit=arguments.get('limit',25)
        if len(items)>limit or value['next_after'] is not None and len(items)!=limit:return False
    for item in items:
        key=item['assertion_id'];version=item['revision'];review=item['review'];body=item['body']
        if not review_consistent(review,dict(assertion_id=key)) or review['assertion_revision']!=version:return False
        if item['acceptance_status'] is None:
            if item['accepted_revision'] is not None or item['acceptance_revision']!=0:return False
        elif item['accepted_revision'] is None or item['accepted_revision']>version or item['acceptance_revision']==0:return False
        dependencies=item['endpoint_dependencies']
        if item['protected_content']:
            if dependencies is not None or set(body)!={'kind','text'}:return False
            if body['text'] not in ('[来源已停止使用]','[凭据规则命中，内容已隐藏]'):return False
        else:
            if dependencies is None or dependencies['assertion_id']!=key or dependencies['assertion_revision']!=version:return False
            required=dependencies['required_revisions'];inactive=dependencies['inactive_revisions']
            if required!=sorted(set(required)) or inactive!=sorted(set(inactive)) or not set(inactive)<=set(required):return False
            if any(v>version for v in required) or dependencies['bindings_checked']!=len(required):return False
            if dependencies['applicable']!=(not bool(inactive)):return False
            if len(body['text'])>1000 or item['text_truncated'] and len(body['text'])!=1000:return False
        if arguments is not None:
            if key<=arguments.get('after',''):return False
            if arguments.get('kind','all')!='all' and body['kind']!=arguments['kind']:return False
            if arguments.get('status','all')!='all' and review['status']!=arguments['status']:return False
            minimum=arguments.get('min_confidence')
            if minimum is not None and (review['confidence'] is None or review['confidence']<minimum):return False
    return True
