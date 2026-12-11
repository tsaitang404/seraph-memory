"""Durable local scope barrier; never stops external Agents or remote services."""
import json
from .core import fail,text,revision,encode
from .privacy import credential_like


class ScopeMaintenance:
    def __init__(self,store):self.store=store

    def _read(self,scope):
        row=self.store.db.execute('''SELECT r.* FROM scope_maintenance_heads h JOIN scope_maintenance_revisions r
            ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?''',(scope,)).fetchone()
        if not row:return {'scope_id':scope,'revision':0,'frozen':False,'outbox_watermark':None,'interrupted_jobs':0,'exhausted_interrupted_jobs':0}
        interrupted=json.loads(row['interrupted_jobs_json'])
        return {'scope_id':scope,'revision':row['revision'],'frozen':bool(row['frozen']),'reason':row['reason'],
            'outbox_watermark':row['outbox_watermark'],'created_at':row['created_at'],
            'interrupted_jobs':len(interrupted),'exhausted_interrupted_jobs':sum(item['attempts']>=item['max_attempts'] for item in interrupted)}

    def get(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read',recovery_metadata=True)
            return self._read(scope_id)

    def _remote_quiet(self,scope):
        # expected_present does not prove that an earlier network request has
        # finished. Unknown/conflicting/no-op attempts require explicit drain.
        unresolved=self.store.db.execute('''SELECT a.id FROM trilium_push_attempts a WHERE a.scope_id=?
            AND COALESCE((SELECT o.state FROM trilium_push_observations o WHERE o.attempt_id=a.id ORDER BY o.revision DESC LIMIT 1),'unknown')!='target_present' LIMIT 1''',(scope,)).fetchone()
        adoption=self.store.db.execute('SELECT a.id FROM trilium_adoption_attempts a LEFT JOIN trilium_adoption_confirmations c ON c.adoption_id=a.adoption_id WHERE a.scope_id=? AND c.adoption_id IS NULL LIMIT 1',(scope,)).fetchone()
        from .sync_identity_interlock import identity_review_interlock
        if identity_review_interlock(self.store,scope):
            fail('SCOPE_REMOTE_NOT_QUIET','Reconcile the existing identity review attempt before establishing a barrier.')
        plugin=self.store.db.execute('''SELECT a.id FROM plugin_sync_attempts a JOIN jobs j ON j.id=a.job_id
            LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.scope_id=? AND j.attempts>0
            AND (r.attempt_id IS NULL OR (j.state='running' AND j.lease_until>?)) LIMIT 1''',(scope,self.store.clock())).fetchone()
        if plugin:fail('SCOPE_REMOTE_NOT_QUIET','Reconcile the existing plugin delivery before establishing a barrier.')
        if adoption:fail('SCOPE_REMOTE_NOT_QUIET','Resolve the existing adoption attempt before establishing a barrier.')
        if unresolved:fail('SCOPE_REMOTE_NOT_QUIET','Resolve or drain the existing remote attempt before establishing a barrier.')
        if self.store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND kind='trilium.push/1' AND state='running' AND lease_until>? LIMIT 1",
                (scope,self.store.clock())).fetchone():fail('SCOPE_REMOTE_NOT_QUIET','An external push lease is still active; drain it first.')

    def configure(self,session,scope_id,*,frozen,expected_revision,reason,operation_id):
        if type(frozen) is not bool:fail('INPUT_INVALID','Frozen must be a boolean.')
        revision(expected_revision,zero=True);reason=text(reason,'reason',2000)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in maintenance reasons.')
        payload=dict(frozen=frozen,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                old=self._read(scope_id)
                if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Maintenance state changed; read it again.')
                if old['frozen']==frozen:return {**old,'changed':False,'fresh_read_required':True}
                from .forgetting_catalog import ForgettingCatalog
                recovery=ForgettingCatalog(self.store)
                proof=recovery.before_unfreeze(session,scope_id,old['revision']) if not frozen else None
                interrupted=[]
                if frozen:
                    self._remote_quiet(scope_id)
                    rows=self.store.db.execute("SELECT id,fencing_token,attempts,max_attempts FROM jobs WHERE scope_id=? AND state='running' ORDER BY id LIMIT 1001",(scope_id,)).fetchall()
                    if len(rows)>1000:fail('SCOPE_DRAIN_REQUIRED','Drain running tasks before establishing this bounded barrier.')
                    interrupted=[dict(row) for row in rows]
                    # Preserve attempt history and finite retry budgets. Expired
                    # fenced leases can be reclaimed after resume, or fail if
                    # their original budget is exhausted. Never grant retries.
                    self.store.db.execute("UPDATE jobs SET fencing_token=fencing_token+1,lease_until=?,error_code='SCOPE_MAINTENANCE',updated_at=? WHERE scope_id=? AND state='running'",
                        (self.store.clock(),self.store.clock(),scope_id))
                new=old['revision']+1
                self.store._event(scope_id,'scope_maintenance',scope_id,new,'scope.maintenance_changed',operation_id)
                watermark=self.store.db.execute('SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=?',(scope_id,)).fetchone()[0]
                self.store.db.execute('INSERT INTO scope_maintenance_revisions VALUES (?,?,?,?,?,?,?,?,?)',
                    (scope_id,new,int(frozen),reason,encode(interrupted),watermark,session.principal_id,operation_id,self.store.clock()))
                self.store.db.execute('INSERT INTO scope_maintenance_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,new))
                recovery.released(session,scope_id,proof,new,reason,operation_id)
                return {**self._read(scope_id),'changed':True,'fresh_read_required':True}
            return self.store._command(session,scope_id,'maintenance',operation_id,'scope.maintenance_configure',payload,action)
