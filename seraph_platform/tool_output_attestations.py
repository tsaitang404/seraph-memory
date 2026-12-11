"""Privileged attestations describe scoped origin and stored identity, not transferred trust."""
from copy import deepcopy

READS=frozenset({'source_attestation_get','entity_identity_get'})
WRITES=frozenset({'source_attest','entity_identity_attest'})


def schemas(obj):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};count={'type':'integer','minimum':0}
    boolean={'type':'boolean'};ids={'type':'array','items':key}
    lineage=obj({'roots':ids,'families':ids,'model_derived':boolean,'invalid_ancestor':boolean})
    default=obj({'source_id':key,'current_source_revision':rev,'attestation_revision':{'type':'integer','enum':[0]},
        'status':{'type':'string','enum':['unverified']},'lineage':lineage})
    attested=obj({'source_id':key,'current_source_revision':rev,'attestation_revision':rev,
        'status':{'type':'string','enum':['verified','disputed','retracted','stale']},'source_revision':rev,
        'origin_family':key,'origin_ref':key,'parents':{'type':'array','maxItems':16,'items':obj({'source_id':key,'source_revision':rev})},'lineage':lineage})
    source={'type':'object','anyOf':[default,attested]}
    identity=obj({'entity_id':key,'current_entity_revision':rev,'attestation_revision':count,
        'status':{'type':'string','enum':['unverified','verified','disputed','retracted']},
        'keys':{'type':'array','items':obj({'namespace':key,'external_key':key})}})
    return {'source_attestation_get':source,'source_attest':deepcopy(source),
        'entity_identity_get':identity,'entity_identity_attest':deepcopy(identity)}


def consistent(name,value,arguments):
    if name in ('source_attestation_get','source_attest'):
        lineage=value['lineage']
        if any(lineage[k]!=sorted(set(lineage[k])) for k in ('roots','families')):return False
        if 'source_revision' in value:
            if value['source_revision']>value['current_source_revision']:return False
            if (value['status']=='stale')!=(value['source_revision']!=value['current_source_revision']):return False
            parents=[(p['source_id'],p['source_revision']) for p in value['parents']]
            if len(parents)!=len(set(parents)) or any(p[0]==value['source_id'] for p in parents):return False
        if arguments is not None and value['source_id']!=arguments['source_id']:return False
        if name=='source_attestation_get':return True
        if not value['attestation_revision'] or value['status']=='stale':return False
        if arguments is None:return True
        if (value['attestation_revision']!=arguments['expected_attestation_revision']+1 or value['source_revision']!=arguments['source_revision']
            or value['status']!=arguments['status'] or value['origin_family']!=arguments['origin_family'].strip().casefold()
            or value['origin_ref']!=arguments['origin_ref'].strip()):return False
        parents=arguments.get('parents')
        if parents is not None and value['parents']!=[dict(source_id=p['source_id'].strip(),source_revision=p['source_revision']) for p in parents]:return False
        return True
    keys=[(k['namespace'],k['external_key']) for k in value['keys']]
    if keys!=sorted(set(keys)) or value['attestation_revision']==0 and value['status']!='unverified':return False
    if arguments is not None and value['entity_id']!=arguments['entity_id']:return False
    if name=='entity_identity_get':return True
    if value['attestation_revision']==0 or value['status']=='unverified':return False
    return arguments is None or (value['attestation_revision']==arguments['expected_attestation_revision']+1
        and value['current_entity_revision']==arguments['entity_revision'] and value['status']==arguments['status']
        and (arguments['namespace'].strip(),arguments['external_key'].strip()) in keys)
