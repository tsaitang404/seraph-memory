"""Single-use exact native evidence target authorized by a live approval guard."""
from dataclasses import dataclass
from .core import digest,fail

@dataclass(frozen=True)
class ExtensionEvidenceTarget:
 guard:object
 approval:dict
 def binding(self):
  value=self.approval;prepared=value['preparation']
  return dict(schema='seraph.extension-evidence-target/1',approval_principal_id=value['principal_id'],approval_operation_id=value['operation_id'],approval_digest=digest(value),preparation_digest=prepared['preparation_digest'],extension_id=prepared['extension_id'])
 def resolve(self,store,session,scope,body,source,source_revision):
  checked=self.guard.check(store,session,scope)
  if checked['approval']!=self.approval:fail('EXTENSION_APPROVAL_UNPROVEN','Use the exact native approval capture.')
  prepared=checked['preparation'];binding=prepared['binding']
  if (source,source_revision)!=(binding['source_id'],binding['source_revision']):fail('EXTENSION_APPROVAL_UNPROVEN','Attach only the approved exact source version.')
  current=store.get_assertion(session,scope,binding['assertion_id'])
  normalized,key=store._body(scope,body)
  if current['current_revision']!=binding['assertion_revision'] or normalized!=current['body'] or current.get('content_suppressed'):fail('REVISION_CONFLICT','Approved canonical body or version changed.')
  if store.db.execute('SELECT 1 FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope,binding['assertion_id'],binding['assertion_revision'],source,source_revision)).fetchone():fail('EXTENSION_ALREADY_ATTACHED','Existing physical support requires its original review path.')
  row=store.db.execute('SELECT * FROM assertions WHERE scope_id=? AND id=?',(scope,binding['assertion_id'])).fetchone()
  return current['body'],key,row
