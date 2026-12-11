"""Read-only native claim provenance check, not identity mutation admission.

This deliberately does not validate review decisions or pending job reports.
Callers must not use it as a complete extraction-history retention contract.
"""
import hashlib
import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import digest,fail,PlatformError

MAX_CLAIMS=1000
MAX_BYTES=8*1024*1024


@lru_cache(maxsize=1)
def _schema():
 with closing(sqlite3.connect(':memory:')) as db:
  for version in (8,58):db.executescript(Path(__file__).with_name(f'migration_v{version}.sql').read_text())
  return dict(db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))


def claim_provenance_contract(store,scope):
 """Check all retained auto-ingested claims in an already authorized snapshot.

 Native receipt linkage proves exact recorded output, not a reconstruction of
 the original model request: endpoint aliases may have been canonicalized.
 Source trust, current eligibility and caller permissions are separate checks.
 """
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect claims in an authorized snapshot.')
 reasons=set();validated=0;fingerprints=[];used=0
 expected=_schema();actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))
 def load(raw):
  nonlocal used
  if not isinstance(raw,str):fail('EXTRACTION_CLAIM_UNPROVEN','Missing retained claim document.')
  used+=len(raw.encode())
  if used>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Claim verification exceeds its complete content budget.')
  try:return json.loads(raw)
  except (ValueError,TypeError,RecursionError):fail('EXTRACTION_CLAIM_UNPROVEN','Invalid retained claim document.')
 try:
  if any(actual.get(k)!=v for k,v in expected.items()):fail('EXTRACTION_SCHEMA_UNREVIEWED','Claim schema differs from the reviewed definition.')
  rows=store.db.execute('SELECT * FROM extraction_claims WHERE scope_id=? ORDER BY job_id,ordinal LIMIT ?',(scope,MAX_CLAIMS+1)).fetchall()
  if len(rows)>MAX_CLAIMS:fail('EXTRACTION_RETENTION_LIMIT','Claim verification exceeds its complete row budget.')
  for row in rows:
   job=store.db.execute("SELECT length(CAST(payload_json AS BLOB))+length(CAST(result_json AS BLOB)) AS bytes FROM jobs WHERE id=? AND scope_id=? AND kind='knowledge.extract' AND state='succeeded'",(row['job_id'],scope)).fetchone()
   if job is None or job['bytes'] is None:fail('EXTRACTION_CLAIM_UNPROVEN','Claim lacks a completed extraction job.')
   if used+job['bytes']>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Claim job exceeds its complete content budget.')
   job=store.db.execute('SELECT payload_json,result_json FROM jobs WHERE id=? AND scope_id=?',(row['job_id'],scope)).fetchone()
   payload=load(job['payload_json']);result=load(job['result_json'])
   if (payload['source_id'],payload['source_revision'])!=(row['source_id'],row['source_revision']):fail('EXTRACTION_CLAIM_UNPROVEN','Claim source differs from its job.')
   matches=[v for v in result['ingested'] if v['ordinal']==row['ordinal']]
   if matches!=[dict(ordinal=row['ordinal'],assertion_id=row['assertion_id'],revision=row['assertion_revision'])]:fail('EXTRACTION_CLAIM_UNPROVEN','Claim differs from saved extraction output.')
   size=store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,row['source_id'],row['source_revision'])).fetchone()
   if size is None:fail('EXTRACTION_CLAIM_UNPROVEN','Claim source revision is missing.')
   if used+size[0]>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Claim source exceeds its complete content budget.')
   source=store.db.execute('SELECT content,content_hash FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,row['source_id'],row['source_revision'])).fetchone();used+=size[0]
   content=source['content']
   if not 0<=row['span_start']<row['span_end']<=len(content) or digest(content[row['span_start']:row['span_end']])!=row['quote_digest'] or hashlib.sha256(content.encode()).hexdigest()!=source['content_hash'] or payload['source_digest']!=source['content_hash']:
    fail('EXTRACTION_CLAIM_UNPROVEN','Claim evidence span differs from its original source.')
   producer=store.db.execute('''SELECT c.*,length(CAST(o.result_json AS BLOB)) AS bytes FROM evidence_producer_bindings b
    JOIN evidence_contributions c ON c.id=b.contribution_id AND c.scope_id=b.scope_id
    JOIN scopes s ON s.id=c.scope_id AND s.workspace_id=c.workspace_id
    JOIN operations o ON o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
    WHERE b.scope_id=? AND b.job_id=? AND b.ordinal=? AND b.kind='extraction.auto' AND b.decision_revision=0''',(scope,row['job_id'],row['ordinal'])).fetchone()
   if producer is None:fail('EXTRACTION_PRODUCER_UNPROVEN','Claim has no exact native producer receipt.')
   if producer['bytes'] is None or used+producer['bytes']>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Claim receipt exceeds its complete content budget.')
   receipt=load(store.db.execute('SELECT result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
    (producer['workspace_id'],producer['principal_id'],producer['operation_id'])).fetchone()[0])
   if producer['origin_kind']!='assertion.create' or producer['operation_id']!=f"extract:{row['job_id']}:{row['ordinal']}" or any(producer[k]!=row[k] for k in ('assertion_id','assertion_revision','source_id','source_revision')) or receipt!=dict(assertion_id=row['assertion_id'],revision=row['assertion_revision']):
    fail('EXTRACTION_PRODUCER_UNPROVEN','Claim producer differs from its native receipt.')
   fingerprints.append(digest(dict(claim=dict(row),job_payload=hashlib.sha256(job['payload_json'].encode()).hexdigest(),
    job_result=hashlib.sha256(job['result_json'].encode()).hexdigest(),contribution_id=producer['id'])));validated+=1
 except PlatformError as error:reasons.add(error.code)
 except (KeyError,TypeError,ValueError):reasons.add('EXTRACTION_CLAIM_UNPROVEN')
 complete=not reasons
 return dict(schema='seraph.extraction-claim-provenance/1',complete=complete,reason_codes=sorted(reasons),
  validated_claims=validated if complete else None,claims_fingerprint=digest(fingerprints) if complete else None,
  history_rewritten=False,identity_mutation_admitted=False,source_eligibility_checked=False,permissions_granted=False)
