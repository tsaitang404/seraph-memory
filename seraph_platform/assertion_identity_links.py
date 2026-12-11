"""Versioned canonical knowledge association, not an evidence-coalescence writer.

Internal writes only. Existing ingestion, retrieval, evidence and L3 readers do
not adopt these links until their complete native coalescence contract exists.
"""
import math,re,sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail,text,revision,digest,encode
from .privacy import credential_like

TABLES=('assertion_identity_link_revisions','assertion_identity_link_heads')
KIND='assertion.identity_link'
SCHEMA='seraph.assertion-identity-link/1'


@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v85.sql').read_text())
  return dict(db.execute('SELECT name,sql FROM sqlite_master'))


def verify_schema(store,*,code='SCHEMA_VERSION'):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN ('assertion_identity_link_revisions','assertion_identity_link_heads')"))
 if actual!=expected_objects():fail(code,'Canonical knowledge association schema is missing or incompatible.')


class AssertionIdentityLinks:
 MAX_HOPS=32
 def __init__(self,store):self.store=store
 def _head_revision(self,scope,aid):
  row=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,aid)).fetchone()
  if not row:fail('NOT_FOUND','Scoped knowledge is unavailable.')
  return row[0]
 def _identity(self,scope,aid,version,budget,cache,*,require_usable=False):
  key=(aid,version)
  if key not in cache:
   row=self.store.db.execute('SELECT length(CAST(body_json AS BLOB)) FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,aid,version)).fetchone()
   if not row:fail('ASSERTION_IDENTITY_INTEGRITY','Recorded knowledge revision is unavailable.')
   budget[0]+=row[0]
   if budget[0]>800000:fail('ASSERTION_IDENTITY_LIMIT','Complete association bodies exceed their byte budget.')
   from .assertion_interpretation import AssertionInterpretation
   from .assertion_interpretation_identity import revision_identity
   from .identity_fact_retention import PREDICATE
   api=AssertionInterpretation(self.store);body=api._body(scope,aid,version);meaning=api._interpret_in_snapshot(scope,aid,version)
   if credential_like(encode(body)) or any(v['pinned'] for v in meaning['endpoints'].values()):fail('ASSERTION_IDENTITY_REVIEW_REQUIRED','Protected or fixed knowledge needs its own review contract.')
   projected,identity=revision_identity(self.store,scope,aid,version,body,canonical_unpinned=True)
   if 'subject_id' not in projected or projected.get('predicate')==PREDICATE or projected.get('subject_id')==projected.get('object_entity_id'):fail('ASSERTION_IDENTITY_REVIEW_REQUIRED','Use ordinary structured non-self knowledge, not registration declarations.')
   cache[key]=digest(dict(key=identity,kind=projected['kind'],valid_from=projected.get('valid_from'),valid_until=projected.get('valid_until')))
  if require_usable:
   from .source_blocks import assertion_blocked
   if assertion_blocked(self.store,scope,aid,version):fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot establish a new association.')
  return cache[key]
 def _request(self,row):
  return dict(source_id=row['source_id'],target_id=row['target_id'],state=row['state'],expected_link_revision=row['revision']-1,expected_source_revision=row['source_assertion_revision'],expected_target_revision=row['target_assertion_revision'],identity_digest=row['identity_digest'],reason=row['reason'])
 def _result(self,row):
  return dict(schema=SCHEMA,scope_id=row['scope_id'],principal_id=row['principal_id'],operation_id=row['operation_id'],request=self._request(row),source_id=row['source_id'],target_id=row['target_id'],link_revision=row['revision'],state=row['state'],created_at=row['created_at'],history_retained=True,evidence_combined=False,confidence_transferred=False,acceptance_transferred=False,ingestion_adoption_ready=False,coalescence_complete=False)
 def _history(self,scope,aid,budget):
  head=self.store.db.execute('SELECT scope_id,revision FROM assertion_identity_link_heads WHERE source_id=?',(aid,)).fetchone()
  limits={'source_id':200,'scope_id':200,'target_id':200,'identity_digest':64,'workspace_id':200,'principal_id':200,'operation_id':200,'reason':8000}
  sizes=','.join('coalesce(length(CAST('+k+' AS BLOB)),0) '+k+'_bytes' for k in limits)
  stubs=self.store.db.execute('SELECT revision,'+sizes+' FROM assertion_identity_link_revisions WHERE source_id=? ORDER BY revision LIMIT 1001',(aid,)).fetchall();count=len(stubs)
  if count>1000 or budget[1]+count>1000:fail('ASSERTION_IDENTITY_LIMIT','Complete association history exceeds its row budget.')
  for stub in stubs:
   for field,maximum in limits.items():
    if stub[field+'_bytes']>maximum:fail('ASSERTION_IDENTITY_LIMIT','Association metadata exceeds its field budget.')
    budget[2]+=stub[field+'_bytes']
  if budget[2]>8*1024*1024:fail('ASSERTION_IDENTITY_LIMIT','Complete association metadata exceeds its byte budget.')
  if not head:
   if count:fail('ASSERTION_IDENTITY_INTEGRITY','Association history has no retained head.')
   return None
  if head['scope_id']!=scope or type(head['revision']) is not int or head['revision']<1 or count!=head['revision']:fail('ASSERTION_IDENTITY_INTEGRITY','Association head/history is incomplete.')
  budget[1]+=count
  if budget[1]>1000:fail('ASSERTION_IDENTITY_LIMIT','Complete association history exceeds its row budget.')
  rows=self.store.db.execute('SELECT * FROM assertion_identity_link_revisions WHERE source_id=? ORDER BY revision',(aid,)).fetchall()
  workspace=self.store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
  for expected,row in enumerate(rows,1):
   if row['scope_id']!=scope or row['workspace_id']!=workspace or row['revision']!=expected or row['state'] not in ('active','released') or type(row['created_at']) not in (int,float) or not math.isfinite(row['created_at']):fail('ASSERTION_IDENTITY_INTEGRITY','Association record context is invalid.')
   args=(workspace,row['principal_id'],row['operation_id'])
   size=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
   if not size:fail('ASSERTION_IDENTITY_INTEGRITY','Association has no native operation receipt.')
   budget[2]+=size[0]
   if size[0]>262144 or budget[2]>8*1024*1024:fail('ASSERTION_IDENTITY_LIMIT','Complete native association receipts exceed their byte budget.')
   op=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
   if op['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=self._request(row))) or op['result_json']!=encode(self._result(row)):fail('ASSERTION_IDENTITY_INTEGRITY','Association differs from its exact native receipt.')
  return rows[-1]
 def _resolve(self,scope,requested,*,budget=None,cache=None):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Resolve associations in a managed snapshot.')
  verify_schema(self.store,code='ASSERTION_IDENTITY_INTEGRITY');budget=[0,0,0] if budget is None else budget;cache={} if cache is None else cache;seen=set();path=[];current=requested
  for depth in range(self.MAX_HOPS+1):
   if current in seen:fail('ASSERTION_IDENTITY_INTEGRITY','Association cycle prevents complete resolution.')
   seen.add(current);version=self._head_revision(scope,current);row=self._history(scope,current,budget)
   if row is None or row['state']=='released':
    if row is not None:path.append(dict(source_id=current,target_id=None,revision=row['revision'],state='released'))
    return dict(schema='seraph.assertion-identity-resolution/1',scope_id=scope,requested_id=requested,canonical_id=current,canonical_revision=version,redirected=current!=requested,path=path,canonical_reference_only=True,evidence_eligibility_checked=False,evidence_combined=False,confidence_transferred=False,acceptance_transferred=False,ingestion_adoption_ready=False,coalescence_complete=False)
   if depth==self.MAX_HOPS:fail('ASSERTION_IDENTITY_LIMIT','Association exceeds its complete chain budget.')
   target=row['target_id'];target_version=self._head_revision(scope,target)
   if version!=row['source_assertion_revision'] or target_version!=row['target_assertion_revision']:fail('ASSERTION_IDENTITY_STALE','Knowledge changed after the association; review again.')
   left=self._identity(scope,current,version,budget,cache);right=self._identity(scope,target,target_version,budget,cache)
   if left!=right or left!=row['identity_digest']:fail('ASSERTION_IDENTITY_STALE','Current semantic identity no longer matches the association.')
   path.append(dict(source_id=current,target_id=target,revision=row['revision'],state='active'));current=target
 def resolve(self,session,scope_id,*,assertion_id):
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact existing assertion ID.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ASSERTION_IDENTITY_CONTEXT','Resolve in an independent read-only snapshot.')
   return self._resolve(scope_id,assertion_id)
 def _append_local(self,session,scope_id,*,source_id,target_id,state,expected_link_revision,expected_source_revision,expected_target_revision,identity_digest,reason,operation_id):
  """Internal receipt-backed building block; not a public coalescence command."""
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  payload=dict(source_id=text(source_id,'source_id'),target_id=text(target_id,'target_id') if target_id is not None else None,state=state,expected_link_revision=revision(expected_link_revision,zero=True),expected_source_revision=revision(expected_source_revision),expected_target_revision=revision(expected_target_revision) if expected_target_revision is not None else None,identity_digest=identity_digest,reason=text(reason,'reason',2000))
  if payload['source_id']!=source_id or payload['target_id']!=target_id:fail('INPUT_INVALID','Use exact existing assertion IDs.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in association reasons.')
  if state not in ('active','released') or state=='active' and (payload['target_id'] is None or payload['expected_target_revision'] is None or not isinstance(identity_digest,str) or not re.fullmatch('[a-f0-9]{64}',identity_digest)) or state=='released' and (target_id is not None or expected_target_revision is not None or identity_digest is not None):fail('INPUT_INVALID','Use a complete active or released association.')
  def action():
   verify_schema(self.store)
   for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   source=payload['source_id'];target=payload['target_id'];current_revision=self._head_revision(scope_id,source);head=self._history(scope_id,source,[0,0,0])
   if (head['revision'] if head else 0)!=payload['expected_link_revision'] or current_revision!=payload['expected_source_revision']:fail('REVISION_CONFLICT','Association or source knowledge changed.')
   if state=='active':
    if source==target or head is not None and head['state']=='active' or self._resolve(scope_id,target)['redirected']:fail('ASSERTION_IDENTITY_REVIEW_REQUIRED','Choose distinct unassociated canonical records.')
    if self._head_revision(scope_id,target)!=payload['expected_target_revision']:fail('REVISION_CONFLICT','Target knowledge changed.')
    budget=[0,0,0];cache={};left=self._identity(scope_id,source,payload['expected_source_revision'],budget,cache,require_usable=True);right=self._identity(scope_id,target,payload['expected_target_revision'],budget,cache,require_usable=True)
    if left!=right or left!=identity_digest:fail('ASSERTION_IDENTITY_REVIEW_REQUIRED','Only exact current structured identities can be associated.')
    from .assertion_knowledge_gate import inspect
    holds=inspect(self.store,session,scope_id,[dict(assertion_id=source,current_revision=current_revision),dict(assertion_id=target,current_revision=payload['expected_target_revision'])])
    if holds['held']:fail('ASSERTION_KNOWLEDGE_HELD','Resolve native knowledge or endpoint holds before activating an association.')
   elif head is None or head['state']!='active':fail('ASSERTION_IDENTITY_REVIEW_REQUIRED','Release an existing active association.')
   principal=self.store._admin(session);row=dict(source_id=source,scope_id=scope_id,revision=payload['expected_link_revision']+1,target_id=target,state=state,source_assertion_revision=payload['expected_source_revision'],target_assertion_revision=payload['expected_target_revision'],identity_digest=identity_digest,workspace_id=principal['workspace_id'],principal_id=session.principal_id,operation_id=operation_id,reason=payload['reason'],created_at=float(self.store.clock()))
   self.store.db.execute('INSERT INTO assertion_identity_link_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',tuple(row.values()))
   if head:self.store.db.execute('UPDATE assertion_identity_link_heads SET revision=? WHERE source_id=?',(row['revision'],source))
   else:self.store.db.execute('INSERT INTO assertion_identity_link_heads VALUES (?,?,?)',(source,scope_id,row['revision']))
   self.store._event(scope_id,'assertion_identity',source,row['revision'],'assertion.identity_associated' if state=='active' else 'assertion.identity_released',operation_id)
   return self._result(row)
  return self.store._command(session,scope_id,'admin',operation_id,KIND,payload,action)

 def component(self,session,scope_id,*,assertion_id):
  """Complete reverse membership and preservation checkpoint, never merge authority."""
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact existing assertion ID.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ASSERTION_IDENTITY_CONTEXT','Inspect a component in an independent read-only snapshot.')
   return self._component(scope_id,exact)

 def _component(self,scope_id,assertion_id):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Inspect in an owning managed snapshot.')
  budget=[0,0,0];cache={};root=self._resolve(scope_id,assertion_id,budget=budget,cache=cache)['canonical_id']
  pending=[root];seen={root};members=[];edges=0
  while pending:
   current=pending.pop()
   resolved=self._resolve(scope_id,current,budget=budget,cache=cache)
   if resolved['canonical_id']!=root:fail('ASSERTION_IDENTITY_INTEGRITY','Association component has inconsistent canonical ownership.')
   members.append(dict(assertion_id=current,current_revision=self._head_revision(scope_id,current),path=resolved['path']))
   rows=self.store.db.execute("SELECT r.source_id,r.scope_id FROM assertion_identity_link_heads h JOIN assertion_identity_link_revisions r ON r.source_id=h.source_id AND r.scope_id=h.scope_id AND r.revision=h.revision WHERE r.target_id=? AND r.state='active' ORDER BY r.source_id LIMIT 1001",(current,)).fetchall()
   edges+=len(rows)
   if edges>1000:fail('ASSERTION_IDENTITY_LIMIT','Complete association component exceeds its edge budget.')
   for row in rows:
    if row['scope_id']!=scope_id:fail('ASSERTION_IDENTITY_INTEGRITY','Association component crosses its scope.')
    source=row['source_id']
    if source in seen:fail('ASSERTION_IDENTITY_INTEGRITY','Association component repeats a member.')
    if len(seen)>=1000:fail('ASSERTION_IDENTITY_LIMIT','Complete association component exceeds its member budget.')
    seen.add(source);pending.append(source)
  from .identity_fact_retention import checkpoint
  members.sort(key=lambda item:item['assertion_id'])
  value=dict(schema='seraph.assertion-identity-component/1',scope_id=scope_id,canonical_id=root,members=members,knowledge_snapshot_digest=checkpoint(self.store,scope_id,sorted(seen)),complete=True,canonical_reference_only=True,evidence_eligibility_checked=False,evidence_combined=False,confidence_transferred=False,acceptance_transferred=False,ingestion_adoption_ready=False,coalescence_complete=False)
  value['input_digest']=digest(value)
  return value
