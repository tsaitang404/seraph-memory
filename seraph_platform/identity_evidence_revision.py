"""Internal composition of a native identity-only revision and its ancestry."""
from .core import fail,digest
from .evidence_inheritance import EvidenceInheritance


def revise_candidate(store,session,scope,*,assertion_id,body,evidence,expected_revision,reason,
                     revision_operation_id,attachment_operation_prefix,registration_operation_id,_restore_revision=None,_endpoint_review=None):
 api=EvidenceInheritance(store)
 plan=api.plan(session,scope,assertion_id=assertion_id,from_revision=expected_revision)
 expected=[dict(source_id=e['source_id'],source_revision=e['source_revision']) for e in plan['edges']]
 if plan['blockers'] or not expected or evidence!=expected:
  fail('EVIDENCE_INHERITANCE_INCOMPLETE','Use the exact complete active original evidence inventory.')
 def register(frame,operation):
  row=store.db.execute('SELECT id FROM evidence_contributions WHERE scope_id=? AND principal_id=? AND operation_id=?',
   (scope,session.principal_id,operation)).fetchone()
  if row is None:fail('EVIDENCE_INHERITANCE_UNPROVEN','A newly executed native contribution is required.')
  frame.register(plan,contribution_id=row[0])
 with api.capture(session,scope,operation_id=registration_operation_id,reason=reason) as frame:
  first=evidence[0]
  write=store.revise_assertion if _restore_revision is None and _endpoint_review is None else store._revise_assertion
  extra={} if _restore_revision is None else dict(_restore_revision=_restore_revision)
  if _endpoint_review is not None:extra['_endpoint_review']=_endpoint_review
  result=write(session,scope,assertion_id,body=body,source_id=first['source_id'],source_revision=first['source_revision'],
   expected_revision=expected_revision,reason=reason,operation_id=revision_operation_id,**extra)
  register(frame,revision_operation_id)
  for ref in evidence[1:]:
   operation=attachment_operation_prefix+digest([revision_operation_id,ref])
   from .inherited_evidence_target import attach
   supported=attach(frame,plan,result,ref,operation)
   if supported!=result:fail('MAPPING_INTEGRITY','Inherited evidence resolved to an unexpected assertion version.')
   register(frame,operation)
 return result
