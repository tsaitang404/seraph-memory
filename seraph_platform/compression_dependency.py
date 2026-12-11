"""Automatic pipeline compression waits for the exact archived extraction attempt."""
import json
from .core import fail
from .queue import JobQueue
from .extraction import Extraction


def extraction_complete(job):
    report=job['result']
    return job['state']=='succeeded' and isinstance(report,dict) and all(isinstance(report.get(key),list) for key in ('ingested','review'))


def run_ready(cache,session,scope,*,limit=100,lease_seconds=600):
    if type(lease_seconds) is not int or not 1<=lease_seconds<=3600:fail('INPUT_INVALID','Lease must be 1–3600 seconds.')
    store=cache.store;queue=JobQueue(store);selected=None;blocked=None
    with store.transaction():
        for permission in ('read','write','work'):store._authorize(session,scope,permission)
        now=store.clock()
        store.db.execute("""UPDATE jobs SET state='failed',error_code='LEASE_EXHAUSTED',lease_until=NULL,updated_at=?
          WHERE scope_id=? AND kind IN ('memory.compress','memory.manual_summary') AND state='running'
          AND lease_until<=? AND attempts>=max_attempts""",(now,scope,now))
        # Readiness is only an ordering hint. The native dependency and input
        # checks below remain authoritative before any task can be claimed.
        rows=store.db.execute("""SELECT work.* FROM jobs work LEFT JOIN jobs dependency
          ON dependency.id=json_extract(work.payload_json,'$.extraction_job_id') AND dependency.scope_id=work.scope_id
          WHERE work.scope_id=? AND work.kind IN ('memory.compress','memory.manual_summary') AND work.attempts<work.max_attempts
          AND ((work.state IN ('queued','retry_wait') AND work.run_after<=?) OR (work.state='running' AND work.lease_until<=?))
          ORDER BY CASE WHEN dependency.state='succeeded' AND dependency.kind='knowledge.extract'
            AND json_type(dependency.result_json,'$.ingested')='array' AND json_type(dependency.result_json,'$.review')='array'
            THEN 0 ELSE 1 END,work.run_after,work.created_at,work.id LIMIT ?""",(scope,now,now,limit+1)).fetchall()
        for row in rows[:limit]:
            payload=json.loads(row['payload_json']);versions=json.loads(row['input_versions_json'])
            if not queue._input_current(scope,row['kind'],payload,versions):
                # Let the original queue perform its fenced supersession checks.
                selected=row;break
            if 'extraction_job_id' in payload:
                dependency=queue.get(session,scope,payload['extraction_job_id'])
                bound=dependency['payload']
                if dependency['kind']!='knowledge.extract' or any(bound.get(key)!=expected for key,expected in (
                    ('source_id',payload['archived_source_id']),('source_revision',1),('model_revision',payload['model_revision']))):
                    fail('COMPRESSION_DEPENDENCY_INVALID','Compression prerequisite does not match its exact archived source and model version.')
            else:
                # Legacy jobs had no pinned extraction reference; never rewrite their payload.
                dependency=Extraction(store).enqueue(session,scope,source_id=payload['archived_source_id'],source_revision=1,model_revision=payload['model_revision'])
            if extraction_complete(dependency):
                selected=row;break
            if blocked is None:blocked={'state':'blocked','reason':'EXTRACTION_INCOMPLETE','dependency_state':dependency['state']}
        if selected is None:
            if len(rows)>limit:return {'state':'blocked','reason':'COMPRESSION_DEPENDENCY_SCAN_LIMIT'}
            if blocked is not None:return blocked
            return {'state':'idle'}
    if selected['kind']=='memory.manual_summary':
        from .processing import CacheProcessing
        return CacheProcessing(store)._run_manual(session,scope,job_id=selected['id'],lease_seconds=lease_seconds)
    return cache._run_one(session,scope,job_id=selected['id'],lease_seconds=lease_seconds)
