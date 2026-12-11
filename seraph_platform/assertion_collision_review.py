"""Exact projected-key groups for identity review, never coalescence authority.

An assertion may witness several historical keys. Group by key, not by a
transitive union of assertion IDs. Storage sameness is not semantic proof.
"""
from .core import fail,digest,encode,PlatformError
from .privacy import credential_like
from .assertion_interpretation import AssertionInterpretation
from .entity_merge_components import projected_key_owners
from .identity_fact_retention import checkpoint,retained_ids


def review(store,session,scope,plan,*,max_revisions=1000):
 store._admin(session);store._authorize(session,scope,'read')
 if not store.db.in_transaction or store._transaction_token is None or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('MERGE_PREVIEW_CONTEXT','Inspect collision groups in a managed read-only snapshot.')
 if plan.get('schema')!='seraph.entity-merge-preview/1' or plan.get('scope_id')!=scope or digest({k:v for k,v in plan.items() if k!='plan_digest'})!=plan.get('plan_digest'):fail('REVISION_CONFLICT','Use the exact native scoped impact plan.')
 def result(complete,reason,groups=None,storage=None):
  value=dict(schema='seraph.assertion-collision-review/1',scope_id=scope,native_plan_digest=plan['plan_digest'],complete=complete,reason=reason,
   groups=groups or [],group_count=len(groups) if complete else None,storage_digest=storage,
   read_only=True,knowledge_changed=False,model_called=False,automatic_resolution_authorized=False,
   key_ownership_transferred=False,confidence_transferred=False,acceptance_transferred=False,
   evidence_eligibility_checked=False,text_equivalence_proven=False,execution_available=False)
  value['input_digest']=digest(value) if complete else None
  return value
 try:
  members={v['entity_id'] for side in ('source','target') for v in plan['identity_components'][side]['members']};destination=plan['identity_components']['target']['canonical_id']
  api=AssertionInterpretation(store);cache={};retained=set();identity=plan.get('identity_fact_retention')
  if identity:
   ids=retained_ids(identity)
   if checkpoint(store,scope,ids)!=identity['snapshot_digest']:fail('REVISION_CONFLICT','Registration-equivalence preservation changed.')
   for impact in plan['assertion_revisions']:
    if impact['assertion_id'] in ids:retained.add((impact['assertion_id'],store._body(scope,api._body(scope,impact['assertion_id'],impact['revision']))[1]))
  owners,_=projected_key_owners(store,scope,members,destination,max_revisions,retained_identity_keys=retained)
  owners={key:set(ids) for key,ids in owners.items()}
  impacts={v['assertion_id']:v for v in plan['assertion_revisions'] if v['current']}
  projections={}
  def projection(aid,version):
   body=api._body(scope,aid,version);meaning=api._interpret_in_snapshot(scope,aid,version,resolution_cache=cache);projected=dict(body);impact=impacts.get(aid)
   fields=impact['projection_roles'] if impact else []
   for field,value in meaning['endpoints'].items():
    if field in fields:projected[field]=destination
    elif value['pinned'] or fields and 'reviewed_endpoint_migration' in plan:projected[field]=value['interpreted_entity_id']
   projected,key=store._body(scope,projected)
   return body,projected,key,sorted(k for k,v in meaning['endpoints'].items() if v['pinned'])
  planned=set()
  for aid,impact in impacts.items():
   if not impact['projection_roles']:continue
   p=projection(aid,impact['revision']);projections[aid]=p;planned.add(p[2]);owners.setdefault(p[2],set()).add(aid)
  registered={}
  for key in sorted(owners):
   if len(owners[key])<2 and key not in planned:continue
   row=store.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?',(scope,key)).fetchone()
   registered[key]=row[0] if row else None
   if row:owners[key].add(row[0])
  collisions={key:ids for key,ids in owners.items() if len(ids)>1}
  if len(collisions)>1000:fail('MERGE_PREVIEW_LIMIT','Collision key groups exceed the complete review budget.')
  pairs={tuple(sorted((r['assertion_id'],r['other_assertion_id']))) for r in plan['identity_collisions']}
  if any(not any(set(pair)<=ids for ids in collisions.values()) for pair in pairs):return result(False,'COLLISION_WITNESS_UNAVAILABLE')
  ids=sorted({aid for values in collisions.values() for aid in values})
  if len(ids)>1000:fail('MERGE_PREVIEW_LIMIT','Collision owners exceed the complete review budget.')
  storage=checkpoint(store,scope,ids) if ids else None;current={}
  for aid in ids:
   record=store.get_assertion(session,scope,aid);body,projected,key,pins=projections.get(aid) or projection(aid,record['current_revision'])
   protected=bool(record.get('content_suppressed') or credential_like(encode(body)))
   current[aid]=dict(assertion_id=aid,revision=record['current_revision'],projected_key=key,
    body_digest=None if protected else digest(projected),
    kind_time_digest=None if protected else digest({k:projected.get(k) for k in ('kind','valid_from','valid_until')}),
    fixed_fields=pins,protected=protected,evidence_count=None if protected else len(record['evidence']))
  memberships={}
  for key,ids in collisions.items():
   for aid in ids:memberships.setdefault(aid,set()).add(digest(key))
  groups=[]
  for key,ids in sorted(collisions.items()):
   records=[];reasons=set();kinds=set()
   for aid in sorted(ids):
    c=current[aid];matches=c['projected_key']==key
    if not matches:reasons.add('CURRENT_KEY_DIFFERS_FROM_COLLIDING_HISTORY')
    if c['fixed_fields']:reasons.add('FIXED_ENDPOINT_REVIEW_REQUIRED')
    if c['protected']:reasons.add('CURRENT_RECORD_PROTECTED')
    else:kinds.add(c['kind_time_digest'])
    records.append(dict(assertion_id=aid,revision=c['revision'],current_key_matches=matches,
     projected_body_digest=c['body_digest'],kind_time_digest=c['kind_time_digest'],fixed_fields=c['fixed_fields'],
     protected=c['protected'],evidence_count=c['evidence_count']))
   if len(kinds)>1:reasons.add('CURRENT_KIND_OR_TIME_DIFFERS')
   all_match=not reasons
   related=sorted({other for aid in ids for other in memberships[aid] if other!=digest(key)})
   if related:reasons.add('OWNER_PARTICIPATES_IN_MULTIPLE_COLLISION_KEYS')
   groups.append(dict(key_digest=digest(key),owners=records,existing_registered_key_owner=registered.get(key),
    current_structured_identity_matches=all_match,
    state='requires_native_coalescence' if not reasons else 'requires_independent_reconciliation',reason_codes=sorted(reasons),related_group_key_digests=related,
    semantic_review_required=True,independent_evidence_review_required=True))
  if len(encode(groups).encode())>262144:fail('MERGE_PREVIEW_LIMIT','Complete collision review metadata exceeds its byte budget.')
  return result(True,None,groups,storage)
 except PlatformError as error:
  if error.code in ('MERGE_PREVIEW_LIMIT','INPUT_TOO_LARGE'):return result(False,'COLLISION_REVIEW_LIMIT')
  raise
