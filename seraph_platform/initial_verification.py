"""Queue initial checks for native extracted candidates without inventing a score."""
from .core import fail,encode
from .automation import AutomationPolicy
from .review import KnowledgeReview

TRIGGER='initial_extraction_review/v1'


def inputs_current(store,scope,payload):
    if payload.get('trigger')!=TRIGGER:return True
    policy=AutomationPolicy(store)._read(scope)
    if not policy['values']['auto_verify'] or policy['revision']!=payload.get('automation_policy_revision'):return False
    key=payload.get('assertion_id');version=payload.get('assertion_revision');head=payload.get('review_revision')
    if store.db.execute("SELECT 1 FROM acceptances WHERE scope_id=? AND assertion_id=? AND (status!='accepted' OR accepted_revision=?)",(scope,key,version)).fetchone():return False
    if type(head) is not int or head<0:return False
    row=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,key)).fetchone()
    if (row[0] if row else 0)!=head:return False
    selected=store.db.execute('SELECT status FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',(scope,key,version)).fetchone()
    return selected is None or selected[0]=='unassessed'


def enqueue(store,session,scope,assertion):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INITIAL_REVIEW_CONTEXT','Schedule initial review in the authorized dispatcher transaction.')
    for permission in ('read','write'):store._authorize(session,scope,permission)
    policy=AutomationPolicy(store)._read(scope)
    if not policy['values']['auto_verify']:return None
    record=store.get_assertion(session,scope,assertion)
    state=KnowledgeReview(store).get(session,scope,assertion)
    if state['status']!='unassessed':return None
    # Only native extraction claims are eligible for this initial path. This is
    # a work request, not proof that the model or its claimed fact is correct.
    claim=store.db.execute('''SELECT 1 FROM extraction_claims c JOIN jobs j ON j.id=c.job_id AND j.scope_id=c.scope_id
        WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? AND j.kind='knowledge.extract' AND j.state='succeeded' LIMIT 1''',
        (scope,assertion,record['revision'])).fetchone()
    if not claim:return None
    if store.db.execute("SELECT 1 FROM acceptances WHERE scope_id=? AND assertion_id=? AND (status!='accepted' OR accepted_revision=?)",(scope,assertion,record['revision'])).fetchone():return None
    from .privacy import credential_like_json
    from .source_blocks import assertion_blocked
    if credential_like_json(record['body'],encode(record['body'])) or assertion_blocked(store,scope,assertion,record['revision']):return None
    payload=dict(assertion_id=assertion,assertion_revision=record['revision'],review_revision=state['review_revision'],trigger=TRIGGER,automation_policy_revision=policy['revision'])
    versions=[dict(type='assertion',id=assertion,revision=record['revision'])]
    if state['review_revision']:versions.append(dict(type='review',id=assertion,revision=state['review_revision']))
    from .evidence_tasks import enqueue as enqueue_evidence
    return enqueue_evidence(store,scope,kind='knowledge.verify',dedupe_key=f"initial-verify:{assertion}:{record['revision']}:{state['review_revision']}:{policy['revision']}",payload=payload,input_versions=versions)
