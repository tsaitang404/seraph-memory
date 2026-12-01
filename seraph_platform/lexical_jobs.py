"""Explicit owner-only prototype maintenance jobs; no automatic scheduling."""
import sqlite3
from .core import digest, fail, PlatformError
from .queue import JobQueue
from .lexical_canonical import CanonicalLexicalIndex

KIND='index.lexical.v1'
COMMAND='lexical.index.enqueue'


def valid_payload(payload):
    if not isinstance(payload,dict) or set(payload)!={'schema','generation','mode','requester','operation_id'}:
        return False
    if payload['schema']!='seraph.lexical-job/1' or payload['mode'] not in ('refresh','rebuild'):
        return False
    if type(payload['generation']) is not int or payload['generation']<0:
        return False
    if not all(isinstance(payload[key],str) and payload[key] for key in ('requester','operation_id')):
        return False
    return True


def inputs_current(store, scope, payload):
    if not valid_payload(payload):return False
    try:
        generation=store.db.execute('SELECT generation FROM lexical_canonical_generation WHERE id=1').fetchone()
        requester=store.db.execute('''SELECT 1 FROM principals p JOIN scopes s ON s.workspace_id=p.workspace_id
            WHERE s.id=? AND p.id=? AND p.admin=1 AND p.disabled=0''',(scope,payload['requester'])).fetchone()
        return bool(generation and generation[0]==payload['generation'] and requester)
    except sqlite3.DatabaseError:
        return False


class LexicalMaintenanceJobs:
    def __init__(self, store):
        self.store=store;self.queue=JobQueue(store);self.index=CanonicalLexicalIndex(store)

    def _anchor(self, workspace):
        try:
            row=self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation WHERE id=1').fetchone()
        except sqlite3.DatabaseError:
            fail('LEXICAL_INDEX_CONFIGURATION','Maintenance anchor metadata needs an explicit schema upgrade.')
        if not row:fail('LEXICAL_INDEX_CONFIGURATION','Maintenance anchor metadata is unavailable.')
        anchor=row[0]
        scopes={anchor} if anchor is not None else set()
        # The persisted anchor is authoritative. Only inspect out-of-anchor
        # history; initial adoption inspects all retained jobs and receipts.
        sql='SELECT j.* FROM jobs j JOIN scopes s ON s.id=j.scope_id WHERE s.workspace_id=? AND j.kind=?'
        arguments=[workspace,KIND]
        if anchor is not None:sql+=' AND j.scope_id<>?';arguments.append(anchor)
        for record in self.store.db.execute(sql,arguments):
            job=self.queue._decode(record)
            if self._provenance(job['scope_id'],job):scopes.add(job['scope_id'])
        if len(scopes)>1:fail('LEXICAL_INDEX_ANCHOR','Verified maintenance history has conflicting queue scopes.')
        return next(iter(scopes),None)

    def _authorize(self, session, scope):
        principal=self.store._admin(session)
        if self.store.db.execute('SELECT 1 FROM workspaces WHERE id<>? LIMIT 1',(principal['workspace_id'],)).fetchone():
            fail('LEXICAL_INDEX_WORKSPACE','Global index maintenance requires a dedicated workspace database.')
        self.store._authorize(session,scope,'maintenance')
        if self.store.db.execute('''SELECT 1 FROM scope_grants g JOIN principals p ON p.id=g.principal_id
            WHERE g.scope_id=? AND p.admin=0 LIMIT 1''',(scope,)).fetchone():
            fail('LEXICAL_INDEX_SCOPE','Global maintenance jobs require an existing owner-private scope.')
        for row in self.store.db.execute('SELECT id FROM scopes WHERE workspace_id=?',(principal['workspace_id'],)).fetchall():
            for permission in ('read','write','work','maintenance'):
                self.store._authorize(session,row[0],permission)
        anchor=self._anchor(principal['workspace_id'])
        if anchor is not None and anchor!=scope:
            fail('LEXICAL_INDEX_SCOPE','Reuse the existing maintenance queue scope.')

    def enqueue(self, session, scope, *, operation_id, mode='refresh'):
        if mode not in ('refresh','rebuild'):fail('INPUT_INVALID','Unknown lexical maintenance mode.')
        with self.store.transaction():
            self._authorize(session,scope)
            def action():
                if not self.index._tracking_intact():fail('LEXICAL_INDEX_TRACKING','Index maintenance is not initialized.')
                # The enclosing write transaction serializes first binding with
                # both task insertion and the authenticated operation receipt.
                self.store.db.execute('UPDATE lexical_canonical_generation SET queue_scope_id=? WHERE id=1 AND queue_scope_id IS NULL',(scope,))
                generation=self.index._generation()
                dedupe=f'lexical:{generation}:{mode}'
                existing=self.store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope,dedupe)).fetchone()
                if existing:
                    previous=self.queue._decode(existing)
                    if previous['kind']!=KIND or not self._provenance(scope,previous):
                        fail('LEXICAL_INDEX_REQUEST','Existing maintenance task has no verified owner request.')
                    return previous
                payload={'schema':'seraph.lexical-job/1','generation':generation,'mode':mode,
                         'requester':session.principal_id,'operation_id':operation_id}
                return self.queue._enqueue(scope,kind=KIND,dedupe_key=dedupe,
                    payload=payload,input_versions=[],max_attempts=3)
            return self.store._command(session,scope,'maintenance',operation_id,COMMAND,{'mode':mode},action)

    def _provenance(self, scope, job):
        payload=job['payload']
        if not valid_payload(payload):return False
        fingerprint=digest({'kind':COMMAND,'scope_id':scope,'payload':{'mode':payload['mode']}})
        return bool(self.store.db.execute('''SELECT 1 FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
            WHERE s.id=? AND o.principal_id=? AND o.operation_id=? AND o.input_digest=?
              AND json_extract(o.result_json,'$.id')=?''',
            (scope,payload['requester'],payload['operation_id'],fingerprint,job['id'])).fetchone())

    def run_one(self, session, scope, *, lease_seconds=60):
        with self.store.transaction():self._authorize(session,scope)
        job=self.queue.claim(session,scope,kinds=[KIND],lease_seconds=lease_seconds)
        if job is None:return None
        return self.complete(session,scope,job['id'],job['fencing_token'])

    def complete(self, session, scope, job_id, fencing_token):
        with self.store.transaction():
            self._authorize(session,scope)
            job=self.queue._read(scope,job_id)
            if job['kind']!=KIND:fail('INPUT_INVALID','Task is not lexical maintenance.')
            # A generic scoped queue producer must not trick an owner worker
            # into global maintenance by spoofing requester fields.
            if not self._provenance(scope,job):
                return self.queue.retry(session,scope,job_id,fencing_token,
                    error_code='LEXICAL_INDEX_REQUEST',retryable=False)
            marker={'schema':'seraph.lexical-completion/1','input_digest':job['input_digest']}
            def effect():
                self._authorize(session,scope)
                if job['payload']['mode']=='refresh':self.index.refresh()
                else:self.index.rebuild()
                return {'schema':'seraph.lexical-maintenance-result/1','mode':job['payload']['mode'],
                        'generation':job['payload']['generation'],'read_only':False}
            try:
                return self.queue.complete(session,scope,job_id,fencing_token,result=marker,effect=effect)
            except PlatformError as error:
                if error.code=='STALE_LEASE':raise
                return self.queue.retry(session,scope,job_id,fencing_token,error_code=error.code,
                    retryable=error.code in ('LEXICAL_INDEX_COVERAGE','LEXICAL_INDEX_INTEGRITY'))
