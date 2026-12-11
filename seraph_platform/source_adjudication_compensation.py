"""Exact consumed-decision attribution and counterfactual compensation inventory.

Read-only groundwork for atomic compensation, not withdrawal authority. A source
match alone never proves which decision produced a contribution.
"""
from .core import digest,fail,encode
from .source_review_adjudication import SourceAdjudication
from .source_adjudication_withdrawal import native as withdrawal
from .coalescence_extension_inventory import ExtensionInventory
from .coalescence_extension_decisions import ExtensionDecisions
from .coalescence_adoptions import CoalescenceAdoptions
from .coalescence_adoption_states import effective
from .coalescence_read_proof import issue
from .evidence_inheritance import EvidenceInheritance,_Reader,MAX_ROOTS
from .review import KnowledgeReview

class SourceAdjudicationCompensation:
 def __init__(self,store):self.store=store
 def preview(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read',_fresh=True);api=SourceAdjudication(self.store);decision=api._native(session,scope_id,source_review_job_id)
   if decision is None:fail('NOT_FOUND','A native source decision is required for contribution attribution.')
   b=decision['basis'];job=api.reviews._job(session,scope_id,source_review_job_id);source=job['payload']['binding']['source']
   expected=dict(schema='seraph.adjudicated-source-assessment/1',scope_id=scope_id,**source,observation=decision['observation'],source_review_job_id=source_review_job_id,adjudication_principal_id=decision['principal_id'],adjudication_operation_id=decision['operation_id'],adjudication_digest=digest(decision),evidence_approved=False)
   applications=ExtensionInventory(self.store).load(session,scope_id,b['assertion_id'],b['assertion_revision']);matches=[]
   for registered in applications:
    request=registered['request'];approved=ExtensionDecisions(self.store)._native(session,scope_id,request['approval_principal_id'],request['approval_operation_id']);prepared=approved['preparation']
    if prepared['assessment_job_id']!=source_review_job_id:continue
    if prepared['extension_id']!=b['extension_id'] or prepared['adoption_id']!=b['adoption_id'] or prepared['binding']!=source or prepared['assessment_digest']!=digest(expected) or decision['observation']['verdict']!='supports':fail('SOURCE_COMPENSATION_UNPROVEN','Registered append differs from the exact original source decision and support assessment.')
    matches.append((registered,approved))
   if len(matches)!=1:fail('SOURCE_COMPENSATION_UNPROVEN','Exactly one registered append must prove consumption of this precise decision; source coincidence is insufficient.')
   registered,approved=matches[0];cid=registered['contribution_id'];proof=issue(self.store,session,scope_id,b['adoption_id']);adoption=CoalescenceAdoptions(self.store)._native(session,scope_id,b['adoption_id'],_read_proof=proof);lifecycle=effective(self.store,session,scope_id,adoption,_read_proof=proof)
   if adoption['canonical_id']!=b['assertion_id'] or adoption['canonical_revision']!=b['assertion_revision']:fail('SOURCE_COMPENSATION_UNPROVEN','Original adoption and consumed canonical revision differ.')
   impact=EvidenceInheritance(self.store)._withdrawal_impact(scope_id,cid);reader=_Reader(self.store,scope_id);cohorts=[];targets=[]
   for edge in impact['edges']:
    args=(scope_id,edge['assertion_id'],edge['assertion_revision'],edge['source_id'],edge['source_revision'])
    rows=self.store.db.execute('SELECT id FROM evidence_contributions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=? ORDER BY id LIMIT ?',(*args,MAX_ROOTS+1)).fetchall()
    if len(rows)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Complete compensation cohort exceeds its budget.')
    reader.charge(len(rows));cohorts.append(dict(edge=args[1:],contributions=[reader.state(r['id']) for r in rows]))
    current=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope_id,edge['assertion_id'])).fetchone()
    if current is None:fail('SOURCE_COMPENSATION_UNPROVEN','Affected knowledge identity is unavailable.')
    review=KnowledgeReview(self.store).get(session,scope_id,edge['assertion_id'],assertion_revision=edge['assertion_revision']);row=self.store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,edge['assertion_id'])).fetchone();acceptance=None if row is None else dict(row)
    targets.append(dict(assertion_id=edge['assertion_id'],assertion_revision=edge['assertion_revision'],current_assertion_revision=current[0],review=review,acceptance=acceptance,accepted_version_affected=bool(acceptance and acceptance['status']=='accepted' and acceptance['accepted_revision']==edge['assertion_revision'])))
   if len(encode(cohorts).encode())>8*1024*1024:fail('EVIDENCE_INHERITANCE_LIMIT','Complete compensation cohorts exceed their byte budget.')
   blockers=['COMPENSATION_EXECUTOR_REQUIRED']
   if impact.get('cross_assertion_descendants',0):blockers.append('CROSS_ASSERTION_PROPAGATION_REQUIRED')
   if any(t['assertion_id']==b['assertion_id'] and t['current_assertion_revision']!=b['assertion_revision'] for t in targets):blockers.append('CANONICAL_REVISION_CHANGED')
   if withdrawal(self.store,session,scope_id,decision) is not None:blockers.append('DECISION_WITHDRAWN')
   value=dict(schema='seraph.source-adjudication-compensation-preview/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=b['extension_id'],assertion_id=b['assertion_id'],assertion_revision=b['assertion_revision'],adoption_id=b['adoption_id'],adjudication_principal_id=decision['principal_id'],actor_is_original_owner=session.principal_id==decision['principal_id'],adjudication_digest=digest(decision),registration_digest=digest(registered),approval_digest=digest(approved),preparation_digest=approved['preparation']['preparation_digest'],contribution_id=cid,assessment_digest=digest(expected),cohorts_digest=digest(cohorts),adoption_lifecycle=lifecycle,impact=impact,targets=targets,blockers=blockers,read_only=True,executable=False,withdrawal_authorized=False,physical_edges_deleted=0,contributions_withdrawn=0,confidence_changed=False,knowledge_accepted=False,model_called=False)
   if len(encode(value).encode())>262144:fail('SOURCE_COMPENSATION_LIMIT','Complete compensation preview exceeds its response byte budget.')
   return {**value,'preview_digest':digest(value)}
