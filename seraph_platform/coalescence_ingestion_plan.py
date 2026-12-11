"""Exact routing inputs for ingestion; no evidence is appended by this module.

Read validation runs under query_only inside the owning IMMEDIATE transaction.
The returned volatile guard cannot survive a write, rollback or caller change.
"""
from dataclasses import dataclass
from .core import digest,encode,fail,text,revision
from .assertion_identity import canonical_body,identity_owners
from .coalescence_routing import CoalescenceRouting


def _plan(store,session,scope,body,source,source_revision):
 if not store.db.in_transaction or store._transaction_token is None or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_INGESTION_CONTEXT','Build ingestion routing inputs in a native read-only section.')
 store._authorize(session,scope,'read',_fresh=True);store._source(scope,source,source_revision)
 normalized,key=canonical_body(store,scope,body);owners=sorted(identity_owners(store,scope,normalized,key))
 if len(owners)<2:fail('COALESCENCE_INGESTION_NOT_REQUIRED','Ordinary ingestion handles zero or one retained identity owner.')
 routes=CoalescenceRouting(store);cache={};selected=None
 for owner in owners:
  row=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,owner)).fetchone()
  if row is None:fail('COALESCENCE_INGESTION_UNPROVEN','Complete current retained identity ownership is required.')
  value=routes._resolve(session,scope,owner,row[0],cache)
  if not value['routing_verified']:fail('COALESCENCE_INGESTION_HELD','Every retained identity owner requires the same current native adoption.')
  binding=(value['adoption_id'],value['canonical_id'],value['canonical_revision'])
  if selected is not None and selected!=binding:fail('COALESCENCE_INGESTION_AMBIGUOUS','Retained keys resolve to different adopted knowledge.')
  selected=binding
 adoption=cache[selected[0]];members=adoption['members'];known=[]
 for member in members:
  record=store.get_assertion(session,scope,member['assertion_id'],member['assertion_revision'])
  variant,_=canonical_body(store,scope,record['body'])
  if variant==normalized:known.append(dict(member))
 if not known:fail('COALESCENCE_INGESTION_MEANING_REVIEW_REQUIRED','An unseen body cannot borrow a structured identity review; compare the complete new meaning first.')
 active=store.db.execute('SELECT 1 FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope,selected[1],selected[2],source,source_revision)).fetchone() is not None
 value=dict(schema='seraph.coalescence-ingestion-plan/1',scope_id=scope,adoption_id=selected[0],canonical_id=selected[1],canonical_revision=selected[2],retained_owner_ids=owners,body_digest=digest(normalized),identity_key_digest=digest(key),source_id=source,source_revision=source_revision,matched_reviewed_variants=known,evidence_mode='existing_support' if active else 'new_support_requires_extension',evidence_extension_required=True,executable=False,evidence_appended=False,confidence_transferred=False,acceptance_transferred=False)
 if len(encode(value).encode())>262144:fail('COALESCENCE_INGESTION_LIMIT','Complete ingestion routing metadata exceeds its byte budget.')
 return {**value,'plan_digest':digest(value)}


@dataclass(frozen=True)
class _IngestionGuard:
 store:object
 token:object
 caller:str
 scope:str
 changes:int
 plan:dict
 seal:str
 def check(self,store,session,scope):
  if store is not self.store or store._transaction_token is not self.token or not store.db.in_transaction or scope!=self.scope or session.principal_id!=self.caller or store.db.total_changes!=self.changes or store.db.execute('PRAGMA query_only').fetchone()[0] or store._read_authority is not None or getattr(store,'_reader',False) or digest(self.plan)!=self.seal:fail('COALESCENCE_INGESTION_STALE','Use unchanged ingestion inputs only within their original owning writer transaction.')
  store._authorize(session,scope,'read',_fresh=True);store._authorize(session,scope,'write',_fresh=True)
  return dict(self.plan)


class CoalescenceIngestionPlan:
 def __init__(self,store):self.store=store
 def _inputs(self,source,version):
  exact=text(source,'source_id');number=revision(version)
  if exact!=source or number>=2**63:fail('INPUT_INVALID','Use the exact source ID and revision.')
  return exact,number
 def preview(self,session,scope_id,*,body,source_id,source_revision):
  source,version=self._inputs(source_id,source_revision)
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_INGESTION_CONTEXT','Use an independent read-only ingestion preview.')
   return _plan(self.store,session,scope_id,body,source,version)
 def capture(self,session,scope_id,*,body,source_id,source_revision):
  source,version=self._inputs(source_id,source_revision)
  with self.store._lock:
   if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0] or self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('COALESCENCE_INGESTION_CONTEXT','Capture only in the owning managed native write transaction.')
   self.store._authorize(session,scope_id,'read',_fresh=True);self.store._authorize(session,scope_id,'write',_fresh=True)
   # PlatformStore starts owning write transactions with BEGIN IMMEDIATE.
   # No external writer can change the validated state before this owner commits.
   self.store.db.execute('PRAGMA query_only=ON')
   try:value=_plan(self.store,session,scope_id,body,source,version)
   finally:self.store.db.execute('PRAGMA query_only=OFF')
   if self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_INGESTION_CONTEXT','Native write mode was not restored.')
   guard=_IngestionGuard(self.store,self.store._transaction_token,session.principal_id,scope_id,self.store.db.total_changes,value,digest(value));guard.check(self.store,session,scope_id)
   return guard
