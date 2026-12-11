"""Leased, bounded catch-up of stale extraction inputs; never reauthorize identity."""
from pathlib import Path
from .core import fail, digest, encode, PlatformError
from .queue import JobQueue
from .models import ModelConfiguration, strict_json
from .extraction import Extraction
from .extraction_aliases import RECIPE, inventory, historical_shape

KIND='knowledge.extract-refresh-scan'
SCHEMA='seraph.extraction-refresh-scan/1'
STATES=('queued','retry_wait','running','superseded')



def verify_schema(store):
    sql=Path(__file__).with_name('migration_v80.sql').read_text()
    for part in sql.split('CREATE INDEX ')[1:]:
        expected='CREATE INDEX '+part.split(';',1)[0].strip();name=part.split(' ',1)[0]
        row=store.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?",(name,)).fetchone()
        if not row or row[0]!=expected:fail('SCHEMA_VERSION','Native extraction refresh cursor indexes are missing or incompatible.')


def context(store,scope):
    row=store.db.execute('SELECT revision FROM model_configuration_heads WHERE scope_id=?',(scope,)).fetchone()
    return dict(model_revision=row[0] if row else 0,inventory_digest=inventory(store,scope),recipe=RECIPE)


def current(store,scope,payload,refs):
    try:
        if not isinstance(payload,dict) or set(payload)!={'schema','context','frontier','epoch','after'} or payload['schema']!=SCHEMA:return False
        if any(type(payload[key]) is not int or not 0<=payload[key]<2**63 for key in ('frontier','epoch')):return False
        if not isinstance(payload['after'],str) or len(payload['after'])>200:return False
        actual=context(store,scope)
        return actual['model_revision']>0 and actual==payload['context'] and refs==[dict(type='model_configuration',id=scope,revision=actual['model_revision'])]
    except (ValueError,TypeError,KeyError,RecursionError,PlatformError):return False


def bound(job):
    return (job['max_attempts']==3 and job['dedupe_key']=='extract-refresh:'+digest(job['payload'])
        and job['input_digest']==digest(dict(kind=KIND,payload=job['payload'],input_versions=job['input_versions'],max_attempts=3,run_after=None)))


class ExtractionRefresh:
    def __init__(self,store,*,transport=None):
        self.store=store;self.queue=JobQueue(store);self.extraction=Extraction(store,transport=transport)

    def authorize(self,session,scope):
        for permission in ('read','write','work'):self.store._authorize(session,scope,permission)

    def saved_success(self,session,scope,key):
        saved=self.queue.get(session,scope,key)
        if saved['state']!='succeeded':return None
        marker=dict(schema='seraph.extraction-refresh-completion/1',job_id=saved['id'],payload_digest=digest(saved['payload']))
        value=saved['result']
        if (not bound(saved) or saved['completion_digest']!=digest(marker) or not isinstance(value,dict)
            or set(value)!={'schema','processed','items','next_job_id','knowledge_changed','model_called'}
            or value['schema']!='seraph.extraction-refresh-result/1' or type(value['processed']) is not int
            or not isinstance(value['items'],list) or not 0<=value['processed']==len(value['items'])<=25
            or value['knowledge_changed'] is not False or value['model_called'] is not False):
            fail('IMPORT_INTEGRITY','Refresh completion differs from its bound native metadata marker.')
        return saved

    def dispatch_status(self,session,scope_id):
        value=self.dispatch(session,scope_id)
        return dict(schema='seraph.extraction-refresh-dispatch/1',state=value['state'],job_id=value.get('job_id'),job_state=value.get('job_state'),reason=value.get('reason'),knowledge_changed=False,model_called=False)

    def status(self,session,scope_id,*,job_id):
        with self.store.transaction(read_only=True):
            job=self.queue.get(session,scope_id,job_id)
            if job['kind']!=KIND or not bound(job):fail('NOT_FOUND','Use a native same-scope extraction refresh task.')
            if job['state']=='succeeded':job=self.saved_success(session,scope_id,job_id)
            return self.summary(job)

    @staticmethod
    def summary(job):
        value=job['result'] if job and job['state']=='succeeded' else None
        return dict(schema='seraph.extraction-refresh-status/1',state=job['state'] if job else 'idle',job_id=job['id'] if job else None,
            attempts=job['attempts'] if job else 0,error_code=job['error_code'] if job else None,processed=value['processed'] if value else 0,
            items=value['items'] if value else [],next_job_id=value['next_job_id'] if value else None,knowledge_changed=False,model_called=False)

    def run_one(self,session,scope_id,*,limit=25):
        job=self.scan_one(session,scope_id,limit=limit)
        if job['state']=='idle':return self.summary(None)
        return self.status(session,scope_id,job_id=job['id'])

    def enqueue(self,scope,value,frontier,epoch,after=''):
        if not after:
            rows=self.store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND kind=? AND state IN ('queued','retry_wait','running') AND CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.context') END=? ORDER BY created_at,id LIMIT 26",(scope,KIND,encode(value))).fetchall()
            for row in rows:
                job=self.queue._decode(row)
                if job['payload'].get('context')==value and bound(job) and current(self.store,scope,job['payload'],job['input_versions']):return job
            if len(rows)>25:fail('EXTRACTION_REFRESH_LIMIT','Pending extraction refresh inventory requires inspection.')
        payload=dict(schema=SCHEMA,context=value,frontier=frontier,epoch=epoch,after=after)
        return self.queue._enqueue(scope,kind=KIND,dedupe_key='extract-refresh:'+digest(payload),payload=payload,
            input_versions=[dict(type='model_configuration',id=scope,revision=value['model_revision'])])

    def dispatch(self,session,scope_id):
        with self.store.transaction():
            self.authorize(session,scope_id)
            config=ModelConfiguration(self.store).get(session,scope_id)
            if config['values'] is None:return dict(state='blocked',reason='MODEL_UNCONFIGURED')
            last=self.store.db.execute("SELECT rowid FROM jobs INDEXED BY extraction_refresh_frontier WHERE scope_id=? AND kind='knowledge.extract' ORDER BY rowid DESC LIMIT 1",(scope_id,)).fetchone()
            frontier=last[0] if last else 0
            if not frontier:return dict(state='idle')
            value=context(self.store,scope_id)
            epoch=self.store.db.execute("SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=? AND aggregate_type IN ('source','source_attestation','model_configuration','scope_maintenance','entity','entity_identity','identity_attestation')",(scope_id,)).fetchone()[0]
            job=self.enqueue(scope_id,value,frontier,epoch)
            return dict(state='dispatched',job_id=job['id'],job_state=job['state'])

    def select(self,session,scope,row):
        summary=dict(original_job_id=row['id'])
        def held(reason):return dict(summary,state='held',reason=reason)
        if row['payload_json'] is None or row['input_versions_json'] is None:return held('RECORD_BUDGET')
        try:
            with self.store.transaction():
                payload=strict_json(row['payload_json']);refs=strict_json(row['input_versions_json'])
                if (row['max_attempts']!=3 or not historical_shape(payload,scope,refs)
                    or row['dedupe_key']!='extract:'+digest([payload,refs])
                    or row['input_digest']!=digest(dict(kind='knowledge.extract',payload=payload,input_versions=refs,max_attempts=3,run_after=None))):return held('NATIVE_TASK_BINDING_REQUIRED')
                if self.queue._input_current(scope,'knowledge.extract',payload,refs):return dict(summary,state='current')
                source=self.store.get_source(session,scope,payload['source_id'],payload['source_revision'])
                head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,payload['source_id'])).fetchone()
                if not head or head[0]!=payload['source_revision'] or source['content_hash']!=payload['source_digest']:return held('SOURCE_BASELINE_CHANGED')
                # Reusing manual endpoint authority after a revision or redirect is
                # not an alias refresh. Keep the original job for explicit review.
                explicit=refs[2:2+len(payload['entity_ids'])]
                if not self.queue._versions(scope,explicit):return held('ENTITY_BASELINE_CHANGED')
                if any(self.store.db.execute('SELECT 1 FROM entity_redirect_heads WHERE scope_id=? AND source_id=?',(scope,key)).fetchone() for key in payload['entity_ids']):return held('ENTITY_IDENTITY_REVIEW_REQUIRED')
                model=ModelConfiguration(self.store).get(session,scope)
                fresh=self.extraction.enqueue(session,scope,source_id=payload['source_id'],source_revision=payload['source_revision'],model_revision=model['revision'],entity_ids=payload['entity_ids'])
                if fresh['id']==row['id']:return held('REFRESH_INPUTS_UNCHANGED')
                # Fence a stale live generation only after fresh native enqueue
                # succeeds, in this same outer scan-completion transaction.
                self.store.db.execute("UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=? WHERE scope_id=? AND id=? AND state IN ('queued','retry_wait','running')",(self.store.clock(),scope,row['id']))
                return dict(summary,state='scheduled' if fresh['state'] in ('queued','retry_wait','running') else 'existing',job_id=fresh['id'],job_state=fresh['state'])
        except PlatformError as error:
            if error.code in ('NOT_FOUND','REVISION_CONFLICT','SOURCE_USE_BLOCKED','SOURCE_REVIEW_REQUIRED','IMPORT_INTEGRITY','ALIAS_INVENTORY_LIMIT','ALIAS_SCAN_LIMIT','SKILL_INTEGRITY','INPUT_INVALID','OUTPUT_CONTRACT_INVALID'):
                return held(error.code)
            raise
        except (ValueError,TypeError,KeyError,RecursionError):return held('NATIVE_TASK_BINDING_REQUIRED')

    def scan_one(self,session,scope_id,*,limit=25):
        if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Refresh 1 to 25 original extraction tasks.')
        if self.store.db.in_transaction:fail('EXTRACTION_REFRESH_CONTEXT','Claim refresh work outside an open transaction.')
        with self.store.transaction():
            self.authorize(session,scope_id);job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=600)
        if job is None:return dict(state='idle')
        payload=job['payload']
        def effect():
            self.authorize(session,scope_id)
            if not bound(job):fail('EXTRACTION_REFRESH_TASK_INVALID','Refresh requires its exact native task and bounded attempt budget.')
            rows=self.store.db.execute("""SELECT id,state,dedupe_key,input_digest,max_attempts,
                CASE WHEN length(CAST(payload_json AS BLOB))<=1000000 THEN payload_json END payload_json,
                CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json
                FROM jobs INDEXED BY extraction_refresh_candidates WHERE scope_id=? AND kind='knowledge.extract' AND rowid<=? AND id>?
                AND state IN ('queued','retry_wait','running','superseded') ORDER BY id LIMIT ?""",(scope_id,payload['frontier'],payload['after'],limit+1)).fetchall()
            items=[self.select(session,scope_id,row) for row in rows[:limit]]
            following=self.enqueue(scope_id,payload['context'],payload['frontier'],payload['epoch'],rows[limit-1]['id']) if len(rows)>limit else None
            if context(self.store,scope_id)!=payload['context']:fail('REVISION_CONFLICT','Refresh inputs changed during page completion.')
            return dict(schema='seraph.extraction-refresh-result/1',processed=min(len(rows),limit),items=items,next_job_id=following['id'] if following else None,knowledge_changed=False,model_called=False)
        try:
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(schema='seraph.extraction-refresh-completion/1',job_id=job['id'],payload_digest=digest(payload)),effect=effect)
        except PlatformError as error:
            saved=self.saved_success(session,scope_id,job['id'])
            if saved is not None:return saved
            if error.code in ('STALE_LEASE','ACCESS_DENIED','INSUFFICIENT_SCOPE'):raise
            with self.store.transaction(read_only=True):
                still_current=self.queue._input_current(scope_id,KIND,payload,job['input_versions'])
            if not still_current:return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(schema='seraph.extraction-refresh-completion/1',job_id=job['id'],payload_digest=digest(payload)))
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=error.code,retryable=False)
        except Exception:
            # Effects roll back before bounded retry bookkeeping. Never store
            # exception text or grant an unbounded refresh loop.
            saved=self.saved_success(session,scope_id,job['id'])
            if saved is not None:return saved
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code='EXTRACTION_REFRESH_ERROR',retryable=True)
