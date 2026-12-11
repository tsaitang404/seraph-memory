"""Public exact preview and approval receipts without exposing private journals."""
from .core import digest,fail,text
from .privacy import credential_like
from .coalescence_extension_preparation import ExtensionPreparation
from .coalescence_extension_decisions import ExtensionDecisions
from .split_preparation_checkpoint import receipt_ledger_intact

class EvidenceReviewCommands:
 def __init__(self,store):self.store=store
 def prepare(self,session,scope_id,*,extension_id,job_id):
  value=ExtensionPreparation(self.store).preview(session,scope_id,extension_id=extension_id,job_id=job_id);binding=value['binding']
  return dict(schema='seraph.evidence-review-preparation/1',scope_id=scope_id,extension_id=extension_id,job_id=job_id,assertion_id=binding['assertion_id'],assertion_revision=binding['assertion_revision'],source_id=binding['source_id'],source_revision=binding['source_revision'],adoption_id=value['adoption_id'],preparation_digest=value['preparation_digest'],approval_required=True,evidence_appended=False,source_truth_proven=False,independence_proven=False,read_only=True)
 def approve(self,session,scope_id,*,extension_id,job_id,preparation_digest,reason,operation_id,confirm_approve=False):
  if confirm_approve is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly approve the exact prepared source; this does not append evidence.')
  reason=text(reason,'reason',2000)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in approval reasons.')
  payload=dict(extension_id=extension_id,job_id=job_id,preparation_digest=preparation_digest,reason=reason,confirm_approve=True)
  with self.store.transaction():
   principal=self.store._authorize(session,scope_id,'read',_fresh=True)
   for permission in ('write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if not receipt_ledger_intact(self.store):fail('EXTENSION_APPROVAL_UNPROVEN','Immutable approval receipts are required before replay.')
   def action():
    inner='era:'+digest([principal['workspace_id'],session.principal_id,scope_id,operation_id]);value=ExtensionDecisions(self.store).approve(session,scope_id,**{**payload,'operation_id':inner});prepared=value['preparation'];binding=prepared['binding']
    return dict(schema='seraph.evidence-review-approval/1',scope_id=scope_id,extension_id=prepared['extension_id'],assertion_id=binding['assertion_id'],assertion_revision=binding['assertion_revision'],source_id=binding['source_id'],source_revision=binding['source_revision'],approval_principal_id=session.principal_id,approval_operation_id=inner,approval_digest=digest(value),preparation_digest=prepared['preparation_digest'],approval_recorded=True,evidence_appended=False,knowledge_accepted=False,current_recheck_required=True)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.review_approve',payload,action)
