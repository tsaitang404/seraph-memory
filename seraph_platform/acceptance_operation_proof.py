"""Read-only proof of the current stored L3 acceptance operation.

Proves an immutable command result, not present source eligibility or truth.
"""
from .core import digest,fail
from .models import strict_json

MAX_REVISION_CANDIDATES=1000

def inspect(store,scope,assertion_id):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Inspect acceptance in an authorized native snapshot.')
 assertion=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion_id)).fetchone()
 if not assertion:fail('NOT_FOUND','Assertion is unavailable in this scope.')
 head=store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,assertion_id)).fetchone()
 history=store.db.execute('SELECT assertion_id,scope_id,revision,accepted_revision,status,CASE WHEN length(CAST(reason AS BLOB))<=8192 THEN reason END reason,length(CAST(reason AS BLOB)) reason_bytes,principal_id,operation_id,recorded_at FROM acceptance_history WHERE scope_id=? AND assertion_id=? ORDER BY revision DESC LIMIT 1',(scope,assertion_id)).fetchone()
 base=dict(proof_state='not_recorded',acceptance_revision=None,accepted_assertion_revision=None,status=None,current_assertion_revision=assertion[0],accepted_version_is_current=False,acceptance_operation_verified=False,effective_acceptance_checked=False,factual_truth_proven=False)
 if head is None:
  if history is not None:fail('MAPPING_INTEGRITY','Acceptance head is missing from its recorded history.')
  return base
 if history is None or any(head[k]!=history[k] for k in ('assertion_id','scope_id','revision','accepted_revision','status')):fail('MAPPING_INTEGRITY','Acceptance head differs from its latest history.')
 if history['reason_bytes']>8192:fail('ACCEPTANCE_INPUT_LIMIT','Acceptance reason exceeds the proof budget.')
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 receipt=store.db.execute('SELECT input_digest,CASE WHEN length(CAST(result_json AS BLOB))<=4096 THEN result_json END result_json,length(CAST(result_json AS BLOB)) result_bytes FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,history['principal_id'],history['operation_id'])).fetchone()
 if receipt is None:base['proof_state']='unbound';return base
 if receipt['result_bytes']>4096:fail('ACCEPTANCE_INPUT_LIMIT','Acceptance receipt exceeds its proof budget.')
 from .split_preparation_checkpoint import receipt_ledger_intact
 if not receipt_ledger_intact(store):fail('MAPPING_INTEGRITY','Acceptance proof requires its native immutable receipt ledger.')
 first=head['accepted_revision'];last=assertion[0]
 if type(first) is not int or first<1 or first>last:fail('MAPPING_INTEGRITY','Acceptance target is not an existing assertion version.')
 if last-first+1>MAX_REVISION_CANDIDATES:fail('ACCEPTANCE_INPUT_LIMIT','Original acceptance input exceeds the bounded revision proof window.')
 try:
  if len(receipt['result_json'].encode())>4096:raise ValueError()
  expected=dict(assertion_id=assertion_id,accepted_revision=first,acceptance_revision=head['revision'],status=head['status'])
  if strict_json(receipt['result_json'])!=expected:raise ValueError()
  # Historical acceptance rows retain the selected version, but old command
  # receipts store only the request hash, not expected_assertion_revision.
  # Reconstruct this one missing bounded integer; never infer it from today.
  payload=dict(assertion_id=assertion_id,assertion_revision=first,expected_acceptance_revision=head['revision']-1,reason=history['reason'],status=head['status'])
  matches=[rev for rev in range(first,last+1) if digest(dict(kind='assertion.accept',scope_id=scope,payload=dict(payload,expected_assertion_revision=rev)))==receipt['input_digest']]
  if len(matches)!=1:raise ValueError()
 except (KeyError,ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Acceptance history differs from its native command receipt.')
 return dict(base,proof_state='verified',acceptance_revision=head['revision'],accepted_assertion_revision=first,status=head['status'],accepted_version_is_current=first==last,acceptance_operation_verified=True)
