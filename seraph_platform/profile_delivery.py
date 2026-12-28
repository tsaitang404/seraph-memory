"""Profile delivery plans, trusted queued requests and existing-binding receipts."""
import json
from contextlib import ExitStack
from .core import digest,fail,text,PlatformError
from .queue import JobQueue
from .client import ClientError
from .profiles import Profiles
from .plugins import PluginRegistry
from .config_sync import ConfigDocuments,note_decode,document_text

class ProfileDelivery:
    def __init__(self,store):self.store=store

    def preview(self,session,scope_id,*,preset_id=None,instance_id=None):
        with self.store.transaction():
            profiles=Profiles(self.store);context=profiles.context(session,scope_id,preset_id=preset_id)
            plugins=PluginRegistry(self.store);hermes=plugins.get(session,scope_id,plugin_id='hermes');trilium=plugins.get(session,scope_id,plugin_id='trilium')
            reasons=[];targets=[];selection=context['selection'];preset=context['preset']
            if not preset:reasons.append('PROFILE_SELECTION_REQUIRED')
            elif selection['preset_id']!=preset['preset_id']:reasons.append('PROFILE_SELECTION_REQUIRED')
            for name,plugin,read,write in [('hermes',hermes,'files.read','files.write'),('trilium',trilium,'notes.read','notes.write')]:
                if not plugin['enabled'] or read not in plugin['grants']:reasons.append(name.upper()+'_READ_DISABLED')
                if write not in plugin['grants']:reasons.append(name.upper()+'_WRITE_DISABLED')
            if not context['files']:reasons.append('PROFILE_CONTEXT_EMPTY')
            for f in context['files']:
                if f['visibility']=='private':
                    reasons.append('PRIVATE_DESTINATION_NOT_AUTHORIZED');continue
                relative={'soul.md':'SOUL.md','user.md':'memories/USER.md'}.get(f['path_key'])
                if relative is None:reasons.append('PROFILE_PATH_NOT_BOUND');continue
                if instance_id is None:
                    row=self.store.db.execute('SELECT id FROM plugin_documents WHERE scope_id=? AND profile_id=? AND relative_path=?',(scope_id,hermes['config'].get('profile_id',''),relative)).fetchone()
                else:
                    row=self.store.db.execute('SELECT id FROM plugin_documents WHERE scope_id=? AND instance_id=? AND profile_id=? AND relative_path=?',(scope_id,instance_id,hermes['config'].get('profile_id',''),relative)).fetchone()
                if not row:reasons.append('EXISTING_DOCUMENT_REQUIRED');continue
                d=ConfigDocuments(self.store).get(session,scope_id,document_id=row['id'])
                if d['baseline']['state']!='synced' or d['source']['content']!=d['baseline']['content']:reasons.append('DOCUMENT_RECONCILIATION_REQUIRED')
                pending=self.store.db.execute('''SELECT 1 FROM plugin_sync_attempts a JOIN jobs j ON j.id=a.job_id
                    LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.document_id=? AND
                    (r.attempt_id IS NULL OR (j.state='running' AND j.lease_until>?)) LIMIT 1''',(d['id'],self.store.clock())).fetchone()
                if pending:reasons.append('DOCUMENT_SYNC_IN_FLIGHT')
                cache_revision=None
                if d['cache_id']:
                    from .cache import MemoryCache
                    cached=MemoryCache(self.store).get(session,scope_id,d['cache_id']);cache_revision=cached['revision']
                    if cached['auto_compress']:reasons.append('PROFILE_CACHE_AUTO_COMPRESSION_ENABLED')
                targets.append({'cache_revision':cache_revision,'file_id':f['id'],'file_revision':f['revision'],'path':f['path'],'document_id':d['id'],'profile_id':d['profile_id'],'relative_path':relative,'note_id':d['note_id'],'cache_id':d['cache_id'],'document_revision':d['revision'],'source_id':d['source_id'],'source_revision':d['source']['revision'],'current_content':d['source']['content'],'desired_content':f['content'],'changed':f['content']!=d['source']['content']})
            # Missing/disabled slots need an explicit clear/load policy, never silent inheritance.
            if {t['relative_path'] for t in targets}!={'SOUL.md','memories/USER.md'}:reasons.append('PROFILE_DESTINATION_SET_INCOMPLETE')
            result={'state':'blocked' if reasons else 'metadata_ready','reasons':sorted(set(reasons)),'selection':selection,'preset_id':preset['preset_id'] if preset else None,'preset_revision':preset['revision'] if preset else None,'plugin_revisions':{'hermes':hermes['revision'],'trilium':trilium['revision']},'targets':targets,'host_files_changed':False,'persistent_intent_created':False,'fresh_endpoint_observation_required':True,'host_delivery':context['host_delivery']}
            return {**result,'plan_digest':digest(result)}


    def stage(self,session,scope_id,*,preset_id,plan_digest,reason,operation_id):
        reason=text(reason,'reason',1500);document_text(reason);plan_digest=text(plan_digest,'plan_digest',64)
        def action():
            self.store._admin(session);self.store._authorize(session,scope_id,'work')
            plan=self.preview(session,scope_id,preset_id=preset_id)
            if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Read the current delivery preview.')
            if plan['state']!='metadata_ready':fail('PROFILE_DELIVERY_BLOCKED','Resolve the recorded delivery conditions first.')
            versions=[{'type':'profile_preset','id':preset_id,'revision':plan['preset_revision']}]
            for target in plan['targets']:
                versions.extend([{'type':'plugin_document','id':target['document_id'],'revision':target['document_revision']},{'type':'source','id':target['source_id'],'revision':target['source_revision']}])
                if target['cache_id']:versions.append({'type':'cache','id':target['cache_id'],'revision':target['cache_revision']})
            payload={'schema':'seraph.profile-apply/1','actor':session.principal_id,'plan':plan}
            queue=JobQueue(self.store);job=queue._enqueue(scope_id,kind='profile.apply/1',dedupe_key='profile-apply:'+digest([scope_id,session.principal_id,plan_digest]),payload=payload,input_versions=versions,max_attempts=3)
            old=self.store.db.execute('SELECT * FROM profile_delivery_requests WHERE job_id=?',(job['id'],)).fetchone()
            if old:
                if old['payload_digest']!=digest(payload) or old['principal_id']!=session.principal_id:fail('PROFILE_REQUEST_UNTRUSTED','Existing request differs.')
            else:
                self.store.db.execute('INSERT INTO profile_delivery_requests VALUES (?,?,?,?,?,?,?,?)',(job['id'],scope_id,session.principal_id,preset_id,digest(payload),reason,operation_id,self.store.clock()))
                self.store._event(scope_id,'profile_delivery',job['id'],1,'profile.delivery_requested',operation_id)
            return {'job_id':job['id'],'state':job['state'],'host_files_changed':False,'agent_load_confirmed':False}
        return self.store._command(session,scope_id,'write',operation_id,'profile.delivery_stage',dict(preset_id=preset_id,plan_digest=plan_digest,reason=reason),action)

    def retry(self,session,scope_id,*,job_id,expected_fencing_token,reason,operation_id):
        from .core import revision
        revision(expected_fencing_token);reason=text(reason,'reason',1500);document_text(reason)
        def action():
            self.store._admin(session);self.store._authorize(session,scope_id,'work')
            queue=JobQueue(self.store);job=queue.get(session,scope_id,job_id)
            req=self.store.db.execute('SELECT * FROM profile_delivery_requests WHERE job_id=? AND scope_id=?',(job_id,scope_id)).fetchone()
            if not req or req['principal_id']!=session.principal_id or req['payload_digest']!=digest(job['payload']):fail('PROFILE_REQUEST_UNTRUSTED','Retry only the existing host-owned request.')
            if job['state'] not in ('failed','cancelled') or job['fencing_token']!=expected_fencing_token:fail('REVISION_CONFLICT','Read the current terminal request first.')
            plan=self.preview(session,scope_id,preset_id=req['preset_id'])
            if plan['state']!='metadata_ready' or plan['plan_digest']!=job['payload']['plan']['plan_digest']:fail('PROFILE_PLAN_STALE','Use a new reviewed plan after input changes.')
            if self.store.db.execute('SELECT 1 FROM profile_binding_revisions WHERE delivery_job_id=?',(job_id,)).fetchone():fail('PROFILE_REQUEST_HAS_EFFECTS','Reconcile recorded effects rather than replaying staging.')
            maximum=max(job['max_attempts'],job['attempts']+1)
            if maximum>100:fail('PROFILE_RETRY_LIMIT','Request exceeded its explicit retry limit.')
            self.store.db.execute("UPDATE jobs SET state='queued',max_attempts=?,run_after=?,lease_until=NULL,fencing_token=fencing_token+1,retry_digest=NULL,error_code=NULL,updated_at=? WHERE id=?",(maximum,self.store.clock(),self.store.clock(),job_id))
            self.store._event(scope_id,'profile_delivery',job_id,expected_fencing_token+1,'profile.delivery_retry_requested',operation_id)
            return {'job_id':job_id,'state':'queued','host_files_changed':False,'reason':reason}
        return self.store._command(session,scope_id,'write',operation_id,'profile.delivery_retry',dict(job_id=job_id,expected_fencing_token=expected_fencing_token,reason=reason),action)

    def list(self,session,scope_id,*,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100 or not isinstance(after,str):fail('INPUT_INVALID','Use bounded request pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('''SELECT r.job_id,r.preset_id,r.created_at,j.state,j.error_code FROM profile_delivery_requests r
              JOIN jobs j ON j.id=r.job_id WHERE r.scope_id=? AND r.principal_id=? AND r.job_id>? ORDER BY r.job_id LIMIT ?''',(scope_id,session.principal_id,after,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                status=self.status(session,scope_id,job_id=row['job_id'])
                items.append({**dict(row),'phase':status['phase'],'preset_name':status['preset_name']})
            return {'items':items,'next_after':rows[limit-1]['job_id'] if len(rows)>limit else None}

    def status(self,session,scope_id,*,job_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');queue=JobQueue(self.store);job=queue.get(session,scope_id,job_id)
            request=self.store.db.execute('SELECT preset_id FROM profile_delivery_requests WHERE job_id=? AND scope_id=? AND principal_id=?',(job_id,scope_id,session.principal_id)).fetchone()
            if not request or job['kind']!='profile.apply/1':fail('NOT_FOUND','Profile delivery request is unavailable.')
            preset=Profiles(self.store)._preset(session,scope_id,request['preset_id'])
            visible={f['id'] for f in Profiles(self.store).context(session,scope_id,preset_id=request['preset_id'])['files']}
            targets=[]
            if job['state']=='succeeded':
                for target in job['payload']['plan']['targets']:
                    head=self.store.db.execute('''SELECT r.* FROM profile_binding_heads h JOIN profile_binding_revisions r
                       USING(scope_id,document_id,revision) WHERE h.scope_id=? AND h.document_id=?''',(scope_id,target['document_id'])).fetchone()
                    state='superseded'
                    if head and head['delivery_job_id']==job_id:
                        doc=ConfigDocuments(self.store).get(session,scope_id,document_id=target['document_id'])
                        f=Profiles(self.store).file_get(session,scope_id,file_id=head['file_id'])
                        state='pending'
                        if doc['baseline']['state']=='conflict':state='conflict'
                        elif f['id'] not in visible or f['revision']!=head['file_revision']:state='profile_changed'
                        elif doc['source']['content']!=f['content']:state='document_changed'
                        elif doc['baseline']['state']=='synced' and doc['baseline']['content']==f['content']:state='files_confirmed'
                    targets.append({'document_id':target['document_id'],'path':target['path'],'state':state,'last_confirmed_at':doc['baseline']['created_at'] if state=='files_confirmed' else None})
            confirmed=sum(t['state']=='files_confirmed' for t in targets)
            phase=job['state']
            if job['state']=='succeeded':
                phase='files_confirmed' if confirmed==len(targets) and targets else 'partially_confirmed' if confirmed else 'platform_staged'
                if any(t['state']=='superseded' for t in targets):phase='superseded'
                elif any(t['state'] in ('conflict','profile_changed','document_changed') for t in targets):phase='needs_review'
            return {'job_id':job_id,'preset_id':request['preset_id'],'preset_name':preset['name'],'requested_preset_revision':job['payload']['plan']['preset_revision'],'current_preset_revision':preset['revision'],'job_state':job['state'],'phase':phase,'error_code':job['error_code'],'fencing_token':job['fencing_token'],'attempts':job['attempts'],'targets':targets,'files_confirmed':confirmed,'agent_load_confirmed':False}


class ProfileApply:
    """Trusted native host only: observe endpoints, atomically stage platform state.

    File and note writes remain exclusively in the existing DocumentSync worker.
    """
    def __init__(self,store,*,files,remote,instance_id=None):
        self.store=store;self.files=files;self.remote=remote;self.instance_id=instance_id;self.queue=JobQueue(store);self.delivery=ProfileDelivery(store)

    def process_one(self,session,scope_id):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write')
            job=self.queue.claim(session,scope_id,kinds=['profile.apply/1'],lease_seconds=120,instance_id=self.instance_id)
            if job is None:return {'state':'idle'}
        def guard():
            with self.store.transaction():
                self.store._admin(session);self.store._authorize(session,scope_id,'write')
                self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                req=self.store.db.execute('SELECT * FROM profile_delivery_requests WHERE job_id=? AND scope_id=?',(job['id'],scope_id)).fetchone()
                if not req or req['principal_id']!=session.principal_id or req['payload_digest']!=digest(job['payload']) or job['payload']['actor']!=session.principal_id:fail('PROFILE_REQUEST_UNTRUSTED','Only a recorded host-owned profile request may execute.')
                plan=self.delivery.preview(session,scope_id,preset_id=req['preset_id'],instance_id=self.instance_id)
                if plan['state']!='metadata_ready' or plan['plan_digest']!=job['payload']['plan']['plan_digest']:fail('PROFILE_PLAN_STALE','Profile selection, configuration or document changed.')
                from .config_sync import DocumentSync
                DocumentSync(self.store,files=self.files,remote=self.remote,instance_id=self.instance_id)._authority(session,scope_id,write=True)
                return plan
        try:
            plan=guard()
            with ExitStack() as stack:
                for target in sorted(plan['targets'],key=lambda t:t['relative_path']):stack.enter_context(self.files.locked(target['relative_path']))
                for target in plan['targets']:
                    guard();local=self.files.read(target['relative_path']);observation=self.remote.observe(target['note_id'])
                    doc=ConfigDocuments(self.store).get(session,scope_id,document_id=target['document_id'])
                    if local!=target['current_content'] or note_decode(observation.content)!=target['current_content']:fail('PROFILE_ENDPOINT_CHANGED','Reconcile existing endpoints before applying another profile.')
                def effect():
                    guard();bindings=[]
                    for target in plan['targets']:
                        docs=ConfigDocuments(self.store)
                        if target['changed']:docs.write(session,scope_id,document_id=target['document_id'],content=target['desired_content'],expected_revision=target['source_revision'],reason='Explicit queued profile delivery',operation_id='profile-document:'+job['id']+':'+target['document_id'])
                        doc=docs.get(session,scope_id,document_id=target['document_id'])
                        old=self.store.db.execute('SELECT revision FROM profile_binding_heads WHERE scope_id=? AND document_id=?',(scope_id,doc['id'])).fetchone();ver=old[0]+1 if old else 1
                        self.store.db.execute('INSERT INTO profile_binding_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(scope_id,doc['id'],ver,job['id'],target['file_id'],target['file_revision'],doc['source_id'],doc['source']['revision'],doc['revision'],session.principal_id,'Queued profile desired state staged',self.store.clock()))
                        self.store.db.execute('INSERT INTO profile_binding_heads VALUES (?,?,?) ON CONFLICT(scope_id,document_id) DO UPDATE SET revision=excluded.revision',(scope_id,doc['id'],ver))
                        bindings.append({'document_id':doc['id'],'binding_revision':ver})
                    return {'phase':'platform_staged','bindings':bindings,'agent_load_confirmed':False}
                return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result={'plan_digest':plan['plan_digest']},effect=effect)
        except (PlatformError,ClientError) as exc:
            if exc.code=='STALE_LEASE':raise
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=exc.code,retryable=exc.code in ('TRILIUM_TRANSPORT_ERROR','TRILIUM_REMOTE_ERROR','TRILIUM_RESPONSE_INVALID'))
