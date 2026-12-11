"""Bounded native candidate audit, never routing or L3 authorization."""
from .core import digest,encode,fail,text
from .coalescence_read_proof import actor
from .models import strict_json
from .split_preparation_checkpoint import receipt_ledger_intact
from .assertion_coalescence_candidates import KIND
from .assertion_identity_links import AssertionIdentityLinks
from .assertion_coalescence import AssertionCoalescence
from .evidence_coalescence import KIND as REGISTER_KIND,SCHEMA as REGISTER_SCHEMA
from .evidence_inheritance import _Reader

MAX_BYTES=262144


def invalid():fail('COALESCENCE_CANDIDATE_UNPROVEN','Complete exact native candidate receipt and registration are required.')


class CoalescenceCandidateInspection:
 def __init__(self,store):self.store=store
 def _operation(self,workspace,principal,operation):
  args=(workspace,principal,operation);row=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  if row is None:fail('NOT_FOUND','Candidate operation is unavailable for this actor.')
  if row[0]>MAX_BYTES:fail('COALESCENCE_CANDIDATE_LIMIT','Complete candidate receipt exceeds its byte budget.')
  row=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  try:value=strict_json(row['result_json'])
  except (ValueError,TypeError,RecursionError,UnicodeError):invalid()
  return row['input_digest'],value
 def inspect(self,session,scope_id,*,operation_id):
  exact=text(operation_id,'operation_id')
  if exact!=operation_id:fail('INPUT_INVALID','Use the exact candidate operation ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_CANDIDATE_CONTEXT','Use an independent read-only candidate audit.')
   return self._inspect_in_snapshot(session,scope_id,exact)
 def _inspect_in_snapshot(self,session,scope_id,exact,*,_read_proof=None):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_CANDIDATE_CONTEXT','Inspect inside an owning managed snapshot.')
  principal=actor(self.store,session,scope_id,_read_proof);self.store._authorize(session,scope_id,'read',_fresh=True)
  if not receipt_ledger_intact(self.store):fail('COALESCENCE_CANDIDATE_INTEGRITY','Immutable native receipt history is required.')
  fingerprint,value=self._operation(principal['workspace_id'],principal['id'],exact)
  try:
   keys={'schema','scope_id','request','assertion_id','revision','from_revision','submission_digest','submission_inputs','registration_operation_id','contribution_ids','history_retained','candidate_created','identity_rebinding_required','identity_rebinding','canonical_routing_adopted','knowledge_accepted','confidence_transferred','acceptance_transferred','independent_support_created'}
   if type(value) is not dict or set(value)!=keys or value['schema']!='seraph.coalescence-candidate/1' or value['scope_id']!=scope_id:invalid()
   for field in ('history_retained','candidate_created'):
    if value[field] is not True:invalid()
   for field in ('identity_rebinding_required','canonical_routing_adopted','knowledge_accepted','confidence_transferred','acceptance_transferred','independent_support_created'):
    if value[field] is not False:invalid()
   request=value['request'];inputs=value['submission_inputs'];plan=inputs['registration_plan']
   fields={'assertion_id','preparation_operation_id','assessment_job_id','decision_source_id','decision_source_revision','submission_digest','reason','confirm_candidate'}
   if type(request) is not dict or set(request)!=fields or request['confirm_candidate'] is not True or fingerprint!=digest(dict(kind=KIND,scope_id=scope_id,payload=request)):invalid()
   unsealed=dict(inputs);sealed=unsealed.pop('input_digest')
   if sealed!=digest(unsealed) or sealed!=value['submission_digest'] or sealed!=request['submission_digest'] or inputs['scope_id']!=scope_id or inputs['principal_id']!=principal['id']:invalid()
   for field in ('preparation_operation_id','assessment_job_id','decision_source_id','decision_source_revision'):
    if inputs[field]!=request[field]:invalid()
   unsealed=dict(plan);sealed=unsealed.pop('input_digest')
   if sealed!=digest(unsealed) or plan['scope_id']!=scope_id or plan['target_assertion_id']!=value['assertion_id'] or plan['to_revision']!=value['revision'] or plan['from_revision']!=value['from_revision']:invalid()
   children=value['contribution_ids'];groups=plan['registrations']
   if type(children) is not list or not 1<=len(children)<=1000 or len(children)!=len(groups) or any(type(k) is not str for k in children) or len(set(children))!=len(children):invalid()
   internal=lambda slot:'cc:'+digest([principal['workspace_id'],principal['id'],scope_id,exact,slot])
   if value['registration_operation_id']!=internal('register'):invalid()
   registration={k:plan[k] for k in ('scope_id','target_assertion_id','from_revision','to_revision','child_body_digest','members')}
   registration.update(preparation_digest=inputs['preparation_digest'],decision_digest=inputs['decision_digest'],assessment_digest=inputs['assessment_digest'],registrations=[dict(g,contribution_id=k) for g,k in zip(groups,children)],reason=request['reason'])
   expected=dict(schema=REGISTER_SCHEMA,scope_id=scope_id,request=registration,history_retained=True,knowledge_accepted=False,independent_support_created=False)
   key,record=self._operation(principal['workspace_id'],principal['id'],value['registration_operation_id'])
   if key!=digest(dict(kind=REGISTER_KIND,scope_id=scope_id,payload=registration)) or record!=expected:invalid()
   reader=_Reader(self.store,scope_id);active=True
   for ordinal,(child,group) in enumerate(zip(children,groups)):
    if child!='ec:'+digest(dict(workspace=principal['workspace_id'],principal=principal['id'],operation=internal(ordinal))):invalid()
    state=reader.state(child)
    if state['roots']!=group['root_ids'] or not state['attribution_known']:invalid()
    active &= state['active_roots']==group['root_ids']
   if digest(reader.body(value['assertion_id'],value['revision']))!=plan['child_body_digest']:invalid()
  except (ValueError,TypeError,KeyError,RecursionError,OverflowError):invalid()
  # Current usage eligibility is separate from immutable history. Any stale
  # component is rejected by the ordinary complete-component contract.
  component=AssertionIdentityLinks(self.store)._component(scope_id,value['assertion_id'])
  expected={m['assertion_id']:(value['revision'] if m['assertion_id']==value['assertion_id'] else m['assertion_revision']) for m in plan['members']}
  current={m['assertion_id']:m['current_revision'] for m in component['members']}
  if current!=expected:fail('COALESCENCE_CANDIDATE_STALE','Current component differs from the retained candidate membership.')
  fresh=AssertionCoalescence(self.store)._evidence_plan(session,scope_id,value['assertion_id'],_read_proof=_read_proof);blockers=list(fresh['blockers'])
  if not active:blockers.append('CANDIDATE_ORIGINAL_SUPPORT_CHANGED')
  from .coalescence_extension_inventory import ExtensionInventory
  appended=ExtensionInventory(self.store).load(session,scope_id,value['assertion_id'],value['revision'])
  rows=self.store.db.execute('SELECT id FROM evidence_contributions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY id LIMIT 1001',(scope_id,value['assertion_id'],value['revision'])).fetchall()
  edges=self.store.db.execute('SELECT source_id,source_revision FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision LIMIT 1001',(scope_id,value['assertion_id'],value['revision'])).fetchall()
  if len(rows)>1000 or len(edges)>1000:fail('COALESCENCE_CANDIDATE_LIMIT','Complete current candidate evidence exceeds its audit budget.')
  if [r[0] for r in rows]!=sorted(children+[e['contribution_id'] for e in appended]) or [tuple(r) for r in edges]!=sorted([(g['source_id'],g['source_revision']) for g in groups]+[(e['source_id'],e['source_revision']) for e in appended]):blockers.append('CANDIDATE_SUPPORT_INVENTORY_CHANGED')
  from .identity_fact_retention import routing_checkpoint
  semantic_component={k:v for k,v in component.items() if k!='input_digest'}
  semantic_component['knowledge_snapshot_digest']=routing_checkpoint(self.store,scope_id,sorted(current))
  result=dict(schema='seraph.coalescence-candidate-inspection/2',scope_id=scope_id,operation_id=exact,assertion_id=value['assertion_id'],revision=value['revision'],native_candidate_verified=True,all_original_support_active=bool(active),current_blockers=sorted(set(blockers)),current_component_digest=digest(semantic_component),derived_vector_cache_excluded=True,submission_digest=value['submission_digest'],review_revalidation_required=True,canonical_routing_authorized=False,knowledge_accepted=False,read_only=True)
  if appended:result.update(schema='seraph.coalescence-candidate-inspection/3',approved_extensions=appended,extension_inventory_digest=digest(appended))
  return {**result,'inspection_digest':digest(result)}
