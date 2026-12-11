"""Read exact immutable resumption receipts; never infer an old report was applied."""
import hashlib
from pathlib import Path
from .core import fail,digest,encode
from .models import strict_json


def verify_schema(store):
 sql=Path(__file__).with_name('migration_v78.sql').read_text()
 for definition in sql.split('CREATE INDEX ')[1:]:
  expected='CREATE INDEX '+definition.split(';',1)[0].strip()
  name=definition.split(' ',1)[0]
  row=store.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?",(name,)).fetchone()
  if not row or row[0]!=expected:fail('SCHEMA_VERSION','Resumption lookup index is missing or incompatible.')


def resumptions(store,scope,job):
 if not store.db.in_transaction or store._transaction_token is None:fail('RESUME_PROOF_CONTEXT','Inspect resumption receipts in an authorized native snapshot.')
 events=store.db.execute("SELECT aggregate_revision,operation_id FROM outbox INDEXED BY verification_resumption_events WHERE scope_id=? AND aggregate_type='verification' AND aggregate_id=? AND event_type='verification.resumed' ORDER BY aggregate_revision LIMIT 101",(scope,job['id'])).fetchall()
 if not events:return []
 from .verification_resume import bound_task
 if not bound_task(job):fail('MAPPING_INTEGRITY','Unbound tasks cannot prove original resumption effects.')
 if len(events)>100:fail('MAPPING_INTEGRITY','Resumption history exceeds the native bounded attempt budget.')
 from .split_preparation_checkpoint import receipt_ledger_intact
 if not receipt_ledger_intact(store):fail('MAPPING_INTEGRITY','Original resumption receipt guards are unavailable.')
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 proofs=[];seen=set()
 for event in events:
  if event['aggregate_revision'] in seen:fail('MAPPING_INTEGRITY','Ambiguous native resumption generation.')
  seen.add(event['aggregate_revision'])
  rows=store.db.execute("""SELECT input_digest,result_json FROM operations INDEXED BY verification_resumption_receipts WHERE workspace_id=? AND operation_id=?
   AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.schema') END='seraph.verification-resume/1'
   AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.job_id') END=?
   AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.fencing_token') END=? LIMIT 2""",(workspace,event['operation_id'],job['id'],event['aggregate_revision'])).fetchall()
  if len(rows)!=1:fail('MAPPING_INTEGRITY','Original resumption receipt is missing or ambiguous.')
  row=rows[0]
  try:
   if len(row['result_json'].encode())>16384:raise ValueError('Receipt budget')
   value=strict_json(row['result_json'])
   args=dict(job_id=job['id'],expected_fencing_token=value['previous_fencing_token'],expected_input_digest=value['input_digest'],
    reason=value['reason'],operation_id=event['operation_id'],additional_attempts=value['max_attempts']-value['previous_max_attempts'],confirm_resume=True)
   from .tool_outputs import validate
   validate('verification_resume',value,arguments=args)
   payload={k:v for k,v in args.items() if k!='operation_id'}
   valid=(row['input_digest']==digest(dict(kind='verification.resume',scope_id=scope,payload=payload))
    and value['job_id']==job['id'] and value['kind']==job['kind'] and value['input_digest']==job['input_digest']
    and value['fencing_token']==event['aggregate_revision'] and value['fencing_token']<=job['fencing_token']
    and value['max_attempts']<=job['max_attempts'] and value['attempts']<=job['attempts'])
  except (ValueError,TypeError,KeyError,RecursionError):valid=False
  if not valid:fail('MAPPING_INTEGRITY','Resumption history differs from its exact native command.')
  proofs.append(dict(schema='seraph.resumed-verification-generation/1',job_id=job['id'],scope_id=scope,kind=job['kind'],input_digest=job['input_digest'],
   previous_fencing_token=value['previous_fencing_token'],fencing_token=value['fencing_token'],attempts=value['attempts'],previous_max_attempts=value['previous_max_attempts'],max_attempts=value['max_attempts'],
   receipt_sha256=hashlib.sha256(encode(value).encode()).hexdigest(),native_receipt_checked=True,previous_generation_applied=False,read_only=True))
 return proofs
