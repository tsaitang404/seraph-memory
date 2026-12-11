"""Direct evidence/audit reads preserve native versions and suppression boundaries."""
from copy import deepcopy
import hashlib


def schemas(obj,search):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};string={'type':'string'}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    source=obj({'source_id':key,'scope_id':key,'revision':rev,'external_revision':nullable(key),'content':string,
        'content_hash':{'type':'string','pattern':'^[0-9a-f]{64}$'},'observed_at':nullable(string),
        'recorded_at':{'type':'number'},'operation_id':key})
    search_item=search['properties']['items']['items']['properties']
    evidence=deepcopy(search_item['evidence']);evidence['minItems']=0
    fields={'assertion_id':key,'scope_id':key,'revision':rev,'source_id':key,'source_revision':rev,'reason':string,
        'operation_id':key,'recorded_at':{'type':'number'},'body':deepcopy(search_item['body']),
        'current_revision':rev,'evidence':evidence}
    suppressed=dict(fields,body=obj({'kind':deepcopy(search_item['body']['anyOf'][0]['properties']['kind']),
        'text':{'type':'string','enum':['[来源已停止使用]']}}),
        reason={'type':'string','enum':['[来源已停止使用]']},content_suppressed={'type':'boolean','enum':[True]})
    def branches(accepted):
        variants=[dict(fields),dict(suppressed)]
        if accepted:
            for variant in variants:variant['acceptance_revision']=rev
        return {'type':'object','anyOf':[obj(v) for v in variants],'$defs':deepcopy(search['$defs'])}
    review={'assertion_id':key,'assertion_revision':rev,'review_revision':{'type':'integer','minimum':0},
        'status':{'type':'string','enum':['unassessed','needs_review','verified','rejected']},
        'confidence':nullable({'type':'number','minimum':0,'maximum':1})}
    review_schema={'type':'object','anyOf':[obj(review),obj(dict(review,current_assertion_revision=rev,
        selected_review_revision={'type':'integer','minimum':0}))]}
    return {'knowledge_review_get':review_schema,'source_get':source,'assertion_get':branches(False),'accepted_get':branches(True)}


def consistent(name,value,arguments):
    if name=='knowledge_review_get':return review_consistent(value,arguments)
    if name=='source_get':
        if hashlib.sha256(value['content'].encode()).hexdigest()!=value['content_hash']:return False
        return arguments is None or (value['scope_id']==arguments['scope_id'] and
            value['source_id']==arguments['source_id'].strip() and value['revision']==arguments['source_revision'])
    if value['revision']>value['current_revision']:return False
    evidence=[(r['source_id'],r['source_revision']) for r in value['evidence']]
    if len(evidence)!=len(set(evidence)):return False
    if arguments is not None:
        if value['scope_id']!=arguments['scope_id'] or value['assertion_id']!=arguments['assertion_id']:return False
        if name=='assertion_get' and value['revision']!=(arguments.get('assertion_revision') or value['current_revision']):return False
    return True


def review_consistent(value,arguments):
    if value['status']=='unassessed' and value['confidence'] is not None:return False
    if value['status'] in ('verified','rejected') and value['confidence'] is None:return False
    selected=value.get('selected_review_revision',value['review_revision'])
    if selected>value['review_revision']:return False
    if selected==0 and (value['status']!='unassessed' or value['confidence'] is not None):return False
    if 'current_assertion_revision' in value and value['assertion_revision']>value['current_assertion_revision']:return False
    if arguments is not None:
        if value['assertion_id']!=arguments['assertion_id']:return False
        explicit=arguments.get('assertion_revision') is not None
        if explicit!=('selected_review_revision' in value):return False
        if explicit and value['assertion_revision']!=arguments['assertion_revision']:return False
    return True
