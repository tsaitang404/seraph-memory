"""Knowledge holds for canonical association planning and internal activation.

A clear hold inventory is never an approval to merge or to carry confidence.
Fixed endpoints are read literally; unpinned endpoints include every alias lock.
"""
from .core import digest,encode,fail
from .knowledge_locks import KnowledgeLocks
from .review import KnowledgeReview
from .privacy import credential_like
from .assertion_interpretation import AssertionInterpretation
from .assertion_identity import _aliases
from .entity_redirects import EntityRedirects
from .endpoint_review_dependencies import check
from .retrieval_time import TemporalEligibility

MAX_ENTITIES=1024


def inspect(store,session,scope,members):
 if not store.db.in_transaction or store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Inspect knowledge holds in an authorized managed snapshot.')
 store._authorize(session,scope,'read');locks=KnowledgeLocks(store);reviews=KnowledgeReview(store);meaning=AssertionInterpretation(store);resolver=EntityRedirects(store);entities={};components={};items=[];budget=0;temporal=TemporalEligibility(store.clock())
 def lock(kind,key):
  value=locks._read(scope,kind,key)
  return {k:value[k] for k in ('target_kind','target_id','revision','source_id','locked')}
 for member in members:
  aid=member['assertion_id'];version=member['current_revision']
  row=store.db.execute('SELECT length(CAST(body_json AS BLOB)) FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,aid,version)).fetchone()
  if row is None:fail('NOT_FOUND','Knowledge hold revision is unavailable.')
  budget+=row[0]
  if budget>800000:fail('ASSERTION_COALESCENCE_LIMIT','Complete knowledge hold bodies exceed their byte budget.')
  record=store.get_assertion(session,scope,aid,version)
  if record['current_revision']!=version:fail('REVISION_CONFLICT','Knowledge changed before its hold inventory.')
  reasons=[];assertion_lock=lock('assertion',aid);acceptance=store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone();review=reviews.get(session,scope,aid,assertion_revision=version)
  if assertion_lock['locked']:reasons.append('MANUAL_KNOWLEDGE_LOCK')
  if acceptance and acceptance['status'] in ('disputed','retracted'):reasons.append('KNOWLEDGE_ACCEPTANCE_HOLD')
  if review['status'] in ('needs_review','rejected'):reasons.append('KNOWLEDGE_REVIEW_HOLD')
  protected=record.get('content_suppressed',False) or credential_like(encode(record['body']))
  endpoint_digest=None;endpoint_ids=[]
  if protected:reasons.append('PROTECTED_KNOWLEDGE')
  else:
   if not temporal.observe(record['body']):reasons.append('KNOWLEDGE_OUTSIDE_VALIDITY')
   dependencies=check(store,session,scope,aid,version);endpoint_digest=dependencies['input_digest']
   if not dependencies['applicable']:reasons.append('ENDPOINT_REVIEW_INACTIVE')
   interpreted=meaning._interpret_in_snapshot(scope,aid,version)
   selected=set()
   for endpoint in interpreted['endpoints'].values():
    root=endpoint['interpreted_entity_id'];selected.add(endpoint['stored_entity_id'])
    if endpoint['pinned']:selected.add(root)
    else:
     if root not in components:
      aliases=_aliases(store,scope,root)
      if len(set(entities)|set(aliases))>MAX_ENTITIES:fail('ASSERTION_COALESCENCE_LIMIT','Complete endpoint lock inventory exceeds its member budget.')
      for key in aliases:
       if resolver._resolve_in_snapshot(scope,key)['canonical_id']!=root:fail('ASSERTION_COALESCENCE_INTEGRITY','Endpoint aliases do not share a canonical identity.')
      components[root]=aliases
     selected.update(components[root])
   for key in sorted(selected):
    if key not in entities:
     if len(entities)>=MAX_ENTITIES:fail('ASSERTION_COALESCENCE_LIMIT','Complete endpoint lock inventory exceeds its member budget.')
     # Verify exact scope ownership before reading configuration by target ID.
     store.get_entity(session,scope,key);entities[key]=lock('entity',key)
    if entities[key]['locked']:reasons.append('MANUAL_ENDPOINT_LOCK')
   endpoint_ids=sorted(selected)
  items.append(dict(assertion_id=aid,assertion_revision=version,lock=assertion_lock,acceptance=None if acceptance is None else dict(acceptance),review_status=review['status'],review_revision=review['selected_review_revision'],endpoint_review_digest=endpoint_digest,endpoint_ids=endpoint_ids,reason_codes=sorted(set(reasons)),held=bool(reasons)))
 value=dict(schema='seraph.assertion-knowledge-gate/1',scope_id=scope,items=items,entity_locks=[entities[k] for k in sorted(entities)],next_temporal_transition=None if temporal.next_transition is None else temporal.next_transition.isoformat(),held=any(i['held'] for i in items),complete=True,independent_review_required=True,confidence_transferred=False,acceptance_transferred=False)
 if len(encode(value).encode())>262144:fail('ASSERTION_COALESCENCE_LIMIT','Complete knowledge holds exceed their metadata budget.')
 return {**value,'input_digest':digest(value)}
