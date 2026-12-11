"""Native creation linkage from a saved report to its adjudication task."""
from .core import digest,fail
from .models import strict_json
from .verification_report_binding import inspect as report_proof

SCHEMA='seraph.verification-followup-binding/1'
KIND='verification.followup_bind'
FIELDS=('id','scope_id','kind','dedupe_key','input_digest','payload','input_versions')
def key(parent):return f"verification-followup-binding:{parent['id']}:{parent['fencing_token']}"
def request(parent,child):
 return dict(parent_job_id=parent['id'],parent_fencing_token=parent['fencing_token'],parent_input_digest=parent['input_digest'],child={k:child[k] for k in FIELDS})
def bind(store,session,scope,parent,child):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Bind a followup during native report completion.')
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 operation=key(parent)
 if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,session.principal_id,operation)).fetchone():fail('MAPPING_INTEGRITY','Occupied followup binding cannot be adopted.')
 value=request(parent,child)
 return store._command(session,scope,'work',operation,KIND,value,lambda:dict(schema=SCHEMA,request=value))
def inspect(store,scope,parent,child):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Inspect followup in an authorized snapshot.')
 if report_proof(store,scope,parent) is None:return None
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 row=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,parent['lease_owner'],key(parent))).fetchone()
 if row is None:return None
 try:
  if len(row['result_json'].encode())>327680:raise ValueError()
  value=strict_json(row['result_json']);expected=request(parent,child);result=parent['result'];s=result['submission']
  p={**parent['payload'],'report_job_id':parent['id'],'proposal':s,'reporter_id':parent['lease_owner']}
  valid=(value==dict(schema=SCHEMA,request=expected)
    and row['input_digest']==digest(dict(kind=KIND,scope_id=scope,payload=expected))
    and result['applied'] is False and result['adjudication_job_id']==child['id']
    and child['scope_id']==scope and child['kind']=='knowledge.adjudicate'
    and child['payload']==p and child['dedupe_key']==f"adjudicate:{parent['id']}:{digest(s)}")
 except (ValueError,TypeError,KeyError,RecursionError):valid=False
 if not valid:fail('MAPPING_INTEGRITY','Followup differs from its native creation binding.')
 return dict(parent_job_id=parent['id'],adjudication_job_id=child['id'],creation_link_verified=True,current_inputs_checked=False,adjudication_completed=False)
