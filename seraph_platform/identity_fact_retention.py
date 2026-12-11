"""Retain unqualified registration equivalence, never turn it into a self edge.

This is passive preservation, not evidence that a merge is correct. Native
identity proof, independent decision evidence and all other gates still apply.
"""
import hashlib,re
from .core import fail,digest,encode
from .privacy import credential_like

PREDICATE='seraph.entity.same_as'
TABLES=('assertions','assertion_revisions','assertion_keys','assertion_evidence',
 'review_revisions','review_heads','acceptances','acceptance_history','promotion_records',
 'assertion_interpretations','evidence_contributions','assertion_vectors','knowledge_feedback')
CONTRIBUTION_TABLES=('evidence_producer_bindings','evidence_contribution_withdrawals',
 'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals')


def checkpoint(store,scope,ids):
 return _checkpoint(store,scope,ids,TABLES+CONTRIBUTION_TABLES)


def routing_checkpoint(store,scope,ids):
 # Only derived vector caches are outside the routing semantic dependency.
 # The original preservation checkpoint above remains byte-for-byte complete.
 return digest(dict(schema='seraph.coalescence-routing-retention/1',checkpoint=_checkpoint(store,scope,ids,tuple(t for t in TABLES+CONTRIBUTION_TABLES if t!='assertion_vectors'))))


def _checkpoint(store,scope,ids,tables):
 if not store.db.in_transaction or store._transaction_token is None:fail('IDENTITY_RETENTION_CONTEXT','Inspect identity facts in an owning managed snapshot.')
 if type(ids) is not list or not ids or len(ids)>1000 or any(type(i) is not str or not i or len(i)>200 or i!=i.strip() for i in ids) or len(set(ids))!=len(ids):fail('INPUT_INVALID','Use distinct exact identity-fact IDs.')
 selected=encode(sorted(ids));inventory=[];total_rows=0;total_bytes=0
 for table in tables:
  columns=[r[1] for r in store.db.execute('PRAGMA table_info('+table+')')]
  if not columns:fail('MAPPING_INTEGRITY','Identity-fact retention table is missing.')
  key='id' if table=='assertions' else 'assertion_id'
  where='scope_id=? AND '+key+' IN (SELECT value FROM json_each(?))';args=(scope,selected)
  if table in CONTRIBUTION_TABLES:
   where='scope_id=? AND contribution_id IN (SELECT id FROM evidence_contributions WHERE scope_id=? AND assertion_id IN (SELECT value FROM json_each(?)))';args=(scope,scope,selected)
  size='+'.join('coalesce(length(CAST("'+c.replace('"','""')+'" AS BLOB)),0)' for c in columns)
  count,amount=store.db.execute('SELECT count(*),coalesce(sum('+size+'),0) FROM '+table+' WHERE '+where,args).fetchone()
  if table=='assertions' and count!=len(ids):fail('MAPPING_INTEGRITY','Identity-fact snapshot requires every exact scoped assertion.')
  total_rows+=count;total_bytes+=amount
  if total_rows>10000 or total_bytes>8*1024*1024:fail('MERGE_PREVIEW_LIMIT','Complete identity-fact preservation exceeds its row/byte budget.')
  hashes=[]
  for row in store.db.execute('SELECT * FROM '+table+' WHERE '+where,args):
   values={k:dict(storage='blob',bytes=len(v),sha256=hashlib.sha256(v).hexdigest()) if isinstance(v,bytes) else dict(storage='text',bytes=len(v.encode()),sha256=hashlib.sha256(v.encode()).hexdigest()) if isinstance(v,str) else v for k,v in dict(row).items()}
   hashes.append(digest(values))
  inventory.append(dict(table=table,columns=columns,rows=sorted(hashes)))
 return digest(dict(scope_id=scope,assertion_ids=sorted(ids),tables=inventory))


def prepare(store,scope,rows,members):
 from .assertion_interpretation import AssertionInterpretation
 api=AssertionInterpretation(store);groups={};cache={}
 for row in rows:groups.setdefault(row['assertion_id'],[]).append(row)
 ids=[];keys=set();items=[]
 for aid,versions in sorted(groups.items()):
  # All immutable versions must be in this complete affected inventory. A past
  # conditional/temporal/fixed version cannot inherit passive equivalence rules.
  if versions[-1]['current_revision']!=len(versions) or [r['revision'] for r in versions]!=list(range(1,len(versions)+1)):continue
  eligible=True;owned=set()
  for row in versions:
   body=api._body(scope,aid,row['revision'])
   if body.get('predicate')!=PREDICATE:eligible=False;break
   body,key=store._body(scope,body)
   if (body.get('kind')!='fact' or body.get('predicate')!=PREDICATE or body.get('polarity')!='positive'
       or body.get('subject_id')==body.get('object_entity_id') or body.get('subject_id') not in members or body.get('object_entity_id') not in members
       or body.get('object_value') is not None or body.get('qualifiers') or body.get('episode_id') is not None
       or body.get('valid_from') is not None or body.get('valid_until') is not None or credential_like(encode(body))):eligible=False;break
   meaning=api._interpret_in_snapshot(scope,aid,row['revision'],resolution_cache=cache)
   if any(v['pinned'] for v in meaning['endpoints'].values()):eligible=False;break
   owned.add((aid,key))
  if eligible:
   ids.append(aid);keys.update(owned);items.append(dict(assertion_id=aid,current_revision=versions[-1]['current_revision'],versions_retained=len(versions)))
 if not ids:return set(),None
 return keys,dict(schema='seraph.identity-fact-retention/1',items=items,
  snapshot_digest=checkpoint(store,scope,ids),registration_equivalence_only=True,
  original_endpoints_retained=True,original_keys_retained=True,candidate_versions_created=False,
  acceptance_transferred=False,merge_authorized=False)


def retained_ids(value):
 expected={'schema','items','snapshot_digest','registration_equivalence_only','original_endpoints_retained','original_keys_retained','candidate_versions_created','acceptance_transferred','merge_authorized'}
 if type(value) is not dict or set(value)!=expected or value['schema']!='seraph.identity-fact-retention/1' or type(value['snapshot_digest']) is not str or not re.fullmatch('[a-f0-9]{64}',value['snapshot_digest']):fail('COMPENSATION_UNSUPPORTED','Identity-fact retention receipt is incomplete.')
 for field in ('registration_equivalence_only','original_endpoints_retained','original_keys_retained'):
  if value[field] is not True:fail('COMPENSATION_UNSUPPORTED','Identity-fact preservation was not proven.')
 for field in ('candidate_versions_created','acceptance_transferred','merge_authorized'):
  if value[field] is not False:fail('COMPENSATION_UNSUPPORTED','Identity-fact preservation is not migration authority.')
 items=value['items']
 if type(items) is not list or not 1<=len(items)<=1000:fail('COMPENSATION_UNSUPPORTED','Identity-fact inventory is incomplete.')
 ids=[]
 for item in items:
  if type(item) is not dict or set(item)!={'assertion_id','current_revision','versions_retained'} or type(item['assertion_id']) is not str or not item['assertion_id'] or len(item['assertion_id'])>200 or type(item['current_revision']) is not int or item['current_revision']<1 or type(item['versions_retained']) is not int or item['versions_retained']!=item['current_revision']:fail('COMPENSATION_UNSUPPORTED','Identity-fact version inventory is invalid.')
  ids.append(item['assertion_id'])
 if len(set(ids))!=len(ids):fail('COMPENSATION_UNSUPPORTED','Identity-fact inventory repeats an assertion.')
 return ids
