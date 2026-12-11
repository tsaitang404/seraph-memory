"""Exact native inputs for the atomic coalescence writer.

This builds no candidate and grants no approval. Only active original roots
are retained in proposed registrations; retired roots cannot be resurrected.
"""
import re
from .core import digest,encode,fail,text
from .assertion_coalescence import AssertionCoalescence
from .evidence_inheritance import _Reader
from .interpretation_revision import prepare

MAX_BYTES=262144
MAX_MEMBERS=100
MAX_REGISTRATIONS=1000


class CoalescenceRegistrationPlan:
 def __init__(self,store):self.store=store
 def _plan(self,session,scope,assertion):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_REGISTRATION_CONTEXT','Use an owning managed snapshot.')
  self.store._admin(session);self.store._authorize(session,scope,'read',_fresh=True)
  plan=AssertionCoalescence(self.store)._evidence_plan(session,scope,assertion)
  if plan['blockers']:fail('COALESCENCE_REGISTRATION_HELD','Resolve all current knowledge and source holds before planning registration.')
  items=plan['knowledge_evaluation']['items']
  if not 2<=len(items)<=MAX_MEMBERS:fail('COALESCENCE_REGISTRATION_LIMIT','A complete bounded multi-record component is required.')
  members=[];revisions={};reader=_Reader(self.store,scope)
  for item in sorted(items,key=lambda item:item['assertion_id']):
   aid=item['assertion_id'];version=item['assertion_revision'];body=reader.body(aid,version)
   revisions[aid]=version;members.append(dict(assertion_id=aid,assertion_revision=version,body_digest=digest(body)))
  target=plan['canonical_id'];version=revisions[target]
  if version>=2**63-1:fail('COALESCENCE_REGISTRATION_LIMIT','The target revision cannot be advanced.')
  registrations=[];covered=set()
  for group in plan['groups']:
   # Inactive physical cohorts remain historical; they are never reattached.
   if not group['active_root_ids']:continue
   if not group['usable_attributed_support']:fail('COALESCENCE_REGISTRATION_HELD','Every selected cohort must have usable attributed support.')
   parents=[];roots=set()
   for member in group['members']:
    for key in member['contribution_ids']:
     state=reader.state(key)
     if not state['active_roots']:continue
     if not state['attribution_known']:fail('COALESCENCE_REGISTRATION_HELD','Every selected parent must have known original attribution.')
     parents.append(key);roots.update(state['active_roots']);covered.add(member['assertion_id'])
   if not parents or not roots:fail('COALESCENCE_REGISTRATION_HELD','A selected cohort lost its complete active support.')
   roots=sorted(roots)
   registrations.append(dict(source_id=group['source_id'],source_revision=group['source_revision'],parent_ids=sorted(parents),root_ids=roots,root_count=len(roots),roots_digest=digest(roots),attribution_known=True))
   if len(registrations)>MAX_REGISTRATIONS:fail('COALESCENCE_REGISTRATION_LIMIT','Complete registration inventory exceeds its cohort budget.')
  if covered!=set(revisions):fail('COALESCENCE_REGISTRATION_HELD','Each reviewed member must retain usable attributed support.')
  value=dict(schema='seraph.coalescence-registration-plan/1',scope_id=scope,target_assertion_id=target,from_revision=version,to_revision=version+1,child_body_digest=digest(prepare(self.store,session,scope,target,version,reader.body(target,version)).body),members=members,registrations=registrations,evidence_plan_digest=plan['plan_digest'],knowledge_snapshot_digest=plan['knowledge_snapshot_digest'],history_retained=True,executable=False,knowledge_accepted=False,independent_support_created=False,confidence_transferred=False,acceptance_transferred=False)
  if len(encode(value).encode())>MAX_BYTES:fail('COALESCENCE_REGISTRATION_LIMIT','Complete registration plan exceeds its byte budget.')
  return {**value,'input_digest':digest(value)}
 def preview(self,session,scope_id,*,assertion_id):
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact existing knowledge identifier.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_REGISTRATION_CONTEXT','Use an independent read-only registration snapshot.')
   return self._plan(session,scope_id,exact)
 def recheck(self,session,scope_id,*,assertion_id,expected_digest):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_REGISTRATION_CONTEXT','Recheck inside the owning native write transaction.')
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id or type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the exact identity and complete registration digest.')
  value=self._plan(session,scope_id,exact)
  if value['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Complete registration inputs changed before submission.')
  return value
