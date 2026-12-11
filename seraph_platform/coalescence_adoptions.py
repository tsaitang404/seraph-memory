"""Durable native routing intent; current validation is never implied by history."""
from .core import digest,encode,fail,text
from .coalescence_read_proof import actor
from .privacy import credential_like
from .coalescence_adoption_schema import verify_schema
from .coalescence_candidate_semantics import CoalescenceCandidateSemantics
from .coalescence_candidate_inspection import CoalescenceCandidateInspection
from .split_preparation_checkpoint import receipt_ledger_intact

KIND='assertion.coalescence_adopt'
SCHEMA='seraph.coalescence-adoption/1'


class CoalescenceAdoptions:
 def __init__(self,store):self.store=store
 def adopt(self,session,scope_id,*,candidate_operation_id,semantic_digest,reason,operation_id,confirm_adopt=False):
  if confirm_adopt is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm recording routing adoption; this does not accept knowledge into L3.')
  exact=text(candidate_operation_id,'candidate_operation_id');reason=text(reason,'reason',2000)
  if exact!=candidate_operation_id:fail('INPUT_INVALID','Use the exact native candidate operation.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in adoption reasons.')
  payload=dict(candidate_operation_id=exact,semantic_digest=semantic_digest,reason=reason,confirm_adopt=True)
  with self.store.transaction():
   principal=self.store._admin(session)
   for permission in ('read','work','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   verify_schema(self.store)
   def action():
    semantics=CoalescenceCandidateSemantics(self.store).recheck(session,scope_id,operation_id=exact,expected_digest=semantic_digest)
    if self.store.db.execute('SELECT 1 FROM coalescence_adoptions WHERE scope_id=? AND canonical_id=? AND canonical_revision=?',(scope_id,semantics['assertion_id'],semantics['revision'])).fetchone():fail('COALESCENCE_ALREADY_ADOPTED','This exact candidate revision already has an adoption; inspect the existing record.')
    _,candidate=CoalescenceCandidateInspection(self.store)._operation(principal['workspace_id'],session.principal_id,exact)
    members=sorted([dict(assertion_id=m['assertion_id'],assertion_revision=candidate['revision'] if m['assertion_id']==candidate['assertion_id'] else m['assertion_revision']) for m in candidate['submission_inputs']['registration_plan']['members']],key=lambda m:m['assertion_id'])
    key='ca:'+digest([principal['workspace_id'],session.principal_id,operation_id]);now=float(self.store.clock())
    self.store.db.execute('INSERT INTO coalescence_adoptions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,scope_id,candidate['assertion_id'],candidate['revision'],principal['workspace_id'],session.principal_id,operation_id,exact,semantic_digest,len(members),digest(members),reason,now))
    for member in members:self.store.db.execute('INSERT INTO coalescence_adoption_members VALUES (?,?,?,?)',(key,scope_id,member['assertion_id'],member['assertion_revision']))
    self.store._event(scope_id,'coalescence_adoption',key,1,'assertion.coalescence_adopted',operation_id)
    return dict(schema=SCHEMA,id=key,scope_id=scope_id,canonical_id=candidate['assertion_id'],canonical_revision=candidate['revision'],request=payload,members=members,semantic_validation=semantics,created_at=now,routing_intent_recorded=True,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)
   result=self.store._command(session,scope_id,'accept',operation_id,KIND,payload,action)
   self._native(session,scope_id,result['id'])
   return result
 def _native(self,session,scope,key,*,_read_proof=None):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_ADOPTION_CONTEXT','Inspect native adoption inside an owning snapshot.')
  principal=actor(self.store,session,scope,_read_proof)
  if _read_proof is not None and key!=_read_proof.adoption:fail('COALESCENCE_READ_CONTEXT','Read proof belongs to another adoption.')
  self.store._authorize(session,scope,'read',_fresh=True);verify_schema(self.store)
  if not receipt_ledger_intact(self.store):fail('COALESCENCE_ADOPTION_UNPROVEN','Immutable native adoption receipts are required.')
  row=self.store.db.execute('SELECT * FROM coalescence_adoptions WHERE scope_id=? AND id=?',(scope,key)).fetchone()
  if row is None or row['principal_id']!=principal['id'] or row['workspace_id']!=principal['workspace_id']:fail('NOT_FOUND','Native adoption is unavailable for this actor.')
  members=[dict(r) for r in self.store.db.execute('SELECT assertion_id,assertion_revision FROM coalescence_adoption_members WHERE scope_id=? AND adoption_id=? ORDER BY assertion_id LIMIT 101',(scope,key))]
  if len(members)!=row['member_count'] or digest(members)!=row['members_digest']:fail('COALESCENCE_ADOPTION_UNPROVEN','Complete immutable adoption membership is required.')
  inspector=CoalescenceCandidateInspection(self.store);fingerprint,value=inspector._operation(principal['workspace_id'],principal['id'],row['operation_id'])
  try:
   request=dict(candidate_operation_id=row['candidate_operation_id'],semantic_digest=row['semantic_digest'],reason=row['reason'],confirm_adopt=True);validation=value['semantic_validation'];unsealed=dict(validation);sealed=unsealed.pop('semantic_digest')
   expected=dict(schema=SCHEMA,id=key,scope_id=scope,canonical_id=row['canonical_id'],canonical_revision=row['canonical_revision'],request=request,members=members,semantic_validation=validation,created_at=row['created_at'],routing_intent_recorded=True,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)
   if value!=expected or fingerprint!=digest(dict(kind=KIND,scope_id=scope,payload=request)) or sealed!=digest(unsealed) or sealed!=row['semantic_digest'] or validation['operation_id']!=row['candidate_operation_id'] or validation['assertion_id']!=row['canonical_id'] or validation['revision']!=row['canonical_revision']:raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError):fail('COALESCENCE_ADOPTION_UNPROVEN','Native adoption differs from its complete receipt.')
  return value
 def inspect(self,session,scope_id,*,adoption_id):
  exact=text(adoption_id,'adoption_id')
  if exact!=adoption_id:fail('INPUT_INVALID','Use the exact native adoption ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_ADOPTION_CONTEXT','Use an independent read-only adoption inspection.')
   value=self._native(session,scope_id,exact)
   from .coalescence_adoption_states import effective
   lifecycle=effective(self.store,session,scope_id,value)
   if lifecycle['state']!='active':return dict(schema='seraph.coalescence-adoption-state/2',adoption=value,lifecycle=lifecycle,current_inputs_checked=False,inputs_current=None,routing_consumers_enabled=False,l2_retrieval_enabled=False,ingestion_enabled=False,l3_routing_enabled=False,knowledge_accepted=False,read_only=True)
   current=CoalescenceCandidateSemantics(self.store)._check(session,scope_id,value['request']['candidate_operation_id'])
   if current['semantic_digest']!=lifecycle['semantic_digest']:fail('REVISION_CONFLICT','Adoption inputs changed; retain history but do not route from this record.')
   return dict(schema='seraph.coalescence-adoption-state/2',adoption=value,lifecycle=lifecycle,current_inputs_checked=True,inputs_current=True,routing_consumers_enabled=True,l2_retrieval_enabled=True,ingestion_enabled=False,l3_routing_enabled=False,knowledge_accepted=False,read_only=True)
