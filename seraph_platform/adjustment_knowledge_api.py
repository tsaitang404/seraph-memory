"""Versioned public routing without widening legacy durable task semantics."""
import re
from .core import fail,text,digest
from .adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from .adjustment_mixed import AdjustmentMixed


class AdjustmentKnowledgeAPI:
 def __init__(self,store):
  self.store=store;self.legacy=AdjustmentKnowledgeExecution(store);self.mixed=AdjustmentMixed(store)

 def _select(self,session,scope,key):
  binding=self.legacy._prepare(session,scope,key)
  kinds={i['target']['kind'] for i in binding['items'] if i['state']!='no_change'}
  return self.mixed if kinds=={'entity','assertion'} else self.legacy

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   for permission in ('read','work'):self.store._authorize(session,scope_id,permission)
   return self._select(session,scope_id,key).preview(session,scope_id,assessment_job_id=key)

 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the unchanged versioned preview digest.')
  if not isinstance(operation_id,str) or operation_id!=operation_id.strip():fail('INPUT_INVALID','Operation ID must not contain surrounding whitespace.')
  operation_id=text(operation_id,'operation_id')
  with self.store.transaction():
   for permission in ('read','write','work'):principal=self.store._authorize(session,scope_id,permission,_fresh=True)
   previous=self.store.db.execute('SELECT input_digest FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],session.principal_id,operation_id)).fetchone()
   if previous:
    payload=dict(assessment_job_id=key,expected_digest=expected_digest)
    for kind,api in (('adjustment.knowledge-candidates',self.legacy),('adjustment.mixed-execute',self.mixed)):
     if previous['input_digest']==digest(dict(kind=kind,scope_id=scope_id,payload=payload)):
      # The original native command performs the authorized exact replay. Do
      # not reselect against dependencies changed by the already-committed edit.
      return api.apply(session,scope_id,**payload,operation_id=operation_id)
    fail('OPERATION_REUSED','Operation ID was already used for different input.')
   return self._select(session,scope_id,key).apply(session,scope_id,assessment_job_id=key,expected_digest=expected_digest,operation_id=operation_id)
