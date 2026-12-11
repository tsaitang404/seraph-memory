"""Deferred rechecks use durable review holds, never undo pauses for expected scheduling blockers."""
from .core import PlatformError,digest

BLOCKERS=frozenset(('SOURCE_USE_BLOCKED','MIGRATION_REVIEW_REQUIRED',
    'HISTORICAL_INTERPRETATION_REQUIRED','RECONCILIATION_INPUT_LIMIT','PROVENANCE_LIMIT','RECHECK_INPUT_LIMIT'))


def _current_blocker(store,scope,assertion,version):
    from .source_blocks import assertion_blocked
    if assertion_blocked(store,scope,assertion,version):return 'SOURCE_USE_BLOCKED'
    from .trust import EvidenceTrust
    from .migration_quarantine import source_held
    refs=store.db.execute('SELECT source_id,source_revision FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 101',
        (scope,assertion,version)).fetchall()
    if len(refs)>100:return 'RECHECK_INPUT_LIMIT'
    trust=EvidenceTrust(store);ancestors=set()
    for ref in refs:
        ancestors.update(trust.lineage(scope,ref['source_id'],ref['source_revision'])['visited'])
        if len(ancestors)>1024:return 'RECHECK_INPUT_LIMIT'
    if any(source_held(store,scope,sid) for sid in ancestors):return 'MIGRATION_REVIEW_REQUIRED'
    return None


def _blocked(store,scope,assertion,version,reason):
    from .knowledge_lifecycle import supersede_revision_jobs
    fenced=supersede_revision_jobs(store,scope,assertion,version)
    return dict(job_id=None,reason=reason,scheduling_state='blocked',scheduling_fenced_jobs=fenced)


def schedule(store,session,scope,assertion,version,current,held_review):
    """A failed attempt has its own savepoint; only known availability errors are deferred."""
    from .historical_reconciliation import HistoricalReconciliation
    from .evidence_tasks import verify_pending,enqueue
    from .queue import JobQueue
    mode='CURRENT_VERIFY' if version==current else 'HISTORICAL_RECONCILIATION'
    prefix=None;seen=set()
    for _ in range(16):
        try:
            with store.transaction():
                if version==current:
                    blocker=_current_blocker(store,scope,assertion,version)
                    if blocker:return _blocked(store,scope,assertion,version,blocker)
                    original=verify_pending(store,scope,assertion,version)
                    if original is None:return dict(job_id=None,reason='RECHECK_REVIEW_CHANGED',scheduling_state='blocked')
                    job=original if prefix is None else enqueue(store,scope,kind=original['kind'],dedupe_key=prefix,
                        payload=original['payload'],input_versions=original['input_versions'])
                else:
                    job=HistoricalReconciliation(store)._request(session,scope,assertion,version,dedupe_prefix=prefix)
        except PlatformError as error:
            if error.code not in BLOCKERS:raise
            return _blocked(store,scope,assertion,version,error.code)
        if job['state']=='superseded':
            if job['id'] in seen:return dict(job_id=job['id'],reason='RECHECK_INPUTS_STALE',scheduling_state='blocked')
            seen.add(job['id'])
            prefix='endpoint-recheck:'+digest([scope,assertion,version,held_review,job['id']])
            continue
        if job['state'] in ('queued','running','retry_wait'):
            # Validate live inputs even for a reused queued/running generation.
            queue=JobQueue(store)
            if not queue._input_current(scope,job['kind'],job['payload'],job['input_versions']):
                prefix='endpoint-recheck:'+digest([scope,assertion,version,held_review,job['id']])
                continue
            return dict(job_id=job['id'],reason=mode,scheduling_state=job['state'])
        reason={'succeeded':'AWAITING_RECHECK_RESOLUTION','failed':'RECHECK_FAILED','cancelled':'RECHECK_CANCELLED'}.get(job['state'],'RECHECK_STATE_UNKNOWN')
        return dict(job_id=job['id'],reason=reason,scheduling_state='awaiting_resolution')
    return dict(job_id=None,reason='RECHECK_GENERATION_LIMIT',scheduling_state='blocked')
