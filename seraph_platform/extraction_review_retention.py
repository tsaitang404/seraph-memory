"""Validate native append-only review history without carrying approval forward.

Not an identity admission gate: pending reports and claim provenance require
their own complete contracts. No record is rewritten or reinterpreted here.
"""
import hashlib
import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail,digest,PlatformError
from .evidence_producers import EvidenceProducers
from .extraction_reopen_proof import linked_withdrawal_proof

MAX_ROWS=1000
MAX_BYTES=8*1024*1024


@lru_cache(maxsize=1)
def _schema():
 with closing(sqlite3.connect(':memory:')) as db:
  for version in (49,50,58,69):db.executescript(Path(__file__).with_name(f'migration_v{version}.sql').read_text())
  return dict(db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))


def review_history_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect review history in an authorized snapshot.')
 reasons=set();used=0;fingerprints=[];heads={};jobs={};job_fingerprints={};sources={}
 def charge(size):
  nonlocal used
  if size is None or size<0:fail('EXTRACTION_REVIEW_UNPROVEN','Missing retained review document.')
  used+=size
  if used>MAX_BYTES:fail('EXTRACTION_RETENTION_LIMIT','Review verification exceeds its complete content budget.')
 def parse(raw):
  try:return json.loads(raw)
  except (ValueError,TypeError,RecursionError):fail('EXTRACTION_REVIEW_UNPROVEN','Invalid retained review document.')
 def document(table,where,args,column):
  size=store.db.execute('SELECT length(CAST('+column+' AS BLOB)) FROM '+table+' WHERE '+where,args).fetchone()
  if size is None:fail('EXTRACTION_REVIEW_UNPROVEN','Missing native review context.')
  charge(size[0])
  return store.db.execute('SELECT '+column+' FROM '+table+' WHERE '+where,args).fetchone()[0]
 try:
  actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))
  if any(actual.get(k)!=v for k,v in _schema().items()):fail('EXTRACTION_SCHEMA_UNREVIEWED','Review schema differs from the reviewed definition.')
  fields='scope_id,job_id,ordinal,action,preview_digest,principal_id,reason,source_id,source_revision,target_assertion_id,target_revision,result_json,operation_id,created_at'
  union='SELECT '+fields+',1 AS revision FROM extraction_review_resolutions WHERE scope_id=? UNION ALL SELECT '+fields+',revision FROM extraction_review_events WHERE scope_id=?'
  # Read sizes before loading any stored review bodies or explanations.
  sizes=store.db.execute('SELECT length(CAST(result_json AS BLOB))+length(CAST(reason AS BLOB)) FROM ('+union+') LIMIT ?',(scope,scope,MAX_ROWS+1)).fetchall()
  if len(sizes)>MAX_ROWS:fail('EXTRACTION_RETENTION_LIMIT','Review verification exceeds its complete row budget.')
  for size in sizes:charge(size[0])
  rows=store.db.execute('SELECT * FROM ('+union+') ORDER BY job_id,ordinal,revision',(scope,scope)).fetchall()
  for row in rows:
   key=(row['job_id'],row['ordinal']);previous=heads.get(key)
   if row['revision']!=(1 if previous is None else previous['revision']+1):fail('EXTRACTION_REVIEW_UNPROVEN','Review history has a missing generation.')
   action=row['action']
   if row['job_id'] not in jobs:
    where="id=? AND scope_id=? AND kind='knowledge.extract' AND state='succeeded'";args=(row['job_id'],scope)
    raw_payload=document('jobs',where,args,'payload_json');raw_report=document('jobs',where,args,'result_json')
    payload=parse(raw_payload);report=parse(raw_report)
    job_fingerprints[row['job_id']]=[hashlib.sha256(value.encode()).hexdigest() for value in (raw_payload,raw_report)]
    jobs[row['job_id']]=(payload,report)
   payload,report=jobs[row['job_id']]
   if (row['source_id'],row['source_revision'])!=(payload['source_id'],payload['source_revision']):fail('EXTRACTION_REVIEW_UNPROVEN','Review source differs from its original report.')
   proposals=[p for p in report['review'] if p['ordinal']==row['ordinal']]
   if len(proposals)!=1:fail('EXTRACTION_REVIEW_UNPROVEN','Original proposal is missing or ambiguous.')
   sourcekey=(row['source_id'],row['source_revision'])
   if sourcekey not in sources:
    sources[sourcekey]=document('source_revisions','scope_id=? AND source_id=? AND revision=?',(scope,*sourcekey),'content')
   content=sources[sourcekey];evidence=proposals[0]['proposal']['evidence'];start=evidence['start'];end=evidence['end']
   if type(start) is not int or type(end) is not int or not 0<=start<end<=len(content) or evidence['quote']!=content[start:end] or hashlib.sha256(content.encode()).hexdigest()!=payload['source_digest']:
    fail('EXTRACTION_REVIEW_UNPROVEN','Retained proposal differs from its source span.')
   if action=='reopen':
    if previous is None or previous['action'] not in ('dismiss','link_existing'):fail('EXTRACTION_REVIEW_UNPROVEN','Review reopen has no prior final decision.')
    if previous['action']=='link_existing':
     binding=EvidenceProducers(store).link(scope,row['job_id'],row['ordinal'],previous['revision'])
     if binding is None:fail('EXTRACTION_PRODUCER_UNPROVEN','Linked reopen lacks its original producer.')
     # Account for the helper's receipt before it loads/parses the full JSON.
     size=store.db.execute('''SELECT length(CAST(o.result_json AS BLOB)) FROM evidence_contribution_withdrawals w
      JOIN operations o ON o.workspace_id=w.workspace_id AND o.principal_id=w.principal_id AND o.operation_id=w.operation_id
      WHERE w.scope_id=? AND w.contribution_id=?''',(scope,binding['contribution_id'])).fetchone()
     if size is None:fail('EXTRACTION_REVIEW_UNPROVEN','Linked reopen lacks an exact native withdrawal.')
     charge(size[0])
     if linked_withdrawal_proof(store,scope,row['job_id'],row['ordinal'],previous)['status']!='verified':fail('EXTRACTION_REVIEW_UNPROVEN','Linked reopen lacks an exact native withdrawal.')
    payload_request=dict(job_id=row['job_id'],ordinal=row['ordinal'],preview_digest=row['preview_digest'],reason=row['reason'],confirm_reopen=True)
    expected=dict(job_id=row['job_id'],ordinal=row['ordinal'],decision_revision=row['revision'],resolution_reopened=True,linked_evidence_removed=False,assessment_applied=False,promoted=False)
    kind='extraction.review_reopen'
   else:
    if action not in ('dismiss','link_existing') or (previous is not None and previous['action']!='reopen'):fail('EXTRACTION_REVIEW_UNPROVEN','Review decisions are out of sequence.')
    target=None
    if action=='link_existing':
     binding=EvidenceProducers(store).link(scope,row['job_id'],row['ordinal'],row['revision'])
     if binding is None or any(binding[k]!=row[v] for k,v in (('assertion_id','target_assertion_id'),('assertion_revision','target_revision'),('source_id','source_id'),('source_revision','source_revision'))):fail('EXTRACTION_PRODUCER_UNPROVEN','Reviewed link lacks its exact native producer.')
     contribution=store.db.execute('SELECT principal_id,operation_id,origin_kind FROM evidence_contributions WHERE id=? AND scope_id=?',(binding['contribution_id'],scope)).fetchone()
     if contribution is None or contribution['principal_id']!=row['principal_id'] or contribution['origin_kind']!='assertion.create' or contribution['operation_id']!=f"extraction-review:{row['job_id']}:{row['ordinal']}:{row['revision']}":fail('EXTRACTION_PRODUCER_UNPROVEN','Reviewed link producer attribution differs.')
     target=dict(assertion_id=row['target_assertion_id'],revision=row['target_revision'])
     leaf=parse(document('operations','workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope,row['principal_id'],contribution['operation_id']),'result_json'))
     if leaf!=target:fail('EXTRACTION_PRODUCER_UNPROVEN','Reviewed link producer receipt differs.')
    elif row['target_assertion_id'] is not None or row['target_revision'] is not None:fail('EXTRACTION_REVIEW_UNPROVEN','Dismissal retains an unexpected target.')
    payload_request=dict(job_id=row['job_id'],ordinal=row['ordinal'],action=action,preview_digest=row['preview_digest'],reason=row['reason'],assertion_id=row['target_assertion_id'])
    expected=dict(job_id=row['job_id'],ordinal=row['ordinal'],action=action,resolution_applied=True,linked_assertion=target,created_entities=0,created_assertions=0,assessment_applied=False,promoted=False)
    kind='extraction.review_resolve'
   where='workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?';args=(scope,row['principal_id'],row['operation_id'])
   receipt=parse(document('operations',where,args,'result_json'))
   request=store.db.execute('SELECT input_digest FROM operations WHERE '+where,args).fetchone()[0]
   if request!=digest(dict(kind=kind,scope_id=scope,payload=payload_request)) or receipt!=expected or parse(row['result_json'])!=expected:fail('EXTRACTION_REVIEW_UNPROVEN','Review differs from its exact native command receipt.')
   if action=='reopen' and (row['target_assertion_id'] is not None or row['target_revision'] is not None):fail('EXTRACTION_REVIEW_UNPROVEN','Reopen retains an unexpected target.')
   fingerprints.append(digest(dict(row)));heads[key]=dict(row)
 except PlatformError as error:reasons.add(error.code)
 except (KeyError,TypeError,ValueError,IndexError):reasons.add('EXTRACTION_REVIEW_UNPROVEN')
 complete=not reasons
 return dict(schema='seraph.extraction-review-history/1',complete=complete,reason_codes=sorted(reasons),
  validated_decisions=len(fingerprints) if complete else None,history_fingerprint=digest(dict(decisions=fingerprints,jobs=job_fingerprints,
   sources=sorted((key,hashlib.sha256(value.encode()).hexdigest()) for key,value in sources.items()))) if complete else None,
  history_rewritten=False,identity_approval_transferred=False,identity_mutation_admitted=False,permissions_granted=False)
