"""Single-flight source reviewer; unknown delivery blocks further work."""
import copy,json
from .client import ClientError
from .core import digest,encode
from .source_review_delivery import SourceReviewDelivery
from .coalescence_extension_assessment import validate
from .tool_outputs import validate as validate_output

class SourceReviewConsumer:
 STAGE='source-review'
 PREFIX='evidence_source_review'
 DELIVERY_CLASS=SourceReviewDelivery
 APPLY_ASSESSMENT=False
 def __init__(self,client,evaluator,*,lease_seconds=60,evidence_bytes=262144,delivery=None):
  if not callable(evaluator) or type(lease_seconds) is not int or not 1<=lease_seconds<=3600 or type(evidence_bytes) is not int or not 1<=evidence_bytes<=1048576:raise ClientError('CLIENT_CONFIGURATION')
  if delivery is not None and (delivery.binding_id!=client.binding_id or delivery.REPORT_KIND!=self.DELIVERY_CLASS.REPORT_KIND):raise ClientError('DELIVERY_BINDING_MISMATCH')
  self.client=client;self.evaluator=evaluator;self.lease_seconds=lease_seconds;self.evidence_bytes=evidence_bytes;self.delivery=delivery;self._pending=None if delivery is None else delivery.pending_report();self._busy=False
 def pending_status(self):
  if self._pending is None:return dict(state='no_pending_report')
  return dict(state='report_retry_required',job_id=self._pending['job_id'],fencing_token=self._pending['fencing_token'],assessment_applied=False)
 def _arguments(self):return {k:copy.deepcopy(v) for k,v in self._pending.items() if k!='binding_digest'}
 def _accept(self,r):
  p=self._pending
  try:validate_output(self.PREFIX+'_get',r,arguments=dict(job_id=p['job_id']))
  except Exception:raise ClientError('CLIENT_RESPONSE_INVALID') from None
  if r['binding_digest']!=p['binding_digest']:raise ClientError('CLIENT_RESPONSE_INVALID')
  observation={k:p[k] for k in ('verdict','quotes','reason')}
  if r['state']=='succeeded' and r['fencing_token']==p['fencing_token'] and r['stored_result_present'] and r['completion_digest']==digest(observation):state='reported'
  elif r['state']=='superseded' and r['fencing_token']>=p['fencing_token'] and not r['stored_result_present'] and r['completion_digest'] is None and r['lease_until'] is None and not r['inputs_current']:state='superseded'
  else:return dict(state='unconfirmed',job_id=p['job_id'],assessment_applied=False)
  result=dict(state=state,job_id=p['job_id'],job_state=r['state'],assessment_applied=False)
  if self.delivery is not None:self.delivery.acknowledge(p,result)
  self._pending=None;return result
 def _submit(self):
  if self.delivery is not None:self.delivery.enqueue_report(self._pending)
  return self._accept(self.client.call(self.PREFIX+'_report',self._arguments()))
 def retry_report(self):
  if self._busy:raise ClientError('CLIENT_BUSY')
  if self._pending is None:return dict(state='no_pending_report')
  self._busy=True
  try:return self._submit()
  finally:self._busy=False
 def reconcile_report(self):
  if self._busy:raise ClientError('CLIENT_BUSY')
  if self._pending is None:return dict(state='no_pending_report')
  self._busy=True
  try:return self._accept(self.client.call(self.PREFIX+'_get',dict(job_id=self._pending['job_id'])))
  finally:self._busy=False
 def reconcile_input_change(self):return self.reconcile_report()
 def reconcile_evidence_change(self):return self.reconcile_report()
 def abandon_report(self,*,expected_job_id,expected_fencing_token,reason,confirm_abandon=False):
  from .privacy import credential_like
  if self._busy:raise ClientError('CLIENT_BUSY')
  p=self._pending
  if p is None:return dict(state='no_pending_report')
  if confirm_abandon is not True or expected_job_id!=p['job_id'] or type(expected_fencing_token) is not int or expected_fencing_token!=p['fencing_token'] or type(reason) is not str or not reason.strip() or len(reason)>1500 or credential_like(reason):raise ClientError('CLIENT_CONFIGURATION')
  result=dict(state='abandoned',job_id=p['job_id'],fencing_token=p['fencing_token'],remote_task_cancelled=False,report_saved=None)
  if self.delivery is not None:self.delivery.abandon(p,reason,result)
  self._pending=None;return result
 def run_once(self):
  if self._busy:raise ClientError('CLIENT_BUSY')
  if self.delivery is not None and self._pending is None:self._pending=self.delivery.pending_report()
  if self._pending is not None:return dict(state='report_retry_required')
  self._busy=True
  try:
   prepare=getattr(self.evaluator,'prepare',None)
   if callable(prepare):prepare()
   lease=self.client.call(self.PREFIX+'_claim',dict(lease_seconds=self.lease_seconds));validate_output(self.PREFIX+'_claim',lease)
   if lease is None:return dict(state='idle')
   identity=dict(job_id=lease['job_id'],fencing_token=lease['fencing_token'])
   def retry():
    r=self.client.call(self.PREFIX+'_retry',dict(**identity,error_code='SOURCE_EVALUATOR_FAILED'));return dict(state='deferred',job_id=lease['job_id'],job_state=r['state'])
   try:
    context=self.client.call(self.PREFIX+'_context',dict(job_id=lease['job_id']));validate_output(self.PREFIX+'_context',context,arguments=identity)
    if len(encode(context).encode())>self.evidence_bytes:return retry()
    def heartbeat():
     r=self.client.call(self.PREFIX+'_heartbeat',dict(**identity,lease_seconds=self.lease_seconds));validate_output(self.PREFIX+'_heartbeat',r,arguments=identity)
     if not r['inputs_current']:raise ClientError('CLIENT_CONTEXT_CHANGED')
    heartbeat();proposal=self.evaluator(copy.deepcopy(context),heartbeat)
    if type(proposal) is not dict or set(proposal)!={'verdict','quotes','reason'}:raise ClientError('CLIENT_RESPONSE_INVALID')
    raw=dict(schema='seraph.extension-assessment-response/1',extension_id=context['extension_id'],source_id=context['source']['source_id'],source_revision=context['source']['source_revision'],**proposal)
    observation=validate(encode(raw),context);heartbeat()
    fresh=self.client.call(self.PREFIX+'_context',dict(job_id=lease['job_id']))
    if fresh.get('binding_digest')!=context['binding_digest']:raise ClientError('CLIENT_CONTEXT_CHANGED')
   except Exception:return retry()
   self._pending=dict(**identity,binding_digest=context['binding_digest'],**observation);self.DELIVERY_CLASS._payload(self._pending)
   if self.delivery is not None:self.delivery.enqueue_report(self._pending)
   return self._submit()
  finally:self._busy=False
