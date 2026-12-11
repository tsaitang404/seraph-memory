"""Persistent L1 workbench over existing cache, archive, queue and Skill IDs."""
import json
from .core import fail,text,revision,digest,encode,PlatformError
from .skills import SkillRegistry,BUILTINS
from .privacy import credential_like

SYSTEM='platform.cache-processing/1'
DEFAULTS={'compress':'memory.compress','extract':'memory.extract'}


def resolve_skill(store,session,scope,purpose,*,cache_id=None,source_id=None):
    if cache_id is None and source_id is not None:
        row=store.db.execute('''SELECT DISTINCT m.id FROM memory_caches m LEFT JOIN l1_archives a
          ON a.scope_id=m.scope_id AND a.source_id=m.source_id WHERE m.scope_id=? AND
          (m.source_id=? OR a.archived_source_id=?)''',(scope,source_id,source_id)).fetchone()
        cache_id=row[0] if row else None
    if cache_id is None:return SkillRegistry(store).pin(session,scope,DEFAULTS[purpose])
    binding=CacheProcessing(store).ensure(session,scope,cache_id)
    return binding['skills'][purpose]


class CacheProcessing:
    def __init__(self,store):
        from .cache import MemoryCache
        from .extraction import Extraction
        from .queue import JobQueue
        from .models import ModelConfiguration
        self.store=store;self.cache=MemoryCache(store);self.skills=SkillRegistry(store)
        self.extraction=Extraction(store);self.queue=JobQueue(store);self.models=ModelConfiguration(store)

    def _release(self,session,scope,purpose,selection):
        if not isinstance(selection,dict) or set(selection)!={'skill_id','revision'}:fail('INPUT_INVALID','Select an exact published Skill revision.')
        release=self.skills.get(session,scope,selection['skill_id'],skill_revision=selection['revision'])
        if release['state'] not in ('builtin','published') or release['revision']!=selection['revision'] or release['manifest']['purpose']!=purpose:
            fail('SKILL_NOT_PUBLISHED','Use a published Skill of the matching purpose.')
        return {key:release[key] for key in ('skill_id','revision','release_version','manifest','content_digest')}

    def bindings_get(self,session,scope_id,*,cache_id):
        self.cache.get(session,scope_id,cache_id)
        row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope_id,SYSTEM,cache_id)).fetchone()
        if row:
            config=json.loads(self.store.get_source(session,scope_id,row['id'],row['current_revision'])['content'])
            skills={p:self._release(session,scope_id,p,config[p]) for p in DEFAULTS}
        else:skills={p:self.skills.pin(session,scope_id,key) for p,key in DEFAULTS.items()}
        return {'cache_id':cache_id,'revision':row['current_revision'] if row else 0,'fixed':bool(row),'skills':skills}

    def bindings_set(self,session,scope_id,*,cache_id,document,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);self.cache.get(session,scope_id,cache_id);reason=text(reason,'reason',2000)
        if not isinstance(document,dict) or set(document)!=set(DEFAULTS):fail('INPUT_INVALID','Select both compression and extraction Skills.')
        for purpose in DEFAULTS:self._release(session,scope_id,purpose,document[purpose])
        def action():
            old=self.bindings_get(session,scope_id,cache_id=cache_id)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','File processing versions changed.')
            self.store.record_source(session,scope_id,system=SYSTEM,external_id=cache_id,content=encode(document),expected_revision=expected_revision,operation_id='cache-processing-source:'+digest(operation_id))
            return self.bindings_get(session,scope_id,cache_id=cache_id)
        return self.store._command(session,scope_id,'write',operation_id,'cache.processing_set',dict(cache_id=cache_id,document=document,expected_revision=expected_revision,reason=reason),action)

    def ensure(self,session,scope,cache):
        old=self.bindings_get(session,scope,cache_id=cache)
        if old['fixed']:return old
        selections={p:{'skill_id':r['skill_id'],'revision':r['revision']} for p,r in old['skills'].items()}
        return self.bindings_set(session,scope,cache_id=cache,document=selections,expected_revision=0,reason='Pin current processing releases for this existing cache identity',operation_id='cache-processing-initial:'+digest(cache))

    def get(self,session,scope_id,*,cache_id):
        with self.store.transaction():
            head=self.cache.get(session,scope_id,cache_id);bindings=self.bindings_get(session,scope_id,cache_id=cache_id)
            files=[dict(r) for r in self.store.db.execute('''SELECT d.id,d.profile_id,d.relative_path,d.note_id,b.state
              FROM plugin_documents d JOIN plugin_document_baselines b ON b.document_id=d.id AND b.revision=d.revision
              WHERE d.scope_id=? AND d.cache_id=?''',(scope_id,cache_id))]
            rows=self.store.db.execute('''SELECT id,kind,state,error_code,attempts,payload_json,result_json,created_at,updated_at,run_after
              FROM jobs WHERE scope_id=? AND (json_extract(payload_json,'$.cache_id')=? OR
              json_extract(payload_json,'$.source_id') IN (SELECT archived_source_id FROM l1_archives WHERE scope_id=? AND source_id=?))
              ORDER BY created_at DESC,id DESC LIMIT 30''',(scope_id,cache_id,scope_id,head['source_id'])).fetchall()
            jobs=[]
            for r in rows:
                job=dict(r);payload=json.loads(job.pop('payload_json'));result=json.loads(job.pop('result_json')) if job['result_json'] else None
                job.pop('result_json',None);skill=payload.get('skill');job['skill']=None if not skill else {k:skill[k] for k in ('skill_id','revision','release_version')}
                job['cache_revision']=payload.get('cache_revision',payload.get('expected_cache_revision'))
                job['summary']=result if job['state']=='succeeded' else None;jobs.append(job)
            model=self.models.get(session,scope_id)
            return {'cache':head,'bindings':bindings,'files':files,'jobs':jobs,'model_revision':model['revision'],'model_configured':model['values'] is not None}

    def history(self,session,scope_id,*,cache_id,before_revision=None,limit=25):
        self.cache.get(session,scope_id,cache_id)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded history pages.')
        if before_revision is not None:revision(before_revision)
        rows=self.store.db.execute('SELECT revision,source_revision,reason,created_at FROM cache_revisions WHERE scope_id=? AND cache_id=? AND revision<? ORDER BY revision DESC LIMIT ?',
                                   (scope_id,cache_id,before_revision or 9223372036854775807,limit+1)).fetchall()
        return {'items':[dict(r) for r in rows[:limit]],'next_before':rows[limit-1]['revision'] if len(rows)>limit else None}

    def edit(self,session,scope_id,*,cache_id,content,capacity_chars,auto_compress,compress_at,compression_mode,expected_revision,reason,operation_id):
        self.cache._policy(capacity_chars,auto_compress,compress_at,compression_mode)
        if not isinstance(content,str) or len(content.encode())>200000:fail('INPUT_INVALID','Use a complete bounded UTF-8 cache document.')
        reason=text(reason,'reason',2000);revision(expected_revision)
        payload=dict(cache_id=cache_id,content=content,capacity_chars=capacity_chars,auto_compress=auto_compress,compress_at=compress_at,compression_mode=compression_mode,expected_revision=expected_revision,reason=reason)
        def action():
            policy={k:payload[k] for k in ('capacity_chars','auto_compress','compress_at','compression_mode')}
            return self.cache._replace(session,scope_id,cache_id,content,expected_revision,reason,operation_id,policy)
        return self.store._command(session,scope_id,'write',operation_id,'cache.edit',payload,action)

    def _checked(self,session,scope,cache,expected,processing,model):
        revision(expected);revision(processing,zero=True);revision(model,zero=True)
        head=self.cache.get(session,scope,cache);binding=self.bindings_get(session,scope,cache_id=cache);configured=self.models.get(session,scope)
        if head['revision']!=expected or binding['revision']!=processing or configured['revision']!=model:fail('REVISION_CONFLICT','Cache, processing versions or model changed; refresh first.')
        return head,configured

    def enqueue(self,session,scope_id,*,cache_id,action,expected_revision,expected_processing_revision,expected_model_revision,operation_id):
        if action not in ('compress','extract'):fail('INPUT_INVALID','Choose compression or extraction.')
        payload=dict(cache_id=cache_id,action=action,expected_revision=expected_revision,expected_processing_revision=expected_processing_revision,expected_model_revision=expected_model_revision)
        def apply():
            head,model=self._checked(session,scope_id,cache_id,expected_revision,expected_processing_revision,expected_model_revision)
            if head['configuration_managed']:return {'state':'blocked','reason':'PROFILE_CONFIGURATION'}
            if model['values'] is None:return {'state':'blocked','reason':'MODEL_UNCONFIGURED'}
            if action=='compress':return self.cache.enqueue_compression(session,scope_id,cache_id,force=True)
            archived=self.cache.archives.ensure(session,scope_id,head['source_id'],head['source_revision'])
            job=self.extraction.enqueue(session,scope_id,source_id=archived,source_revision=1,model_revision=model['revision'])
            return {'state':job['state'],'job_id':job['id']}
        return self.store._command(session,scope_id,'write',operation_id,'cache.process',payload,apply)

    def manual_summary(self,session,scope_id,*,cache_id,content,expected_revision,expected_processing_revision,expected_model_revision,reason,operation_id):
        if not isinstance(content,str) or not content.strip() or credential_like(content):fail('INPUT_INVALID','Supply a nonempty summary without credentials.')
        reason=text(reason,'reason',2000);payload=dict(cache_id=cache_id,content=content,expected_revision=expected_revision,expected_processing_revision=expected_processing_revision,expected_model_revision=expected_model_revision,reason=reason)
        def action():
            self.store._authorize(session,scope_id,'work')
            head,model=self._checked(session,scope_id,cache_id,expected_revision,expected_processing_revision,expected_model_revision)
            if head['configuration_managed']:fail('PROFILE_CONFIGURATION','Profile configuration must not be summarized or extracted as working memory.')
            if model['values'] is None:fail('MODEL_UNCONFIGURED','Configure extraction before replacing the working cache.')
            if len(content)>=len(head['content']) or len(content)>head['capacity_chars']:fail('COMPRESSION_CAPACITY','Manual summary must shorten the cache within its capacity.')
            from .compression_protection import validate_preservation
            validate_preservation(head['content'],content)
            archive=self.cache.archives.ensure(session,scope_id,head['source_id'],head['source_revision'])
            extracted=self.extraction.enqueue(session,scope_id,source_id=archive,source_revision=1,model_revision=model['revision'])
            candidate=dict(cache_id=cache_id,cache_revision=expected_revision,source_id=head['source_id'],source_revision=head['source_revision'],
                archived_source_id=archive,model_revision=model['revision'],extraction_job_id=extracted['id'],content=content,
                summary_digest=digest(content),reason=reason,submitted_by=session.principal_id)
            job=self.queue._enqueue(scope_id,kind='memory.manual_summary',dedupe_key='manual-summary:'+digest([scope_id,session.principal_id,operation_id]),payload=candidate,
                input_versions=[{'type':'cache','id':cache_id,'revision':expected_revision},{'type':'source','id':head['source_id'],'revision':head['source_revision']},
                    {'type':'model_configuration','id':scope_id,'revision':model['revision']}],max_attempts=1)
            from .compression_dependency import extraction_complete
            if extraction_complete(extracted):
                completed=self._run_manual(session,scope_id,job_id=job['id'])
                state=completed['state']
            else:state=job['state']
            return {'state':state,'job_id':job['id'],'cache_revision':expected_revision+1,'extraction_job_id':extracted['id']}
        with self.store.transaction():return self.store._command(session,scope_id,'write',operation_id,'cache.manual_summary',payload,action)

    def _run_manual(self,session,scope_id,*,job_id,lease_seconds=600):
        with self.store.transaction():
            for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
            job=self.queue.claim(session,scope_id,kinds=['memory.manual_summary'],job_id=job_id,lease_seconds=lease_seconds)
            if job is None:return {'state':'idle'}
            candidate=job['payload']
            def effect():
                from .core import Session
                from .compression_protection import validate_preservation
                author=Session(candidate['submitted_by'])
                for permission in ('read','write','work'):self.store._authorize(author,scope_id,permission)
                head=self.cache.get(session,scope_id,candidate['cache_id'])
                if head['configuration_managed']:fail('PROFILE_CONFIGURATION','Profile configuration cannot be summarized.')
                if digest(candidate['content'])!=candidate['summary_digest']:fail('IMPORT_INTEGRITY','Manual candidate fingerprint differs.')
                if len(candidate['content'])>=len(head['content']) or len(candidate['content'])>head['capacity_chars']:fail('COMPRESSION_CAPACITY','Manual summary must shorten the cache within capacity.')
                validate_preservation(head['content'],candidate['content'])
                dependency=self.queue.get(session,scope_id,candidate['extraction_job_id'])
                from .compression_dependency import extraction_complete
                if not extraction_complete(dependency):fail('EXTRACTION_INCOMPLETE','Original extraction has no complete persisted report.')
                result=self.cache._replace(session,scope_id,candidate['cache_id'],candidate['content'],candidate['cache_revision'],candidate['reason'],'manual-apply:'+job['id'],schedule=False)
                report={'schema':'seraph.manual-compression/1','executor':'manual','extraction_job_id':dependency['id']}
                self.store.db.execute('INSERT INTO cache_compressions VALUES (?,?,?,?,?,?,?,?)',(job['id'],scope_id,candidate['cache_id'],candidate['cache_revision'],result['revision'],result['source_revision'],candidate['archived_source_id'],encode(report)))
                return dict(result,origin='manual_summary',archived_source_id=candidate['archived_source_id'],extraction_job_id=dependency['id'])
            try:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result={'summary_digest':candidate['summary_digest']},effect=effect)
            except PlatformError as error:
                if error.code=='STALE_LEASE':raise
                return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=error.code,retryable=False)

    def skill_history(self,session,scope_id,*,skill_id,before_revision=None,limit=25):
        skill_id=self.skills.get(session,scope_id,skill_id,published=False)['skill_id']
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded history pages.')
        if before_revision is not None:revision(before_revision)
        rows=self.store.db.execute('SELECT revision,state,release_version,reason,created_at FROM skill_revisions WHERE scope_id=? AND skill_id=? AND revision<? ORDER BY revision DESC LIMIT ?',
                                   (scope_id,skill_id,before_revision or 9223372036854775807,limit+1)).fetchall()
        return {'items':[dict(r) for r in rows[:limit]],'next_before':rows[limit-1]['revision'] if len(rows)>limit else None,'builtin_available':skill_id in BUILTINS}
