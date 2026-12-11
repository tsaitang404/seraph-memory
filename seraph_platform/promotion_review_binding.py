"""Native automatic acceptance binds the exact reviewed revision in its transaction."""
from .core import digest,fail
from .models import strict_json

SCHEMA='seraph.promotion-review-binding/1'
KIND='promotion.review_bind'
def operation(aid,revision):return f'promotion-review-binding:{aid}:{revision}'
def request(record,review):
 return dict(scope_id=record['scope_id'],assertion_id=record['assertion_id'],assertion_revision=record['assertion_revision'],acceptance_revision=record['acceptance_revision'],promotion_record_id=record['id'],promotion_record_digest=digest(record),review_revision=review['revision'],review_principal_id=review['principal_id'],review_operation_id=review['operation_id'],review_digest=digest(dict(review)))
def bind(store,session,scope,record,report):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Bind promotion in its native acceptance transaction.')
 store._authorize(session,scope,'accept')
 review=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,record['assertion_id'],report['review_revision'])).fetchone()
 if record['action']!='accepted' or review is None or review['assertion_revision']!=record['assertion_revision'] or review['status']!='verified':fail('MAPPING_INTEGRITY','Promotion lacks its exact verified review revision.')
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0];key=operation(record['assertion_id'],record['acceptance_revision'])
 if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,session.principal_id,key)).fetchone():fail('MAPPING_INTEGRITY','Occupied promotion binding cannot be adopted.')
 payload=request(record,review)
 return store._command(session,scope,'accept',key,KIND,payload,lambda:dict(schema=SCHEMA,request=payload))
def inspect(store,scope,assertion_id):
 from .acceptance_operation_proof import inspect as acceptance_proof
 acceptance=acceptance_proof(store,scope,assertion_id)
 if acceptance['proof_state']!='verified' or acceptance['status']!='accepted':return None
 revision=acceptance['acceptance_revision']
 rows=store.db.execute('SELECT id,scope_id,assertion_id,assertion_revision,acceptance_revision,action,policy_revision,CASE WHEN length(CAST(report_json AS BLOB))<=262144 THEN report_json END report_json,length(CAST(report_json AS BLOB)) report_bytes,created_at FROM promotion_records WHERE scope_id=? AND assertion_id=? AND acceptance_revision=? LIMIT 2',(scope,assertion_id,revision)).fetchall()
 if not rows:return None
 if len(rows)!=1 or rows[0]['report_bytes']>262144:fail('MAPPING_INTEGRITY','Promotion record exceeds its exact bounded format.')
 record=dict(rows[0]);record.pop('report_bytes');history=store.db.execute('SELECT principal_id,operation_id FROM acceptance_history WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,assertion_id,revision)).fetchone()
 workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
 receipt=store.db.execute('SELECT input_digest,CASE WHEN length(CAST(result_json AS BLOB))<=16384 THEN result_json END result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,history['principal_id'],operation(assertion_id,revision))).fetchone()
 if receipt is None:return None
 try:
  if receipt['result_json'] is None:raise ValueError()
  report=strict_json(record['report_json'])
  review=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,assertion_id,report['review_revision'])).fetchone()
  if review is None:raise ValueError()
  payload=request(record,review)
  valid=(strict_json(receipt['result_json'])==dict(schema=SCHEMA,request=payload)
    and receipt['input_digest']==digest(dict(kind=KIND,scope_id=scope,payload=payload))
    and record['action']=='accepted' and record['assertion_revision']==acceptance['accepted_assertion_revision']
    and report['assertion_id']==assertion_id and report['assertion_revision']==record['assertion_revision']
    and report['policy_revision']==record['policy_revision'] and report['enabled'] is True and report['ready'] is True
    and report['reasons']==[] and review['status']=='verified' and review['assertion_revision']==record['assertion_revision']
    and history['operation_id']=='auto-promotion:'+digest([report,'accepted',revision-1]))
  if not valid:raise ValueError()
 except (ValueError,KeyError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Promotion differs from its native reviewed acceptance binding.')
 return dict(assertion_id=assertion_id,assertion_revision=record['assertion_revision'],acceptance_revision=revision,review_revision=review['revision'],review_principal_id=review['principal_id'],review_operation_id=review['operation_id'],promotion_review_binding_verified=True,current_eligibility_checked=False,factual_truth_proven=False)
def for_report(store,scope,job):
 from .verification_assessment_binding import inspect as assessment_proof
 assessment=assessment_proof(store,scope,job)
 if assessment is None:return None
 promotion=inspect(store,scope,assessment['assertion_id'])
 if promotion is None:return None
 if (promotion['assertion_revision']!=assessment['assertion_revision'] or promotion['review_revision']!=assessment['assessment_review_revision'] or promotion['review_principal_id']!=job['lease_owner'] or promotion['review_operation_id']!=f"verification:{job['id']}:{job['fencing_token']}"):return None
 return dict(job_id=job['id'],assertion_id=promotion['assertion_id'],assertion_revision=promotion['assertion_revision'],review_revision=promotion['review_revision'],acceptance_revision=promotion['acceptance_revision'],causal_binding_verified=True,current_eligibility_checked=False,factual_truth_proven=False)
