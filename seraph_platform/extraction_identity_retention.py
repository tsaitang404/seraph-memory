"""Complete, bounded passive retention of extraction reports and decisions.

No entity IDs, candidate hints, bodies, pinned Skills or evidence are rewritten.
The scope gate must explicitly opt into this contract; this module grants no
permission to merge, replay jobs, approve proposals or restore confidence.
"""
import hashlib
import json
from .core import fail,digest,PlatformError
from .extraction_claim_retention import claim_provenance_contract
from .extraction_review_retention import review_history_contract

EXTRACTION_HISTORY_TABLES=frozenset(('extraction_claims','extraction_review_resolutions','extraction_review_events'))
MAX_JOBS=1000
MAX_BYTES=8*1024*1024


def extraction_reference_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect extraction history in an authorized snapshot.')
 claims=claim_provenance_contract(store,scope);reviews=review_history_contract(store,scope)
 reasons=set(claims['reason_codes']+reviews['reason_codes']);used=0;reports=[];sources={};complete=claims['complete'] and reviews['complete']
 def charge(size):
  nonlocal used
  if size is None:fail('EXTRACTION_REPORT_UNPROVEN','Missing retained extraction document.')
  used+=size
  if used>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Report verification exceeds its complete content budget.')
 def parse(raw):
  try:return json.loads(raw)
  except (ValueError,TypeError,RecursionError):fail('EXTRACTION_REPORT_UNPROVEN','Invalid retained extraction document.')
 try:
  if not complete:fail('EXTRACTION_HISTORY_UNPROVEN','The complete claim and review contracts are required before inspecting reports.')
  sizes=store.db.execute("SELECT length(CAST(payload_json AS BLOB))+length(CAST(input_versions_json AS BLOB))+coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs WHERE scope_id=? AND kind='knowledge.extract' LIMIT ?",(scope,MAX_JOBS+1)).fetchall()
  if len(sizes)>MAX_JOBS:fail('EXTRACTION_RETENTION_LIMIT','Report verification exceeds its complete job budget.')
  for size in sizes:charge(size[0])
  jobs=store.db.execute("SELECT id,state,payload_json,input_versions_json,result_json,input_digest,completion_digest,dedupe_key,max_attempts FROM jobs WHERE scope_id=? AND kind='knowledge.extract' ORDER BY id",(scope,)).fetchall()
  for row in jobs:
   if row['state'] in ('queued','running','retry_wait','failed'):reasons.add('RECOVERABLE_TASKS_REQUIRE_REVIEW')
   payload=parse(row['payload_json']);versions=parse(row['input_versions_json'])
   from .extraction_aliases import RECIPES,historical_shape
   if payload['recipe'] not in RECIPES or not isinstance(versions,list):fail('EXTRACTION_REPORT_UNPROVEN','Extraction contract requires explicit review.')
   entity_ids=payload['entity_ids']
   if not isinstance(entity_ids,list) or len(entity_ids)>80 or any(not isinstance(key,str) for key in entity_ids) or len(set(entity_ids))!=len(entity_ids):fail('EXTRACTION_REPORT_UNPROVEN','Invalid original entity context.')
   expected_input=digest(dict(kind='knowledge.extract',payload=payload,input_versions=versions,max_attempts=3,run_after=None))
   if row['max_attempts']!=3 or row['input_digest']!=expected_input or row['dedupe_key']!='extract:'+digest([payload,versions]):fail('EXTRACTION_REPORT_UNPROVEN','Original extraction request differs from its native enqueue fingerprint.')
   required=[dict(type='source',id=payload['source_id'],revision=payload['source_revision']),dict(type='model_configuration',id=scope,revision=payload['model_revision'])]
   if not historical_shape(payload,scope,versions):fail('EXTRACTION_REPORT_UNPROVEN','Original extraction input versions differ from its explicit and weak entity contexts.')
   sourcekey=(payload['source_id'],payload['source_revision'])
   if sourcekey not in sources:
    size=store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,*sourcekey)).fetchone()
    if size is None:fail('EXTRACTION_REPORT_UNPROVEN','Original extraction source is missing.')
    charge(size[0]);sources[sourcekey]=store.db.execute('SELECT content FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,*sourcekey)).fetchone()[0]
   content=sources[sourcekey]
   if hashlib.sha256(content.encode()).hexdigest()!=payload['source_digest']:fail('EXTRACTION_REPORT_UNPROVEN','Original extraction source fingerprint differs.')
   if row['state']=='succeeded':
    result=parse(row['result_json'])
    if result['recipe']!=payload['recipe'] or result['promoted']!=0 or result['created_entities']!=0:fail('EXTRACTION_REPORT_UNPROVEN','Unexpected extraction output contract.')
    ingested=result['ingested'];held=result['review']
    if not isinstance(ingested,list) or not isinstance(held,list) or len(ingested)+len(held)>100:fail('EXTRACTION_REPORT_UNPROVEN','Invalid original proposal inventory.')
    ordinals=[v['ordinal'] for v in ingested+held]
    if any(type(v) is not int for v in ordinals) or sorted(ordinals)!=list(range(len(ordinals))):fail('EXTRACTION_REPORT_UNPROVEN','Original proposal inventory has duplicates or gaps.')
    recorded=[dict(ordinal=r['ordinal'],assertion_id=r['assertion_id'],revision=r['assertion_revision']) for r in store.db.execute('SELECT ordinal,assertion_id,assertion_revision FROM extraction_claims WHERE scope_id=? AND job_id=? ORDER BY ordinal',(scope,row['id']))]
    if sorted(ingested,key=lambda value:value['ordinal'])!=recorded:fail('EXTRACTION_REPORT_UNPROVEN','Saved output and native claim inventory differ.')
    for item in held:
     proposal=item['proposal'];evidence=proposal['evidence'];start=evidence['start'];end=evidence['end']
     if type(start) is not int or type(end) is not int or not 0<=start<end<=len(content) or content[start:end]!=evidence['quote'] or proposal['body']['text']!=evidence['quote']:
      fail('EXTRACTION_REPORT_UNPROVEN','Pending proposal differs from its original evidence span.')
     # Candidate/endpoint IDs are retained as historical hints. They are never
     # resolved into identity approval or used to create a replacement entity.
     if 'candidate_ids' in item and (not isinstance(item['candidate_ids'],list) or len(item['candidate_ids'])>10 or any(not isinstance(key,str) for key in item['candidate_ids'])):
      fail('EXTRACTION_REPORT_UNPROVEN','Invalid original candidate hints.')
   elif row['result_json'] is not None:fail('EXTRACTION_REPORT_UNPROVEN','Non-completed extraction has an unreviewed saved result.')
   retained=dict(row)
   for key in ('payload_json','input_versions_json','result_json'):
    if retained[key] is not None:retained[key]=hashlib.sha256(retained[key].encode()).hexdigest()
   reports.append(digest(retained))
 except PlatformError as error:reasons.add(error.code);complete=False
 except (KeyError,TypeError,ValueError,IndexError):reasons.add('EXTRACTION_REPORT_UNPROVEN');complete=False
 return dict(schema='seraph.extraction-reference-contract/1',supported=complete and not reasons,complete=complete,
  reason_codes=sorted(reasons),validated_jobs=len(reports) if complete else None,history_fingerprint=digest(dict(reports=reports,claims=claims,reviews=reviews)) if complete else None,
  claim_provenance_contract=claims,review_history_contract=reviews,history_rewritten=False,
  identity_approval_transferred=False,model_called=False,permissions_granted=False)
