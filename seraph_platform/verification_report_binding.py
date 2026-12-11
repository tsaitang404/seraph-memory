"""Native immutable attribution of a report to its exact task generation.

A binding proves the recorded completion, not model execution or factual truth.
Legacy completions remain unbound; inspection never backfills authority.
"""
from .core import digest,fail
from .models import strict_json

SCHEMA='seraph.verification-report-binding/1'
KIND='verification.report_bind'

def operation(job):return f"verification-report-binding:{job['id']}:{job['fencing_token']}"

def request(scope,job,result):
 return dict(scope_id=scope,job_id=job['id'],kind=job['kind'],fencing_token=job['fencing_token'],
             input_digest=job['input_digest'],payload_digest=digest(job['payload']),
             input_versions_digest=digest(job['input_versions']),result_digest=digest(result),
             submission_digest=digest(result['submission']))

def bind(store,session,scope,job,result):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Bind a report in its native completion transaction.')
 store._authorize(session,scope,'work')
 if job['kind'] not in ('knowledge.verify','knowledge.adjudicate') or job['lease_owner']!=session.principal_id:fail('MAPPING_INTEGRITY','Report binding requires the original native task owner.')
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 key=operation(job)
 if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,session.principal_id,key)).fetchone():fail('MAPPING_INTEGRITY','An occupied report binding cannot be adopted.')
 value=request(scope,job,result)
 return store._command(session,scope,'work',key,KIND,value,lambda:dict(schema=SCHEMA,request=value))

def inspect(store,scope,job):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Inspect report bindings inside an authorized snapshot.')
 if job['state']!='succeeded':return None
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 row=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,job['lease_owner'],operation(job))).fetchone()
 if row is None:return None
 from .split_preparation_checkpoint import receipt_ledger_intact
 if not receipt_ledger_intact(store):fail('MAPPING_INTEGRITY','Report binding requires its immutable native receipt ledger.')
 try:
  if len(row['result_json'].encode())>16384:raise ValueError()
  value=strict_json(row['result_json']);expected=request(scope,job,job['result'])
  valid=(value==dict(schema=SCHEMA,request=expected)
         and row['input_digest']==digest(dict(kind=KIND,scope_id=scope,payload=expected))
         and job['completion_digest']==expected['submission_digest']
         and job['result']['reporter_id']==job['lease_owner'])
 except (ValueError,TypeError,KeyError,RecursionError):valid=False
 if not valid:fail('MAPPING_INTEGRITY','Report binding differs from its original task completion.')
 return dict(schema=SCHEMA,job_id=job['id'],fencing_token=job['fencing_token'],reporter_id=job['lease_owner'],completion_verified=True,factual_truth_proven=False)
