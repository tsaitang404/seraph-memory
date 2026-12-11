"""Canonical source eligibility for a complete association evidence inventory.

The conservative native scope/global epoch binds all mutable lineage inputs.
No source contents, attestation reasons or origin references leave this gate.
"""
from .core import digest,fail
from .read_mutation_tracking import OrdinaryMutationPlan
from .scope_mutation_tracking import capture
from .trust import EvidenceTrust
from .retrieval import Retrieval

MAX_LINEAGE_VISITS=10000


def evaluate(store,scope,groups):
 if not store.db.in_transaction or store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Inspect sources in a managed snapshot.')
 if not OrdinaryMutationPlan.inspect(store.db).audit(store.db)['ordinary_tracking_intact']:fail('ASSERTION_SOURCE_TRACKING_REQUIRED','Complete native ordinary tracking is required.')
 guard=capture(store,scope);trust=EvidenceTrust(store);retrieval=Retrieval(store);items=[];used=0
 for group in groups:
  source=group['source_id'];version=group['source_revision']
  head=store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,source)).fetchone()
  if head is None:fail('ASSERTION_COALESCENCE_INTEGRITY','Retained evidence source is unavailable.')
  lineage=trust.lineage(scope,source,version);used+=len(lineage['visited'])
  if used>MAX_LINEAGE_VISITS:fail('ASSERTION_COALESCENCE_LIMIT','Complete source lineage exceeds its visit budget.')
  # Preserve the canonical source reader's additional migration suppression
  # rule. This is the same native predicate used by L2/L3 retrieval.
  eligible=retrieval._source_eligible(scope,source,version,head[0],trust=trust)
  reasons=[]
  if version!=head[0]:reasons.append('SOURCE_REVISION_CHANGED')
  if lineage['invalid_ancestor']:reasons.append('SOURCE_LINEAGE_UNUSABLE')
  if not eligible and not reasons:reasons.append('SOURCE_SUPPRESSED')
  lineage_digest=digest(dict(roots=sorted(lineage['roots']),families=sorted(lineage['families']),derived=lineage['derived'],invalid_ancestor=lineage['invalid_ancestor'],visited=sorted(lineage['visited'])))
  items.append(dict(source_id=source,source_revision=version,current_source_revision=head[0],eligible=eligible,reason_codes=reasons,lineage_digest=lineage_digest))
 value=dict(schema='seraph.assertion-source-gate/1',scope_id=scope,mutation_guard=guard,items=items,lineage_visits=used,complete=True,source_eligibility_checked=True,truth_verified=False,independent_support_proven=False)
 return {**value,'input_digest':digest(value)}
