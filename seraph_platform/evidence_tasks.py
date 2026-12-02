"""Evidence-scoped generations for new direct jobs; never adopt old task receipts."""
from .core import fail,text

KINDS=('knowledge.embed','knowledge.verify','knowledge.adjudicate')
EVENTS=('evidence.attached','evidence.contribution_withdrawn')


def target_revision(kind,payload):
    if kind not in KINDS or not isinstance(payload,dict):return None
    value=payload.get('assertion_revision')
    if kind=='knowledge.embed' and value is None:value=payload.get('expected_assertion_revision')
    return value if type(value) is int and 0<value<2**63 else None


def epoch(store,scope,assertion,version):
    row=store.db.execute("""SELECT max(sequence) FROM outbox WHERE scope_id=? AND aggregate_id=? AND aggregate_revision=?
        AND aggregate_type='assertion' AND event_type IN ('evidence.attached','evidence.contribution_withdrawn')""",(scope,assertion,version)).fetchone()
    return row[0] or 0


def inputs_current(store,scope,kind,payload):
    if kind not in KINDS or not isinstance(payload,dict) or 'evidence_epoch' not in payload:return True
    version=target_revision(kind,payload);bound=payload['evidence_epoch']
    return (version is not None and isinstance(payload.get('assertion_id'),str) and type(bound) is int and 0<=bound<2**63
            and bound==epoch(store,scope,payload['assertion_id'],version))


def enqueue(store,scope,*,kind,dedupe_key,payload,input_versions):
    if not store.db.in_transaction:raise RuntimeError('Evidence tasks require the enclosing authorized transaction')
    version=target_revision(kind,payload)
    if version is None or not isinstance(payload.get('assertion_id'),str):fail('INPUT_INVALID','An exact direct knowledge revision is required.')
    bound=epoch(store,scope,payload['assertion_id'],version)
    values={**payload,'evidence_epoch':bound}
    dedupe_key=text(dedupe_key,'task dedupe_key',450)
    from .queue import JobQueue
    return JobQueue(store)._enqueue(scope,kind=kind,dedupe_key=f'{dedupe_key}:evidence:{bound}',payload=values,input_versions=input_versions)


def verify_pending(store,scope,assertion,version):
    current=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion)).fetchone()
    selected=store.db.execute('SELECT status FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',(scope,assertion,version)).fetchone()
    head=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,assertion)).fetchone()
    if not current or current[0]!=version or not selected or selected[0]!='needs_review' or not head:return None
    return enqueue(store,scope,kind='knowledge.verify',dedupe_key=f'verify:{assertion}:{head[0]}',
        payload={'assertion_id':assertion,'assertion_revision':version,'review_revision':head[0]},
        input_versions=[{'type':'assertion','id':assertion,'revision':version},{'type':'review','id':assertion,'revision':head[0]}])


def changed(store,scope,assertion,version,event):
    if not store.db.in_transaction:raise RuntimeError('Evidence changes require the enclosing command transaction')
    # Keep accepted historical L3 work when only a newer L2 revision changes.
    store.db.execute("""UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=?
        WHERE scope_id=? AND state IN ('queued','running','retry_wait')
        AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate')
        AND json_extract(payload_json,'$.assertion_id')=?
        AND (CASE WHEN kind='knowledge.embed' THEN coalesce(json_extract(payload_json,'$.assertion_revision'),json_extract(payload_json,'$.expected_assertion_revision'))
             ELSE json_extract(payload_json,'$.assertion_revision') END = ?
          OR CASE WHEN kind='knowledge.embed' THEN coalesce(json_extract(payload_json,'$.assertion_revision'),json_extract(payload_json,'$.expected_assertion_revision'))
             ELSE json_extract(payload_json,'$.assertion_revision') END IS NULL)""",(store.clock(),scope,assertion,version))
    # Withdrawal records feedback after this event and queues its new current hold.
    if event=='evidence.attached':verify_pending(store,scope,assertion,version)
