"""Database-backed at-least-once jobs and transactional outbox dispatch.

Effects passed to complete() are trusted, local database commands only. They run
inside the completion transaction, never as HTTP callbacks or external I/O.
"""
from __future__ import annotations
import json
import math
from .core import PlatformStore, digest, encode, fail, identifier, revision, text


class JobQueue:
    def __init__(self, store: PlatformStore):
        self.store = store

    def _maintenance_authority(self, session, scope_id, kind):
        if kind=='knowledge.evidence-source-adjudicate':
            self.store._admin(session)
            for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
        if kind in ('knowledge.coalescence-input-review','knowledge.coalescence-assess'):
            self.store._admin(session)
            self.store._authorize(session,scope_id,'read',_fresh=True)
        if kind=='index.lexical.v1':
            from .lexical_jobs import LexicalMaintenanceJobs
            LexicalMaintenanceJobs(self.store)._authorize(session,scope_id)

    def _versions(self, scope_id, versions):
        if not isinstance(versions, list) or len(versions) > 100:
            fail('INPUT_INVALID', 'Input versions must be a list of at most 100 references.')
        seen = set()
        current = True
        for ref in versions:
            if not isinstance(ref, dict) or set(ref) != {'type', 'id', 'revision'} or ref['type'] not in ('source', 'entity', 'assertion', 'acceptance', 'review', 'model_configuration', 'cache', 'source_attestation', 'identity_attestation', 'promotion_policy', 'profile_preset', 'plugin_document'):
                fail('INPUT_INVALID', 'Invalid version reference.')
            text(ref['id'], 'input id')
            revision(ref['revision'])
            key = (ref['type'], ref['id'])
            if key in seen:
                fail('INPUT_INVALID', 'Duplicate input version reference.')
            seen.add(key)
            table = {'source': 'sources', 'entity': 'entities', 'assertion': 'assertions', 'acceptance': 'acceptances', 'review': 'review_heads', 'model_configuration': 'model_configuration_heads', 'cache': 'memory_caches','source_attestation':'source_attestation_heads','identity_attestation':'identity_attestation_heads','promotion_policy':'promotion_policy_heads','profile_preset':'profile_presets','plugin_document':'plugin_documents'}[ref['type']]
            id_column, version_column = ('assertion_id', 'revision') if ref['type'] in ('acceptance','review') else ('id', 'current_revision')
            if ref['type'] in ('profile_preset','plugin_document'):id_column,version_column='id','revision'
            if ref['type']=='source_attestation': id_column,version_column='source_id','revision'
            if ref['type']=='identity_attestation': id_column,version_column='entity_id','revision'
            if ref['type']=='promotion_policy': id_column,version_column='scope_id','revision'
            if ref['type']=='model_configuration': id_column,version_column='scope_id','revision'
            row = self.store.db.execute(f'SELECT {version_column} FROM {table} WHERE {id_column}=? AND scope_id=?', (ref['id'], scope_id)).fetchone()
            if not row:
                fail('NOT_FOUND', 'Task input is unavailable in this scope.')
            if row[0] != ref['revision']:
                current = False
        return current

    def _current_for_caller(self,session,scope,kind,payload,versions):
        # Preserve the established four-argument currentness hook for existing
        # job protocols; only the actor-bound review needs an actual caller.
        if kind in ('knowledge.coalescence-input-review','knowledge.coalescence-assess','knowledge.coalescence-evidence-assess','knowledge.evidence-source-review','knowledge.evidence-source-adjudicate'):
            return self._input_current(scope,kind,payload,versions,session=session)
        return self._input_current(scope,kind,payload,versions)

    def _input_current(self,scope,kind,payload,versions,*,session=None):
        current=self._versions(scope,versions)
        if kind=='knowledge.coalescence-input-review':
            from .assertion_coalescence_tasks import inputs_current
            if session is None or not inputs_current(self.store,session,scope,payload,versions):return False
        if kind=='knowledge.coalescence-assess':
            from .assertion_coalescence_assessment_tasks import inputs_current
            if session is None or not inputs_current(self.store,session,scope,payload,versions):return False
        if kind=='knowledge.evidence-source-adjudicate':
            from .source_adjudication_tasks import inputs_current as source_adjudication_current
            if not source_adjudication_current(self.store,session,scope,payload,versions):return False
        if kind=='knowledge.evidence-source-review':
            from .evidence_source_reviews import inputs_current as source_review_current
            if not source_review_current(self.store,session,scope,payload,versions):return False
        if kind=='knowledge.coalescence-evidence-assess':
            from .coalescence_extension_tasks import inputs_current as extension_current
            if session is None or not extension_current(self.store,session,scope,payload,versions):return False
        if kind=='knowledge.extract-refresh-scan':
            from .extraction_refresh import current as extraction_refresh_current
            if not extraction_refresh_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.extract':
            from .extraction_aliases import current as extraction_current
            if not extraction_current(self.store,scope,payload,versions):return False
        from .evidence_tasks import inputs_current
        if not inputs_current(self.store,scope,kind,payload):return False
        if kind in ('knowledge.verify','knowledge.adjudicate') and isinstance(payload,dict):
            from .initial_verification import inputs_current as initial_current
            if not initial_current(self.store,scope,payload):return False
        if kind=='knowledge.reconcile':
            from .historical_reconciliation import inputs_current as reconciliation_current
            if not reconciliation_current(self.store,scope,payload):return False
        if kind=='index.lexical.v1':
            from .lexical_jobs import inputs_current
            if not inputs_current(self.store,scope,payload):return False
        if kind=='knowledge.adjust-scan':
            from .adjustment_scheduler import scan_current
            if not scan_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-execution-scan':
            from .adjustment_execution_scheduler import scan_current as execution_scan_current
            if not execution_scan_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-revision':
            from .adjustment_knowledge_tasks import inputs_current as knowledge_candidate_current
            if not knowledge_candidate_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-composite':
            from .adjustment_composite_tasks import inputs_current as composite_change_current
            if not composite_change_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-entity':
            from .adjustment_entity_tasks import inputs_current as entity_change_current
            if not entity_change_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-execute':
            from .adjustment_execution_tasks import inputs_current as adjustment_execution_current
            if not adjustment_execution_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-assessment-scan':
            from .adjustment_assessment_scheduler import scan_current as assessment_scan_current
            if not assessment_scan_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-assess':
            from .adjustment_assessment_tasks import inputs_current as assessment_current
            if not assessment_current(self.store,scope,payload,versions):return False
        if kind=='knowledge.adjust-plan':
            from .adjustment_tasks import inputs_current as adjustment_current
            if not adjustment_current(self.store,scope,payload,versions):return False
        if kind in ('knowledge.verify','knowledge.adjudicate') and isinstance(payload,dict):
            from .evidence_confirmation import inputs_current as confirmation_current
            if not confirmation_current(self.store,scope,payload):return False
        from .source_blocks import job_blocked
        if job_blocked(self.store,scope,payload,versions):return False
        from .knowledge_lifecycle import JOB_KINDS,withdrawn
        if kind in JOB_KINDS and isinstance(payload,dict) and isinstance(payload.get('assertion_id'),str) and withdrawn(self.store,scope,payload['assertion_id']):return False
        if kind in ('knowledge.verify','knowledge.adjudicate') and isinstance(payload,dict) and payload.get('trigger')=='structural_conflict/v1':
            from .predicate_policy import PredicatePolicy
            from .automation import AutomationPolicy
            policy=AutomationPolicy(self.store)._read(scope)
            if (not policy['values']['auto_verify'] or policy['revision']!=payload.get('automation_policy_revision')
                    or PredicatePolicy(self.store)._read(scope)['revision']!=payload.get('structural_policy_revision')):return False
            heads=payload.get('structural_heads')
            if not isinstance(heads,list) or len(heads)>42:return False
            for ref in heads:
                if not isinstance(ref,dict) or ref.get('type') not in ('review','acceptance'):return False
                table='review_heads' if ref['type']=='review' else 'acceptances'
                row=self.store.db.execute(f'SELECT revision FROM {table} WHERE scope_id=? AND assertion_id=?',(scope,ref.get('id'))).fetchone()
                if (row[0] if row else 0)!=ref.get('revision'):return False
        return current

    def _enqueue(self, scope_id, *, kind, dedupe_key, payload, input_versions, max_attempts=3, run_after=None, _session=None):
        # Called only in an authorized transaction.
        kind, dedupe_key = text(kind, 'kind'), text(dedupe_key, 'dedupe_key', 500)
        if type(max_attempts) is not int or not 1 <= max_attempts <= 100:
            fail('INPUT_INVALID', 'max_attempts must be 1–100.')
        now = self.store.clock()
        requested_run_after = run_after
        run_after = now if run_after is None else run_after
        if type(run_after) not in (int, float) or not math.isfinite(run_after):
            fail('INPUT_INVALID', 'run_after must be a finite timestamp.')
        payload_json, versions_json = encode(payload), encode(input_versions)
        fingerprint = digest({'kind': kind, 'payload': payload, 'input_versions': input_versions,
                              'max_attempts': max_attempts, 'run_after': requested_run_after})
        old = self.store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND dedupe_key=?', (scope_id, dedupe_key)).fetchone()
        if old:
            if old['input_digest'] != fingerprint:
                fail('JOB_KEY_REUSED', 'Task dedupe key has different input; do not create a replacement blindly.')
            return self._decode(old)
        if kind=='knowledge.coalescence-evidence-assess':
            if type(payload) is not dict or type(payload.get('binding')) is not dict:
                fail('INPUT_INVALID','Source-review tasks require their native binding document.')
            if dedupe_key!='extension-assessment:'+digest(payload['binding']):fail('JOB_KEY_REUSED','Use the one native source-review key for these exact inputs.')
        if kind=='knowledge.evidence-source-adjudicate':
            if type(payload) is not dict or dedupe_key!='source-adjudication-task:'+digest(payload):fail('JOB_KEY_REUSED','Use the exact native source decision task key.')
        if kind=='knowledge.evidence-source-review':
            if type(payload) is not dict or type(payload.get('binding')) is not dict or dedupe_key!='source-agent-review:'+digest(payload['binding']):fail('JOB_KEY_REUSED','Use the one exact native Agent source-review binding.')
        current = self._current_for_caller(_session,scope_id,kind,payload,input_versions)
        key = identifier()
        self.store.db.execute('''INSERT INTO jobs
            (id,scope_id,kind,dedupe_key,input_digest,payload_json,input_versions_json,state,max_attempts,run_after,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
            (key, scope_id, kind, dedupe_key, fingerprint, payload_json, versions_json,
             'queued' if current else 'superseded', max_attempts, run_after, now, now))
        return self._decode(self.store.db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone())

    def enqueue(self, session, scope_id, *, kind, dedupe_key, payload, input_versions=None, max_attempts=3, run_after=None):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'write')
            if kind in ('knowledge.evidence-source-review','knowledge.evidence-source-adjudicate'):fail('SOURCE_REVIEW_HISTORY_API_REQUIRED','Use the exact source review protocol rather than generic enqueue result replay.')
            self._maintenance_authority(session,scope_id,kind)
            return self._enqueue(scope_id, kind=kind, dedupe_key=dedupe_key, payload=payload,
                                 input_versions=[] if input_versions is None else input_versions,
                                 max_attempts=max_attempts, run_after=run_after,_session=session)

    @staticmethod
    def _decode(row):
        result = dict(row)
        for key in ('payload', 'input_versions', 'result'):
            raw = result.pop(key+'_json')
            result[key] = json.loads(raw) if raw is not None else None
        return result

    def get(self, session, scope_id, job_id):
        with self.store._lock:
            self.store._authorize(session, scope_id, 'read')
            result=self._read(scope_id, job_id)
            if result['kind'] in ('knowledge.coalescence-evidence-assess','knowledge.evidence-source-review','knowledge.evidence-source-adjudicate'):fail('EXTENSION_ASSESSMENT_HISTORY_API_REQUIRED','Use source-review history so stopped or stale model text is not disclosed.')
            self._maintenance_authority(session,scope_id,result['kind'])
            return result

    def _read(self, scope_id, job_id):
        # Internal helper only after a caller checked read/work/write permission.
        row = self.store.db.execute('SELECT * FROM jobs WHERE id=? AND scope_id=?', (job_id, scope_id)).fetchone()
        if not row:
            fail('NOT_FOUND', 'Task is unavailable.')
        return self._decode(row)

    def claim(self, session, scope_id, *, kinds=None, lease_seconds=60, job_id=None, instance_id=None):
        if instance_id is not None:instance_id=text(instance_id,'instance_id',128)
        if type(lease_seconds) is not int or not 1 <= lease_seconds <= 3600:
            fail('INPUT_INVALID', 'Lease must be 1–3600 seconds.')
        if kinds is not None and (not isinstance(kinds, list) or not kinds or len(kinds)>100 or any(not isinstance(k,str) or not k.strip() for k in kinds)):
            fail('INPUT_INVALID', 'kinds must be a nonempty list of task kinds.')
        if job_id is not None:job_id=text(job_id,'job_id')
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'work')
            now = self.store.clock()
            # Exhausted leases become failed, not immortal running tasks.
            exhausted = "scope_id=? AND state='running' AND lease_until<=? AND attempts>=max_attempts"
            # Even a zero-row UPDATE can initialize an AUTOINCREMENT sequence
            # used by a trigger. Keep an idle claim free of durable writes.
            if self.store.db.execute('SELECT 1 FROM jobs WHERE '+exhausted+' LIMIT 1', (scope_id, now)).fetchone():
                self.store.db.execute("UPDATE jobs SET state='failed',error_code='LEASE_EXHAUSTED',lease_until=NULL,updated_at=? WHERE "+exhausted, (now, scope_id, now))
            query = "SELECT * FROM jobs WHERE scope_id=? AND attempts<max_attempts AND ((state IN ('queued','retry_wait') AND run_after<=?) OR (state='running' AND lease_until<=?))"
            params = [scope_id, now, now]
            if job_id is not None:
                query+=' AND id=?';params.append(job_id)
            if kinds is not None:
                query += ' AND kind IN ('+','.join('?' for _ in kinds)+')'
                params += kinds
            query += ' ORDER BY run_after,created_at,id'
            for row in self.store.db.execute(query, params).fetchall():
                owner_payload=json.loads(row['payload_json'])
                if instance_id is not None and (not isinstance(owner_payload,dict) or owner_payload.get('instance_id')!=instance_id):
                    continue
                if row['kind'] in ('knowledge.coalescence-input-review','knowledge.coalescence-assess','knowledge.evidence-source-adjudicate'):
                    if isinstance(owner_payload,dict) and isinstance(owner_payload.get('principal_id'),str) and owner_payload['principal_id'] and owner_payload['principal_id']!=session.principal_id:
                        # Another caller must not retire valid actor-bound work
                        # merely by scanning this shared queue.
                        continue
                self._maintenance_authority(session,scope_id,row['kind'])
                if not self._current_for_caller(session,scope_id,row['kind'],json.loads(row['payload_json']),json.loads(row['input_versions_json'])):
                    self.store.db.execute("UPDATE jobs SET state='superseded',lease_until=NULL,updated_at=? WHERE id=?", (now, row['id']))
                    continue
                self.store.db.execute("UPDATE jobs SET state='running',attempts=attempts+1,fencing_token=fencing_token+1,lease_owner=?,lease_until=?,retry_digest=NULL,updated_at=? WHERE id=?", (session.principal_id, now+lease_seconds, now, row['id']))
                return self._decode(self.store.db.execute('SELECT * FROM jobs WHERE id=?', (row['id'],)).fetchone())
            return None

    def _owned(self, session, scope_id, job_id, fencing_token):
        revision(fencing_token)
        self.store._authorize(session, scope_id, 'work')
        row = self.store.db.execute('SELECT * FROM jobs WHERE id=? AND scope_id=?', (job_id, scope_id)).fetchone()
        if not row:
            fail('NOT_FOUND', 'Task is unavailable.')
        self._maintenance_authority(session,scope_id,row['kind'])
        if row['lease_owner'] != session.principal_id or row['fencing_token'] != fencing_token:
            fail('STALE_LEASE', 'Worker no longer owns this task generation.')
        return row

    def _running(self, row):
        if row['state'] != 'running' or row['lease_until'] <= self.store.clock():
            fail('STALE_LEASE', 'Task lease has expired or task is not running.')

    def heartbeat(self, session, scope_id, job_id, fencing_token, *, lease_seconds=60):
        if type(lease_seconds) is not int or not 1 <= lease_seconds <= 3600:
            fail('INPUT_INVALID', 'Lease must be 1–3600 seconds.')
        with self.store.transaction():
            row = self._owned(session, scope_id, job_id, fencing_token)
            self._running(row)
            now = self.store.clock()
            self.store.db.execute('UPDATE jobs SET lease_until=?,updated_at=? WHERE id=?', (now+lease_seconds, now, job_id))
            return self._read(scope_id, job_id)

    def complete(self, session, scope_id, job_id, fencing_token, *, result=None, effect=None, prepare=None):
        """Commit result and optional local effect atomically, after lease/version checks.

        Effect must call authorized commands using this same store. A thrown
        exception rolls back knowledge, operations, outbox and job completion.
        Input result acts as the stable completion fingerprint for retry recovery.
        """
        fingerprint = digest(result)
        with self.store.transaction():
            row = self._owned(session, scope_id, job_id, fencing_token)
            if row['state'] == 'succeeded':
                if row['completion_digest'] != fingerprint:
                    fail('COMPLETION_REUSED', 'Completion retry has different input.')
                return self._decode(row)
            self._running(row)
            now = self.store.clock()
            if not self._current_for_caller(session,scope_id,row['kind'],json.loads(row['payload_json']),json.loads(row['input_versions_json'])):
                self.store.db.execute("UPDATE jobs SET state='superseded',lease_until=NULL,updated_at=? WHERE id=?", (now, job_id))
                return self._read(scope_id, job_id)
            if prepare is not None:
                prepare()
            outcome = effect() if effect is not None else result
            encoded = encode(outcome)
            # A callback may not consume its own lease or mutate its generation.
            fresh = self._owned(session, scope_id, job_id, fencing_token)
            self._running(fresh)
            # Heartbeat may renew this same live lease. Task identity, input,
            # retry budget and unpublished completion fields stay immutable.
            if set(fresh.keys())!=set(row.keys()) or any(fresh[k]!=row[k] for k in row.keys() if k not in ('lease_until','updated_at')):
                fail('JOB_CHANGED_DURING_COMPLETION','Local effect changed its own task identity or completion input.')
            self.store.db.execute("UPDATE jobs SET state='succeeded',result_json=?,completion_digest=?,lease_until=NULL,updated_at=? WHERE id=?", (encoded, fingerprint, now, job_id))
            return self._read(scope_id, job_id)

    def retry(self, session, scope_id, job_id, fencing_token, *, error_code, retryable=True, base_delay=5):
        error_code = text(error_code, 'error_code', 80)
        if not all(c.isupper() or c.isdigit() or c=='_' for c in error_code):
            fail('INPUT_INVALID', 'Persist a safe error code, not response bodies or credentials.')
        if type(retryable) is not bool or type(base_delay) is not int or not 1 <= base_delay <= 3600:
            fail('INPUT_INVALID', 'Invalid retry policy.')
        with self.store.transaction():
            row = self._owned(session, scope_id, job_id, fencing_token)
            retry_digest=digest({'error_code':error_code,'retryable':retryable,'base_delay':base_delay})
            if row['state'] in ('retry_wait','failed') and row['retry_digest'] is not None:
                if row['retry_digest']!=retry_digest:
                    fail('RETRY_REUSED','Retry receipt has different input.')
                return self._decode(row)
            self._running(row)
            now = self.store.clock()
            state = 'retry_wait' if retryable and row['attempts'] < row['max_attempts'] else 'failed'
            delay = min(3600, base_delay * 2 ** min(row['attempts']-1, 12))
            self.store.db.execute('UPDATE jobs SET state=?,run_after=?,lease_until=NULL,error_code=?,retry_digest=?,updated_at=? WHERE id=?', (state, now+delay, error_code, retry_digest, now, job_id))
            return self._read(scope_id, job_id)

    def cancel(self, session, scope_id, job_id):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'write')
            row = self._read(scope_id, job_id)
            if row['kind'] in ('knowledge.coalescence-evidence-assess','knowledge.evidence-source-review','knowledge.evidence-source-adjudicate'):fail('EXTENSION_ASSESSMENT_HISTORY_API_REQUIRED','Use the source-review task API for cancellation metadata.')
            self._maintenance_authority(session,scope_id,row['kind'])
            if row['state'] in ('succeeded', 'failed', 'superseded', 'cancelled'):
                return row
            self.store.db.execute("UPDATE jobs SET state='cancelled',fencing_token=fencing_token+1,lease_until=NULL,updated_at=? WHERE id=?", (self.store.clock(), job_id))
            return self._read(scope_id, job_id)

    def dispatch(self, session, scope_id, *, consumer, event_types, limit=100):
        """Durably turn outbox events into jobs; no external delivery in a DB transaction.

        Consumer includes handler version, e.g. extraction.v1. Each event has one
        durable delivery per consumer; concurrent dispatchers cannot duplicate it.
        """
        consumer = text(consumer, 'consumer')
        if not isinstance(event_types, list) or not event_types or len(event_types)>100 or any(not isinstance(t,str) or not t for t in event_types):
            fail('INPUT_INVALID', 'Provide explicit subscribed event types.')
        if type(limit) is not int or not 1 <= limit <= 1000:
            fail('INPUT_INVALID', 'Dispatch limit must be 1–1000.')
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'work')
            query = '''SELECT o.* FROM outbox o WHERE o.scope_id=? AND o.event_type IN ('''+','.join('?' for _ in event_types)+''') AND NOT EXISTS
                (SELECT 1 FROM outbox_deliveries d WHERE d.event_id=o.event_id AND d.consumer=?) ORDER BY o.sequence LIMIT ?'''
            rows = self.store.db.execute(query, [scope_id]+event_types+[consumer,limit]).fetchall()
            results = []
            for row in rows:
                versions = [{'type':row['aggregate_type'],'id':row['aggregate_id'],'revision':row['aggregate_revision']}]
                job = self._enqueue(scope_id, kind=consumer, dedupe_key=encode([row['event_id'],consumer]),
                                    payload={'event_id':row['event_id'],'event_type':row['event_type']}, input_versions=versions)
                self.store.db.execute('INSERT INTO outbox_deliveries VALUES (?,?,?)', (row['event_id'], consumer, job['id']))
                results.append(job)
            return results
