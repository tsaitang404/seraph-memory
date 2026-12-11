"""Default bounded native event scheduling for reviewed adjustment proposals.

No identity creation, confidence approval or knowledge modification. Unsupported
identity meaning and missing exact evidence are held, never guessed by a model.
"""
from .core import fail,digest,PlatformError
from .queue import JobQueue
from .models import ModelConfiguration
from .review import KnowledgeReview
from .trust import EvidenceTrust
from .adjustment_policy import AdjustmentPolicy,SYSTEM
from .adjustment_tasks import AdjustmentTasks

CONSUMER='adjustment-planning/1'
SCAN='knowledge.adjust-scan'
EVENTS=('review.changed','assertion.created','assertion.updated','evidence.attached')


def scan_current(store,scope,payload,refs):
 try:
  if not isinstance(payload,dict) or set(payload)!={'schema','policy','model_revision','epoch','after'} or payload['schema']!='seraph.adjustment-scan/1':return False
  if type(payload['model_revision']) is not int or not 1<=payload['model_revision']<2**63:return False
  if type(payload['epoch']) is not int or not 1<=payload['epoch']<2**63 or not isinstance(payload['after'],str) or len(payload['after'])>200:return False
  policy=AdjustmentPolicy(store).binding(scope)
  from .core import encode
  if encode(policy)!=encode(payload['policy']) or not policy['values']['enabled']:return False
  expected=[dict(type='model_configuration',id=scope,revision=payload['model_revision'])]
  if policy['source_id'] is not None:expected.append(dict(type='source',id=policy['source_id'],revision=policy['revision']))
  return refs==expected
 except (ValueError,TypeError,KeyError,PlatformError):return False


class AdjustmentScheduler:
 def __init__(self,store,*,transport=None):
  self.store=store;self.queue=JobQueue(store);self.tasks=AdjustmentTasks(store,transport=transport)

 def _authorize(self,session,scope):
  for permission in ('read','write','work'):self.store._authorize(session,scope,permission)

 def _select(self,session,scope,key,model):
  return dict(assertion_id=key,**self._select_current(session,scope,key,model))

 def _select_current(self,session,scope,key,model):
  from .knowledge_lifecycle import withdrawn
  claim=self.store.get_assertion(session,scope,key)
  if claim.get('content_suppressed') or withdrawn(self.store,scope,key):return dict(state='held',reason='KNOWLEDGE_STOPPED')
  review=KnowledgeReview(self.store).get(session,scope,key)
  if review['status']!='verified':return dict(state='held',reason='CURRENT_REVIEW_REQUIRED')
  from .assertion_interpretation import AssertionInterpretation
  meaning=AssertionInterpretation(self.store)._interpret_in_snapshot(scope,key,claim['current_revision'])
  if any(e['pinned'] or e['interpreted_entity_id']!=e['stored_entity_id'] for e in meaning['endpoints'].values()):return dict(state='held',reason='IDENTITY_MEANING_REVIEW_REQUIRED')
  entities=sorted({e['interpreted_entity_id'] for e in meaning['endpoints'].values()})
  quote=claim['body']['text'];refs=claim['evidence']
  if len(refs)>100 or len(quote.encode())>10000:return dict(state='held',reason='EVIDENCE_SELECTION_LIMIT')
  spans=[]
  for ref in refs:
   try:
    source=self.store.get_source(session,scope,ref['source_id'],ref['source_revision'])
    head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,ref['source_id'])).fetchone()
    if head[0]!=ref['source_revision'] or EvidenceTrust(self.store).lineage(scope,ref['source_id'],ref['source_revision'])['invalid_ancestor']:continue
   except PlatformError as error:
    if error.code in ('SOURCE_USE_BLOCKED','NOT_FOUND'):continue
    raise
   content=source['content']
   native=self.store.db.execute("SELECT c.span_start,c.span_end,c.quote_digest,b.contribution_id,ec.id AS bound_id,w.contribution_id AS withdrawn,d.contribution_id AS inherited FROM extraction_claims c JOIN jobs j ON j.id=c.job_id AND j.scope_id=c.scope_id LEFT JOIN evidence_producer_bindings b ON b.scope_id=c.scope_id AND b.job_id=c.job_id AND b.ordinal=c.ordinal AND b.kind='extraction.auto' AND b.decision_revision=0 LEFT JOIN evidence_contributions ec ON ec.id=b.contribution_id AND ec.scope_id=c.scope_id AND ec.assertion_id=c.assertion_id AND ec.assertion_revision=c.assertion_revision AND ec.source_id=c.source_id AND ec.source_revision=c.source_revision LEFT JOIN evidence_contribution_withdrawals w ON w.contribution_id=ec.id LEFT JOIN evidence_identity_derivations d ON d.contribution_id=ec.id WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? AND c.source_id=? AND c.source_revision=? AND j.kind='knowledge.extract' AND j.state='succeeded' ORDER BY c.span_start,c.span_end LIMIT 101",(scope,key,claim['current_revision'],ref['source_id'],ref['source_revision'])).fetchall()
   if len(native)>100:return dict(state='held',reason='EVIDENCE_SELECTION_LIMIT')
   if native:
    if any(row['contribution_id'] is not None and row['bound_id'] is None for row in native):fail('MAPPING_INTEGRITY','Native quote producer differs from its exact contribution.')
    active=[row for row in native if row['bound_id'] is not None and row['withdrawn'] is None and row['inherited'] is None]
    if not active:continue
    chosen=active[0];start=chosen['span_start'];end=chosen['span_end']
    if not 0<=start<end<=len(content) or digest(content[start:end])!=chosen['quote_digest']:fail('MAPPING_INTEGRITY','Native extraction quote differs from its retained source.')
    if len(content[start:end].encode())>10000:return dict(state='held',reason='EVIDENCE_SELECTION_LIMIT')
   else:
    start=content.find(quote)
    if start<0 or content.find(quote,start+1)>=0:continue
    end=start+len(quote)
   spans.append(dict(source_id=ref['source_id'],source_revision=ref['source_revision'],start=start,end=end))
   if len(spans)==3:break
  if not spans:return dict(state='held',reason='EXACT_UNAMBIGUOUS_EVIDENCE_REQUIRED')
  try:job=self.tasks.enqueue(session,scope,entity_ids=entities,assertion_ids=[key],evidence_spans=spans,model_revision=model)
  except PlatformError as error:
   if error.code in ('SOURCE_USE_BLOCKED','ADJUSTMENT_PRIVATE_INPUT','ADJUSTMENT_INPUT_LIMIT','ADJUSTMENT_DISABLED','SKILL_INTEGRITY','IMPORT_INTEGRITY'):return dict(state='held',reason=error.code)
   raise
  return dict(state='task',job_id=job['id'],job_state=job['state'])

 def _scan_enqueue(self,scope,policy,model,epoch,after=''):
  if not after:
   rows=self.store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND kind=? AND state IN ('queued','retry_wait','running') AND json_extract(payload_json,'$.after')='' AND json_extract(payload_json,'$.model_revision')=? AND json_extract(payload_json,'$.policy.revision')=? AND json_extract(payload_json,'$.policy.source_id') IS ? ORDER BY created_at,id LIMIT 26",(scope,SCAN,model,policy['revision'],policy['source_id'])).fetchall()
   for row in rows:
    job=self.queue._decode(row)
    if self.queue._input_current(scope,SCAN,job['payload'],job['input_versions']):return job
   if len(rows)>25:fail('ADJUSTMENT_INPUT_LIMIT','Pending scan inventory requires review before creating another root scan.')
  payload=dict(schema='seraph.adjustment-scan/1',policy=policy,model_revision=model,epoch=epoch,after=after)
  refs=[dict(type='model_configuration',id=scope,revision=model)]
  if policy['source_id'] is not None:refs.append(dict(type='source',id=policy['source_id'],revision=policy['revision']))
  return self.queue._enqueue(scope,kind=SCAN,dedupe_key='adjust-scan:'+digest(payload),payload=payload,input_versions=refs)

 def dispatch(self,session,scope_id,*,limit=100):
  if type(limit) is not int or not 1<=limit<=1000:fail('INPUT_INVALID','Use 1 to 1000 adjustment event records.')
  with self.store.transaction():
   self._authorize(session,scope_id);config=ModelConfiguration(self.store).get(session,scope_id)
   if config['values'] is None:return dict(state='blocked',reason='MODEL_UNCONFIGURED',processed=0)
   policy=AdjustmentPolicy(self.store).binding(scope_id)
   cursor=self.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE scope_id=? AND consumer=?',(scope_id,CONSUMER)).fetchone();after=cursor[0] if cursor else 0
   rows=self.store.db.execute('SELECT * FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?',(scope_id,after,limit)).fetchall()
   outcomes=[];rescan=False;seen=set()
   if policy['values']['enabled']:
    for event in rows:
     kind=event['event_type'];key=event['aggregate_id']
     if kind in EVENTS and key not in seen:
      seen.add(key)
      exists=self.store.db.execute('SELECT 1 FROM assertions WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
      if exists:outcomes.append(self._select(session,scope_id,key,config['revision']))
     elif kind in ('model.configuration_changed','source.attested'):rescan=True
     elif kind=='source.recorded':
      source=self.store.db.execute('SELECT system FROM sources WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
      rescan=rescan or bool(source and source[0]==SYSTEM)
    if rescan and rows:
     eligible=self.store.db.execute("SELECT 1 FROM assertions a WHERE a.scope_id=? AND (SELECT r.status FROM review_revisions r WHERE r.scope_id=a.scope_id AND r.assertion_id=a.id AND r.assertion_revision=a.current_revision ORDER BY r.revision DESC LIMIT 1)='verified' LIMIT 1",(scope_id,)).fetchone()
     if eligible:
      scan=self._scan_enqueue(scope_id,policy,config['revision'],rows[-1]['sequence']);outcomes.append(dict(state='scan',job_id=scan['id']))
   if rows:
    after=rows[-1]['sequence'];self.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?) ON CONFLICT(scope_id,consumer) DO UPDATE SET last_sequence=excluded.last_sequence',(scope_id,CONSUMER,after))
   return dict(state='dispatched',processed=len(rows),last_sequence=after,page_full=len(rows)==limit,items=outcomes,enabled=policy['values']['enabled'])

 def run_one(self,session,scope_id):
  # Worker/CLI status must not copy private patches or pinned prompt text.
  job=self.tasks.run_one(session,scope_id)
  if job['state']=='idle':return dict(state='idle',knowledge_changed=False)
  return dict(schema='seraph.adjustment-worker-status/1',state=job['state'],job_id=job['id'],attempts=job['attempts'],
   error_code=job['error_code'],plan_saved=job['state']=='succeeded',knowledge_changed=False)

 def scan_one(self,session,scope_id,*,limit=25):
  if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Scan 1 to 25 adjustment candidate records per step.')
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run scan leasing outside an open database transaction.')
  with self.store.transaction():
   self._authorize(session,scope_id);job=self.queue.claim(session,scope_id,kinds=[SCAN],lease_seconds=600)
  if job is None:return dict(state='idle')
  payload=job['payload']
  def dispatch_page():
   self._authorize(session,scope_id)
   # Selected status is read again by _select; no historical approval transfer.
   rows=self.store.db.execute("SELECT a.id FROM assertions a WHERE a.scope_id=? AND a.id>? ORDER BY a.id LIMIT ?",(scope_id,payload['after'],limit+1)).fetchall()
   items=[self._select(session,scope_id,row['id'],payload['model_revision']) for row in rows[:limit]]
   next_job=None
   if len(rows)>limit:next_job=self._scan_enqueue(scope_id,payload['policy'],payload['model_revision'],payload['epoch'],rows[limit-1]['id'])['id']
   return dict(schema='seraph.adjustment-scan-result/1',items=items,next_job_id=next_job,knowledge_changed=False,model_called=False)
  def effect():
   from .adjustment_scan_receipts import record
   return record(self.store,session,scope_id,job,dispatch_page)
  return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=dict(epoch=payload['epoch'],after=payload['after'],limit=limit),effect=effect)
