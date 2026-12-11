"""Atomic reviewed L2 candidate revisions with retained cross-record ancestry.

This does not adopt canonical routing or L3 acceptance. Existing associations
are rebound to the new revision within the same checked candidate transaction.
"""
from .core import digest,encode,fail,text
from .privacy import credential_like
from .assertion_coalescence_submission import CoalescenceSubmission
from .evidence_coalescence import KIND as REGISTER_KIND,SCHEMA as REGISTER_SCHEMA,verify_schema
from .evidence_contributions import EvidenceContributions
from .evidence_inheritance import _Reader
from .interpretation_revision import prepare,carry
from .assertion_identity_links import AssertionIdentityLinks

KIND='assertion.coalescence_candidate'


class CoalescenceCandidates:
 def __init__(self,store):self.store=store
 def create(self,session,scope_id,*,assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision,submission_digest,reason,operation_id,confirm_candidate=False):
  if confirm_candidate is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm creating an L2 candidate; no L3 acceptance or canonical routing is adopted.')
  reason=text(reason,'reason',2000)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in candidate reasons.')
  checks=CoalescenceSubmission(self.store);checks._inputs(assertion_id,preparation_operation_id,assessment_job_id,decision_source_id,decision_source_revision)
  # _command validates operation ID and its exact retry fingerprint.
  payload=dict(assertion_id=assertion_id,preparation_operation_id=preparation_operation_id,assessment_job_id=assessment_job_id,decision_source_id=decision_source_id,decision_source_revision=decision_source_revision,submission_digest=submission_digest,reason=reason,confirm_candidate=True)
  with self.store.transaction():
   principal=self.store._admin(session)
   for permission in ('read','work','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   verify_schema(self.store)
   def action():
    inputs=checks.recheck(session,scope_id,assertion_id=assertion_id,preparation_operation_id=preparation_operation_id,assessment_job_id=assessment_job_id,decision_source_id=decision_source_id,decision_source_revision=decision_source_revision,expected_digest=submission_digest)
    plan=inputs['registration_plan'];target=plan['target_assertion_id'];version=plan['to_revision'];groups=plan['registrations']
    body=self.store.get_assertion(session,scope_id,target,plan['from_revision'])['body'];meaning=prepare(self.store,session,scope_id,target,plan['from_revision'],body)
    if digest(meaning.body)!=plan['child_body_digest']:fail('COALESCENCE_CANDIDATE_MEANING_CHANGED','Candidate normalization differs from the reviewed body; prepare exact candidate meaning first.')
    links=AssertionIdentityLinks(self.store);component=links._component(scope_id,target);rebinding=[]
    for member in component['members']:
     head=links._history(scope_id,member['assertion_id'],[0,0,0])
     if head is not None and head['state']=='active' and head['target_id']==target:rebinding.append(dict(head))
    internal=lambda slot:'cc:'+digest([principal['workspace_id'],session.principal_id,scope_id,operation_id,slot])
    native_ids=[internal(i) for i in range(len(groups))];register_id=internal('register')
    rebind_ids=[internal([phase,row['source_id']]) for row in rebinding for phase in ('release','activate')]
    for key in native_ids+[register_id]+rebind_ids:
     if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],session.principal_id,key)).fetchone():fail('COALESCENCE_OPERATION_COLLISION','Reserved candidate subcommand already exists; no partial resume is allowed.')
    children=[]
    for ordinal,group in enumerate(groups):
     native_id=native_ids[ordinal]
     native_payload=dict(assertion_id=target,revision=version,source_id=group['source_id'],source_revision=group['source_revision'],submission_digest=submission_digest,candidate_operation_id=operation_id)
     def append():
      if ordinal==0:
       self.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)',(target,scope_id,version,encode(meaning.body),group['source_id'],group['source_revision'],reason,native_id,self.store.clock()))
       changed=self.store.db.execute('UPDATE assertions SET current_revision=? WHERE scope_id=? AND id=? AND current_revision=?',(version,scope_id,target,plan['from_revision'])).rowcount
       if changed!=1:fail('REVISION_CONFLICT','Target changed before candidate creation.')
       if meaning.document['copies']:carry(self.store,session,scope_id,meaning,version,native_id)
      self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(target,version,scope_id,group['source_id'],group['source_revision']))
      EvidenceContributions(self.store)._record(session,scope_id,target,version,group['source_id'],group['source_revision'],operation_id=native_id,kind='assertion.revise',edge_added=True)
      return dict(assertion_id=target,revision=version)
     self.store._command(session,scope_id,'write',native_id,'assertion.revise',native_payload,append)
     children.append('ec:'+digest(dict(workspace=principal['workspace_id'],principal=session.principal_id,operation=native_id)))
    request={k:plan[k] for k in ('scope_id','target_assertion_id','from_revision','to_revision','child_body_digest','members')}
    request.update(preparation_digest=inputs['preparation_digest'],decision_digest=inputs['decision_digest'],assessment_digest=inputs['assessment_digest'],registrations=[dict(group,contribution_id=child) for group,child in zip(groups,children)],reason=reason)
    def register():
     for group in request['registrations']:
      child=group['contribution_id']
      self.store.db.execute('INSERT INTO evidence_coalescence_derivations VALUES (?,?,?,?,?,?,?,?)',(child,scope_id,principal['workspace_id'],session.principal_id,register_id,plan['from_revision'],reason,float(self.store.clock())))
      for root in group['root_ids']:self.store.db.execute('INSERT INTO evidence_coalescence_roots VALUES (?,?,?)',(child,scope_id,root))
      self.store.db.execute('INSERT INTO evidence_coalescence_seals VALUES (?,?,?,?,?,?,?)',(child,scope_id,group['root_count'],group['roots_digest'],session.principal_id,register_id,float(self.store.clock())))
     return dict(schema=REGISTER_SCHEMA,scope_id=scope_id,request=request,history_retained=True,knowledge_accepted=False,independent_support_created=False)
    self.store._command(session,scope_id,'accept',register_id,REGISTER_KIND,request,register)
    reader=_Reader(self.store,scope_id)
    for group,child in zip(groups,children):
     state=reader.state(child)
     if state['active_roots']!=group['root_ids'] or not state['attribution_known']:fail('COALESCENCE_CANDIDATE_INTEGRITY','New candidate ancestry differs from its checked registration.')
    rebound=[]
    for head in rebinding:
     source=head['source_id'];source_version=head['source_assertion_revision']
     release=links._append_local(session,scope_id,source_id=source,target_id=None,state='released',expected_link_revision=head['revision'],expected_source_revision=source_version,expected_target_revision=None,identity_digest=None,reason=reason,operation_id=internal(['release',source]))
     identity=links._identity(scope_id,source,source_version,[0,0,0],{},require_usable=True)
     active=links._append_local(session,scope_id,source_id=source,target_id=target,state='active',expected_link_revision=release['link_revision'],expected_source_revision=source_version,expected_target_revision=version,identity_digest=identity,reason=reason,operation_id=internal(['activate',source]))
     rebound.append(dict(source_id=source,target_id=target,previous_link_revision=head['revision'],link_revision=active['link_revision']))
    fresh=links._component(scope_id,target)
    expected={m['assertion_id']:(version if m['assertion_id']==target else m['current_revision']) for m in component['members']}
    if fresh['canonical_id']!=target or {m['assertion_id']:m['current_revision'] for m in fresh['members']}!=expected:fail('COALESCENCE_CANDIDATE_INTEGRITY','Complete knowledge component changed during candidate rebinding.')
    result=dict(schema='seraph.coalescence-candidate/1',scope_id=scope_id,request=payload,assertion_id=target,revision=version,from_revision=plan['from_revision'],submission_digest=submission_digest,submission_inputs=inputs,registration_operation_id=register_id,contribution_ids=children,history_retained=True,candidate_created=True,identity_rebinding_required=False,identity_rebinding=rebound,canonical_routing_adopted=False,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)
    if len(encode(result).encode())>262144:fail('COALESCENCE_CANDIDATE_LIMIT','Complete candidate receipt exceeds its byte budget.')
    self.store._event(scope_id,'assertion',target,version,'assertion.coalescence_candidate',operation_id)
    return result
   return self.store._command(session,scope_id,'accept',operation_id,KIND,payload,action)
