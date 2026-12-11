"""Private exact-revision attachment for newly staged knowledge candidates.

Unlike identity inheritance, every allowed source is an explicit proposed cite.
The capability is confined to its originating store/session/write transaction,
exact native revision command and the preserved endpoint interpretation.
"""
from dataclasses import dataclass
from .core import fail,digest,encode
from .assertion_interpretation import AssertionInterpretation
from .assertion_interpretation_identity import revision_identity
from .assertion_identity import identity_owners
from .promotion import Promotion


@dataclass(frozen=True)
class CandidateEvidenceTarget:
 store: object
 token: object
 principal_id: str
 scope_id: str
 assertion_id: str
 version: int
 body_fingerprint: str
 meaning_fingerprint: str
 revision_operation_id: str
 revision_payload: dict
 sources: tuple

 def binding(self):
  return dict(schema='seraph.candidate-evidence-target/1',assertion_id=self.assertion_id,assertion_revision=self.version,body_fingerprint=self.body_fingerprint,meaning_fingerprint=self.meaning_fingerprint,revision_operation_id=self.revision_operation_id,revision_input_digest=digest(self.revision_payload),sources=[dict(source_id=s,source_revision=v) for s,v in self.sources])

 def resolve(self,store,session,scope,body,source,source_revision):
  if store is not self.store or store._transaction_token is not self.token or not store.db.in_transaction or store.db.execute('PRAGMA query_only').fetchone()[0] or session.principal_id!=self.principal_id or scope!=self.scope_id:fail('CANDIDATE_EVIDENCE_CONTEXT','Use the originating authorized candidate write transaction.')
  for permission in ('read','write','work'):store._authorize(session,scope,permission,_fresh=True)
  if (source,source_revision) not in self.sources:fail('CANDIDATE_EVIDENCE_MISMATCH','Attach only explicitly bound original candidate evidence.')
  error,_=Promotion(store)._source_candidate(scope,source,source_revision)
  if error:fail('REVISION_CONFLICT','Candidate original evidence is no longer eligible.')
  current=store.get_assertion(session,scope,self.assertion_id)
  if current['current_revision']!=self.version or current['operation_id']!=self.revision_operation_id or current.get('content_suppressed'):fail('REVISION_CONFLICT','Candidate revision changed before evidence attachment.')
  p=store._principal(session);receipt=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(p['workspace_id'],session.principal_id,self.revision_operation_id)).fetchone()
  expected=digest(dict(kind='assertion.revise',scope_id=scope,payload=self.revision_payload))
  if not receipt or receipt['input_digest']!=expected or receipt['result_json']!=encode(dict(assertion_id=self.assertion_id,revision=self.version)):fail('CANDIDATE_EVIDENCE_UNPROVEN','Use the exact originating native revision receipt.')
  normalized,_=store._body(scope,body);meaning=AssertionInterpretation(store)._interpret_in_snapshot(scope,self.assertion_id,self.version)
  if digest(current['body'])!=self.body_fingerprint or digest(normalized)!=self.body_fingerprint or digest(meaning)!=self.meaning_fingerprint:fail('REVISION_CONFLICT','Candidate body or endpoint meaning changed.')
  identity,key=revision_identity(store,scope,self.assertion_id,self.version,current['body'],canonical_unpinned=True)
  if identity_owners(store,scope,identity,key)-{self.assertion_id}:fail('IDENTITY_AMBIGUOUS','Candidate identity belongs to another assertion.')
  row=store.db.execute('SELECT * FROM assertions WHERE scope_id=? AND id=?',(scope,self.assertion_id)).fetchone()
  return current['body'],key,row
