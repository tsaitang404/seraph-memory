"""Native task assessment attribution; names and reporter-declared model metadata are not proof."""
import json
from .core import digest,encode,fail


def _operation(actor,assessment):
    return 'automatic-review-binding:'+digest([actor,assessment])


def bind(store,session,scope,job,review,submission):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('REVIEW_BINDING_CONTEXT','Bind an automatic assessment inside its native completion.')
    store._authorize(session,scope,'accept')
    payload=job['payload']
    if review['status']!='verified' or 'endpoint_review_digest' not in payload:return None  # Never backfill old task authority.
    operation=f"verification:{job['id']}:{job['fencing_token']}"
    rows=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND operation_id=? LIMIT 2',
        (scope,payload['assertion_id'],operation)).fetchall()
    row=rows[0] if len(rows)==1 else None
    if not row or row['operation_id']!=operation or row['principal_id']!=session.principal_id:
        fail('MAPPING_INTEGRITY','Automatic assessment differs from its native task.')
    request=dict(assertion_id=row['assertion_id'],assertion_revision=row['assertion_revision'],review_revision=row['revision'],
        assessment_operation_id=operation,review_digest=digest(dict(row)),job_id=job['id'],fencing_token=job['fencing_token'],
        task_input_digest=job['input_digest'],endpoint_review_digest=payload['endpoint_review_digest'],submission_digest=digest(submission))
    key=_operation(session.principal_id,operation)
    workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
    if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
        (workspace,session.principal_id,key)).fetchone():fail('MAPPING_INTEGRITY','An occupied automatic assessment binding cannot be adopted.')
    return store._command(session,scope,'accept',key,'review.automatic_task_bind',request,
        lambda:dict(schema='seraph.automatic-review-binding/1',scope_id=scope,request=request))


def inspect(store,scope,row):
    """Internal authorized snapshot only. Missing bindings remain explicitly unmanaged."""
    if not store.db.in_transaction or store._transaction_token is None:
        fail('REVIEW_BINDING_CONTEXT','Inspect automatic assessment in its managed snapshot.')
    from .split_preparation_checkpoint import receipt_ledger_intact
    if not receipt_ledger_intact(store):fail('MAPPING_INTEGRITY','Automatic assessment requires the native receipt ledger.')
    workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
    native=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
        (workspace,row['principal_id'],_operation(row['principal_id'],row['operation_id']))).fetchone()
    if native is None:return None
    try:
        if len(native['result_json'].encode())>16384:raise ValueError('Binding budget')
        value=json.loads(native['result_json']);p=value['request']
        valid=(value['schema']=='seraph.automatic-review-binding/1' and value['scope_id']==scope
            and native['input_digest']==digest(dict(kind='review.automatic_task_bind',scope_id=scope,payload=p))
            and p['assertion_id']==row['assertion_id'] and p['assertion_revision']==row['assertion_revision']
            and p['review_revision']==row['revision'] and p['review_digest']==digest(dict(row))
            and p['assessment_operation_id']==row['operation_id'])
        job=store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND id=?',(scope,p['job_id'])).fetchone()
        if not job or job['state']!='succeeded' or job['kind'] not in ('knowledge.verify','knowledge.adjudicate'):
            raise ValueError('Incomplete native task')
        if len(job['result_json'].encode())>262144 or len(job['payload_json'].encode())>262144:raise ValueError('Task budget')
        payload=json.loads(job['payload_json']);result=json.loads(job['result_json']);submission=result['submission'];review=result['review']
        assessment=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (workspace,row['principal_id'],row['operation_id'])).fetchone()
        assessment_payload=dict(assertion_id=row['assertion_id'],assertion_revision=row['assertion_revision'],
            expected_review_revision=payload['review_revision'],status=row['status'],confidence=submission['confidence'],
            evidence=json.loads(row['evidence_json']),reason=row['reason'])
        valid=valid and bool(assessment and assessment['input_digest']==digest(dict(kind='knowledge.assess',scope_id=scope,payload=assessment_payload))
            and json.loads(assessment['result_json'])==review
            and row['operation_id']==f"verification:{job['id']}:{job['fencing_token']}"
            and job['lease_owner']==row['principal_id'] and job['fencing_token']==p['fencing_token']
            and job['input_digest']==p['task_input_digest']
            and payload['endpoint_review_digest']==p['endpoint_review_digest']
            and payload['assertion_id']==row['assertion_id'] and payload['assertion_revision']==row['assertion_revision']
            and result['applied'] is True and result['reporter_id']==row['principal_id']
            and submission['apply_assessment'] is True and digest(submission)==p['submission_digest']==job['completion_digest']
            and submission['confidence']==row['confidence'] and encode(submission['evidence'])==row['evidence_json']
            and submission['reason']==row['reason'] and ('needs_review' if submission['outcome']=='uncertain' else submission['outcome'])==row['status']
            and review['assertion_id']==row['assertion_id'] and review['assertion_revision']==row['assertion_revision']
            and type(review['review_revision']) is int and review['review_revision']>=row['revision']
            and review['status']==row['status'] and review['confidence']==row['confidence'])
    except (KeyError,ValueError,TypeError,RecursionError):valid=False
    if not valid:fail('MAPPING_INTEGRITY','Automatic assessment binding differs from native assessment/completion receipts.')
    return dict(job_id=p['job_id'],review_revision=row['revision'],endpoint_review_digest=p['endpoint_review_digest'])
