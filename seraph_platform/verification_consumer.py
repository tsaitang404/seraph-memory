"""Explicit host-side verification consumer. No provider, daemon or implicit hooks."""
import copy
import json
import math
from .client import ClientError
from .privacy import credential_like


def _same_json(left,right):
    """Compare exact JSON values, retaining boolean and numeric representation."""
    try:
        options={'sort_keys':True,'ensure_ascii':False,'allow_nan':False}
        return json.dumps(left,**options)==json.dumps(right,**options)
    except (TypeError,ValueError,RecursionError):
        return False


class VerificationConsumer:
    """The host supplies a trusted local evaluator and an existing scoped client.

    Reports are proposals only. An ambiguous report stays in memory for explicit
    exact retry; never retry a claim or rerun an evaluator to guess its outcome.
    This object is single-flight. Optional delivery persists bounded proposals,
    never evidence bodies or credentials.
    """
    def __init__(self, client, evaluator, *, lease_seconds=60, evidence_bytes=524288, delivery=None):
        if (not callable(evaluator) or type(lease_seconds) is not int or not 1<=lease_seconds<=3600
                or type(evidence_bytes) is not int or not 1<=evidence_bytes<=1048576):
            raise ClientError('CLIENT_CONFIGURATION')
        if delivery is not None and delivery.binding_id!=client.binding_id:raise ClientError('DELIVERY_BINDING_MISMATCH')
        self.delivery=delivery
        self.client=client;self.evaluator=evaluator;self.lease_seconds=lease_seconds
        self.evidence_bytes=evidence_bytes;self._pending=delivery.pending_report() if delivery is not None else None;self._busy=False

    def _submit(self):
        # Copy on every attempt so a transport cannot mutate the saved request.
        if self.delivery is not None:self.delivery.enqueue_report(self._pending)
        result=self.client.call('verification_report',copy.deepcopy(self._pending))
        return self._accept_receipt(result)

    def _evidence_superseded(self,job):
        binding=job.get('evidence_binding') if isinstance(job,dict) else None
        if not isinstance(binding,dict):return False
        old=binding.get('bound_epoch');current=binding.get('current_epoch');fence=job.get('fencing_token');expected=self._pending.get('fencing_token')
        return (job.get('id')==self._pending['job_id'] and job.get('kind')=='knowledge.verify'
                and job.get('state')=='superseded' and 'result' in job and job['result'] is None and 'lease_until' in job and job['lease_until'] is None
                and type(expected) is int and expected>0 and type(fence) is int and fence>=expected
                and binding.get('schema')=='seraph.evidence-task-binding/1'
                and isinstance(job.get('payload'),dict) and type(job['payload'].get('evidence_epoch')) is int and job['payload']['evidence_epoch']==old
                and type(old) is int and type(current) is int and 0<=old<current<2**63)

    def reconcile_evidence_change(self):
        """Only a proven terminal evidence supersession retires an old local report."""
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        self._busy=True
        try:
            snapshot=self.client.call('verification_evidence_status',{'job_id':self._pending['job_id']})
            if not isinstance(snapshot,dict) or snapshot.get('schema')!='seraph.verification-evidence-status/1' or snapshot.get('read_only') is not True or not isinstance(snapshot.get('job'),dict):
                raise ClientError('CLIENT_RESPONSE_INVALID')
            job={**snapshot['job'],'evidence_binding':snapshot.get('evidence_binding')}
            if not self._evidence_superseded(job):return {'state':'unconfirmed','reason':'NO_EVIDENCE_SUPERSESSION_PROOF','job_id':self._pending['job_id']}
            return self._accept_receipt(job,allow_evidence_superseded=True)
        finally:self._busy=False

    def _accept_receipt(self,result,*,allow_evidence_superseded=False):
        expected={key:value for key,value in self._pending.items() if key not in ('job_id','fencing_token')}
        if (not isinstance(result,dict) or result.get('id')!=self._pending['job_id']
                or type(result.get('fencing_token')) is not int or result['fencing_token']<1
                or (result.get('fencing_token')!=self._pending['fencing_token'] and not (allow_evidence_superseded and self._evidence_superseded(result)))
                or result.get('state') not in ('succeeded','superseded')):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        saved=result.get('result')
        if result['state']=='succeeded':
            if (not isinstance(saved,dict) or saved.get('applied') is not False
                    or not _same_json(saved.get('submission'),expected)
                    or not isinstance(saved.get('adjudication_job_id'),str) or not saved['adjudication_job_id']):
                raise ClientError('CLIENT_RESPONSE_INVALID')
        elif saved is not None:raise ClientError('CLIENT_RESPONSE_INVALID')
        summary={'state':'reported' if result['state']=='succeeded' else 'superseded',
                 'job_id':result['id'],'job_state':result['state'],'assessment_applied':False}
        if self.delivery is not None:self.delivery.acknowledge(self._pending,summary)
        self._pending=None
        return summary

    def retry_report(self):
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        self._busy=True
        try:return self._submit()
        finally:self._busy=False

    def pending_status(self):
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        return {'state':'report_retry_required','job_id':self._pending['job_id'],
                'fencing_token':self._pending['fencing_token'],'durable':self.delivery is not None}

    def reconcile_report(self):
        """Explicit read-only remote lookup; only exact terminal proof clears local pending."""
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        self._busy=True
        try:
            job=self.client.call('verification_get',{'job_id':self._pending['job_id']})
            if (not isinstance(job,dict) or job.get('id')!=self._pending['job_id']
                    or type(job.get('fencing_token')) is not int or job['fencing_token']<1):raise ClientError('CLIENT_RESPONSE_INVALID')
            if job.get('fencing_token')!=self._pending['fencing_token']:
                return {'state':'unconfirmed','reason':'LEASE_GENERATION_CHANGED','job_id':self._pending['job_id']}
            if job.get('state') not in ('succeeded','superseded'):
                return {'state':'unconfirmed','reason':'NO_TERMINAL_REPORT','job_id':self._pending['job_id'],'job_state':job.get('state')}
            return self._accept_receipt(job)
        finally:self._busy=False

    def abandon_report(self, *, expected_job_id, expected_fencing_token, reason, confirm_abandon=False):
        """Retire only the local retry intent; never cancel or undo remote work."""
        if (type(expected_fencing_token) is not int or expected_fencing_token<1
                or not isinstance(expected_job_id,str) or not expected_job_id
                or confirm_abandon is not True or not isinstance(reason,str) or not reason.strip()
                or len(reason)>2000 or credential_like(reason)):raise ClientError('CLIENT_CONFIRMATION_REQUIRED')
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        if self._pending['job_id']!=expected_job_id or self._pending['fencing_token']!=expected_fencing_token:
            raise ClientError('CLIENT_PENDING_REPORT_CHANGED')
        self._busy=True
        try:
            job=self.client.call('verification_get',{'job_id':expected_job_id})
            if (not isinstance(job,dict) or job.get('id')!=expected_job_id
                    or type(job.get('fencing_token')) is not int or job['fencing_token']<1):raise ClientError('CLIENT_RESPONSE_INVALID')
            if job.get('fencing_token')==expected_fencing_token and job.get('state') in ('succeeded','superseded'):
                raise ClientError('CLIENT_RECONCILE_REQUIRED')
            summary={'state':'abandoned','job_id':expected_job_id,'fencing_token':expected_fencing_token,
                     'observed_job_state':job.get('state'),'remote_task_cancelled':False,'report_saved':None}
            if self.delivery is not None:self.delivery.abandon(self._pending,reason.strip(),summary)
            self._pending=None
            return summary
        finally:self._busy=False

    def run_once(self):
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is not None:return {'state':'report_retry_required'}
        self._busy=True
        try:
            prepare=getattr(self.evaluator,'prepare',None)
            if callable(prepare):prepare()
            job=self.client.call('verification_claim',{'stage':'verify','lease_seconds':self.lease_seconds})
            if job is None:return {'state':'idle'}
            identity={'job_id':job['id'],'fencing_token':job['fencing_token']}
            def retry(code):
                result=self.client.call('verification_retry',{**identity,'error_code':code,'retryable':True})
                return {'state':'deferred','job_id':job['id'],'job_state':result['state'],'reason':code}
            context=self.client.call('verification_context',{'job_id':job['id']})
            if not context['task_versions_current']:return retry('TASK_INPUT_CHANGED')
            refs=context['assertion']['evidence']
            if not refs or len(refs)>98:return retry('EVIDENCE_BUDGET')
            combined={(ref['source_id'],ref['source_revision']):ref for ref in refs}
            for counterpart in context.get('counterparts',[]):
                for ref in counterpart['record']['evidence']:combined[(ref['source_id'],ref['source_revision'])]=ref
            if len(combined)>98:return retry('EVIDENCE_BUDGET')
            evidence=[];size=len(json.dumps(context,ensure_ascii=False).encode())
            if size>self.evidence_bytes:return retry('EVIDENCE_BUDGET')
            for ref in combined.values():
                source=self.client.call('source_get',{'source_id':ref['source_id'],'source_revision':ref['source_revision']})
                if (not isinstance(source,dict) or source.get('source_id')!=ref['source_id']
                        or source.get('revision')!=ref['source_revision'] or not isinstance(source.get('content'),str)):
                    return retry('EVIDENCE_RESPONSE_INVALID')
                size+=len(json.dumps(source,ensure_ascii=False).encode())
                if size>self.evidence_bytes:return retry('EVIDENCE_BUDGET')
                evidence.append(source)
            def heartbeat():
                self.client.call('verification_heartbeat',{**identity,'lease_seconds':self.lease_seconds})
            heartbeat()
            try:proposal=self.evaluator(copy.deepcopy(context),copy.deepcopy(evidence),heartbeat)
            except Exception:return retry('EVALUATOR_FAILED')
            if (not isinstance(proposal,dict) or set(proposal) not in ({'outcome','confidence','evidence','reason'},{'outcome','confidence','evidence','reason','model_provenance'})
                    or proposal['outcome'] not in ('verified','rejected','uncertain')
                    or type(proposal['confidence']) not in (int,float) or not math.isfinite(proposal['confidence'])
                    or not 0<=proposal['confidence']<=1 or not isinstance(proposal['reason'],str)
                    or not proposal['reason'].strip() or len(proposal['reason'])>2000
                    or not isinstance(proposal['evidence'],list) or not proposal['evidence'] or len(proposal['evidence'])>98):
                return retry('EVALUATOR_OUTPUT_INVALID')
            if 'model_provenance' in proposal:
                from .verification_provenance import valid_model_provenance
                if not valid_model_provenance(proposal['model_provenance']):return retry('EVALUATOR_OUTPUT_INVALID')
            if credential_like(proposal['reason']):return retry('EVALUATOR_OUTPUT_INVALID')
            allowed={(r['source_id'],r['source_revision']) for r in refs};seen=set()
            for ref in proposal['evidence']:
                if (not isinstance(ref,dict) or set(ref)!={'source_id','source_revision'}
                        or not isinstance(ref['source_id'],str) or type(ref['source_revision']) is not int):return retry('EVALUATOR_OUTPUT_INVALID')
                key=(ref['source_id'],ref['source_revision'])
                if key not in allowed or key in seen:return retry('EVALUATOR_EVIDENCE_INVALID')
                seen.add(key)
            self._pending={**identity,**copy.deepcopy(proposal),'reason':proposal['reason'].strip(),'apply_assessment':False}
            return self._submit()
        finally:self._busy=False
