"""Canonical endpoints for new versions; immutable bodies and keys stay intact."""
import json
from .core import fail,encode
from .entity_redirects import EntityRedirects

ALIAS_LIMIT=512
KEY_LIMIT=1024


def canonical_body(store,scope,body):
 b,key=store._body(scope,body)
 original_subject=b.get('subject_id');original_target=b.get('object_entity_id')
 resolver=EntityRedirects(store)
 for field in ('subject_id','object_entity_id'):
  if field in b:b[field]=resolver._resolve_in_snapshot(scope,b[field])['canonical_id']
 if original_target is not None and original_subject!=original_target and b.get('subject_id')==b.get('object_entity_id'):
  fail('IDENTITY_REVIEW_REQUIRED','Canonicalization introduces a self relation; review before ingestion.')
 return store._body(scope,b)


def _aliases(store,scope,entity):
 rows=store.db.execute('''WITH RECURSIVE aliases(id) AS (
  SELECT ? UNION SELECT h.source_id FROM aliases a
  JOIN entity_redirect_revisions r ON r.target_id=a.id AND r.scope_id=? AND r.state='active'
  JOIN entity_redirect_heads h ON h.source_id=r.source_id AND h.revision=r.revision AND h.scope_id=?
 ) SELECT id FROM aliases LIMIT ?''',(entity,scope,scope,ALIAS_LIMIT+1)).fetchall()
 if len(rows)>ALIAS_LIMIT:fail('ASSERTION_IDENTITY_LIMIT','Canonical entity alias inventory exceeds its complete-check budget.')
 return [row[0] for row in rows]


def identity_owners(store,scope,body,key):
 """Check reserved historical keys as well as the current canonical spelling."""
 direct=store.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?',(scope,key)).fetchone()
 owners={direct[0]} if direct else set()
 if 'subject_id' not in body:return owners
 from .assertion_interpretation_identity import interpreted_owners
 pinned,pinned_count=interpreted_owners(store,scope,body,key,limit=KEY_LIMIT)
 owners.update(pinned)
 # No redirects means exact existing semantics, without a new full-key scan.
 if not store.db.execute("SELECT 1 FROM entity_redirect_heads h JOIN entity_redirect_revisions r ON r.source_id=h.source_id AND r.revision=h.revision WHERE h.scope_id=? AND r.state='active' LIMIT 1",(scope,)).fetchone():return owners
 subjects=_aliases(store,scope,body['subject_id'])
 targets=_aliases(store,scope,body['object_entity_id']) if 'object_entity_id' in body else None
 if len(subjects)==1 and (targets is None or len(targets)==1):return owners
 marks=lambda values:','.join('?' for _ in values)
 sql="SELECT assertion_id,identity_key FROM assertion_keys WHERE scope_id=? AND json_extract(identity_key,'$.predicate')=? AND json_extract(identity_key,'$.subject_id') IN ("+marks(subjects)+')'
 args=[scope,body['predicate'],*subjects]
 if targets is not None:
  sql+=" AND json_extract(identity_key,'$.object_entity_id') IN ("+marks(targets)+')';args.extend(targets)
 else:sql+=" AND json_type(identity_key,'$.object_entity_id')='null'"
 remaining=KEY_LIMIT-pinned_count
 rows=store.db.execute(sql+' LIMIT ?',[*args,remaining+1]).fetchall()
 if len(rows)>remaining:fail('ASSERTION_IDENTITY_LIMIT','Reserved assertion identity inventory exceeds its complete-check budget.')
 for row in rows:
  historical=json.loads(row['identity_key']);historical['subject_id']=body['subject_id']
  if targets is not None:historical['object_entity_id']=body['object_entity_id']
  if encode(historical)==key:owners.add(row['assertion_id'])
 return owners
