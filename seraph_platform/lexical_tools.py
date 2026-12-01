"""Authenticated tool signatures for existing owner-only index maintenance."""
from .core import fail
from .lexical_jobs import LexicalMaintenanceJobs,KIND
from .lexical_policy import LexicalSchedulePolicy
from .lexical_index import NORMALIZATION_VERSION

class LexicalMaintenanceTools:
    def __init__(self,store,*,retrieval_enabled=False):
        if type(retrieval_enabled) is not bool:raise ValueError('Boolean retrieval switch required')
        self.retrieval_enabled=retrieval_enabled
        self.store=store;self.jobs=LexicalMaintenanceJobs(store);self.policy=LexicalSchedulePolicy(store)

    def policy_get(self,session,scope_id,*,policy_revision=None):
        return self.policy.get(session,scope_id,policy_revision=policy_revision)

    def policy_configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
        return self.policy.configure(session,scope_id,values=values,expected_revision=expected_revision,reason=reason,operation_id=operation_id)

    def inspect(self,session,scope_id):
        with self.store.transaction(read_only=True):
            self.jobs._authorize(session,scope_id)
            principal=self.store._principal(session)
            anchor=self.jobs._anchor(principal['workspace_id'])
            head=self.store.db.execute('SELECT format,state,watermark,normalization FROM lexical_index_meta WHERE id=1').fetchone()
            current=bool(head and tuple(head)==(1,'ready',self.jobs.index._generation(),NORMALIZATION_VERSION) and self.jobs.index._tracking_intact())
            rows=self.store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND kind=? ORDER BY updated_at DESC,id DESC LIMIT 25',(scope_id,KIND)).fetchall()
            jobs=[]
            for row in rows:
                job=self.jobs.queue._decode(row);verified=self.jobs._provenance(scope_id,job)
                jobs.append({'job_id':job['id'],'state':job['state'],'mode':job['payload'].get('mode') if verified else None,
                    'fencing_token':job['fencing_token'],'error_code':job['error_code'],'provenance_verified':verified})
            return {'schema':'seraph.lexical-maintenance/1','scope_id':scope_id,'anchor_configured':anchor==scope_id,
                    'checkpoint_current':current,'read_only':True,'worker_observed':False,'retrieval_enabled':self.retrieval_enabled,
                    'jobs':jobs,'jobs_limit':25,'job_list_complete':len(rows)<25}

    def enqueue(self,session,scope_id,*,mode='refresh',operation_id):
        return self.jobs.enqueue(session,scope_id,operation_id=operation_id,mode=mode)

    def run_one(self,session,scope_id,*,lease_seconds=60):
        return self.jobs.run_one(session,scope_id,lease_seconds=lease_seconds)

    def restart_failed(self,session,scope_id,job_id,*,expected_fencing_token,reason,operation_id):
        return self.jobs.restart_failed(session,scope_id,job_id,expected_fencing_token=expected_fencing_token,reason=reason,operation_id=operation_id)

    def recover_completed(self,session,scope_id,job_id,*,expected_fencing_token,reason,operation_id):
        return self.jobs.recover_completed_rebuild(session,scope_id,job_id,expected_fencing_token=expected_fencing_token,reason=reason,operation_id=operation_id)
