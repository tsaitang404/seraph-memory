"""Compare declared inventory IDs with bounded, read-only provider observations.

Current scope evidence never rewrites the snapshot or approves a binding.
Worker list emptiness is deliberately not evidence of deletion or absence.
"""
from collections import defaultdict
from datetime import datetime
from .identity_review import sha
from .resource_evidence import inventory,scoped_evidence,HEX

SCHEMA='seraph.current-resource-evidence/1'


def _id(value):
    if not isinstance(value,str) or not HEX.fullmatch(value):raise ValueError('INVALID_PROVIDER_ID')
    return value.lower()


def _time(value):
    if not isinstance(value,str) or datetime.fromisoformat(value.replace('Z','+00:00')).tzinfo is None:
        raise ValueError('OBSERVATION_TIME_REQUIRED')


def _pages(rows,total):
    if not isinstance(rows,list) or not rows:raise ValueError('PAGINATION_REQUIRED')
    pages=rows[0]['total_pages']
    if type(pages) is not int or pages<0:raise ValueError('PAGINATION_REQUIRED')
    if sorted(row['page'] for row in rows)!=list(range(1,max(1,pages)+1)):raise ValueError('PAGINATION_INCOMPLETE')
    if any(row['total_pages']!=pages or type(row['count']) is not int or row['count']<0 for row in rows):
        raise ValueError('PAGINATION_INCONSISTENT')
    if sum(row['count'] for row in rows)!=total or any(row['total_count']!=total for row in rows):
        raise ValueError('PAGINATION_COUNT_MISMATCH')


def reconcile(notes,scopes,resources,worker_checks):
    if scopes.get('read_only') is not True or scopes.get('complete') is not True:
        raise ValueError('SCOPE_OBSERVATION_INCOMPLETE')
    if (resources.get('read_only') is not True or resources.get('dns_complete') is not True
            or resources.get('accounts_and_zones_complete') is not True):raise ValueError('DNS_OBSERVATION_INCOMPLETE')
    _time(scopes.get('observed_at'));_time(resources.get('observed_at'))
    accounts={_id(row['id']) for row in scopes['accounts']}
    zones={_id(row['id']):row for row in scopes['zones']}
    if len(accounts)!=len(scopes['accounts']) or len(zones)!=len(scopes['zones']):raise ValueError('DUPLICATE_PROVIDER_SCOPE')
    _pages(scopes['pagination']['accounts'],len(accounts));_pages(scopes['pagination']['zones'],len(zones))
    if any(_id(row['account_id']) not in accounts for row in zones.values()):raise ValueError('UNKNOWN_ZONE_ACCOUNT')
    if set(map(_id,resources['zone_ids']))!=set(zones) or set(map(_id,resources['account_ids']))!=accounts:
        raise ValueError('OBSERVATION_SCOPE_CHANGED')
    records=defaultdict(list);zone_counts=defaultdict(int);seen=set()
    for index,row in enumerate(resources['records']):
        if set(row)!={'id','name','type','zone_id','account_id'}:raise ValueError('UNEXPECTED_DNS_METADATA')
        resource_id,zone,account=_id(row['id']),_id(row['zone_id']),_id(row['account_id'])
        if zone not in zones or _id(zones[zone]['account_id'])!=account:raise ValueError('DNS_SCOPE_MISMATCH')
        if (zone,resource_id) in seen:raise ValueError('DUPLICATE_DNS_RECORD')
        if not isinstance(row['name'],str) or not row['name'] or not isinstance(row['type'],str):raise ValueError('INVALID_DNS_METADATA')
        seen.add((zone,resource_id));zone_counts[zone]+=1
        records[resource_id].append((index,row))
    pages=defaultdict(list)
    for row in resources['pagination']:pages[_id(row['zone_id'])].append(row)
    if set(pages)!=set(zones):raise ValueError('ZONE_PAGINATION_MISSING')
    for zone in zones:_pages(pages[zone],zone_counts[zone])
    checks=defaultdict(list)
    if worker_checks:
        if worker_checks.get('read_only') is not True:raise ValueError('WORKER_OBSERVATION_NOT_READ_ONLY')
        _time(worker_checks.get('observed_at'))
        for row in worker_checks['result']:
            if _id(row['account_id']) not in accounts:raise ValueError('WORKER_ACCOUNT_UNKNOWN')
            checks[row['id']].append(row)
    observations_sha256=sha({'scopes':scopes,'resources':resources,'worker_checks':worker_checks})
    base={row['note_id']:row for row in scoped_evidence(notes)};result=[]
    for note in notes:
        snapshot=base[note['noteId']];evidence,error=inventory(note)
        item={'note_id':note['noteId'],'source_record_sha256':sha(note),'snapshot_status':snapshot['status'],
            'snapshot_resource_key_sha256':snapshot['resource_key_sha256'],'current_resource_key_sha256':None,
            'current_status':'SOURCE_INVENTORY_UNSUPPORTED','current_observed_at':resources['observed_at'],
            'observations_sha256':observations_sha256,'binding_approved':False,'snapshot_rewritten':False}
        if error:result.append(item);continue
        kind=evidence['kind'];resource_id=evidence['id']
        if kind=='dns_record':
            candidates=records.get(resource_id,[])
            if not candidates:item['current_status']='DNS_NOT_OBSERVED_IN_VISIBLE_SCOPES'
            elif len(candidates)!=1:item['current_status']='CURRENT_DNS_SCOPE_AMBIGUOUS'
            else:
                index,row=candidates[0]
                if (row['name'].casefold().rstrip('.')!=evidence['raw']['name'].casefold().rstrip('.')
                        or row['type']!=evidence['raw']['type']):item['current_status']='CURRENT_DNS_METADATA_CONFLICT'
                else:
                    key=sha(['cloudflare','dns_record',row['zone_id'].lower(),resource_id])
                    if snapshot['resource_key_sha256'] and snapshot['resource_key_sha256']!=key:
                        item['current_status']='CURRENT_DNS_SCOPE_CONFLICT'
                    else:item.update(current_status='CURRENT_DNS_MATCH',current_resource_key_sha256=key,
                        observation_ref={'dns_record_index':index},scope_origin='current_provider_observation')
        elif kind=='zone':
            item['current_observed_at']=scopes['observed_at']
            row=zones.get(resource_id)
            if row and row['name'].casefold().rstrip('.')==evidence['raw']['name'].casefold().rstrip('.'):
                item.update(current_status='CURRENT_ZONE_MATCH',current_resource_key_sha256=snapshot['resource_key_sha256'])
            else:item['current_status']='ZONE_NOT_OBSERVED_OR_CHANGED'
        elif kind=='account':
            item['current_observed_at']=scopes['observed_at']
            if resource_id in accounts:item.update(current_status='CURRENT_ACCOUNT_MATCH',current_resource_key_sha256=snapshot['resource_key_sha256'])
            else:item['current_status']='ACCOUNT_NOT_OBSERVED_IN_VISIBLE_SCOPES'
        elif kind=='worker':
            if worker_checks:item['current_observed_at']=worker_checks['observed_at']
            observed=checks.get(resource_id,[])
            if any(row.get('http_status') in (401,403) for row in observed):item['current_status']='WORKER_ACCESS_DENIED'
            elif observed and all(row.get('http_status')==404 for row in observed):item['current_status']='WORKER_NOT_OBSERVED_AT_CHECKED_ENDPOINTS'
            else:item['current_status']='WORKER_IDENTITY_UNVERIFIED'
        result.append(item)
    return {'schema':SCHEMA,'observations_sha256':observations_sha256,'items':result,
        'automatic_mutations':False,'binding_approved':False,'visible_scopes_only':True}
