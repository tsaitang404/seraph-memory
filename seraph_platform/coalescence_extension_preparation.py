"""Exact evidence-append preparation; no approval or evidence mutation.

The eventual writer must use a fresh guard and publish a new adoption baseline
atomically. A positive model observation alone never grants that authority.
"""
from dataclasses import dataclass
import re
from .core import digest,fail,text
from .coalescence_extension_tasks import ExtensionAssessmentTasks
from .coalescence_extension_assessment import ExtensionAssessment
from .identity_fact_retention import checkpoint
from .trust import EvidenceTrust


def _inputs(extension_id,job_id):
 values=[text(extension_id,'extension_id'),text(job_id,'job_id')]
 if values!=[extension_id,job_id]:fail('INPUT_INVALID','Use exact pending-extension and task IDs.')
 return values


def _build(store,session,scope,extension_id,job_id):
 if not store.db.in_transaction or store._transaction_token is None or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('EXTENSION_PREPARATION_CONTEXT','Prepare exact append inputs inside an owning read-only section.')
 store._authorize(session,scope,'read',_fresh=True)
 kind=store.db.execute('SELECT kind FROM jobs WHERE scope_id=? AND id=?',(scope,job_id)).fetchone()
 if kind is not None and kind[0]=='knowledge.evidence-source-review':
  from .source_review_adjudication import SourceAdjudication
  assessment=SourceAdjudication(store).support_assessment(session,scope,job_id)
 else:
  task=ExtensionAssessmentTasks(store).get(session,scope,job_id=job_id)
  if not task['inputs_current'] or task['state']!='succeeded' or task['assessment'] is None:fail('EXTENSION_REVIEW_REQUIRED','Complete a current source assessment before preparing evidence append.')
  assessment=task['assessment']
 if assessment['extension_id']!=extension_id:fail('EXTENSION_REVIEW_MISMATCH','The saved assessment belongs to another pending source.')
 if assessment['observation']['verdict']!='supports':fail('EXTENSION_SUPPORT_REVIEW_REQUIRED','Contradictory or insufficient evidence cannot enter the support append path.')
 # Revalidate the complete native context, never trust caller-supplied observations.
 _,_,binding=ExtensionAssessment(store)._snapshot(session,scope,extension_id)
 from .coalescence_extension_provenance import snapshot
 lineage,provenance_digest=snapshot(store,scope,binding['source_id'],binding['source_revision'])
 if lineage['invalid_ancestor']:fail('SOURCE_USE_BLOCKED','Review source provenance before preparing evidence append.')
 row=store.db.execute('SELECT adoption_id FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?',(scope,extension_id)).fetchone()
 members=[r[0] for r in store.db.execute('SELECT assertion_id FROM coalescence_adoption_members WHERE scope_id=? AND adoption_id=? ORDER BY assertion_id',(scope,row[0]))]
 value=dict(schema='seraph.coalescence-extension-preparation/1',scope_id=scope,extension_id=extension_id,assessment_job_id=job_id,assessment_digest=digest(assessment),binding=binding,adoption_id=row[0],retained_member_ids=members,retention_checkpoint=checkpoint(store,scope,members),source_provenance_digest=provenance_digest,declared_provenance=dict(roots=sorted(lineage['roots']),families=sorted(lineage['families']),derived=lineage['derived']),independence_proven=False,source_truth_proven=False,approval_required=True,adoption_baseline_update_required=True,executable=False,evidence_appended=False,knowledge_accepted=False,read_only=True)
 return {**value,'preparation_digest':digest(value)}


@dataclass(frozen=True)
class _ExtensionGuard:
 store:object
 token:object
 caller:str
 scope:str
 changes:int
 document:dict
 seal:str
 def check(self,store,session,scope):
  if store is not self.store or store._transaction_token is not self.token or not store.db.in_transaction or scope!=self.scope or session.principal_id!=self.caller or store.db.total_changes!=self.changes or store.db.execute('PRAGMA query_only').fetchone()[0] or store._read_authority is not None or getattr(store,'_reader',False) or digest(self.document)!=self.seal:fail('EXTENSION_PREPARATION_STALE','Use unchanged append preparation only in its original owning write transaction.')
  for permission in ('read','write','accept'):store._authorize(session,scope,permission,_fresh=True)
  # Return an independent document; callers cannot mutate the sealed guard via it.
  from .models import strict_json
  from .core import encode
  return strict_json(encode(self.document))


class ExtensionPreparation:
 def __init__(self,store):self.store=store
 def preview(self,session,scope_id,*,extension_id,job_id):
  key,job=_inputs(extension_id,job_id)
  with self.store.transaction(read_only=True):return _build(self.store,session,scope_id,key,job)
 def capture(self,session,scope_id,*,extension_id,job_id,expected_digest):
  key,job=_inputs(extension_id,job_id)
  if type(expected_digest) is not str or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the complete append-preparation digest.')
  with self.store._lock:
   if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0] or self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('EXTENSION_PREPARATION_CONTEXT','Capture append preparation in a genuine owning write transaction.')
   for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   self.store.db.execute('PRAGMA query_only=ON')
   try:value=_build(self.store,session,scope_id,key,job)
   finally:self.store.db.execute('PRAGMA query_only=OFF')
   if value['preparation_digest']!=expected_digest:fail('REVISION_CONFLICT','Evidence append inputs changed after preview.')
   guard=_ExtensionGuard(self.store,self.store._transaction_token,session.principal_id,scope_id,self.store.db.total_changes,value,digest(value));guard.check(self.store,session,scope_id)
   return guard
