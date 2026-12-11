"""Caller-private model projections of fixed L3 references, never independent evidence."""
import json
from .core import fail,revision,text,digest,encode,PlatformError
from .context_pins import ContextPins
from .models import ModelConfiguration,ModelTransport
from .skills import SkillRegistry
from .cache import MemoryCache,INSTRUCTIONS,SCHEMA
from .queue import JobQueue

KIND='memory.resident_summary'
STALE={'RESIDENT_NO_PINS','RESIDENT_PIN_UNAVAILABLE','RESIDENT_INPUT_LIMIT'}

class ResidentSummary:
    def __init__(self,store,*,transport=None):
        self.store=store;self.pins=ContextPins(store);self.models=ModelConfiguration(store)
        self.skills=SkillRegistry(store);self.queue=JobQueue(store)
        self.transport=ModelTransport() if transport is None else transport

    def _inputs(self,session,scope):
        selected=self.pins.get(session,scope);resolved=self.pins.resolve(session,scope)
        if not selected['references']:fail('RESIDENT_NO_PINS','Select fixed accepted knowledge first.')
        if resolved['omitted']:fail('RESIDENT_PIN_UNAVAILABLE','Resolve unavailable fixed references first.')
        records={(r['assertion_id'],r['revision'],r['acceptance_revision']):r for r in resolved['items']}
        source='';segments=[];claims=[];ranges=[]
        for ref in selected['references']:
            row=records.get((ref['assertion_id'],ref['assertion_revision'],ref['acceptance_revision']))
            if row is None:fail('RESIDENT_PIN_UNAVAILABLE','Fixed versions no longer agree.')
            if source:source+='\n\n'
            start=len(source);source+=row['body']['text'];end=len(source)
            segments.append({'id':f'{start}:{end}','text':row['body']['text']});ranges.append((start,end,ref))
            claims.append({'reference':ref,'text_digest':digest(row['body']['text']),'evidence':row['evidence']})
        snapshot={'pin_revision':selected['revision'],'claims':claims}
        if len(source.encode())+len(encode(snapshot).encode())>524288:fail('RESIDENT_INPUT_LIMIT','Fixed knowledge exceeds the resident-summary input budget.')
        return snapshot,source,segments,ranges

    def enqueue(self,session,scope_id,*,expected_pin_revision,expected_model_revision,operation_id,target_chars=2000,mode='abstractive',skill_id='memory.compress',skill_revision=None):
        revision(expected_pin_revision);revision(expected_model_revision,zero=True)
        if type(target_chars) is not int or not 64<=target_chars<=100000 or mode not in ('extractive','abstractive'):fail('INPUT_INVALID','Use a bounded summary target and supported mode.')
        if skill_revision is not None:revision(skill_revision,zero=True)
        skill_id=text(skill_id,'skill_id',128)
        args=dict(expected_pin_revision=expected_pin_revision,expected_model_revision=expected_model_revision,target_chars=target_chars,mode=mode,skill_id=skill_id,skill_revision=skill_revision)
        def action():
            snapshot,source,_,_=self._inputs(session,scope_id)
            config=self.models.get(session,scope_id)
            if snapshot['pin_revision']!=expected_pin_revision or config['revision']!=expected_model_revision:fail('REVISION_CONFLICT','Read the current fixed selection and model configuration.')
            if config['values'] is None:fail('MODEL_UNCONFIGURED','Configure a model before requesting resident summaries.')
            skill=self.skills.get(session,scope_id,skill_id,skill_revision=skill_revision)
            if skill['manifest']['purpose']!='compress' or skill['manifest']['output_contract']!=SCHEMA:fail('SKILL_INTEGRITY','Use a published compression Skill.')
            pinned={k:skill[k] for k in ('skill_id','revision','release_version','manifest','content_digest')}
            opaque=digest([scope_id,session.principal_id,operation_id])
            job=self.queue._enqueue(scope_id,kind=KIND,dedupe_key='resident:'+opaque,payload={'resident_summary_request':opaque},input_versions=[{'type':'model_configuration','id':scope_id,'revision':config['revision']}])
            generation=self.store.db.execute('SELECT coalesce(max(generation),0)+1 FROM resident_summary_requests WHERE scope_id=? AND principal_id=?',(scope_id,session.principal_id)).fetchone()[0]
            self.store.db.execute('INSERT INTO resident_summary_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(job['id'],opaque,scope_id,session.principal_id,generation,expected_pin_revision,encode(snapshot),digest(snapshot),target_chars,mode,config['revision'],encode(pinned),self.store.clock()))
            refs={(r['source_id'],r['source_revision']) for claim in snapshot['claims'] for r in claim['evidence']}
            for sid,rev in sorted(refs):self.store.db.execute('INSERT INTO resident_summary_evidence VALUES (?,?,?,?)',(job['id'],scope_id,sid,rev))
            return {'job_id':job['id'],'generation':generation,'state':job['state'],'model_called':False,'host_files_changed':False}
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self.store._command(session,scope_id,'write',operation_id,'resident_summary.enqueue',args,action)

    def refresh(self,session,scope_id):
        """Explicit same-owner scheduler, reusing the exact last requested recipe.

        A terminal failed request is not authorization for an endless fresh-job loop.
        Existing attempts for the same input are retained regardless of state.
        """
        return self._refresh(session,scope_id)

    def automatic_refresh(self,session,scope_id,*,enable_if_unconfigured=False):
        return self._refresh(session,scope_id,automatic=True,enable_if_unconfigured=enable_if_unconfigured)

    def _refresh(self,session,scope_id,*,automatic=False,enable_if_unconfigured=False):
        with self.store.transaction():
            for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
            from .resident_policy import ResidentPolicy
            policy=ResidentPolicy(self.store).get(session,scope_id) if automatic else None
            if automatic and not (policy['values']['enabled'] or (policy['revision']==0 and enable_if_unconfigured)):
                return {'state':'disabled','policy_revision':policy['revision'],'model_called':False}
            latest=self.store.db.execute('SELECT * FROM resident_summary_requests WHERE scope_id=? AND principal_id=? ORDER BY generation DESC LIMIT 1',(scope_id,session.principal_id)).fetchone()
            if latest is None:return {'state':'idle','reason':'NO_PREVIOUS_RECIPE','model_called':False}
            config=self.models.get(session,scope_id)
            if config['values'] is None:return {'state':'blocked','reason':'MODEL_UNCONFIGURED','model_called':False}
            try:snapshot=self._inputs(session,scope_id)[0]
            except PlatformError as error:
                if error.code not in STALE:raise
                return {'state':'blocked','reason':error.code,'model_called':False}
            current=digest(snapshot)
            if current==latest['snapshot_digest'] and config['revision']==latest['model_revision']:
                return {'state':'unchanged','job_id':latest['job_id'],'generation':latest['generation'],'model_called':False}
            if automatic and policy['revision']>0:
                remaining=latest['created_at']+policy['values']['min_interval_seconds']-self.store.clock()
                if remaining>0:return {'state':'deferred','reason':'MINIMUM_INTERVAL','policy_revision':policy['revision'],'retry_after_seconds':remaining,'model_called':False}
            skill=json.loads(latest['skill_json'])
            args={'expected_pin_revision':snapshot['pin_revision'],'expected_model_revision':config['revision'],
                  'target_chars':latest['target_chars'],'mode':latest['mode'],'skill_id':skill['skill_id'],'skill_revision':skill['revision']}
            operation='resident-refresh:'+digest([scope_id,session.principal_id,current,latest['job_id'],args])
            receipt=self.enqueue(session,scope_id,operation_id=operation,**args)
            return {'state':'scheduled','request':receipt,'model_called':False,'host_files_changed':False}

    def _request(self,session,scope,job):
        row=self.store.db.execute('SELECT * FROM resident_summary_requests WHERE job_id=? AND scope_id=? AND principal_id=?',(job,scope,session.principal_id)).fetchone()
        if row is None:fail('NOT_FOUND','Resident summary request is unavailable.')
        return dict(row)

    def get(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            latest=self.store.db.execute('''SELECT r.job_id,r.generation,j.state,j.error_code FROM resident_summary_requests r JOIN jobs j ON j.id=r.job_id
              WHERE r.scope_id=? AND r.principal_id=? ORDER BY r.generation DESC LIMIT 1''',(scope_id,session.principal_id)).fetchone()
            row=self.store.db.execute('''SELECT s.* FROM resident_summary_heads h JOIN resident_summaries s USING(job_id,scope_id,principal_id)
              WHERE h.scope_id=? AND h.principal_id=?''',(scope_id,session.principal_id)).fetchone()
            result={'schema':'seraph.resident-summary/1','state':'missing' if latest is None else 'pending','latest_request':None if latest is None else dict(latest),
                'content':None,'origin':'model_candidate','independent_evidence':False,'read_only':True,'host_files_changed':False,'agent_load_confirmed':False}
            if row is None:
                if latest is not None and latest['state'] in ('failed','superseded','cancelled'):result['state']=latest['state']
                return result
            request=self._request(session,scope_id,row['job_id'])
            result.update(job_id=row['job_id'],generation=request['generation'],pin_revision=request['pin_revision'],target_chars=request['target_chars'],mode=request['mode'])
            try:current=self._inputs(session,scope_id)[0]
            except PlatformError as exc:
                if exc.code not in STALE:raise
                return {**result,'state':'stale','reason':'FIXED_KNOWLEDGE_UNAVAILABLE'}
            if digest(current)!=request['snapshot_digest']:return {**result,'state':'stale','reason':'FIXED_KNOWLEDGE_CHANGED'}
            report=json.loads(row['report_json'])
            available={(r['assertion_id'],r['revision'],r['acceptance_revision']):r for r in self.pins.resolve(session,scope_id)['items']}
            cited={}
            for item in report['items']:
                for evidence in item['evidence']:
                    ref=evidence['knowledge_reference'];key=(ref['assertion_id'],ref['assertion_revision'],ref['acceptance_revision'])
                    if key not in available:fail('RESIDENT_SUMMARY_INTEGRITY','Resident citation is not currently selected.')
                    cited[key]=ref
            if not cited:fail('RESIDENT_SUMMARY_INTEGRITY','Resident summary has no attributed knowledge.')
            reviews=[{'knowledge_reference':ref,'entity_resolution':available[key]['entity_resolution']} for key,ref in cited.items() if available[key].get('requires_identity_review')]
            if reviews:result.update(identity_reviews=reviews,requires_identity_review=True,needs_verification=True)
            return {**result,'state':'ready','content':row['content'],'report':report,
                'references':[claim['reference'] for claim in current['claims']],'model_revision':request['model_revision'],
                'skill':{k:v for k,v in json.loads(request['skill_json']).items() if k in ('skill_id','revision','release_version','content_digest')}}

    def source_impact(self,session,scope_id,*,source_id,source_revision=None):
        source_id=text(source_id,'source_id')
        if source_revision is not None:revision(source_revision)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            if not self.store.db.execute('SELECT 1 FROM sources WHERE scope_id=? AND id=?',(scope_id,source_id)).fetchone():fail('NOT_FOUND','Source metadata is unavailable.')
            sql='''SELECT count(DISTINCT e.job_id),count(DISTINCT s.job_id) FROM resident_summary_evidence e
                LEFT JOIN resident_summaries s ON s.job_id=e.job_id WHERE e.scope_id=? AND e.source_id=?'''
            params=[scope_id,source_id]
            if source_revision is not None:sql+=' AND e.source_revision=?';params.append(source_revision)
            row=self.store.db.execute(sql,params).fetchone()
            return {'source_id':source_id,'source_revision':source_revision,'linked_requests':row[0],'retained_generated_summaries':row[1],
                'coverage':'exact_recorded_source_links_only','content_returned':False,'physical_deletion_performed':False,'external_copies_checked':False,'read_only':True}

    def run_one(self,session,scope_id,*,lease_seconds=600):
        if type(lease_seconds) is not int or not 1<=lease_seconds<=3600:fail('INPUT_INVALID','Use a bounded worker lease.')
        with self.store.transaction():
            for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
            if isinstance(self.transport,ModelTransport) and not self.transport.enabled:return {'state':'blocked','reason':'MODEL_DISABLED'}
            rows=self.store.db.execute('''SELECT r.job_id FROM resident_summary_requests r JOIN jobs j ON j.id=r.job_id WHERE r.scope_id=? AND r.principal_id=?
              AND j.state IN ('queued','retry_wait','running') ORDER BY r.generation LIMIT 20''',(scope_id,session.principal_id)).fetchall()
            job=None
            for row in rows:
                job=self.queue.claim(session,scope_id,kinds=[KIND],job_id=row['job_id'],lease_seconds=lease_seconds)
                if job is not None:break
            if job is None:return {'state':'idle'}
            request=self._request(session,scope_id,job['id'])
        try:
            with self.store.transaction():
                snapshot,source,segments,ranges=self._inputs(session,scope_id)
                if digest(snapshot)!=request['snapshot_digest']:fail('RESIDENT_INPUT_STALE','Fixed summary inputs changed.')
                config=self.models.get(session,scope_id);skill=json.loads(request['skill_json'])
                release=self.skills.get(session,scope_id,skill['skill_id'],skill_revision=skill['revision'])
                if config['revision']!=request['model_revision'] or release['content_digest']!=skill['content_digest'] or digest(skill['manifest'])!=skill['content_digest']:fail('RESIDENT_INPUT_STALE','Pinned model or Skill changed.')
            output=self.transport.language(config['values'],instructions=INSTRUCTIONS+'\nThis is a derived resident context draft, not independent evidence.\n'+skill['manifest']['instructions'],content=encode({'source':source,'segments':segments,'target_chars':request['target_chars'],'mode':request['mode']}))
            summary,report=MemoryCache(self.store)._summary(output,source,request['target_chars'],request['mode'],segments)
            for item in report['items']:
                for evidence in item['evidence']:
                    matching=[ref for start,end,ref in ranges if start<=evidence['start']<evidence['end']<=end]
                    if len(matching)!=1:fail('EVIDENCE_REQUIRED','Each citation must belong to one exact selected knowledge revision.')
                    evidence['knowledge_reference']=matching[0]
            if len(encode(report).encode())>1048576:fail('RESIDENT_INPUT_LIMIT','Summary citation report exceeds its budget.')
            def effect():
                for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission)
                if digest(self._inputs(session,scope_id)[0])!=request['snapshot_digest']:fail('RESIDENT_INPUT_STALE','Fixed summary inputs changed before commit.')
                self.store.db.execute('INSERT INTO resident_summaries VALUES (?,?,?,?,?,?)',(job['id'],scope_id,session.principal_id,summary,encode(report),self.store.clock()))
                head=self.store.db.execute('''SELECT r.generation FROM resident_summary_heads h JOIN resident_summary_requests r USING(job_id,scope_id,principal_id) WHERE h.scope_id=? AND h.principal_id=?''',(scope_id,session.principal_id)).fetchone()
                if head is None or head[0]<request['generation']:self.store.db.execute('INSERT INTO resident_summary_heads VALUES (?,?,?) ON CONFLICT(scope_id,principal_id) DO UPDATE SET job_id=excluded.job_id',(scope_id,session.principal_id,job['id']))
                self.store._event(scope_id,'resident_summary',session.principal_id,request['generation'],'resident.summary_created','resident:'+job['id'])
                return {'summary_job_id':job['id'],'generation':request['generation'],'origin':'model_candidate','created_entities':0,'created_assertions':0,'host_files_changed':False}
            with self.store.transaction():
                return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result={'output_digest':digest(output)},effect=effect)
        except PlatformError as exc:
            if exc.code=='STALE_LEASE':raise
            with self.store.transaction():
                self.store._authorize(session,scope_id,'read')
                return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=exc.code,retryable=exc.code in ('MODEL_RATE_LIMIT','MODEL_UNAVAILABLE'))
