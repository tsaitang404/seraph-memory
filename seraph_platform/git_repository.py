"""Configured native Git repository reads; queued work never publishes a Skill."""
import re
from .core import fail,text,digest,PlatformError,revision
from .plugins import PluginRegistry
from .queue import JobQueue
from .plugin_sdk import NativePluginHost
from .skill_git import path_parts,verify


class GitRepository:
    def __init__(self,store):self.store=store;self.plugins=PluginRegistry(store);self.queue=JobQueue(store)
    def get(self,session,scope_id):
        value=self.plugins.get(session,scope_id,plugin_id='git')
        observed=self.store.db.execute('SELECT commit_id,branch,observed_at FROM git_repository_observations WHERE scope_id=? AND configuration_revision=? ORDER BY observed_at DESC,job_id LIMIT 1',(scope_id,value['revision'])).fetchone()
        return {**value,'state':'repository_observed' if observed else 'configured_not_checked' if value['revision'] else 'not_configured','last_observation':dict(observed) if observed else None,'credentials_stored':False,'credential_validity_verified':False,'automatic_publish':False}
    def configure(self,session,scope_id,*,values,enabled,expected_revision,reason,operation_id):
        with self.store.transaction():
            current=self.plugins.get(session,scope_id,plugin_id='git')
            if 'repository.write' in current['grants']:fail('GIT_WRITE_SETTINGS_REVIEW','Use plugin review to change repository settings or write grants explicitly.')
            return self.plugins.configure(session,scope_id,plugin_id='git',enabled=enabled,grants=['repository.read'] if enabled else [],config=values,expected_revision=expected_revision,reason=reason,operation_id=operation_id)
    def request(self,session,scope_id,*,commit_id,path='',expected_revision,reason,operation_id):
        reason=text(reason,'reason',1500)
        if path:path_parts(path)
        elif path!='':fail('SKILL_GIT_PATH','Use an empty path for a branch-only observation.')
        revision(expected_revision)
        if not isinstance(commit_id,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',commit_id):fail('SKILL_GIT_PROOF','Use an exact expected commit.')
        def action():
            self.store._admin(session);value=self.plugins.require(session,scope_id,'git','repository.read')
            if value['revision']!=expected_revision:fail('REVISION_CONFLICT','Git settings changed.')
            payload={'actor':session.principal_id,'configuration_revision':expected_revision,'commit_id':commit_id,'path':path}
            job=self.queue._enqueue(scope_id,kind='git.repository.read/1',dedupe_key='git-read:'+digest(payload),payload=payload,input_versions=[],max_attempts=1)
            old=self.store.db.execute('SELECT * FROM git_repository_requests WHERE job_id=?',(job['id'],)).fetchone()
            if not old:self.store.db.execute('INSERT INTO git_repository_requests VALUES (?,?,?,?,?,?,?)',(job['id'],scope_id,session.principal_id,expected_revision,digest(payload),reason,self.store.clock()))
            return {'job_id':job['id'],'state':job['state'],'network_request_made':False,'skill_imported':False}
        return self.store._command(session,scope_id,'write',operation_id,'git.repository_request',dict(commit_id=commit_id,path=path,expected_revision=expected_revision,reason=reason),action)
    def status(self,session,scope_id,*,job_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            req=self.store.db.execute('SELECT * FROM git_repository_requests WHERE job_id=? AND scope_id=? AND principal_id=?',(job_id,scope_id,session.principal_id)).fetchone()
            if not req:fail('NOT_FOUND','Git read request is unavailable.')
            job=self.queue.get(session,scope_id,job_id);observation=self.store.db.execute('SELECT * FROM git_repository_observations WHERE job_id=?',(job_id,)).fetchone()
            return {'job_id':job_id,'state':job['state'],'fencing_token':job['fencing_token'],'attempts':job['attempts'],'error_code':job['error_code'],'observation':dict(observation) if observation else None,'proof':job['result']['proof'] if observation and job['state']=='succeeded' else None,'snapshot':job['result'].get('snapshot') if observation and job['state']=='succeeded' else None,'skill_imported':False,'signature_verified':False}
    def retry(self,session,scope_id,*,job_id,expected_fencing_token,reason,operation_id):
        revision(expected_fencing_token);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session);self.store._authorize(session,scope_id,'work')
            status=self.status(session,scope_id,job_id=job_id);job=self.queue.get(session,scope_id,job_id)
            req=self.store.db.execute('SELECT * FROM git_repository_requests WHERE job_id=?',(job_id,)).fetchone()
            current=self.plugins.require(session,scope_id,'git','repository.read')
            if req['payload_digest']!=digest(job['payload']) or current['revision']!=req['configuration_revision']:fail('GIT_CONFIGURATION_CHANGED','Review a new request after changing settings.')
            if status['state'] not in ('failed','cancelled') or status['fencing_token']!=expected_fencing_token or status['observation']:fail('REVISION_CONFLICT','Read the terminal request and reconcile any observation first.')
            maximum=max(job['max_attempts'],job['attempts']+1)
            if maximum>100:fail('GIT_RETRY_LIMIT','Explicit retry limit reached.')
            self.store.db.execute("UPDATE jobs SET state='queued',max_attempts=?,run_after=?,lease_until=NULL,fencing_token=fencing_token+1,retry_digest=NULL,error_code=NULL,updated_at=? WHERE id=?",(maximum,self.store.clock(),self.store.clock(),job_id))
            return {'job_id':job_id,'state':'queued','reason':reason,'network_request_made':False}
        return self.store._command(session,scope_id,'write',operation_id,'git.repository_retry',dict(job_id=job_id,expected_fencing_token=expected_fencing_token,reason=reason),action)

    def list(self,session,scope_id,*,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded request pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT job_id FROM git_repository_requests WHERE scope_id=? AND principal_id=? AND job_id>? ORDER BY job_id LIMIT ?',(scope_id,session.principal_id,after,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                status=self.status(session,scope_id,job_id=row['job_id']);status.pop('proof',None);status.pop('snapshot',None);items.append(status)
            return {'items':items,'next_after':rows[limit-1]['job_id'] if len(rows)>limit else None}

    def process_one(self,session,scope_id,*,fetcher):
        with self.store.transaction():
            self.store._admin(session);job=self.queue.claim(session,scope_id,kinds=['git.repository.read/1'],lease_seconds=180)
            if job is None:return {'state':'idle'}
        binding=None
        def guard():
            nonlocal binding
            with self.store.transaction():
                self.store._admin(session);self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                req=self.store.db.execute('SELECT * FROM git_repository_requests WHERE job_id=? AND scope_id=?',(job['id'],scope_id)).fetchone()
                if not req or req['principal_id']!=session.principal_id or req['payload_digest']!=digest(job['payload']):fail('GIT_REQUEST_UNTRUSTED','Only a recorded host-owned request may access the repository.')
                if binding is None:binding=NativePluginHost(self.store).bind(session,scope_id,plugin_id='git',configuration_revision=req['configuration_revision'],capabilities=['repository.read'])
                value=binding.check()
                return value['config']
        try:
            values=guard();result=fetcher.fetch(values,job['payload']['commit_id'],job['payload']['path'],before_request=guard)
            guard()
            if job['payload']['path']:
                document,provenance=verify(result['proof'])
                from .skill_git import SkillGit
                SkillGit(self.store)._document(document)
            else:
                from .git_transport import verify_snapshot
                provenance={'commit_id':verify_snapshot(result['snapshot']),'path':''}
                if result['proof'] is not None:fail('GIT_FETCH_RESULT','Branch-only reads cannot substitute a Skill proof.')
            if provenance['commit_id']!=job['payload']['commit_id'] or provenance['path']!=job['payload']['path']:fail('GIT_FETCH_RESULT','Returned object differs from the approved request.')
            outcome={'proof':result['proof'],'snapshot':result.get('snapshot'),'repository_read_succeeded':True,'credential_used':result['credential_used'],'signature_verified':False}
            def effect():
                guard();self.store.db.execute('INSERT INTO git_repository_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(job['id'],scope_id,job['payload']['configuration_revision'],values['repository_label'],values['endpoint'],values['branch'],provenance['commit_id'],provenance['path'],digest(result['proof'] if result['proof'] is not None else result['snapshot']),session.principal_id,self.store.clock()))
                return outcome
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=outcome,effect=effect)
        except PlatformError as e:return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=e.code,retryable=False)
