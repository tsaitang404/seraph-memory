"""Scoped bounded stored acceptance-operation proof, never eligibility evaluation."""
from .core import text,fail,PlatformError
from .acceptance_operation_proof import inspect

class AcceptanceProofViews:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,assertion_id):
  aid=text(assertion_id,'assertion_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   row=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope_id,aid)).fetchone()
   if row is None:fail('NOT_FOUND','Assertion is unavailable in this scope.')
   out=dict(schema='seraph.acceptance-operation-detail/1',scope_id=scope_id,assertion_id=aid,proof_state='unavailable',reason='RECORD_INTEGRITY',acceptance_revision=None,accepted_assertion_revision=None,status=None,current_assertion_revision=row[0],accepted_version_is_current=False,acceptance_operation_verified=False,effective_acceptance_checked=False,factual_truth_proven=False,stored_operation_only=True,read_only=True,model_called=False,knowledge_changed=False)
   try:out.update(inspect(self.store,scope_id,aid),reason=None)
   except PlatformError as error:
    if error.code not in ('MAPPING_INTEGRITY','ACCEPTANCE_INPUT_LIMIT'):raise
    out['reason']='RECORD_BUDGET' if error.code=='ACCEPTANCE_INPUT_LIMIT' else 'RECORD_INTEGRITY'
   except (ValueError,KeyError,TypeError,RecursionError):pass
   return out
