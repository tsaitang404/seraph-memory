"""Fair bounded background consumption with atomic effects/progress and retry sweep."""
import math
from .core import digest,fail,PlatformError
from .evidence_append_policy import EvidenceAppendPolicy
from .automatic_evidence_append import AutomaticEvidenceAppend
from .coalescence_extension_tasks import ExtensionAssessmentTasks
from .evidence_append_scan_schema import verify_schema

RETRY_SECONDS=30
SCAN_SQL="""SELECT sequence,aggregate_id FROM outbox INDEXED BY evidence_append_pending_events
 WHERE scope_id=? AND sequence>? AND aggregate_type='coalescence_extension'
 AND event_type='assertion.coalescence_evidence_pending' ORDER BY sequence LIMIT ?"""

class EvidenceAppendScanner:
 def __init__(self,store):self.store=store
 def step(self,session,scope_id,*,limit=10):
  if type(limit) is not int or not 1<=limit<=25:fail('INPUT_INVALID','Scan at most 25 evidence entries per cycle.')
  with self.store.transaction():
   self.store._authorize(session,scope_id,'read',_fresh=True);policy=EvidenceAppendPolicy(self.store)._read(scope_id)
   if not policy['values']['enabled']:return dict(state='disabled',processed=0,applied=0,requeued=0,model_called=False)
   try:
    principal=self.store._admin(session)
    for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   except PlatformError as error:return dict(state='blocked',reason=error.code,processed=0,applied=0,requeued=0,model_called=False)
   if self.store.db.execute('PRAGMA query_only').fetchone()[0] or self.store._read_authority is not None or getattr(self.store,'_reader',False):fail('AUTO_EVIDENCE_CONTEXT','Scan only inside a genuine native writer.')
   verify_schema(self.store);now=self.store.clock()
   if type(now) not in (int,float) or not math.isfinite(now) or now<0:fail('AUTO_EVIDENCE_CLOCK','Use a finite nonnegative native clock.')
   epoch=lambda:self.store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=?',(scope_id,)).fetchone()[0]
   latest=epoch();old=self.store.db.execute('SELECT * FROM evidence_append_scan_states WHERE scope_id=? AND principal_id=?',(scope_id,session.principal_id)).fetchone()
   if old is not None and (old['after_sequence']>latest or old['observed_sequence']>latest or not math.isfinite(old['next_sweep_at']) or old['policy_revision']>policy['revision']):fail('IMPORT_INTEGRITY','Native scan state differs from retained scope history.')
   after=0 if old is None or old['policy_revision']!=policy['revision'] else old['after_sequence']
   if old is not None and old['policy_revision']==policy['revision'] and after==0 and old['next_sweep_at']>now and old['observed_sequence']==latest:return dict(state='idle',processed=0,applied=0,requeued=0,next_sweep_at=old['next_sweep_at'],model_called=False)
   rows=self.store.db.execute(SCAN_SQL,(scope_id,after,limit+1)).fetchall();page=rows[:limit];items=[];applied=0;requeued=0;confirmations=0;automatic=AutomaticEvidenceAppend(self.store)
   for row in page:
    key=row['aggregate_id'];item=dict(extension_id=key,action='held',reasons=[])
    ref=self.store.db.execute('SELECT adoption_id,assertion_id,assertion_revision,source_id,source_revision FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
    if ref is None:fail('IMPORT_INTEGRITY','Pending scan event has no native extension.')
    owner=self.store.db.execute('SELECT principal_id FROM coalescence_adoptions WHERE scope_id=? AND id=?',(scope_id,ref['adoption_id'])).fetchone()
    if owner is None:fail('IMPORT_INTEGRITY','Pending extension has no adoption identity.')
    if owner[0]!=session.principal_id:item['reasons']=['ADOPTION_OWNER_REQUIRED'];items.append(item);continue
    if self.store.db.execute('SELECT 1 FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope_id,ref['assertion_id'],ref['assertion_revision'],ref['source_id'],ref['source_revision'])).fetchone():item['action']='physical_edge_present';items.append(item);continue
    self.store.db.execute('PRAGMA query_only=ON')
    try:decision=automatic._evaluate(session,scope_id,key)
    finally:self.store.db.execute('PRAGMA query_only=OFF')
    item['reasons']=decision['reasons'];item['agent_confirmation_required']=decision['agent_confirmation_required']
    if decision['eligible']:
     operation='evidence-auto-scan:'+digest([scope_id,session.principal_id,key,decision['input_digest']]);automatic.apply(session,scope_id,extension_id=key,expected_digest=decision['input_digest'],operation_id=operation);item['action']='applied';applied+=1
    elif 'SOURCE_SUPPORT_NOT_CONFIRMED' in decision['reasons'] and 'SOURCE_OR_ROUTING_HELD' not in decision['reasons']:
     from .evidence_source_reviews import EvidenceSourceReviews
     try:
      request=EvidenceSourceReviews(self.store).enqueue(session,scope_id,extension_id=key);item['action']='source_review_requested' if request['created'] else 'source_review_pending';item['source_review_job_id']=request['job_id'];confirmations+=int(request['created'])
      if request['state']=='succeeded':
       from .source_adjudication_tasks import SourceAdjudicationTasks
       followup=SourceAdjudicationTasks(self.store).enqueue(session,scope_id,source_review_job_id=request['job_id'])
       if followup['created']:item['action']='source_adjudication_requested';item['source_adjudication_job_id']=followup['job_id'];confirmations+=1
     except PlatformError as error:
      if error.code not in ('AUTO_VERIFY_DISABLED','SOURCE_REVIEW_NOT_REQUIRED','SOURCE_ADJUDICATION_INDEPENDENCE_REQUIRED','SOURCE_ADJUDICATION_HELD','EXTENSION_ASSESSMENT_PRIVATE_INPUT','EXTENSION_ASSESSMENT_INPUT_LIMIT'):raise
      item['reasons']=[error.code]
    elif decision['agent_confirmation_required'] and 'SOURCE_OR_ROUTING_HELD' not in decision['reasons'] and set(decision['reasons'])&{'AGENT_CONFIRMATION_REQUIRED','CANONICAL_CONFIDENCE_REQUIRED'}:
     from .evidence_confirmation import EvidenceConfirmation
     operation='evidence-confirm-request:'+digest([scope_id,session.principal_id,key,decision['input_digest']])
     try:
      prior=self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],session.principal_id,operation)).fetchone()
      request=EvidenceConfirmation(self.store).request(session,scope_id,extension_id=key,expected_digest=decision['input_digest'],operation_id=operation);created=request['created'] and prior is None;item['action']='verification_requested' if created else 'verification_pending';item['verification_job_id']=request['job_id'];item['verification_kind']=request['job_kind'];confirmations+=int(created)
     except PlatformError as error:
      if error.code not in ('AUTO_VERIFY_DISABLED','CONFIRMATION_CONTEXT_HELD','CONFIRMATION_NOT_APPLICABLE','CONFIRMATION_LOOKUP_LIMIT'):raise
      item['reasons']=[error.code]
    elif decision['assessment_job_id'] is None and set(decision['reasons'])=={'CURRENT_SOURCE_ASSESSMENT_REQUIRED'}:
     try:
      job=ExtensionAssessmentTasks(self.store).enqueue(session,scope_id,extension_id=key);item['action']='assessment_queued';item['assessment_job_id']=job['id'];requeued+=1
     except PlatformError as error:
      if error.code not in ('EXTENSION_ASSESSMENT_PRIVATE_INPUT','EXTENSION_ASSESSMENT_INPUT_LIMIT'):raise
      item['reasons']=[error.code]
    items.append(item)
   more=len(rows)>limit;cursor=page[-1]['sequence'] if more else 0;observed=epoch();due=0 if more else float(now+RETRY_SECONDS);revision=1 if old is None else old['revision']+1
   if old is None:self.store.db.execute('INSERT INTO evidence_append_scan_states VALUES (?,?,?,?,?,?,?)',(scope_id,session.principal_id,cursor,observed,due,policy['revision'],revision))
   else:
    changed=self.store.db.execute('UPDATE evidence_append_scan_states SET after_sequence=?,observed_sequence=?,next_sweep_at=?,policy_revision=?,revision=? WHERE scope_id=? AND principal_id=? AND revision=?',(cursor,observed,due,policy['revision'],revision,scope_id,session.principal_id,old['revision'])).rowcount
    if changed!=1:fail('REVISION_CONFLICT','Evidence scan advanced concurrently; no effects committed.')
   return dict(state='applied' if applied else ('queued' if requeued or confirmations else 'scanned'),processed=len(page),applied=applied,requeued=requeued,confirmations=confirmations,has_more=more,next_sweep_at=due,items=items,model_called=False)
