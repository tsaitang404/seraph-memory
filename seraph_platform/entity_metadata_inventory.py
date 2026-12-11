"""Bounded native metadata conflict inventory; no name-based identity inference."""
from .core import digest
from .entity_redirects import EntityRedirects
from .assertion_interpretation import AssertionInterpretation
from .retrieval_time import TemporalEligibility
from .knowledge_lifecycle import withdrawn

PREDICATES={'name':'seraph.entity.name','type_key':'seraph.entity.type'}


def inventory(store,session,scope,entity_id,patch):
 store._authorize(session,scope,'read')
 # Callers must retain this same snapshot through any subsequent preparation.
 if not store.db.in_transaction:raise RuntimeError('Metadata inventory requires a managed snapshot')
 out=dict(state='unavailable',complete=False,binding_digest=None,matched=0)
 graph=store.db.execute("SELECT r.source_id,r.target_id,r.revision FROM entity_redirect_heads h JOIN entity_redirect_revisions r ON r.source_id=h.source_id AND r.revision=h.revision WHERE h.scope_id=? AND r.state='active' ORDER BY r.source_id LIMIT 1001",(scope,)).fetchall()
 if len(graph)>1000:return out
 resolver=EntityRedirects(store)
 if resolver._resolve_in_snapshot(scope,entity_id)['canonical_id']!=entity_id:return out
 members={entity_id};changed=True
 while changed:
  changed=False
  for row in graph:
   if row['target_id'] in members and row['source_id'] not in members:members.add(row['source_id']);changed=True
 predicates=[PREDICATES[k] for k in patch]
 if not predicates:return dict(state='ready',complete=True,binding_digest=digest([]),matched=0)
 member_marks=','.join('?' for _ in members);predicate_marks=','.join('?' for _ in predicates)
 sql="SELECT r.assertion_id FROM assertion_revisions r INDEXED BY assertion_subject_revisions JOIN assertions a ON a.id=r.assertion_id AND a.scope_id=r.scope_id AND a.current_revision=r.revision WHERE r.scope_id=? AND json_extract(r.body_json,'$.subject_id') IN ("+member_marks+") AND json_extract(r.body_json,'$.predicate') IN ("+predicate_marks+") LIMIT 101"
 ids={r[0] for r in store.db.execute(sql,(scope,*sorted(members),*predicates))}
 pinned=store.db.execute("SELECT i.assertion_id FROM assertion_interpretations i JOIN assertions a ON a.id=i.assertion_id AND a.scope_id=i.scope_id AND a.current_revision=i.assertion_revision JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=a.current_revision WHERE i.scope_id=? AND i.field='subject_id' AND i.retained_entity_id=? AND json_extract(r.body_json,'$.predicate') IN ("+predicate_marks+") LIMIT 101",(scope,entity_id,*predicates)).fetchall()
 ids.update(r[0] for r in pinned)
 if len(ids)>100:return out
 checks=[];conflict=False;matched=0;body_bytes=0;clock=TemporalEligibility(store.clock());meaning=AssertionInterpretation(store)
 for aid in sorted(ids):
  row=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,aid)).fetchone()
  raw=store.db.execute('SELECT length(CAST(body_json AS BLOB)) FROM assertion_revisions WHERE assertion_id=? AND revision=?',(aid,row[0])).fetchone()[0]
  body_bytes+=raw
  if raw>262144 or body_bytes>1000000:return out
  claim=store.get_assertion(session,scope,aid);hold=store.db.execute('SELECT revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone();checks.append([aid,row[0],dict(hold) if hold else None,digest(claim)])
  if claim.get('content_suppressed') or withdrawn(store,scope,aid):continue
  body=claim['body'];interpretation=meaning._interpret_in_snapshot(scope,aid,row[0]);checks.append(interpretation)
  if interpretation['endpoints']['subject_id']['interpreted_entity_id']!=entity_id or not clock.observe(body):continue
  field=next((k for k in patch if PREDICATES[k]==body.get('predicate')),None)
  if field is None:continue
  matched+=1
  if body.get('kind')!='fact' or body.get('qualifiers') or body.get('episode_id') or body.get('polarity','positive')!='positive' or body.get('object_value')!={'type':'string','value':patch[field]}:conflict=True
 stamp=digest(dict(entity_id=entity_id,patch=patch,members=sorted(members),graph=[tuple(r) for r in graph],checks=checks,conflict=conflict,matched=matched))
 return dict(state='conflict' if conflict else 'ready',complete=True,binding_digest=stamp,matched=matched,members=sorted(members))
