"""Bounded exact approval recovery; discovery cannot authorize an append."""
from .core import fail,text,digest,PlatformError
from .coalescence_extension_decisions import ExtensionDecisions,MAX_BYTES
from .evidence_review_inbox import EvidenceReviewInbox
from .evidence_approval_lookup import verify_schema

LOOKUP_SQL="""SELECT principal_id,operation_id,length(CAST(result_json AS BLOB)) AS bytes
 FROM operations INDEXED BY coalescence_extension_approval_receipts
 WHERE workspace_id=? AND json_extract(result_json,'$.scope_id')=?
 AND json_extract(result_json,'$.request.extension_id')=?
 AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.schema') END='seraph.coalescence-extension-approval/1'
 AND (principal_id,operation_id)>(?,?) ORDER BY principal_id,operation_id LIMIT ?"""

def exact(value,name):
 result=text(value,name)
 if result!=value:fail('INPUT_INVALID','Use exact approval identities.')
 return result

class EvidenceApprovalViews:
 def __init__(self,store):self.store=store
 def list(self,session,scope_id,*,extension_id,limit=25,after_principal_id=None,after_operation_id=None):
  extension_id=exact(extension_id,'extension_id')
  if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Use approval page size 1..25.')
  if (after_principal_id is None)!=(after_operation_id is None):fail('INPUT_INVALID','Use both exact approval cursor fields.')
  cursor=('', '') if after_principal_id is None else (exact(after_principal_id,'after_principal_id'),exact(after_operation_id,'after_operation_id'))
  with self.store.transaction(read_only=True):
   principal=self.store._authorize(session,scope_id,'read',_fresh=True);verify_schema(self.store)
   EvidenceReviewInbox(self.store).get(session,scope_id,extension_id=extension_id)
   rows=self.store.db.execute(LOOKUP_SQL,(principal['workspace_id'],scope_id,extension_id,*cursor,limit+1)).fetchall();page=rows[:limit]
   if any(r['bytes']>MAX_BYTES for r in page) or sum(r['bytes'] for r in page)>4*1024*1024:fail('EXTENSION_APPROVAL_LIMIT','Complete approval page exceeds its byte budget.')
   items=[]
   for row in page:
    value=ExtensionDecisions(self.store)._native(session,scope_id,row['principal_id'],row['operation_id'])
    if value['request']['extension_id']!=extension_id:fail('EXTENSION_APPROVAL_UNPROVEN','Approval discovery differs from its immutable identity.')
    items.append(dict(approval_principal_id=row['principal_id'],approval_operation_id=row['operation_id'],assertion_id=value['preparation']['binding']['assertion_id'],assertion_revision=value['preparation']['binding']['assertion_revision']))
   more=len(rows)>limit
   return dict(schema='seraph.evidence-approval-list/1',scope_id=scope_id,extension_id=extension_id,items=items,has_more=more,next_after=None if not more else dict(approval_principal_id=page[-1]['principal_id'],approval_operation_id=page[-1]['operation_id']),read_only=True,current_state_checked=False)
 def get(self,session,scope_id,*,extension_id,approval_principal_id,approval_operation_id):
  extension_id=exact(extension_id,'extension_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read',_fresh=True)
   inspected=ExtensionDecisions(self.store).get(session,scope_id,principal_id=approval_principal_id,operation_id=approval_operation_id);value=inspected['approval'];p=value['preparation'];b=p['binding']
   if p['extension_id']!=extension_id:fail('EXTENSION_REVIEW_MISMATCH','Approval belongs to another pending source.')
   current=EvidenceReviewInbox(self.store).get(session,scope_id,extension_id=extension_id)
   adopter=self.store.db.execute('SELECT principal_id FROM coalescence_adoptions WHERE scope_id=? AND id=?',(scope_id,p['adoption_id'])).fetchone()
   actual=self.store.db.execute('SELECT admin,disabled FROM principals WHERE id=?',(session.principal_id,)).fetchone()
   actor=adopter is not None and adopter[0]==session.principal_id and actual is not None and bool(actual['admin']) and not actual['disabled']
   eligible=inspected['eligible_for_apply'] and current['state']=='pending_evidence' and not current['content_suppressed'] and actor
   return dict(schema='seraph.evidence-approval-status/1',scope_id=scope_id,extension_id=extension_id,approval_principal_id=value['principal_id'],approval_operation_id=value['operation_id'],assertion_id=b['assertion_id'],assertion_revision=b['assertion_revision'],source_id=b['source_id'],source_revision=b['source_revision'],adoption_id=p['adoption_id'],job_id=p['assessment_job_id'],preparation_digest=p['preparation_digest'],approval_digest=digest(value) if not inspected['approval_content_suppressed'] else None,inputs_current=bool(inspected['inputs_current']),issuer_authority_current=bool(inspected['issuer_authority_current']),content_suppressed=bool(inspected['approval_content_suppressed'] or current['content_suppressed']),source_support_active=current['source_support_active'],actual_adoption_administrator=bool(actor),eligible_for_apply=bool(eligible),apply_recheck_required=True,knowledge_accepted=False,read_only=True)
