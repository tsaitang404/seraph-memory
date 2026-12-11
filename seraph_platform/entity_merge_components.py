"""Complete bounded identity-component metadata for read-only impact review."""
import hashlib,json
from .core import fail,PlatformError,encode
from .privacy import credential_like
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases


def component_inventory(store,session,scope,source,target,key_loader):
 resolver=EntityRedirects(store)
 from .trust import EvidenceTrust
 trust=EvidenceTrust(store);cache={};raw_types={};domains=set();all_ids=set();result={}
 for side,requested in (('source',source),('target',target)):
  resolution=resolver._resolve_in_snapshot(scope,requested);root=resolution['canonical_id']
  try:members=sorted(_aliases(store,scope,root))
  except PlatformError as error:
   if error.code!='ASSERTION_IDENTITY_LIMIT':raise
   fail('MERGE_PREVIEW_LIMIT','Identity component exceeds its complete-inventory budget.')
  metadata=[]
  for key in members:
   if key not in cache:
    entity=store.get_entity(session,scope,key);identity=trust._identity_state(session,scope,key)
    path=resolver._resolve_in_snapshot(scope,key)
    if path['canonical_id']!=root:fail('MAPPING_INTEGRITY','Component member does not resolve to its recorded root.')
    keys,normalized,invalid=key_loader(key);domains.update(normalized.get('domain',set()));raw_types[key]=entity['type_key']
    cache[key]={'entity_id':key,'revision':entity['current_revision'],
     'type_key':'[redacted]' if credential_like(entity['type_key']) else entity['type_key'],
     'identity':identity,'key_count':len(keys),'key_inventory_fingerprint':hashlib.sha256(encode(keys).encode()).hexdigest(),
     'invalid_domain_key':invalid,'redirect_path_fingerprint':hashlib.sha256(encode(path['path']).encode()).hexdigest(),
     'redirect_path_records':len(path['path'])}
   metadata.append(cache[key]);all_ids.add(key)
  result[side]={'requested_id':requested,'canonical_id':root,'requested_path':resolution['path'],'members':metadata,
   'type_consistent':len({raw_types[key] for key in members})<=1,'identities_verified':all(item['identity']['status']=='verified' for item in metadata)}
 if len(all_ids)>1024:fail('MERGE_PREVIEW_LIMIT','Combined identity components exceed the complete-inventory budget.')
 result.update(schema='seraph.entity-merge-components/1',distinct_entities=len(all_ids),
  disjoint=result['source']['canonical_id']!=result['target']['canonical_id'],distinct_normalized_domains=len(domains))
 return result


def projected_key_owners(store,scope,members,destination,limit,*,retained_identity_keys=frozenset()):
 """Project reserved identity keys as metadata, never rewrite stored keys."""
 if store.db.execute("SELECT 1 FROM assertion_keys WHERE scope_id=? AND (NOT json_valid(identity_key) OR json_type(CASE WHEN json_valid(identity_key) THEN identity_key ELSE '{}' END)!='object') LIMIT 1",(scope,)).fetchone():
  fail('MAPPING_INTEGRITY','Reserved assertion key inventory is invalid.')
 encoded=json.dumps(sorted(members));owners={};count=0;raw_bytes=0
 rows=store.db.execute('''SELECT assertion_id,identity_key FROM assertion_keys WHERE scope_id=?
  AND (json_extract(identity_key,'$.subject_id') IN (SELECT value FROM json_each(?))
   OR json_extract(identity_key,'$.object_entity_id') IN (SELECT value FROM json_each(?)))
  ORDER BY identity_key,assertion_id LIMIT ?''',(scope,encoded,encoded,limit+1))
 for row in rows:
  count+=1;raw_bytes+=len(row['identity_key'].encode())
  if count>limit or raw_bytes>8*1024*1024:fail('MERGE_PREVIEW_LIMIT','Reserved component keys exceed the complete-inventory budget.')
  key=json.loads(row['identity_key'])
  fields={'subject_id','predicate','object_entity_id','object_value','polarity','qualifiers','episode_id'}
  if not isinstance(key,dict) or set(key)!=fields:fail('MAPPING_INTEGRITY','Reserved structured key format is invalid.')
  validation=dict(key,text='identity key metadata')
  if key['object_entity_id'] is None:validation.pop('object_entity_id')
  elif key['object_value'] is None:validation.pop('object_value')
  try:
   _,original_key=store._body(scope,validation)
  except PlatformError as error:
   if error.code=='INPUT_TOO_LARGE':fail('MERGE_PREVIEW_LIMIT','Reserved key exceeds the metadata validation budget.')
   fail('MAPPING_INTEGRITY','Reserved structured key cannot be validated.')
  if original_key!=encode(key):fail('MAPPING_INTEGRITY','Reserved key does not match the native identity contract.')

  retain=(row['assertion_id'],original_key) in retained_identity_keys
  for field in ('subject_id','object_entity_id'):
   value=key.get(field)
   if value is not None and not isinstance(value,str):fail('MAPPING_INTEGRITY','Reserved key endpoint format is invalid.')
   if value in members and not retain:key[field]=destination
  normalized=encode(key);owners.setdefault(normalized,set()).add(row['assertion_id'])
 from .interpretation_key_projection import retained_key_owners
 retained,retained_inventory=retained_key_owners(store,scope,members,destination,limit)
 for key,ids in retained.items():owners.setdefault(key,set()).update(ids)
 fingerprint=hashlib.sha256()
 for key,ids in sorted(owners.items()):
  for data in (key.encode(),encode(sorted(ids)).encode()):
   fingerprint.update(len(data).to_bytes(8,'big'));fingerprint.update(data)
 return owners,{'reserved_keys':count,'projected_keys':len(owners),'fingerprint':fingerprint.hexdigest(),
  'retained_projection':retained_inventory,'registered_key_owners_preserved':True}
