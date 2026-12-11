"""Append-only refresh/pause lifecycle on one immutable adoption identity."""
from .core import digest,encode,fail,text,revision
from .privacy import credential_like
from .split_preparation_checkpoint import receipt_ledger_intact
from .coalescence_read_proof import actor
from .coalescence_adoption_state_schema import verify_schema
from .coalescence_candidate_inspection import CoalescenceCandidateInspection
from .coalescence_candidate_semantics import CoalescenceCandidateSemantics

KIND='assertion.coalescence_adoption_state'
SCHEMA='seraph.coalescence-adoption-lifecycle/1'
MAX_HISTORY=1000
MAX_HISTORY_BYTES=8*1024*1024


def request(row):
 return dict(adoption_id=row['adoption_id'],expected_revision=row['revision']-1,state=row['state'],semantic_digest=row['semantic_digest'],reason=row['reason'],confirm_state=True)

def result(row,validation):
 return dict(schema=SCHEMA,adoption_id=row['adoption_id'],scope_id=row['scope_id'],revision=row['revision'],state=row['state'],semantic_digest=row['semantic_digest'],request=request(row),semantic_validation=validation,created_at=row['created_at'],history_retained=True,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False)


def effective(store,session,scope,adoption,*,_read_proof=None):
 if not store.db.in_transaction or store._transaction_token is None:fail('COALESCENCE_ADOPTION_CONTEXT','Read adoption lifecycle in an owning managed snapshot.')
 principal=actor(store,session,scope,_read_proof);store._authorize(session,scope,'read',_fresh=True);verify_schema(store);key=adoption['id']
 if _read_proof is not None and _read_proof.adoption!=key:fail('COALESCENCE_READ_CONTEXT','Read proof belongs to another adoption.')
 head=store.db.execute('SELECT * FROM coalescence_adoption_state_heads WHERE adoption_id=?',(key,)).fetchone()
 stubs=store.db.execute('SELECT revision,length(CAST(reason AS BLOB)),length(CAST(operation_id AS BLOB)) FROM coalescence_adoption_states WHERE adoption_id=? ORDER BY revision LIMIT ?',(key,MAX_HISTORY+1)).fetchall()
 if len(stubs)>MAX_HISTORY or any(r[1]>8000 or r[2]>200 for r in stubs):fail('COALESCENCE_ADOPTION_HISTORY_LIMIT','Complete adoption lifecycle exceeds its metadata budget.')
 if head is None:
  if stubs:fail('COALESCENCE_ADOPTION_UNPROVEN','Retained adoption lifecycle has no head.')
  return dict(revision=0,state='active',semantic_digest=adoption['request']['semantic_digest'],history_count=0)
 if head['scope_id']!=scope or head['revision']!=len(stubs) or not stubs:fail('COALESCENCE_ADOPTION_UNPROVEN','Adoption lifecycle head differs from complete history.')
 rows=store.db.execute('SELECT * FROM coalescence_adoption_states WHERE adoption_id=? ORDER BY revision',(key,)).fetchall();used=0;inspector=CoalescenceCandidateInspection(store)
 for expected,row in enumerate(rows,1):
  if type(row['reason']) is not str or type(row['operation_id']) is not str or row['revision']!=expected or row['scope_id']!=scope or row['workspace_id']!=principal['workspace_id'] or row['principal_id']!=principal['id']:fail('COALESCENCE_ADOPTION_UNPROVEN','Adoption lifecycle context or sequence differs.')
  args=(row['workspace_id'],row['principal_id'],row['operation_id']);size=store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
  if size is None or size[0]>262144:fail('COALESCENCE_ADOPTION_UNPROVEN','Complete native adoption lifecycle receipt is required.')
  used+=size[0]+len(row['reason'].encode())+len(row['operation_id'].encode())
  if used>MAX_HISTORY_BYTES:fail('COALESCENCE_ADOPTION_HISTORY_LIMIT','Complete adoption lifecycle exceeds its byte budget.')
  fingerprint,value=inspector._operation(*args)
  try:
   validation=value['semantic_validation']
   if row['state']=='active':
    unsealed=dict(validation);sealed=unsealed.pop('semantic_digest')
    if sealed!=row['semantic_digest'] or digest(unsealed)!=sealed or validation['scope_id']!=scope or validation['operation_id']!=adoption['request']['candidate_operation_id'] or validation['assertion_id']!=adoption['canonical_id'] or validation['revision']!=adoption['canonical_revision']:raise ValueError()
   elif row['state']!='paused' or validation is not None or row['semantic_digest'] is not None:raise ValueError()
   if fingerprint!=digest(dict(kind=KIND,scope_id=scope,payload=request(row))) or value!=result(row,validation):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError):fail('COALESCENCE_ADOPTION_UNPROVEN','Native adoption lifecycle differs from its complete receipt.')
 last=rows[-1]
 return dict(revision=last['revision'],state=last['state'],semantic_digest=last['semantic_digest'],history_count=len(rows))


class CoalescenceAdoptionStates:
 def __init__(self,store):self.store=store
 def set(self,session,scope_id,*,adoption_id,expected_revision,state,reason,operation_id,semantic_digest=None,confirm_state=False):
  if confirm_state is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Confirm updating the existing adoption lifecycle, not creating another adoption.')
  key=text(adoption_id,'adoption_id');expected=revision(expected_revision,zero=True);reason=text(reason,'reason',2000)
  if key!=adoption_id or expected>=2**63 or state not in ('active','paused') or (state=='paused' and semantic_digest is not None):fail('INPUT_INVALID','Use exact adoption identity, lifecycle baseline and state.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in adoption lifecycle reasons.')
  payload=dict(adoption_id=key,expected_revision=expected,state=state,semantic_digest=semantic_digest,reason=reason,confirm_state=True)
  with self.store.transaction():
   principal=self.store._admin(session);verify_schema(self.store)
   if not receipt_ledger_intact(self.store):fail('COALESCENCE_ADOPTION_UNPROVEN','Immutable lifecycle receipts are required before command replay.')
   for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if state=='active':self.store._authorize(session,scope_id,'work',_fresh=True)
   def action():
    from .coalescence_adoptions import CoalescenceAdoptions
    adoption=CoalescenceAdoptions(self.store)._native(session,scope_id,key);current=effective(self.store,session,scope_id,adoption)
    if current['revision']!=expected:fail('REVISION_CONFLICT','Adoption lifecycle changed before submission.')
    validation=CoalescenceCandidateSemantics(self.store).recheck(session,scope_id,operation_id=adoption['request']['candidate_operation_id'],expected_digest=semantic_digest) if state=='active' else None
    if current['state']==state and current['semantic_digest']==semantic_digest:fail('COALESCENCE_ADOPTION_UNCHANGED','The existing adoption already has this exact lifecycle state.')
    row=dict(adoption_id=key,scope_id=scope_id,revision=expected+1,state=state,semantic_digest=semantic_digest,workspace_id=principal['workspace_id'],principal_id=session.principal_id,operation_id=operation_id,reason=reason,created_at=float(self.store.clock()))
    self.store.db.execute('INSERT INTO coalescence_adoption_states VALUES (?,?,?,?,?,?,?,?,?,?)',tuple(row.values()))
    if expected:self.store.db.execute('UPDATE coalescence_adoption_state_heads SET revision=? WHERE adoption_id=? AND scope_id=?',(expected+1,key,scope_id))
    else:self.store.db.execute('INSERT INTO coalescence_adoption_state_heads VALUES (?,?,?)',(key,scope_id,1))
    self.store._event(scope_id,'coalescence_adoption',key,expected+1,'assertion.coalescence_adoption_state',operation_id)
    return result(row,validation)
   return self.store._command(session,scope_id,'accept',operation_id,KIND,payload,action)
 def get(self,session,scope_id,*,adoption_id):
  key=text(adoption_id,'adoption_id')
  if key!=adoption_id:fail('INPUT_INVALID','Use the exact adoption ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_ADOPTION_CONTEXT','Use an independent read-only lifecycle inspection.')
   from .coalescence_adoptions import CoalescenceAdoptions
   adoption=CoalescenceAdoptions(self.store)._native(session,scope_id,key)
   return dict(adoption_id=key,scope_id=scope_id,**effective(self.store,session,scope_id,adoption),current_inputs_checked=False,read_only=True)
