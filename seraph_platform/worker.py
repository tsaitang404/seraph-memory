"""Bounded persistent source→extraction→embedding dispatcher and foreground worker."""
import json
from .core import fail, digest, PlatformError
from .models import ModelConfiguration, ModelTransport
from .queue import JobQueue
from .extraction import Extraction
from .vectors import VectorIndex
from .archives import SourceArchives
from .cache import MemoryCache
from .promotion import Promotion
from .trust import EvidenceTrust

CONSUMER='memory-pipeline-v1'
L1_SYSTEM='memory.l1/1'
EXTRACTABLE_SYSTEMS=(L1_SYSTEM,'trilium.manual/1')


class PipelineWorker:
    def __init__(self, store, *, transport=None, verification_consumer=None, refresh_resident_summary=None):
        if refresh_resident_summary is not None and type(refresh_resident_summary) is not bool:fail('INPUT_INVALID','Resident refresh switch must be boolean.')
        self.refresh_resident_summary=refresh_resident_summary
        self.store=store;self.transport=ModelTransport() if transport is None else transport
        self.queue=JobQueue(store);self.models=ModelConfiguration(store)
        self.extraction=Extraction(store,transport=self.transport);self.vectors=VectorIndex(store,transport=self.transport)
        from .extraction_refresh import ExtractionRefresh
        self.extraction_refresh=ExtractionRefresh(store,transport=self.transport)
        self.cache=MemoryCache(store,transport=self.transport)
        from .adjustment_scheduler import AdjustmentScheduler
        self.adjustments=AdjustmentScheduler(store,transport=self.transport)
        from .adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
        self.adjustment_assessments=AdjustmentAssessmentScheduler(store,transport=self.transport)
        from .adjustment_execution_scheduler import AdjustmentExecutionScheduler
        self.adjustment_execution=AdjustmentExecutionScheduler(store)
        from .resident_summary import ResidentSummary
        self.resident_summary=ResidentSummary(store,transport=self.transport)
        self.promotion=Promotion(store)
        self.verification_consumer=verification_consumer

    def _authorize(self, session, scope):
        for permission in ('read','write','work'): self.store._authorize(session,scope,permission)

    def _archive(self, session, scope, source_id, source_revision):
        return SourceArchives(self.store).ensure(session,scope,source_id,source_revision)

    def _delegated_notification(self,scope,source_id):
        return bool(self.store.db.execute("""SELECT 1 FROM legacy_http_revisions r WHERE r.scope_id=? AND r.source_id=? AND
            (EXISTS(SELECT 1 FROM plugin_documents d WHERE d.scope_id=r.scope_id AND d.note_id=r.note_id)
             OR EXISTS(SELECT 1 FROM trilium_sync_maps m WHERE m.scope_id=r.scope_id AND m.instance_id=r.instance_id AND m.note_id=r.note_id)) LIMIT 1""",(scope,source_id)).fetchone())

    def _compress(self,session,scope,cache):
        row=self.store.db.execute('SELECT r.source_id,r.source_revision FROM memory_caches c JOIN cache_revisions r ON r.cache_id=c.id AND r.revision=c.current_revision WHERE c.scope_id=? AND c.id=?',(scope,cache)).fetchone()
        from .source_blocks import blocked
        if row and blocked(self.store,scope,row[0],row[1]):return {'state':'source_blocked'}
        return self.cache.enqueue_compression(session,scope,cache)

    def _embed(self, scope, assertion, model_revision, target=None):
        from .knowledge_lifecycle import withdrawn
        if withdrawn(self.store,scope,assertion):return None
        row=self.store.db.execute('SELECT current_revision FROM assertions WHERE id=? AND scope_id=?',(assertion,scope)).fetchone()
        if not row: return None
        if target==row[0]: target=None
        payload={'assertion_id':assertion,'expected_assertion_revision':row[0],'expected_model_revision':model_revision,'assertion_revision':target}
        versions=[{'type':'assertion','id':assertion,'revision':row[0]},{'type':'model_configuration','id':scope,'revision':model_revision}]
        if target is not None and target!=row[0]:
            accepted=self.store.db.execute("SELECT revision FROM acceptances WHERE assertion_id=? AND scope_id=? AND accepted_revision=? AND status='accepted'",(assertion,scope,target)).fetchone()
            if not accepted: return None
            versions.append({'type':'acceptance','id':assertion,'revision':accepted[0]})
        from .evidence_tasks import enqueue
        return enqueue(self.store,scope,kind='knowledge.embed',dedupe_key='embed:'+digest(payload),payload=payload,input_versions=versions)

    def dispatch(self, session, scope_id, *, limit=100):
        if type(limit) is not int or not 1<=limit<=1000: fail('INPUT_INVALID','Dispatch limit must be 1 to 1000.')
        with self.store.transaction():
            self._authorize(session,scope_id)
            config=self.models.get(session,scope_id)
            if config['values'] is None: return {'state':'blocked','reason':'MODEL_UNCONFIGURED','processed':0}
            cursor=self.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE scope_id=? AND consumer=?',(scope_id,CONSUMER)).fetchone()
            after=cursor[0] if cursor else 0
            rows=self.store.db.execute('SELECT * FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?',(scope_id,after,limit)).fetchall()
            queued=0
            for event in rows:
                kind=event['event_type'];key=event['aggregate_id']
                if kind=='source.recorded':
                    source=self.store.db.execute('SELECT * FROM sources WHERE id=? AND scope_id=?',(key,scope_id)).fetchone()
                    derived=self.store.db.execute('SELECT 1 FROM cache_compressions c JOIN memory_caches m ON m.id=c.cache_id AND m.scope_id=c.scope_id WHERE m.source_id=? AND c.scope_id=? AND c.to_source_revision=?',(key,scope_id,event['aggregate_revision'])).fetchone()
                    from .cache_lineage import lookup
                    lineage=lookup(self.store,scope_id,key,event['aggregate_revision'])
                    derived=derived or (lineage and lineage.get('kind')!='append')
                    profile_configuration=self.store.db.execute('SELECT 1 FROM profile_binding_heads h JOIN plugin_documents d ON d.id=h.document_id AND d.scope_id=h.scope_id WHERE h.scope_id=? AND d.source_id=?',(scope_id,key)).fetchone()
                    if (source and source['system'] in EXTRACTABLE_SYSTEMS and not derived and not profile_configuration and not self._delegated_notification(scope_id,key)
                            and not EvidenceTrust(self.store).lineage(scope_id,key,event['aggregate_revision'])['invalid_ancestor']):
                        original=self.store.get_source(session,scope_id,key,event['aggregate_revision'])
                        if original['content'].strip():
                            archived=self._archive(session,scope_id,key,event['aggregate_revision'])
                            from .entity_identity import EntityIdentity
                            candidates=EntityIdentity(self.store).source_domain_candidates(session,scope_id,source_id=archived,source_revision=1)
                            self.extraction.enqueue(session,scope_id,source_id=archived,source_revision=1,model_revision=config['revision'],
                                entity_ids=[item['entity_id'] for item in candidates['items']])
                            queued+=1
                elif kind=='cache.updated':
                    cache=self.store.db.execute('SELECT current_revision FROM memory_caches WHERE id=? AND scope_id=?',(key,scope_id)).fetchone()
                    if cache and cache[0]==event['aggregate_revision']:
                        outcome=self._compress(session,scope_id,key)
                        queued+=int('job_id' in outcome)
                elif kind in ('assertion.created','assertion.updated','evidence.attached'):
                    row=self.store.db.execute('SELECT current_revision FROM assertions WHERE id=? AND scope_id=?',(key,scope_id)).fetchone()
                    if row and row[0]==event['aggregate_revision']:
                        if self._embed(scope_id,key,config['revision']):queued+=1
                        from .initial_verification import enqueue as enqueue_initial
                        if enqueue_initial(self.store,session,scope_id,key):queued+=1
                elif kind=='acceptance.changed':
                    accepted=self.store.db.execute("SELECT accepted_revision FROM acceptances WHERE assertion_id=? AND scope_id=? AND status='accepted'",(key,scope_id)).fetchone()
                    if accepted and self._embed(scope_id,key,config['revision'],accepted[0]): queued+=1
                elif kind=='model.configuration_changed':
                    payload={'model_revision':config['revision'],'after':''}
                    self.queue._enqueue(scope_id,kind='pipeline.rebuild',dedupe_key='rebuild:'+digest(payload),payload=payload,
                        input_versions=[{'type':'model_configuration','id':scope_id,'revision':config['revision']}])
                    queued+=1
            if rows:
                after=rows[-1]['sequence']
                self.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?) ON CONFLICT(scope_id,consumer) DO UPDATE SET last_sequence=excluded.last_sequence',(scope_id,CONSUMER,after))
            return {'state':'dispatched','processed':len(rows),'queued_references':queued,'last_sequence':after,'page_full':len(rows)==limit}

    def rebuild_one(self, session, scope_id, *, limit=100):
        if type(limit) is not int or not 1<=limit<=100: fail('INPUT_INVALID','Rebuild page limit must be 1 to 100.')
        with self.store.transaction():
            self._authorize(session,scope_id)
            job=self.queue.claim(session,scope_id,kinds=['pipeline.rebuild'])
            if job is None: return {'state':'idle'}
            payload=job['payload']
            def effect():
                phase=payload.get('phase','assertions')
                if phase not in ('assertions','caches'): fail('INPUT_INVALID','Unknown rebuild phase.')
                table='assertions' if phase=='assertions' else 'memory_caches'
                rows=self.store.db.execute(f'SELECT id FROM {table} WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,payload['after'],limit+1)).fetchall()
                for row in rows[:limit]:
                    if phase=='caches':
                        self._compress(session,scope_id,row['id']);continue
                    self._embed(scope_id,row['id'],payload['model_revision'])
                    accepted=self.store.db.execute("SELECT accepted_revision FROM acceptances WHERE assertion_id=? AND scope_id=? AND status='accepted'",(row['id'],scope_id)).fetchone()
                    if accepted: self._embed(scope_id,row['id'],payload['model_revision'],accepted[0])
                more=len(rows)>limit
                if more:
                    next_payload={**payload,'after':rows[limit-1]['id']}
                    self.queue._enqueue(scope_id,kind='pipeline.rebuild',dedupe_key='rebuild:'+digest(next_payload),payload=next_payload,input_versions=job['input_versions'])
                elif phase=='assertions':
                    next_payload={**payload,'after':'','phase':'caches'}
                    self.queue._enqueue(scope_id,kind='pipeline.rebuild',dedupe_key='rebuild:'+digest(next_payload),payload=next_payload,input_versions=job['input_versions'])
                return {'phase':phase,'scheduled':min(len(rows),limit),'has_more':more}
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=payload,effect=effect)

    def _can_accept(self,session,scope_id):
        with self.store.transaction():
            try:self.store._authorize(session,scope_id,'accept')
            except PlatformError as error:
                if error.code in ('NOT_FOUND','INSUFFICIENT_SCOPE'):return False
                raise
            return True

    def _model_blocked(self,session,scope_id,status,*,limit=100):
        if not self._can_accept(session,scope_id):return status
        return {'state':'stepped','reason':status['reason'],'model':status,'promotion':self.promotion.run_one(session,scope_id,limit=min(limit,100))}

    def step(self, session, scope_id, *, limit=100):
        """Optional explicit same-scope consumer; never share its credentials or trust."""
        if self.verification_consumer is None:return self._pipeline_step(session,scope_id,limit=limit)
        if type(limit) is not int or not 1<=limit<=1000:fail('INPUT_INVALID','Worker event page size must be from 1 to 1000')
        with self.store.transaction():self._authorize(session,scope_id)
        consumer=self.verification_consumer
        if getattr(consumer.client,'scope_id',None)!=scope_id:fail('INPUT_INVALID','Verification consumer must explicitly bind the same scope.')
        # Block before further pipeline effects, not just before another model call.
        pending=consumer.pending_status()
        if pending.get('state')!='no_pending_report':
            from .client import ClientError
            reconcile=getattr(consumer,'reconcile_evidence_change',None)
            if callable(reconcile):
                try:observed=reconcile()
                except ClientError:observed=None
                if isinstance(observed,dict) and observed.get('state') in ('superseded','retired'):
                    return {'state':'stepped','verification':observed,'pipeline_work_performed':False,'model_called':False}
            return {'state':'blocked','reason':'VERIFICATION_REPORT_PENDING','verification':pending}
        if getattr(consumer,'STAGE',None) in ('source-review','source-adjudicate'):
            # Drain existing source work before unrelated disabled model phases.
            from .client import ClientError
            try:source=consumer.run_once()
            except ClientError:
                return {'state':'blocked','reason':'VERIFICATION_REPORT_PENDING' if consumer.pending_status().get('state')!='no_pending_report' else 'VERIFICATION_STEP_FAILED','verification':consumer.pending_status(),'pipeline_work_performed':False}
            if source.get('state')!='idle':
                if source.get('state') in ('report_retry_required','unconfirmed'):return {'state':'blocked','reason':'VERIFICATION_REPORT_PENDING','verification':source,'pipeline_work_performed':False}
                return {'state':'stepped','verification':source,'pipeline_work_performed':False}
        outcome=self._pipeline_step(session,scope_id,limit=limit)
        if outcome['state']!='stepped' or 'model' in outcome:return outcome
        from .client import ClientError
        try:verification=consumer.run_once()
        except ClientError:
            pending=consumer.pending_status()
            return {'state':'blocked','reason':'VERIFICATION_REPORT_PENDING' if pending.get('state')!='no_pending_report' else 'VERIFICATION_STEP_FAILED',
                'pipeline':outcome,'verification':pending,'pipeline_effects_committed':True}
        if verification.get('state') in ('report_retry_required','unconfirmed'):
            return {'state':'blocked','reason':'VERIFICATION_REPORT_PENDING','pipeline':outcome,
                'verification':verification,'pipeline_effects_committed':True}
        return {**outcome,'verification':verification}

    def _coalescence_input_step(self,session,scope_id):
        # Only explicitly queued, actor-bound native input reviews. This local
        # observer can run without enabling a model or dispatching other work.
        with self.store.transaction():
            if not self.store._principal(session)['admin']:return None
            now=self.store.clock()
            row=self.store.db.execute("""SELECT id FROM jobs WHERE scope_id=? AND kind='knowledge.coalescence-input-review'
                AND CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.principal_id') END=?
                AND ((state IN ('queued','retry_wait') AND run_after<=?) OR (state='running' AND lease_until<=?))
                ORDER BY run_after,created_at,id LIMIT 1""",(scope_id,session.principal_id,now,now)).fetchone()
            if row is None:return None
            from .assertion_coalescence_tasks import CoalescenceInputTasks
            return CoalescenceInputTasks(self.store).run_one(session,scope_id,job_id=row['id'])

    def _coalescence_assessment_step(self,session,scope_id):
        with self.store.transaction(read_only=True):
            if not self.store._principal(session)['admin']:return None
            now=self.store.clock()
            row=self.store.db.execute("""SELECT id FROM jobs WHERE scope_id=? AND kind='knowledge.coalescence-assess'
                AND CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.principal_id') END=?
                AND ((state IN ('queued','retry_wait') AND run_after<=?) OR (state='running' AND lease_until<=?))
                ORDER BY run_after,created_at,id LIMIT 1""",(scope_id,session.principal_id,now,now)).fetchone()
        if row is None:return None
        if isinstance(self.transport,ModelTransport) and not self.transport.enabled:
            return {'state':'blocked','reason':'MODEL_DISABLED','model_called':False}
        from .assertion_coalescence_assessment_tasks import CoalescenceAssessmentTasks
        # The provider runs after the selection snapshot has closed.
        return CoalescenceAssessmentTasks(self.store,transport=self.transport).run_one(session,scope_id,job_id=row['id'])

    def _coalescence_extension_step(self,session,scope_id):
        with self.store.transaction(read_only=True):
            now=self.store.clock()
            row=self.store.db.execute("""SELECT id FROM jobs WHERE scope_id=? AND kind='knowledge.coalescence-evidence-assess'
                AND ((state IN ('queued','retry_wait') AND run_after<=?) OR (state='running' AND lease_until<=?))
                ORDER BY run_after,created_at,id LIMIT 1""",(scope_id,now,now)).fetchone()
        if row is None:return None
        if isinstance(self.transport,ModelTransport) and not self.transport.enabled:return {'state':'blocked','reason':'MODEL_DISABLED','job_id':row['id'],'evidence_approved':False}
        from .coalescence_extension_tasks import ExtensionAssessmentTasks
        return ExtensionAssessmentTasks(self.store,transport=self.transport).run_one(session,scope_id,job_id=row['id'])

    def _pipeline_step(self, session, scope_id, *, limit=100):
        if type(limit) is not int or not 1<=limit<=1000:fail('INPUT_INVALID','Worker event page size must be from 1 to 1000')
        with self.store.transaction(): self._authorize(session,scope_id)
        from .evidence_append_scanner import EvidenceAppendScanner
        automatic=EvidenceAppendScanner(self.store).step(session,scope_id,limit=min(limit,25))
        if automatic['applied'] or automatic['requeued'] or automatic.get('confirmations',0):return {'state':'stepped','automatic_evidence':automatic,'model_called':False}
        coalescence_review=self._coalescence_input_step(session,scope_id)
        if coalescence_review is not None:return {'state':'stepped','coalescence_input_review':coalescence_review,'model_called':False}
        coalescence_assessment=self._coalescence_assessment_step(session,scope_id)
        if coalescence_assessment is not None:
            return {'state':'blocked' if coalescence_assessment['state']=='blocked' else 'stepped','coalescence_assessment':coalescence_assessment}
        extension_assessment=self._coalescence_extension_step(session,scope_id)
        if extension_assessment is not None:return {'state':'blocked' if extension_assessment['state']=='blocked' else 'stepped','coalescence_extension_assessment':extension_assessment}
        if isinstance(self.transport,ModelTransport) and not self.transport.enabled:
            result=self._model_blocked(session,scope_id,{'state':'blocked','reason':'MODEL_DISABLED'},limit=limit)
            if automatic['state']!='disabled':result['automatic_evidence_scan']=automatic
            return result
        dispatched=self.dispatch(session,scope_id,limit=limit)
        if dispatched['state']=='blocked': return self._model_blocked(session,scope_id,dispatched,limit=limit)
        extraction_refresh_dispatch=self.extraction_refresh.dispatch(session,scope_id)
        extraction_refresh=self.extraction_refresh.scan_one(session,scope_id)
        rebuild=self.rebuild_one(session,scope_id)
        extraction=self.extraction.run_one(session,scope_id)
        # Include facts produced in this cycle before embedding; cursor and jobs commit together.
        after_extraction=self.dispatch(session,scope_id,limit=limit)
        embedding=self.vectors.run_one(session,scope_id)
        adjustment_dispatch=self.adjustments.dispatch(session,scope_id,limit=limit)
        adjustment_scan=self.adjustments.scan_one(session,scope_id)
        adjustment=self.adjustments.run_one(session,scope_id)
        assessment_dispatch=self.adjustment_assessments.dispatch(session,scope_id,limit=limit)
        assessment_scan=self.adjustment_assessments.scan_one(session,scope_id)
        assessment=self.adjustment_assessments.run_one(session,scope_id)
        execution_dispatch=self.adjustment_execution.dispatch(session,scope_id,limit=limit)
        execution_scan=self.adjustment_execution.scan_one(session,scope_id)
        execution=self.adjustment_execution.run_one(session,scope_id)
        from .compression_dependency import run_ready
        compression=run_ready(self.cache,session,scope_id)
        resident_refresh=self.resident_summary.automatic_refresh(session,scope_id,enable_if_unconfigured=self.refresh_resident_summary is True) if self.refresh_resident_summary is not False else {'state':'disabled'}
        resident_summary=self.resident_summary.run_one(session,scope_id)
        promotion=self.promotion.run_one(session,scope_id,limit=min(limit,100)) if self._can_accept(session,scope_id) else {'state':'deferred','reason':'ACCEPT_PERMISSION_REQUIRED'}
        return {'state':'stepped','dispatch':dispatched,'after_extraction':after_extraction,
                'extraction_refresh_dispatch':extraction_refresh_dispatch,'extraction_refresh':extraction_refresh,
                'execution_dispatch':execution_dispatch,'execution_scan':execution_scan,'execution':execution,'assessment_dispatch':assessment_dispatch,'assessment_scan':assessment_scan,'assessment':assessment,'adjustment_dispatch':adjustment_dispatch,'adjustment_scan':adjustment_scan,'adjustment':adjustment,'rebuild':rebuild,'extraction':extraction,'embedding':embedding,'compression':compression,'resident_refresh':resident_refresh,'resident_summary':resident_summary,'promotion':promotion}


def load_secret_map(path):
    """Only an explicit private file; no environment or Agent credential discovery."""
    import os
    import stat
    import re
    from .models import strict_json
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'r',encoding='utf-8') as source:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid not in (os.getuid(),0) or info.st_size>1048576:
            raise ValueError('A private owned regular credential file is required')
        values=strict_json(source.read(1048577))
    if not isinstance(values,dict) or any(not isinstance(k,str) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',k)
        or not isinstance(v,str) or not v or not v.isascii() or any(c.isspace() for c in v) for k,v in values.items()):
        raise ValueError('Invalid credential reference map')
    return values


def main(argv=None):
    import argparse
    import math
    from pathlib import Path
    import signal
    import sys
    import threading
    from contextlib import ExitStack
    from .core import PlatformStore, Session
    from .client import ClientError
    parser=argparse.ArgumentParser(description='Foreground Seraph memory pipeline worker; no system installation or daemon setup.')
    parser.add_argument('--database',required=True,type=Path)
    parser.add_argument('--principal',required=True)
    parser.add_argument('--scope',required=True)
    parser.add_argument('--enable-model-network',action='store_true')
    parser.add_argument('--refresh-resident-summary',action=argparse.BooleanOptionalAction,default=None,help='Use saved caller policy by default; explicit enable is a fallback only before a policy is saved, explicit disable always suppresses automatic scheduling.')
    parser.add_argument('--model-secrets',type=Path)
    parser.add_argument('--verification-config',type=Path,help='Explicit same-scope verification host configuration; requires model network opt-in.')
    parser.add_argument('--batch-size',type=int,default=16,help='Events per bounded dispatch transaction (1..1000).')
    parser.add_argument('--database-timeout',type=float,default=30.,help='SQLite lock admission wait in seconds (0.01..60), including store startup. Never retries transaction effects.')
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--poll-seconds',type=float,default=2.)
    args=parser.parse_args(argv)
    store=None;handlers={};stop=threading.Event();resources=ExitStack();check_owner=None
    try:
        if (not args.database.is_file() or args.database.is_symlink() or not math.isfinite(args.poll_seconds) or not .1<=args.poll_seconds<=60
                or not 1<=args.batch_size<=1000 or not math.isfinite(args.database_timeout) or not .01<=args.database_timeout<=60):
            raise ValueError('An existing explicit database and bounded polling interval are required')
        consumer=None
        if args.verification_config is not None:
            if not args.enable_model_network:
                print(json.dumps({'state':'blocked','reason':'MODEL_DISABLED'}));return 2
            from .verification_host import open_consumer
            consumer,check_owner=resources.enter_context(open_consumer(args.verification_config,scope_id=args.scope,enable_model_network=True))
        secrets={} if args.model_secrets is None else load_secret_map(args.model_secrets)
        transport=ModelTransport(enabled=args.enable_model_network,resolve_secret=lambda ref:secrets.get(ref))
        store=PlatformStore(args.database,timeout=args.database_timeout)
        worker=PipelineWorker(store,transport=transport,verification_consumer=consumer,refresh_resident_summary=args.refresh_resident_summary);session=Session(args.principal)
        for sig in (signal.SIGINT,signal.SIGTERM):
            handlers[sig]=signal.signal(sig,lambda *_:stop.set())
        while not stop.is_set():
            if check_owner is not None:check_owner()
            outcome=worker.step(session,args.scope,limit=args.batch_size)
            if args.once:
                summary={'state':outcome['state']}
                if 'reason' in outcome: summary['reason']=outcome['reason']
                for kind in ('extraction','embedding','rebuild','compression','resident_refresh','resident_summary','promotion'):
                    if kind in outcome: summary[kind]=outcome[kind]['state']
                if 'verification' in outcome:summary['verification']=outcome['verification']
                if 'pipeline_effects_committed' in outcome:summary['pipeline_effects_committed']=outcome['pipeline_effects_committed']
                print(json.dumps(summary,sort_keys=True))
                if outcome.get('reason')=='VERIFICATION_REPORT_PENDING':return 3
                if outcome.get('reason')=='VERIFICATION_STEP_FAILED':return 1
                if outcome['state']!='stepped': return 2
                states=[outcome[kind]['state'] for kind in ('extraction','embedding','rebuild','compression','resident_summary','promotion') if kind in outcome]
                if 'failed' in states: return 1
                if 'retry_wait' in states: return 3
                if outcome.get('verification',{}).get('state')=='deferred':return 3
                return 0
            if outcome['state']=='blocked':
                print(outcome['reason'],file=sys.stderr)
                return 3 if outcome['reason']=='VERIFICATION_REPORT_PENDING' else 1 if outcome['reason']=='VERIFICATION_STEP_FAILED' else 2
            stop.wait(args.poll_seconds)
        return 0
    except PlatformError as exc:
        print(exc.code,file=sys.stderr);return 1
    except ClientError as exc:
        if exc.code=='CLIENT_HOST_BUSY':
            print(json.dumps({'state':'blocked','reason':'VERIFICATION_HOST_BUSY'}));return 3
        print('WORKER_FAILED',file=sys.stderr);return 1
    except Exception:
        print('WORKER_FAILED',file=sys.stderr);return 1
    finally:
        for sig,handler in handlers.items(): signal.signal(sig,handler)
        try:
            if store is not None: store.close()
        finally:resources.close()


if __name__=='__main__':
    raise SystemExit(main())
