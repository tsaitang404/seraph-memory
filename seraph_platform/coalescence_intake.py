"""Default multi-owner intake reuses current approved identity, never evidence votes."""
from .core import digest,fail,PlatformError
from .coalescence_ingestion_plan import CoalescenceIngestionPlan
from .coalescence_evidence_extensions import CoalescenceEvidenceExtensions


def route(store,session,scope,body,source,version,operation):
 try:plan=CoalescenceIngestionPlan(store).capture(session,scope,body=body,source_id=source,source_revision=version).check(store,session,scope)
 except PlatformError as error:
  if error.code.startswith('COALESCENCE_INGESTION_'):fail('IDENTITY_AMBIGUOUS','Retained assertion owners require a current native adoption and reviewed complete meaning before intake.')
  raise
 metadata=dict(schema='seraph.coalescence-intake/1',mode='existing_support',source_id=source,source_revision=version,evidence_appended=False,review_required=False,knowledge_accepted=False,current_recheck_required=True)
 if plan['evidence_mode']=='new_support_requires_extension':
  principal=store._principal(session);key='cei:'+digest([principal['workspace_id'],session.principal_id,scope,operation])
  value=CoalescenceEvidenceExtensions(store).record(session,scope,body=body,source_id=source,source_revision=version,reason='New source for existing reviewed canonical knowledge',operation_id=key)
  metadata.update(mode='pending_evidence',extension_id=value['extension_id'],review_required=True)
 return dict(assertion_id=plan['canonical_id'],revision=plan['canonical_revision'],coalescence=metadata)
