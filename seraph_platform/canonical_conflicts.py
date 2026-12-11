"""Canonical-ID structural holds, qualified by the unchanged native gates."""
from .core import PlatformError
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases
from .relation_rules import _FixedLeftConflict


def canonical_conflicts(store,session,scope,record,report,source_checks):
 with store.transaction(read_only=True):
  return _in_snapshot(store,session,scope,record,report,source_checks)


def _in_snapshot(store,session,scope,record,report,source_checks):
 from .retrieval import Retrieval
 store._authorize(session,scope,'read')
 resolver=EntityRedirects(store);resolved={}
 def body(record):
  result=dict(record['body'])
  meaning=None
  if store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',
      (scope,record['assertion_id'],record['revision'])).fetchone():
   from .assertion_interpretation import AssertionInterpretation
   meaning=AssertionInterpretation(store)._read(session,scope,record['assertion_id'],record['revision'])
  for field in ('subject_id','object_entity_id'):
   key=result.get(field)
   if key is None:continue
   if meaning and meaning['endpoints'][field]['pinned']:
    result[field]=meaning['endpoints'][field]['interpreted_entity_id']
   else:
    if key not in resolved:resolved[key]=resolver._resolve_in_snapshot(scope,key)['canonical_id']
    result[field]=resolved[key]
  return result
 report={**report,'method':'promotion-canonical-structural-hold/v1','identity_projection':True}
 try:
  left=body(record)
  report['endpoint_identity_review_required']=any(left.get(field)!=record['body'].get(field) for field in ('subject_id','object_entity_id'))
  aliases=tuple(_aliases(store,scope,left['subject_id']));rows={}
  for layer in ('L2','L3'):
   # One LIMIT501 covers all aliases BEFORE exclusion and qualification, rather
   # than granting each old ID a separate 500-row scan budget.
   found=Retrieval(store)._eligible(session,scope,layer,None,_promotion_conflicts=True,
    _subject_id=left['subject_id'],_canonical_subject_ids=aliases,_source_checks=source_checks,
    _exclude_assertion_id=record['assertion_id'])
   for row in found:
    if row['assertion_id']!=record['assertion_id']:rows[(row['assertion_id'],row['revision'])]=row
  comparator=_FixedLeftConflict(left,report['predicate_cardinality']);conflicts=[]
  for key,row in sorted(rows.items()):
   reason=comparator.compare(body(row))
   if reason:conflicts.append({'assertion_id':key[0],'assertion_revision':key[1],'reason':reason})
 except PlatformError as error:
  if error.code not in ('PROMOTION_CONFLICT_SCAN_LIMIT','ASSERTION_IDENTITY_LIMIT'):raise
  return {**report,'complete':False,'blocker':error.code}
 return {**report,'checked_counterparts':len(rows),'conflicting_counterpart_count':len(conflicts),
         'conflicts':conflicts[:20],'truncated':len(conflicts)>20}
