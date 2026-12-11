"""Exact independent decision document for future native coalescence submission.

Verification checks declared native provenance, not human authenticity or truth.
No source is created/attested here and no model observation becomes authority.
"""
import hashlib,re
from .core import digest,encode,fail,text,revision
from .models import strict_json
from .privacy import credential_like
from .coalescence_read_proof import actor
from .trust import EvidenceTrust
from .migration_quarantine import source_held
from .assertion_coalescence import AssertionCoalescence
from .assertion_interpretation import AssertionInterpretation
from .assertion_preparation_journal import semantic_digest

SCHEMA='seraph.knowledge-coalescence-decision/1'
FAMILY='manual-knowledge-review'
MAX_MEMBERS=100
MAX_SOURCES=1000
MAX_VISITS=10000
MAX_DOCUMENT_BYTES=65536


class CoalescenceDecision:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope,*,_read_proof=None):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_REVIEW_CONTEXT','Inspect review inside an owning authorized snapshot.')
  actor(self.store,session,scope,_read_proof);self.store._authorize(session,scope,'read',_fresh=True)
 def _template(self,session,scope,assertion):
  self._authority(session,scope);plan=AssertionCoalescence(self.store)._evidence_plan(session,scope,assertion)
  if plan['blockers']:fail('COALESCENCE_REVIEW_HELD','Resolve current knowledge, source and attribution holds before review.')
  return self._document(scope,plan)
 def _document(self,scope,plan):
  members=plan['knowledge_evaluation']['items']
  if not 2<=len(members)<=MAX_MEMBERS:fail('COALESCENCE_REVIEW_LIMIT','Review a complete component within the bounded member budget.')
  api=AssertionInterpretation(self.store)
  records=[dict(assertion_id=m['assertion_id'],assertion_revision=m['assertion_revision'],body_fingerprint=api._interpret_in_snapshot(scope,m['assertion_id'],m['assertion_revision'])['body_fingerprint']) for m in members]
  value=dict(schema=SCHEMA,scope_id=scope,decision='same_knowledge',canonical_id=plan['canonical_id'],members=sorted(records,key=lambda r:r['assertion_id']),semantic_input_digest=semantic_digest(plan),knowledge_snapshot_digest=plan['knowledge_snapshot_digest'],confidence_transferred=False,acceptance_transferred=False,coalescence_authorized=False)
  if len(encode(value).encode())>MAX_DOCUMENT_BYTES:fail('COALESCENCE_REVIEW_LIMIT','Complete decision template exceeds its byte budget.')
  return value
 def template(self,session,scope_id,*,assertion_id):
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact knowledge identifier.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_REVIEW_CONTEXT','Use an independent read-only template snapshot.')
   return self._template(session,scope_id,exact)
 def _verify(self,session,scope,assertion,source,version):
  self._authority(session,scope)
  return self._verify_document(session,scope,self._template(session,scope,assertion),source,version)
 def _verify_document(self,session,scope,document,source,version,*,_read_proof=None,_approved_extensions=()):
  self._authority(session,scope,_read_proof=_read_proof)
  size=self.store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,source,version)).fetchone()
  if size is None:fail('NOT_FOUND','Decision source revision is unavailable.')
  if size[0]>MAX_DOCUMENT_BYTES:fail('COALESCENCE_REVIEW_LIMIT','Complete decision source exceeds its byte budget.')
  head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,source)).fetchone()
  trust=EvidenceTrust(self.store);attestation=trust._head('source',scope,source)
  if head is None or head[0]!=version or attestation is None or attestation['source_revision']!=version or attestation['status']!='verified' or attestation['origin_family']!=FAMILY or source_held(self.store,scope,source):fail('COALESCENCE_REVIEW_REQUIRED','Use a current explicitly verified manual knowledge review source.')
  lineage=trust.lineage(scope,source,version)
  if lineage['derived'] or lineage['invalid_ancestor']:fail('COALESCENCE_REVIEW_REQUIRED','Decision ancestry must be current, usable and not model-derived.')
  record=self.store.get_source(session,scope,source,version);raw=record['content']
  if credential_like(raw) or hashlib.sha256(raw.encode()).hexdigest()!=record['content_hash']:fail('COALESCENCE_REVIEW_INVALID','Decision content is protected or differs from its immutable digest.')
  try:parsed=strict_json(raw)
  except (ValueError,TypeError,RecursionError,UnicodeError):fail('COALESCENCE_REVIEW_INVALID','Use the exact closed structured review document.')
  if parsed!=document or encode(parsed)!=encode(document):fail('COALESCENCE_REVIEW_REQUIRED','Review document must bind the complete current records, meaning and support.')
  ids=encode([m['assertion_id'] for m in document['members']])
  # Only the candidate auditor supplies exact fully verified append registrations.
  # The original signed review still proves only its original source inventory.
  exclusions=encode([dict(assertion_id=e['assertion_id'],assertion_revision=e['assertion_revision'],source_id=e['source_id'],source_revision=e['source_revision']) for e in _approved_extensions])
  refs=self.store.db.execute('''SELECT source_id,source_revision FROM assertion_evidence e WHERE scope_id=? AND assertion_id IN (SELECT value FROM json_each(?))
   AND NOT EXISTS(SELECT 1 FROM json_each(?) x WHERE json_extract(x.value,'$.assertion_id')=e.assertion_id AND json_extract(x.value,'$.assertion_revision')=e.assertion_revision AND json_extract(x.value,'$.source_id')=e.source_id AND json_extract(x.value,'$.source_revision')=e.source_revision)
   UNION SELECT source_id,source_revision FROM assertion_revisions WHERE scope_id=? AND assertion_id IN (SELECT value FROM json_each(?))
   ORDER BY source_id,source_revision LIMIT ?''',(scope,ids,exclusions,scope,ids,MAX_SOURCES+1)).fetchall()
  if not refs:fail('COALESCENCE_REVIEW_REQUIRED','Complete retained knowledge support must be available.')
  if len(refs)>MAX_SOURCES:fail('COALESCENCE_REVIEW_LIMIT','Complete retained source inventory exceeds its budget.')
  roots=set();families=set();used=len(lineage['visited'])
  for sid,ver in refs:
   state=trust.lineage(scope,sid,ver);used+=len(state['visited'])
   if used>MAX_VISITS:fail('COALESCENCE_REVIEW_LIMIT','Complete declared provenance exceeds its visit budget.')
   roots.update(state['roots']);families.update(state['families'])
  if set(lineage['roots'])&roots or set(lineage['families'])&families:fail('COALESCENCE_REVIEW_NOT_INDEPENDENT','The review shares declared roots or families with retained knowledge support.')
  value=dict(schema='seraph.coalescence-review-proof/1',scope_id=scope,canonical_id=document['canonical_id'],members=document['members'],source_id=source,source_revision=version,attestation_revision=attestation['revision'],document_digest=digest(parsed),source_content_digest=record['content_hash'],attestation_digest=digest(dict(attestation)),semantic_input_digest=document['semantic_input_digest'],knowledge_snapshot_digest=document['knowledge_snapshot_digest'],provenance_digest=digest(dict(review_roots=sorted(lineage['roots']),review_families=sorted(lineage['families']),fact_roots=sorted(roots),fact_families=sorted(families))),retained_source_versions=len(refs),declared_provenance_disjoint=True,explicit_document_verified=True,source_truth_proven=False,coalescence_authorized=False,confidence_transferred=False,acceptance_transferred=False)
  return {**value,'input_digest':digest(value)}
 def verify(self,session,scope_id,*,assertion_id,decision_source_id,decision_source_revision):
  exact=text(assertion_id,'assertion_id');source=text(decision_source_id,'decision_source_id');version=revision(decision_source_revision)
  if version>=2**63 or exact!=assertion_id or source!=decision_source_id:fail('INPUT_INVALID','Use exact current review references.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_REVIEW_CONTEXT','Use an independent read-only review snapshot.')
   return self._verify(session,scope_id,exact,source,version)

 def recheck(self,session,scope_id,*,assertion_id,decision_source_id,decision_source_revision,expected_digest):
  """Commit-time guard in the owning writer transaction; still no adoption."""
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_REVIEW_CONTEXT','Recheck review in the owning native write transaction.')
  self._authority(session,scope_id)
  for permission in ('write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
  exact=text(assertion_id,'assertion_id');source=text(decision_source_id,'decision_source_id');version=revision(decision_source_revision)
  if version>=2**63 or exact!=assertion_id or source!=decision_source_id or type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use exact current review references and the complete proof digest.')
  value=self._verify(session,scope_id,exact,source,version)
  if value['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Independent review changed before native submission.')
  return value
