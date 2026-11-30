"""Explicit Git publication approvals and native-only durable write receipts."""
import json
from .core import fail,text,revision,digest,encode,PlatformError,identifier
from .plugins import PluginRegistry
from .queue import JobQueue
from .skill_git import SkillGit,verify
from .git_writer import validate_candidate
from .plugin_sdk import NativePluginHost

ACTIVE=('queued','retry_wait','running')


class GitPublication:
    def __init__(self,store):
        self.store=store;self.plugins=PluginRegistry(store);self.queue=JobQueue(store);self.skills=SkillGit(store)
    @staticmethod
    def repository(config):return {k:config[k] for k in ('repository_label','endpoint','branch')}
    def _get(self,session,scope,key):
        self.store._authorize(session,scope,'read')
        row=self.store.db.execute('SELECT * FROM git_publications WHERE id=? AND scope_id=? AND principal_id=?',(key,scope,session.principal_id)).fetchone()
        if row is None:fail('NOT_FOUND','Publication is unavailable for this identity.')
        return dict(row)
    def _prepared(self,key):
        row=self.store.db.execute('SELECT * FROM git_publication_preparations WHERE publication_id=?',(key,)).fetchone()
        return None if row is None else dict(row)
    def _tasks(self,key):
        return [dict(r) for r in self.store.db.execute('SELECT t.*,j.state,j.fencing_token,j.error_code,j.attempts FROM git_publication_tasks t JOIN jobs j ON j.id=t.job_id WHERE publication_id=? ORDER BY created_at,job_id',(key,))]
    def _latest_approval(self,key):
        row=self.store.db.execute('SELECT * FROM git_publication_approvals WHERE publication_id=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
        return None if row is None else dict(row)
    def _unresolved(self,key):
        # Checks address an attempt ID; two attempts at the same clock tick stay distinct.
        row=self.store.db.execute("""SELECT a.* FROM git_publication_attempts a LEFT JOIN git_publication_attempt_results r ON r.attempt_id=a.id
          WHERE a.publication_id=? AND (r.state IS NULL OR r.state='unknown') AND NOT EXISTS
          (SELECT 1 FROM git_publication_tasks t JOIN git_publication_check_results c ON c.job_id=t.job_id WHERE t.target_attempt_id=a.id)
          ORDER BY a.issued_at,a.id LIMIT 1""",(key,)).fetchone()
        return None if row is None else dict(row)
    def _enqueue(self,session,scope,key,kind,config,reason,*,approval=None,target=None):
        payload={'publication_id':key,'actor':session.principal_id,'nonce':identifier()}
        job=self.queue._enqueue(scope,kind='git.publication.'+kind+'/1',dedupe_key='git-publication:'+payload['nonce'],payload=payload,input_versions=[],max_attempts=1)
        self.store.db.execute('INSERT INTO git_publication_tasks VALUES (?,?,?,?,?,?,?,?,?,?)',(job['id'],key,kind,config,approval,target,session.principal_id,digest(payload),reason,self.store.clock()))
        return job['id']
    def request(self,session,scope_id,*,skill_id,skill_revision,base_observation_job_id,expected_revision,reason,operation_id):
        revision(skill_revision);revision(expected_revision);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session);value=self.plugins.require(session,scope_id,'git','repository.read')
            if value['revision']!=expected_revision:fail('REVISION_CONFLICT','Git settings changed.')
            exported=self.skills.export(session,scope_id,skill_id=skill_id,skill_revision=skill_revision)
            release=self.skills.skills.get(session,scope_id,skill_id,skill_revision=skill_revision)
            if release['state']!='published':fail('SKILL_NOT_PUBLISHED','Publish the selected Skill revision first.')
            observed=self.store.db.execute('SELECT * FROM git_repository_observations WHERE job_id=? AND scope_id=? AND principal_id=?',(base_observation_job_id,scope_id,session.principal_id)).fetchone()
            if observed is None or any(observed[k]!=v for k,v in self.repository(value['config']).items()):fail('GIT_BASE_UNTRUSTED','Use your own native observation of this exact repository and branch.')
            identity={'scope':scope_id,'principal':session.principal_id,'repository':self.repository(value['config']),'base':observed['commit_id'],'skill_id':skill_id,'revision':skill_revision,'document':exported['document']}
            key=digest(identity)
            if self.store.db.execute('SELECT 1 FROM git_publications WHERE id=?',(key,)).fetchone():return self.status(session,scope_id,publication_id=key)
            self.store.db.execute('INSERT INTO git_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)',(key,scope_id,session.principal_id,encode(value['config']),base_observation_job_id,observed['commit_id'],skill_id,skill_revision,encode(exported['document']),max(1,int(self.store.clock())),reason))
            self._enqueue(session,scope_id,key,'prepare',expected_revision,reason)
            return self.status(session,scope_id,publication_id=key)
        return self.store._command(session,scope_id,'write',operation_id,'git.publication_request',dict(skill_id=skill_id,skill_revision=skill_revision,base_observation_job_id=base_observation_job_id,expected_revision=expected_revision,reason=reason),action)
    def status(self,session,scope_id,*,publication_id):
        with self.store.transaction():
            p=self._get(session,scope_id,publication_id);prepared=self._prepared(publication_id);tasks=self._tasks(publication_id)
            confirmed=self.store.db.execute('SELECT * FROM git_publication_confirmations WHERE publication_id=?',(publication_id,)).fetchone()
            checks=[dict(r) for r in self.store.db.execute('SELECT c.job_id,c.state,c.observed_tip,c.observed_at,t.target_attempt_id FROM git_publication_check_results c JOIN git_publication_tasks t ON t.job_id=c.job_id WHERE t.publication_id=? ORDER BY c.observed_at,c.job_id',(publication_id,))]
            approval=self._latest_approval(publication_id);unresolved=self._unresolved(publication_id)
            return {'publication_id':publication_id,'skill_id':p['skill_id'],'skill_revision':p['skill_revision'],'repository':self.repository(json.loads(p['repository_json'])),'base_commit':p['base_commit'],
                'target_commit':None if not prepared else json.loads(prepared['proposal_json'])['proof']['commit_id'],
                'phase':'confirmed' if confirmed else 'needs_reconciliation' if unresolved else 'active' if any(t['state'] in ACTIVE for t in tasks) else 'prepared' if prepared else 'prepare_failed',
                'approval_revision':0 if approval is None else approval['revision'],'tasks':tasks,'checks':checks,
                'unresolved_attempt_id':None if unresolved is None else unresolved['id'],'confirmation':None if confirmed is None else {k:confirmed[k] for k in ('commit_id','observed_tip','branch','confirmed_at')},'signature_verified':False,'current_ref_unchecked':True}
    def list(self,session,scope_id,*,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded publication pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT id FROM git_publications WHERE scope_id=? AND principal_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,session.principal_id,after,limit+1)).fetchall()
            return {'items':[self.status(session,scope_id,publication_id=r['id']) for r in rows[:limit]],'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
    def preview(self,session,scope_id,*,publication_id):
        with self.store.transaction():
            p=self._get(session,scope_id,publication_id);prepared=self._prepared(publication_id);value=self.plugins.inspect(session,scope_id,plugin_id='git');status=self.status(session,scope_id,publication_id=publication_id)
            proposal=None if prepared is None else json.loads(prepared['proposal_json']);blockers=[]
            if not proposal:blockers.append('PREPARATION_REQUIRED')
            if not value['enabled']:blockers.append('PLUGIN_NOT_ENABLED')
            if not {'repository.read','repository.write'}<=set(value['effective_grants']):blockers.append('WRITE_GRANT_REQUIRED')
            if not value['config'] or self.repository(value['config'])!=self.repository(json.loads(p['repository_json'])):blockers.append('GIT_REPOSITORY_CHANGED')
            if status['confirmation']:blockers.append('ALREADY_CONFIRMED')
            if status['unresolved_attempt_id']:blockers.append('RECONCILIATION_REQUIRED')
            if any(t['state'] in ACTIVE for t in status['tasks']):blockers.append('TASK_ACTIVE')
            if any(c['state']=='conflict' for c in status['checks']):blockers.append('GIT_REF_CHANGED')
            current=self.skills.skills.get(session,scope_id,p['skill_id'])
            result={'current_published_revision':current['revision'],'current_release_version':current['release_version'],'publication_id':publication_id,'status':status,'expected_revision':value['revision'],'expected_approval_revision':status['approval_revision'],'config':value['config'],'blockers':blockers,
                    'proposal_digest':None if not prepared else prepared['proposal_digest'],'path':'skills/'+p['skill_id']+'/skill.json','previous_content':None if not proposal else proposal['previous_content'],'document':json.loads(p['document_json']),'network_request_made':False}
            return {**result,'plan_digest':digest(result)}
    def approve(self,session,scope_id,*,publication_id,expected_revision,expected_approval_revision,plan_digest,reason,operation_id):
        revision(expected_revision);revision(expected_approval_revision,zero=True);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session);plan=self.preview(session,scope_id,publication_id=publication_id)
            if plan['expected_revision']!=expected_revision or plan['expected_approval_revision']!=expected_approval_revision or plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Read and approve the current exact publication plan.')
            if plan['blockers']:fail('GIT_PUBLICATION_BLOCKED','Resolve publication blockers before approving a push.')
            rev=expected_approval_revision+1;job=self._enqueue(session,scope_id,publication_id,'push',expected_revision,reason,approval=rev)
            self.store.db.execute('INSERT INTO git_publication_approvals VALUES (?,?,?,?,?,?,?,?,?)',(publication_id,rev,job,expected_revision,plan_digest,plan['proposal_digest'],session.principal_id,reason,self.store.clock()))
            return self.status(session,scope_id,publication_id=publication_id)
        return self.store._command(session,scope_id,'write',operation_id,'git.publication_approve',dict(publication_id=publication_id,expected_revision=expected_revision,expected_approval_revision=expected_approval_revision,plan_digest=plan_digest,reason=reason),action)
    def observe(self,session,scope_id,*,publication_id,expected_revision,reason,operation_id):
        revision(expected_revision);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session);p=self._get(session,scope_id,publication_id);v=self.plugins.require(session,scope_id,'git','repository.read')
            if v['revision']!=expected_revision or self.repository(v['config'])!=self.repository(json.loads(p['repository_json'])):fail('REVISION_CONFLICT','Use the same repository and current read configuration.')
            if self._prepared(publication_id) is None:fail('GIT_PUBLICATION_BLOCKED','Prepare a candidate first.')
            if any(t['state'] in ACTIVE for t in self._tasks(publication_id)):fail('GIT_PUBLICATION_BLOCKED','Wait for or cancel the active task before reconciliation.')
            attempt=self._unresolved(publication_id);approval=self._latest_approval(publication_id)
            self._enqueue(session,scope_id,publication_id,'observe',expected_revision,reason,approval=None if approval is None else approval['revision'],target=None if attempt is None else attempt['id'])
            return self.status(session,scope_id,publication_id=publication_id)
        return self.store._command(session,scope_id,'write',operation_id,'git.publication_observe',dict(publication_id=publication_id,expected_revision=expected_revision,reason=reason),action)
    def prepare_retry(self,session,scope_id,*,publication_id,expected_task_job_id,expected_fencing_token,expected_revision,reason,operation_id):
        revision(expected_fencing_token);revision(expected_revision);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session);p=self._get(session,scope_id,publication_id);v=self.plugins.require(session,scope_id,'git','repository.read');tasks=self._tasks(publication_id)
            old=next((t for t in tasks if t['job_id']==expected_task_job_id),None)
            if not old or old['kind']!='prepare' or old['state'] not in ('failed','cancelled') or old['fencing_token']!=expected_fencing_token or self._prepared(publication_id) or any(t['state'] in ACTIVE for t in tasks):fail('REVISION_CONFLICT','Read the latest failed preparation before retrying.')
            if v['revision']!=expected_revision or self.repository(v['config'])!=self.repository(json.loads(p['repository_json'])):fail('REVISION_CONFLICT','Repository or configuration changed.')
            self._enqueue(session,scope_id,publication_id,'prepare',expected_revision,reason)
            return self.status(session,scope_id,publication_id=publication_id)
        return self.store._command(session,scope_id,'write',operation_id,'git.publication_prepare_retry',dict(publication_id=publication_id,expected_task_job_id=expected_task_job_id,expected_fencing_token=expected_fencing_token,expected_revision=expected_revision,reason=reason),action)
    def _confirm(self,session,scope,p,task,proposal,result):
        key=p['id'];old=self.store.db.execute('SELECT 1 FROM git_publication_confirmations WHERE publication_id=?',(key,)).fetchone()
        if old:return
        if result['state']!='confirmed' or result['proof']!=proposal['proof']:fail('GIT_PUBLICATION_PROOF','Native confirmation differs from the approved commit.')
        repo=json.loads(p['repository_json']);self.store.db.execute('INSERT INTO git_publication_confirmations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(key,scope,repo['repository_label'],repo['endpoint'],repo['branch'],task['configuration_revision'],proposal['proof']['commit_id'],result['tip'],encode(result['proof']),session.principal_id,self.store.clock()))
        document,provenance=verify(result['proof'])
        previous=self.store.db.execute("SELECT id,skill_revision FROM skill_git_links WHERE scope_id=? AND repository_label=? AND commit_id=? AND path=? AND direction='release'",(scope,repo['repository_label'],provenance['commit_id'],provenance['path'])).fetchone()
        if previous and previous['skill_revision']!=p['skill_revision']:fail('SKILL_GIT_RELEASE','Existing binding addresses another release.')
        link=previous['id'] if previous else self.skills._link(session,scope,{'skill_id':p['skill_id'],'repository_label':repo['repository_label'],'provenance':provenance},p['skill_revision'],'release','Native Git publication confirmation','git-publication:'+key)
        self.store.db.execute('INSERT INTO skill_git_publication_links VALUES (?,?)',(link,key))
    def process_one(self,session,scope_id,*,kind,writer):
        if kind not in ('prepare','push','observe'):fail('INPUT_INVALID','Use a native publication stage.')
        with self.store.transaction():
            self.store._admin(session);job=self.queue.claim(session,scope_id,kinds=['git.publication.'+kind+'/1'],lease_seconds=600)
            if job is None:return {'state':'idle'}
        task=None;p=None;attempt=None;binding=None
        def guard():
            nonlocal task,p,binding
            with self.store.transaction():
                self.store._admin(session);self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                row=self.store.db.execute('SELECT * FROM git_publication_tasks WHERE job_id=?',(job['id'],)).fetchone()
                if row is None or row['principal_id']!=session.principal_id or row['payload_digest']!=digest(job['payload']) or row['kind']!=kind:fail('GIT_REQUEST_UNTRUSTED','Only recorded native publication tasks may access Git.')
                task=dict(row);p=self._get(session,scope_id,task['publication_id'])
                if binding is None:binding=NativePluginHost(self.store).bind(session,scope_id,plugin_id='git',configuration_revision=task['configuration_revision'],capabilities=['repository.read','repository.write'] if kind=='push' else ['repository.read'])
                v=binding.check()
                if v['revision']!=task['configuration_revision'] or self.repository(v['config'])!=self.repository(json.loads(p['repository_json'])):fail('GIT_CONFIGURATION_CHANGED','Review changed Git settings before continuing.')
                doc=binding.core('skill.export',{'skill_id':p['skill_id'],'skill_revision':p['skill_revision']})['document']
                if doc!=json.loads(p['document_json']):fail('GIT_PUBLICATION_PROOF','Published Skill snapshot differs.')
                if kind=='push':
                    approved=self._latest_approval(p['id']);prepared=self._prepared(p['id'])
                    if not approved or approved['revision']!=task['approval_revision'] or approved['task_job_id']!=job['id'] or not prepared or approved['proposal_digest']!=prepared['proposal_digest']:fail('GIT_APPROVAL_REQUIRED','Only the exact current approved candidate may be pushed.')
                return v['config']
        try:
            config=guard();document=json.loads(p['document_json']);content=encode(document)+'\n'
            if kind=='prepare':
                proposal=writer.prepare(config,p['base_commit'],document,content,p['id'],p['requested_at'],before_request=guard)
                validate_candidate(proposal,document,p['base_commit'],p['id'],p['requested_at']);outcome={'state':'prepared','commit_id':proposal['proof']['commit_id']}
                def effect():
                    guard();self.store.db.execute('INSERT INTO git_publication_preparations VALUES (?,?,?,?,?)',(p['id'],encode(proposal),digest(proposal),session.principal_id,self.store.clock()));return outcome
            else:
                prepared=self._prepared(p['id'])
                if not prepared:fail('GIT_PUBLICATION_BLOCKED','Preparation is unavailable.')
                proposal=json.loads(prepared['proposal_json']);validate_candidate(proposal,document,p['base_commit'],p['id'],p['requested_at'])
                def before_push():
                    nonlocal attempt
                    with self.store.transaction():
                        guard()
                        if self._unresolved(p['id']):fail('GIT_RECONCILIATION_REQUIRED','Observe any previous attempt before writing again.')
                        attempt=digest({'publication':p['id'],'job':job['id'],'fence':job['fencing_token']})
                        self.store.db.execute('INSERT INTO git_publication_attempts VALUES (?,?,?,?,?,?,?)',(attempt,p['id'],job['id'],job['fencing_token'],proposal['proof']['commit_id'],session.principal_id,self.store.clock()))
                if kind=='push':
                    if self._unresolved(p['id']):fail('GIT_RECONCILIATION_REQUIRED','Observe any previous attempt before writing again.')
                    result=writer.push(config,proposal,document,content,before_request=guard,before_push=before_push)
                else:result=writer.observe(config,proposal,before_request=guard)
                guard()
                if result['state'] not in ('confirmed','not_applied','conflict'):fail('GIT_PUBLICATION_PROOF','Invalid native observation state.')
                if result['state']=='confirmed' and result['proof']!=proposal['proof']:fail('GIT_PUBLICATION_PROOF','Native proof differs.')
                outcome={'state':result['state'],'commit_id':proposal['proof']['commit_id'],'observed_tip':result['tip']}
                def effect():
                    guard()
                    if kind=='observe':self.store.db.execute('INSERT INTO git_publication_check_results VALUES (?,?,?,?,?,?)',(job['id'],result['state'],result['tip'],None if result['proof'] is None else encode(result['proof']),session.principal_id,self.store.clock()))
                    if result['state']=='confirmed':self._confirm(session,scope_id,p,task,proposal,result)
                    if attempt:self.store.db.execute('INSERT INTO git_publication_attempt_results VALUES (?,?,?,?,?,?)',(attempt,'confirmed' if result['state']=='confirmed' else 'unknown',None,result['tip'],session.principal_id,self.store.clock()))
                    return outcome
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=outcome,effect=effect)
        except PlatformError as error:
            if attempt:
                with self.store.transaction():self.store.db.execute('INSERT OR IGNORE INTO git_publication_attempt_results VALUES (?,?,?,?,?,?)',(attempt,'unknown',error.code,None,session.principal_id,self.store.clock()))
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=error.code,retryable=False)
