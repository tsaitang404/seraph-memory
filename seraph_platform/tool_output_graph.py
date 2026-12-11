"""Bounded graph display retains exact relationship identities and approval limits."""
from copy import deepcopy


def schemas(obj,detail):
    key={'type':'string','minLength':1};string={'type':'string'};rev={'type':'integer','minimum':1}
    boolean={'type':'boolean'};true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
    ids={'type':'array','items':key}
    node=obj({'id':key,'name':key,'type':key,'description':string,'revision':rev,'tags':ids,
        'alias_entity_ids':ids,'displayed_alias_entity_ids':ids,'has_revision_bound_references':true,'current_canonical_id':key},
        optional=('alias_entity_ids','displayed_alias_entity_ids','has_revision_bound_references','current_canonical_id'))
    fields=detail['properties']
    edge=obj({'id':key,'assertion_id':key,'revision':rev,'layer':{'type':'string','enum':['L2','L3']},
        'subject':key,'target':key,'predicate':key,'text':string,'status':{'type':'string','enum':['confirmed','candidate']},
        'endpoint_dependencies':deepcopy(fields['endpoint_dependencies']['anyOf'][1]),
        'original_subject':key,'original_target':key,
        'endpoint_projection':{'type':'string','enum':['canonical-id/1','revision-bound/1']},
        'confirmation_scope':{'type':'string','enum':['original_assertion_revision']},'identity_verification_transferred':false,
        'canonical_self_relation':boolean,'identity_interpretation':deepcopy(fields['identity_interpretation']['anyOf'][1])},
        optional=('original_subject','original_target','endpoint_projection','confirmation_scope','identity_verification_transferred',
            'canonical_self_relation','identity_interpretation'))
    return {'knowledge_graph':obj({'nodes':{'type':'array','maxItems':10000,'items':node},
        'edges':{'type':'array','maxItems':40000,'items':edge},'truncated':boolean,'candidate_visibility':boolean,
        'accepted_relationships':{'type':'integer','minimum':0}})}


def consistent(value,arguments):
    nodes=value['nodes'];edges=value['edges'];ids={n['id'] for n in nodes}
    if len(ids)!=len(nodes) or len({e['id'] for e in edges})!=len(edges):return False
    if value['accepted_relationships']!=sum(e['layer']=='L3' for e in edges):return False
    if arguments is not None and value['candidate_visibility']!=arguments.get('include_candidates',True):return False
    aliases=set()
    for node in nodes:
        if node['tags']!=sorted(set(node['tags'])) or '类型:'+node['type'] not in node['tags']:return False
        if len(node['description'])>500:return False
        hidden=node.get('alias_entity_ids',[]);displayed=node.get('displayed_alias_entity_ids',[])
        if len(hidden)!=len(set(hidden)) or len(displayed)!=len(set(displayed)):return False
        if set(hidden)&ids or not set(displayed)<=ids or aliases&set(hidden):return False
        aliases.update(hidden)
        if 'current_canonical_id' in node and (not node.get('has_revision_bound_references') or node['current_canonical_id']==node['id']):return False
    for edge in edges:
        if edge['subject'] not in ids or edge['target'] not in ids or len(edge['text'])>500:return False
        if edge['id']!=edge['assertion_id']+':'+str(edge['revision']):return False
        if edge['status']!=('confirmed' if edge['layer']=='L3' else 'candidate'):return False
        if not value['candidate_visibility'] and edge['layer']=='L2':return False
        dependency=edge['endpoint_dependencies']
        if dependency['assertion_id']!=edge['assertion_id'] or dependency['assertion_revision']!=edge['revision']:return False
        required=dependency['required_revisions'];inactive=dependency['inactive_revisions']
        if required!=sorted(set(required)) or inactive!=sorted(set(inactive)) or not set(inactive)<=set(required):return False
        if dependency['bindings_checked']!=len(required) or dependency['applicable']!=(not bool(inactive)):return False
        if edge['layer']=='L3' and not dependency['applicable']:return False
        projected='endpoint_projection' in edge
        if projected!=('confirmation_scope' in edge) or projected!=('identity_verification_transferred' in edge):return False
        originals='original_subject' in edge
        if originals!=('original_target' in edge) or originals!=('canonical_self_relation' in edge):return False
        if originals:
            if not projected:return False
            if (edge['subject'],edge['target'])==(edge['original_subject'],edge['original_target']):return False
            if edge['canonical_self_relation']!=(edge['subject']==edge['target'] and edge['original_subject']!=edge['original_target']):return False
        meaning=edge.get('identity_interpretation')
        if (edge.get('endpoint_projection')=='revision-bound/1')!=(meaning is not None):return False
        if edge.get('endpoint_projection')=='canonical-id/1' and not originals:return False
        if meaning is not None:
            if meaning['assertion_id']!=edge['assertion_id'] or meaning['assertion_revision']!=edge['revision']:return False
            for field,display in (('subject_id','subject'),('object_entity_id','target')):
                endpoint=meaning['endpoints'].get(field)
                if endpoint is None:return False
                original=edge.get('original_subject' if field=='subject_id' else 'original_target',edge[display])
                if endpoint['stored_entity_id']!=original:return False
                if endpoint['interpreted_entity_id']!=edge[display]:return False
    return True
