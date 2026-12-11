"""Atomic exact native source attachment, registration and adoption refresh."""
from .core import digest,fail,text
from .privacy import credential_like
from .coalescence_extension_decisions import ExtensionDecisions
from .coalescence_extension_target import ExtensionEvidenceTarget
from .coalescence_extension_inventory import ExtensionInventory,operation,SCHEMA,KIND
from .coalescence_adoption_states import CoalescenceAdoptionStates
from .coalescence_candidate_semantics import CoalescenceCandidateSemantics


class ExtensionApply:
 def __init__(self,store):self.store=store
 def apply(self,session,scope_id,*,approval_principal_id,approval_operation_id,reason,operation_id,confirm_apply=False):
  if confirm_apply is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm appending the approved source and refreshing the existing adoption atomically.')
  issuer=text(approval_principal_id,'approval_principal_id');approved_op=text(approval_operation_id,'approval_operation_id');reason=text(reason,'reason',2000)
  if issuer!=approval_principal_id or approved_op!=approval_operation_id:fail('INPUT_INVALID','Use exact approval references.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in append reasons.')
  payload=dict(approval_principal_id=issuer,approval_operation_id=approved_op,reason=reason,confirm_apply=True)
  with self.store.transaction():
   # Existing adoption lifecycle currently requires an actual administrator.
   # Do not synthesize its Session or grant it to another Agent.
   from .split_preparation_checkpoint import receipt_ledger_intact
   principal=self.store._admin(session)
   if not receipt_ledger_intact(self.store):fail('EXTENSION_APPLICATION_UNPROVEN','Immutable application receipts are required before replay.')
   for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    guard=ExtensionDecisions(self.store).capture(session,scope_id,principal_id=issuer,operation_id=approved_op);captured=guard.check(self.store,session,scope_id);approved=captured['approval'];prepared=captured['preparation'];binding=prepared['binding'];adoption=prepared['adoption_id']
    current=self.store.db.execute('SELECT candidate_operation_id,principal_id FROM coalescence_adoptions WHERE scope_id=? AND id=?',(scope_id,adoption)).fetchone()
    if current is None or current['principal_id']!=session.principal_id:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','The actual existing adoption administrator must refresh its lifecycle; do not impersonate it.')
    attach=operation(principal['workspace_id'],session.principal_id,scope_id,operation_id,'attach');register=operation(principal['workspace_id'],session.principal_id,scope_id,operation_id,'register');refresh=operation(principal['workspace_id'],session.principal_id,scope_id,operation_id,'refresh')
    body=self.store.get_assertion(session,scope_id,binding['assertion_id'],binding['assertion_revision'])['body']
    self.store._create_assertion(session,scope_id,body=body,source_id=binding['source_id'],source_revision=binding['source_revision'],operation_id=attach,_extension=ExtensionEvidenceTarget(guard,approved))
    cid='ec:'+digest(dict(workspace=principal['workspace_id'],principal=session.principal_id,operation=attach))
    request=dict(apply_operation_id=operation_id,approval_principal_id=issuer,approval_operation_id=approved_op,approval_digest=digest(approved),preparation_digest=prepared['preparation_digest'])
    def register_action():
     value=dict(schema=SCHEMA,scope_id=scope_id,assertion_id=binding['assertion_id'],assertion_revision=binding['assertion_revision'],adoption_id=adoption,source_id=binding['source_id'],source_revision=binding['source_revision'],contribution_id=cid,attachment_operation_id=attach,request=request,evidence_appended=True,independent_support_created=False)
     self.store._event(scope_id,'coalescence_extension_application',binding['assertion_id'],binding['assertion_revision'],'assertion.coalescence_extension_registered',register)
     return value
    self.store._command(session,scope_id,'accept',register,KIND,request,register_action)
    inventory=ExtensionInventory(self.store).load(session,scope_id,binding['assertion_id'],binding['assertion_revision'])
    semantic=CoalescenceCandidateSemantics(self.store)._check(session,scope_id,current['candidate_operation_id'])
    state=CoalescenceAdoptionStates(self.store).set(session,scope_id,adoption_id=adoption,expected_revision=binding['adoption_state_revision'],state='active',semantic_digest=semantic['semantic_digest'],reason=reason,operation_id=refresh,confirm_state=True)
    # Actual read-only route proof must succeed before the outer transaction commits.
    from .coalescence_ingestion_plan import CoalescenceIngestionPlan
    post=CoalescenceIngestionPlan(self.store).capture(session,scope_id,body=body,source_id=binding['source_id'],source_revision=binding['source_revision']).check(self.store,session,scope_id)
    if post['evidence_mode']!='existing_support' or post['canonical_id']!=binding['assertion_id']:fail('EXTENSION_APPLICATION_UNPROVEN','Updated native routing did not retain the exact appended source.')
    return dict(schema='seraph.coalescence-extension-apply/1',scope_id=scope_id,extension_id=prepared['extension_id'],assertion_id=binding['assertion_id'],assertion_revision=binding['assertion_revision'],adoption_id=adoption,adoption_state_revision=state['revision'],contribution_id=cid,registration_operation_id=register,inventory_digest=digest(inventory),evidence_appended=True,routing_revalidated=True,current_recheck_required=True,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)
   return self.store._command(session,scope_id,'accept',operation_id,'assertion.coalescence_extension_apply',payload,action)
