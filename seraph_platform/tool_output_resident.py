"""Existing resident drafts retain generation provenance without claiming evidence authority."""
from copy import deepcopy


def schemas(obj,context):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0}
    true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]};null={'type':'null'}
    const=lambda v:{'type':'string','enum':[v]}
    latest=obj({'job_id':key,'generation':rev,'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},
        'error_code':{'anyOf':[null,key]}})
    fields={'schema':const('seraph.resident-summary/1'),'state':const('missing'),'latest_request':null,'content':null,
        'origin':const('model_candidate'),'independent_evidence':false,'read_only':true,'host_files_changed':false,'agent_load_confirmed':false}
    missing=obj(fields)
    pending=obj(dict(fields,state={'type':'string','enum':['pending','failed','superseded','cancelled']},latest_request=latest))
    head=dict(fields,latest_request=latest,job_id=key,generation=rev,pin_revision=rev,
        target_chars={'type':'integer','minimum':64,'maximum':100000},mode={'type':'string','enum':['extractive','abstractive']})
    stale=obj(dict(head,state=const('stale'),reason={'type':'string','enum':['FIXED_KNOWLEDGE_UNAVAILABLE','FIXED_KNOWLEDGE_CHANGED']}))
    variants=context['anyOf'][1]['properties']['items']['items']['anyOf']
    draft=next(item['properties'] for item in variants if item['properties']['section']['enum']==['resident_summary'])
    reference=deepcopy(draft['knowledge_references']['items'])
    evidence=obj({'start':count,'end':rev,'quote':key,'knowledge_reference':reference})
    report=obj({'schema':const('seraph.compression/1'),'items':{'type':'array','minItems':1,'maxItems':100,
        'items':obj({'text':key,'evidence':{'type':'array','minItems':1,'maxItems':10,'items':evidence}})}})
    ready=obj(dict(head,state=const('ready'),content=key,report=report,
        references={'type':'array','minItems':1,'maxItems':20,'items':reference},model_revision=rev,
        skill=deepcopy(draft['skill']),identity_reviews=deepcopy(draft['identity_reviews']),requires_identity_review=true,needs_verification=true),
        optional=('identity_reviews','requires_identity_review','needs_verification'))
    return {'resident_summary_get':{'type':'object','anyOf':[missing,pending,stale,ready]}}


def consistent(value,arguments):
    state=value['state'];latest=value['latest_request']
    if latest is None:return state=='missing'
    if 'job_id' not in value:
        expected=latest['state'] if latest['state'] in ('failed','superseded','cancelled') else 'pending'
        return state==expected
    if latest['generation']<value['generation']:return False
    if latest['generation']==value['generation'] and latest['job_id']!=value['job_id']:return False
    if state=='stale':return True
    if state!='ready':return False
    refs=[(r['assertion_id'],r['assertion_revision'],r['acceptance_revision']) for r in value['references']]
    if len(refs)!=len(set(refs)) or len({r[0] for r in refs})!=len(refs):return False
    report=value['report'];cited=set()
    for item in report['items']:
        quotes=[]
        for evidence in item['evidence']:
            ref=evidence['knowledge_reference'];key=(ref['assertion_id'],ref['assertion_revision'],ref['acceptance_revision'])
            if key not in refs or evidence['end']-evidence['start']!=len(evidence['quote']):return False
            cited.add(key);quotes.append(evidence['quote'])
        if value['mode']=='extractive' and item['text']!='\n'.join(quotes):return False
    if value['content']!='\n'.join(i['text'] for i in report['items']) or len(value['content'])>value['target_chars']:return False
    reviews=value.get('identity_reviews')
    if (reviews is not None)!=('requires_identity_review' in value) or (reviews is not None)!=('needs_verification' in value):return False
    if reviews is not None:
        from .tool_output_context import identity_consistent
        reviewed=[]
        for row in reviews:
            ref=row['knowledge_reference'];key=(ref['assertion_id'],ref['assertion_revision'],ref['acceptance_revision'])
            if key not in cited or not identity_consistent(row['entity_resolution']):return False
            reviewed.append(key)
        if len(reviewed)!=len(set(reviewed)):return False
    return True
