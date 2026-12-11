"""Pause only provably task-derived confidence; retain manual decisions and native history."""
import json
from .core import digest,fail
from .automatic_review_binding import inspect
from .endpoint_review_dependencies import check
from .review import KnowledgeReview
from .automation import AutomationPolicy
from .knowledge_lifecycle import supersede_revision_jobs,withdrawn


def revalidate(store,session,scope,assertion):
    store._authorize(session,scope,'accept');store._authorize(session,scope,'read')
    current=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion)).fetchone()[0]
    accepted=store.db.execute('SELECT accepted_revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,assertion)).fetchone()
    if withdrawn(store,scope,assertion):return dict(items=[],reason='RETRACTED')
    versions={current}
    if accepted:versions.add(accepted['accepted_revision'])
    items=[];policy=AutomationPolicy(store)._read(scope)
    for version in sorted(versions):
        state=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
            (scope,assertion,version)).fetchone()
        if not state:continue
        approvals=check(store,session,scope,assertion,version)
        pending=_held(store,scope,state) if state['status']=='needs_review' and state['confidence'] is None else None
        if pending:
            item=dict(assertion_revision=version,review_revision=state['revision'],confidence=None,fenced_jobs=0)
        else:
            if state['status']!='verified' or approvals['applicable']:continue
            proof=inspect(store,scope,state)
            if proof is None:continue
            item=_append_hold(store,session,scope,assertion,version,state,approvals,proof,permission='accept')
        scheduling=dict(job_id=None,reason='AUTOMATION_DISABLED',scheduling_state='disabled')
        if policy['values']['auto_verify']:
            from .endpoint_review_scheduling import schedule
            scheduling=schedule(store,session,scope,assertion,version,current,item['review_revision'])
        items.append(dict(**item,**scheduling))
    return dict(items=items,original_reviews_retained=True,manual_assessments_changed=False)


def _append_hold(store,session,scope,assertion,version,state,approvals,proof,*,permission,quarantine_operation=None):
    operation='endpoint-review-hold:'+digest([scope,assertion,version,state['revision'],approvals['input_digest']])
    payload=dict(assertion_id=assertion,assertion_revision=version,review_revision=state['revision'],
        automatic_binding=proof,endpoint_review_digest=approvals['input_digest'])
    if quarantine_operation is not None:
        payload.update(pause_cause='MIGRATION_QUARANTINE_REVIEW',quarantine_operation_id=quarantine_operation)
    def effect():
        fenced=supersede_revision_jobs(store,scope,assertion,version)
        rev=KnowledgeReview(store)._write(session,scope,assertion,version,'needs_review',None,
            ('Automatic task assessment paused: migration quarantine requires separate verification.' if quarantine_operation is not None
             else 'Automatic task assessment paused: required endpoint review is inactive.'),[],operation)
        held=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,assertion,rev)).fetchone()
        return dict(assertion_revision=version,review_revision=rev,confidence=None,fenced_jobs=fenced,hold_review_digest=digest(dict(held)),request=payload)
    return store._command(session,scope,permission,operation,'review.endpoint_review_hold',payload,effect)


def pause_for_quarantine(store,session,scope,assertion,version,*,operation_id):
    """Audit preservation inside the existing admin/write quarantine effect; never schedule work."""
    if not store.db.in_transaction or store._transaction_token is None or store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('REVIEW_BINDING_CONTEXT','Preserve automatic assessment attribution in its quarantine write command.')
    store._admin(session)
    for permission in ('read','write'):store._authorize(session,scope,permission)
    state=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
        (scope,assertion,version)).fetchone()
    if not state or state['status']!='verified':return None
    approvals=check(store,session,scope,assertion,version)
    proof=inspect(store,scope,state)
    if proof is None:return None
    return _append_hold(store,session,scope,assertion,version,state,approvals,proof,permission='write',quarantine_operation=operation_id)


def _held(store,scope,row):
    workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
    native=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
        (workspace,row['principal_id'],row['operation_id'])).fetchone()
    if not native:return False
    # Ordinary feedback and manual assessments have different native kinds.
    try:
        if len(native['result_json'].encode())>16384:fail('MAPPING_INTEGRITY','Automatic hold receipt exceeds its budget.')
        value=json.loads(native['result_json'])
        if 'hold_review_digest' not in value:return False
        candidates=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND revision<? ORDER BY revision DESC LIMIT 1',
            (scope,row['assertion_id'],row['assertion_revision'],row['revision'])).fetchone()
        proof=inspect(store,scope,candidates) if candidates else None
        if not proof:raise ValueError('Missing task assessment')
        request=value['request']
        valid=(native['input_digest']==digest(dict(kind='review.endpoint_review_hold',scope_id=scope,payload=request))
            and request['assertion_id']==row['assertion_id'] and request['assertion_revision']==row['assertion_revision']
            and request['review_revision']==candidates['revision'] and request['automatic_binding']==proof
            and row['operation_id']=='endpoint-review-hold:'+digest([scope,row['assertion_id'],row['assertion_revision'],candidates['revision'],request['endpoint_review_digest']])
            and value['hold_review_digest']==digest(dict(row)) and value['review_revision']==row['revision']
            and value['assertion_revision']==row['assertion_revision'] and value['confidence'] is None)
    except (ValueError,KeyError,TypeError,RecursionError):valid=False
    if not valid:fail('MAPPING_INTEGRITY','Automatic review hold differs from its native assessment history.')
    return True
