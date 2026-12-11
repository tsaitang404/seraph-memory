"""Local evidence-use guards. Retained records and backups are not erased."""
import json
from .core import PlatformError


def blocked(store,scope,source,revision):
    return bool(store.db.execute('SELECT 1 FROM forgetting_source_blocks WHERE scope_id=? AND source_id=? AND source_revision=?',(scope,source,revision)).fetchone())


def assertion_blocked(store,scope,assertion,revision=None):
    if not store.db.execute('SELECT 1 FROM forgetting_source_blocks WHERE scope_id=? LIMIT 1',(scope,)).fetchone():return False
    if revision is None:
        row=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion)).fetchone()
        if not row:return False
        revision=row[0]
    refs=[tuple(r) for r in store.db.execute('''SELECT source_id,source_revision FROM assertion_evidence
        WHERE scope_id=? AND assertion_id=? AND assertion_revision=? UNION SELECT source_id,source_revision
        FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?''',(scope,assertion,revision,scope,assertion,revision))]
    if not any(blocked(store,scope,*ref) for ref in refs):return False
    from .trust import EvidenceTrust
    trust=EvidenceTrust(store)
    active_refs=store.db.execute('SELECT source_id,source_revision FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=?',(scope,assertion,revision))
    for source,version in active_refs:
        if blocked(store,scope,source,version):continue
        current=store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,source)).fetchone()
        if not current or current[0]!=version:continue
        try:
            if not trust.lineage(scope,source,version)['invalid_ancestor']:return False
        except PlatformError:continue
    return True


def job_blocked(store,scope,payload,versions):
    for ref in versions:
        if ref.get('type')=='source' and blocked(store,scope,ref.get('id'),ref.get('revision')):return True
    if isinstance(payload,dict):
        if isinstance(payload.get('archived_source_id'),str) and blocked(store,scope,payload['archived_source_id'],1):return True
        if isinstance(payload.get('resident_summary_request'),str) and store.db.execute('''SELECT 1 FROM resident_summary_requests r JOIN resident_summary_evidence e ON e.job_id=r.job_id
          JOIN forgetting_source_blocks b ON b.scope_id=e.scope_id AND b.source_id=e.source_id AND b.source_revision=e.source_revision
          WHERE r.scope_id=? AND r.request_key=? LIMIT 1''',(scope,payload['resident_summary_request'])).fetchone():return True
        if isinstance(payload.get('source_id'),str) and type(payload.get('source_revision')) is int and blocked(store,scope,payload['source_id'],payload['source_revision']):return True
        if isinstance(payload.get('assertion_id'),str) and assertion_blocked(store,scope,payload['assertion_id'],payload.get('assertion_revision')):return True
    return False


def fence_jobs(store,scope):
    count=0
    for row in store.db.execute("SELECT id,payload_json,input_versions_json FROM jobs WHERE scope_id=? AND state IN ('queued','running','retry_wait')",(scope,)).fetchall():
        if job_blocked(store,scope,json.loads(row['payload_json']),json.loads(row['input_versions_json'])):
            store.db.execute("UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=? WHERE id=?",(store.clock(),row['id']));count+=1
    return count
