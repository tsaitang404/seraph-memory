"""Fresh identity annotations on returned pages; never retrieval eligibility."""
from .entity_redirects import EntityRedirects
from .core import fail


def identity_epoch(store,scope):
 if not (store.db.execute('SELECT 1 FROM entity_redirect_heads WHERE scope_id=? LIMIT 1',(scope,)).fetchone()
         or store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? LIMIT 1',(scope,)).fetchone()):return None
 # Refuse a cursor proof when the relevant mutation tracking was removed.
 from .read_mutation_tracking import _tracking,_guards,JOURNAL_SQL
 expected=dict((*_guards(),*_tracking(('entity_redirect_heads','entity_redirect_revisions','assertion_interpretations'))))
 marks=','.join('?' for _ in expected)
 actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE type=? AND name IN ('+marks+')',('trigger',*expected)))
 journal=store.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='read_mutation_events'").fetchone()
 if actual!=expected or journal is None or journal[0]!=JOURNAL_SQL:fail('ENTITY_REDIRECT_INTEGRITY','Identity cursor mutation tracking is incomplete.')
 # The journal is monotonic and bounded. Retention-floor changes also invalidate
 # old cursors, so a trimmed redirect event cannot make an old epoch reappear.
 row=store.db.execute("SELECT MIN(sequence),MAX(CASE WHEN table_name IN ('entity_redirect_heads','entity_redirect_revisions','assertion_interpretations') THEN sequence END) FROM read_mutation_events").fetchone()
 return tuple(row)


def annotate_page(store,scope,items,*,session):
 if not store.db.in_transaction or store._transaction_token is None:
  fail('INTERPRETATION_CONTEXT','Annotate identities in a managed authorized snapshot.')
 store._authorize(session,scope,'read')
 resolver=EntityRedirects(store);resolved={};result=[]
 for item in items:
  if item.get('content_suppressed'):
   result.append(item);continue
  interpretation=None
  if store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',
      (scope,item['assertion_id'],item['revision'])).fetchone():
   from .assertion_interpretation import AssertionInterpretation
   from .core import digest
   interpretation=AssertionInterpretation(store)._read(session,scope,item['assertion_id'],item['revision'])
   if digest(item['body'])!=interpretation['body_fingerprint']:
    fail('MAPPING_INTEGRITY','Returned knowledge differs from its bound interpretation.')
  endpoints={}
  for field in ('subject_id','object_entity_id'):
   original=item['body'].get(field)
   if original is None:continue
   if original not in resolved:resolved[original]=resolver._resolve_in_snapshot(scope,original)
   value=resolved[original]
   pinned=interpretation['endpoints'].get(field) if interpretation else None
   if pinned and pinned['pinned']:
    retained=pinned['interpreted_entity_id']
    entity=store.get_entity(session,scope,retained)
    endpoints[field]={'original_id':original,'canonical_id':retained,'canonical_revision':entity['current_revision'],
      'interpretation':'revision-bound/1','pinned':True,'live_canonical_id':value['canonical_id']}
   elif value['redirected']:
    endpoints[field]={'original_id':original,'canonical_id':value['canonical_id'],'canonical_revision':value['canonical_revision'],'path':value['path']}
  if endpoints:
   # Copy, never mutate a retained projection or the original immutable body.
   item={**item,'entity_resolution':{'schema':'seraph.retrieval-identity/1','endpoints':endpoints,'identity_verification_transferred':False,'assertion_body_rewritten':False},'requires_identity_review':True}
   if interpretation:item={**item,'identity_interpretation':interpretation}
  result.append(item)
 return result


def entity_reviews(store,scope,entity_ids):
 # The caller owns the authorized snapshot. Return only changed identity paths,
 # never imported names, keys, bodies or an implied eligibility decision.
 resolver=EntityRedirects(store);reviews=[]
 for key in sorted(set(entity_ids)):
  resolved=resolver._resolve_in_snapshot(scope,key)
  if resolved['redirected']:reviews.append(resolved)
 return reviews
