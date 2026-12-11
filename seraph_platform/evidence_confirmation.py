"""Reuse canonical verification work for low/unknown-confidence pending support.

The pending source is not attached or represented as inspected evidence. Agent
reports remain proposals for existing canonical evidence and require adjudication.
"""
from .core import digest,fail,PlatformError
from .queue import JobQueue
from .automation import AutomationPolicy
from .evidence_append_policy import EvidenceAppendPolicy
from .automatic_evidence_append import AutomaticEvidenceAppend
from .review import KnowledgeReview
from .coalescence_evidence_extensions import source_state
from .privacy import credential_like_json
from .core import encode

TRIGGER='pending_evidence_confirmation/v1'


def support_snapshot(store,scope,assertion,version):
 row=store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,assertion,version)).fetchone()
 if row is None:return None,[]
 refs=store.db.execute('SELECT source_id,source_revision FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision LIMIT 99',(scope,assertion,version)).fetchall()
 if not refs or len(refs)>98:return None,[]
 values=[];versions=[]
 for sid,ver in refs:
  source=store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone();content=store.db.execute('SELECT content_hash FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,sid,ver)).fetchone();att=store.db.execute('SELECT revision FROM source_attestation_heads WHERE scope_id=? AND source_id=?',(scope,sid)).fetchone()
  if source is None or source[0]!=ver or content is None or not source_state(store,scope,sid,ver)['usable']:return None,[]
  values.append([sid,ver,content[0],att[0] if att else 0]);versions.append(dict(type='source',id=sid,revision=ver))
  if att:versions.append(dict(type='source_attestation',id=sid,revision=att[0]))
 return digest(dict(body=row[0],evidence=values)),versions


def inputs_current(store,scope,payload):
 if not isinstance(payload,dict) or payload.get('trigger')!=TRIGGER:return True
 for field,minimum in (('evidence_policy_revision',1),('automation_policy_revision',0)):
  if type(payload.get(field)) is not int or payload[field]<minimum:return False
 signature=payload.get('canonical_support_digest')
 if type(signature) is not str or len(signature)!=64 or any(c not in '0123456789abcdef' for c in signature):return False
 policy=EvidenceAppendPolicy(store)._read(scope);automation=AutomationPolicy(store)._read(scope)
 if not policy['values']['enabled'] or policy['revision']!=payload.get('evidence_policy_revision') or not automation['values']['auto_verify'] or automation['revision']!=payload.get('automation_policy_revision'):return False
 aid=payload.get('assertion_id');version=payload.get('assertion_revision');head=payload.get('review_revision')
 if type(aid) is not str or not aid or type(version) is not int or version<1 or type(head) is not int or head<0:return False
 current=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,aid)).fetchone();review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone()
 if current is None or current[0]!=version or (review[0] if review else 0)!=head:return False
 snapshot,_=support_snapshot(store,scope,aid,version)
 return snapshot is not None and snapshot==payload.get('canonical_support_digest')


def status(store,scope,payload):
 if not isinstance(payload,dict) or payload.get('trigger')!=TRIGGER:return None
 policy=EvidenceAppendPolicy(store)._read(scope);automation=AutomationPolicy(store)._read(scope);aid=payload['assertion_id'];current=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,aid)).fetchone();review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone();support,_=support_snapshot(store,scope,aid,payload['assertion_revision'])
 return dict(schema='seraph.evidence-confirmation-binding/1',scope_id=scope,assertion_id=aid,bound_policy_revision=payload['evidence_policy_revision'],current_policy_revision=policy['revision'],bound_automation_revision=payload['automation_policy_revision'],current_automation_revision=automation['revision'],bound_assertion_revision=payload['assertion_revision'],current_assertion_revision=None if current is None else current[0],bound_review_revision=payload['review_revision'],current_review_revision=review[0] if review else 0,bound_support_digest=payload['canonical_support_digest'],current_support_digest=support,inputs_current=inputs_current(store,scope,payload))


class EvidenceConfirmation:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store)
 def request(self,session,scope_id,*,extension_id,expected_digest,operation_id):
  payload=dict(extension_id=extension_id,expected_digest=expected_digest)
  with self.store.transaction():
   if self.store.db.execute('PRAGMA query_only').fetchone()[0] or self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('CONFIRMATION_CONTEXT','Dispatch only in a genuine native writer.')
   for permission in ('read','write'):self.store._authorize(session,scope_id,permission,_fresh=True)
   from .split_preparation_checkpoint import receipt_ledger_intact
   if not receipt_ledger_intact(self.store):fail('IMPORT_INTEGRITY','Immutable confirmation request receipts are required before replay.')
   def action():
    self.store.db.execute('PRAGMA query_only=ON')
    try:decision=AutomaticEvidenceAppend(self.store)._evaluate(session,scope_id,extension_id)
    finally:self.store.db.execute('PRAGMA query_only=OFF')
    if decision['input_digest']!=expected_digest:fail('REVISION_CONFLICT','Confirmation inputs changed; inspect the current canonical decision.')
    if 'SOURCE_OR_ROUTING_HELD' in decision['reasons'] or not decision['agent_confirmation_required'] or not set(decision['reasons'])&{'AGENT_CONFIRMATION_REQUIRED','CANONICAL_CONFIDENCE_REQUIRED'}:fail('CONFIRMATION_NOT_APPLICABLE','This path rechecks current canonical confidence, not an unadmitted source or held identity.')
    policy=EvidenceAppendPolicy(self.store)._read(scope_id);automation=AutomationPolicy(self.store)._read(scope_id)
    if not policy['values']['enabled'] or not automation['values']['auto_verify']:fail('AUTO_VERIFY_DISABLED','Both delegation and native automatic verification must permit this request.')
    aid=decision['assertion_id'];version=decision['assertion_revision'];record=self.store.get_assertion(session,scope_id,aid,version);review=KnowledgeReview(self.store).get(session,scope_id,aid,assertion_revision=version)
    if record.get('content_suppressed') or credential_like_json(record['body'],encode(record['body'])) or review['status'] not in ('verified','unassessed','needs_review'):fail('CONFIRMATION_CONTEXT_HELD','Current canonical content and review must permit inspection.')
    support,source_refs=support_snapshot(self.store,scope_id,aid,version)
    if support is None:fail('CONFIRMATION_CONTEXT_HELD','Complete current usable canonical evidence is required; pending source is not evidence.')
    rows=self.store.db.execute("""SELECT id,length(CAST(payload_json AS BLOB)),length(CAST(input_versions_json AS BLOB)),coalesce(length(CAST(result_json AS BLOB)),0) FROM jobs INDEXED BY evidence_task_targets WHERE scope_id=? AND json_extract(payload_json,'$.assertion_id')=? AND state IN ('queued','running','retry_wait') AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile') AND kind IN ('knowledge.verify','knowledge.adjudicate') ORDER BY CASE WHEN kind='knowledge.adjudicate' THEN 0 ELSE 1 END,id LIMIT 101""",(scope_id,aid)).fetchall()
    if len(rows)>100 or sum(sum(r[1:]) for r in rows)>8*1024*1024 or any(r[1]>262144 or r[2]>32768 or r[3]>262144 for r in rows):fail('CONFIRMATION_LOOKUP_LIMIT','Complete active verification lookup exceeds its budget.')
    job=None;reused=False
    for row in rows:
     candidate=self.queue._read(scope_id,row[0]);p=candidate['payload']
     if p.get('assertion_revision')==version and p.get('review_revision')==review['review_revision'] and self.queue._current_for_caller(session,scope_id,candidate['kind'],p,candidate['input_versions']):job=candidate;reused=True;break
    if job is None:
     refs=[dict(type='assertion',id=aid,revision=version),dict(type='source',id=policy['source_id'],revision=policy['revision']),*source_refs]
     if review['review_revision']:refs.append(dict(type='review',id=aid,revision=review['review_revision']))
     request=dict(assertion_id=aid,assertion_revision=version,review_revision=review['review_revision'],trigger=TRIGGER,evidence_policy_revision=policy['revision'],automation_policy_revision=automation['revision'],canonical_support_digest=support)
     key='evidence-confirmation:'+digest(request)
     from .evidence_tasks import enqueue,epoch,review_digest
     exact=key+':evidence:'+str(epoch(self.store,scope_id,aid,version))+':review:'+review_digest(self.store,scope_id,aid,version)
     existing=self.store.db.execute('SELECT 1 FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope_id,exact)).fetchone()
     from .evidence_tasks import enqueue
     job=enqueue(self.store,scope_id,kind='knowledge.verify',dedupe_key=key,payload=request,input_versions=refs);reused=existing is not None
    value=dict(schema='seraph.evidence-confirmation-request/1',scope_id=scope_id,extension_id=extension_id,assertion_id=aid,assertion_revision=version,job_id=job['id'],job_kind=job['kind'],job_state=job['state'],reused=reused,created=not reused,canonical_only=True,current_recheck_required=True,pending_source_accepted=False,confidence_changed=False,knowledge_accepted=False,model_called=False)
    self.store._event(scope_id,'coalescence_extension',extension_id,version,'assertion.evidence_confirmation_requested',operation_id)
    return value
   return self.store._command(session,scope_id,'write',operation_id,'evidence.confirmation_request',payload,action)
