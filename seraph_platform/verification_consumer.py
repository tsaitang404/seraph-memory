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
    STAGE='verify'
    APPLY_ASSESSMENT=False

    def __init__(self, client, evaluator, *, lease_seconds=60, evidence_bytes=524288, delivery=None):
        if (not callable(evaluator) or type(lease_seconds) is not int or not 1<=lease_seconds<=3600
                or type(evidence_bytes) is not int or not 1<=evidence_bytes<=1048576):
            raise ClientError('CLIENT_CONFIGURATION')
        if delivery is not None and delivery.binding_id!=client.binding_id:raise ClientError('DELIVERY_BINDING_MISMATCH')
        if delivery is not None and getattr(delivery,'APPLY_ASSESSMENT',False) is not self.APPLY_ASSESSMENT:raise ClientError('DELIVERY_BINDING_MISMATCH')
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
        return (job.get('id')==self._pending['job_id'] and job.get('kind')=='knowledge.'+self.STAGE
                and job.get('state')=='superseded' and 'result' in job and job['result'] is None and 'lease_until' in job and job['lease_until'] is None
                and type(expected) is int and expected>0 and type(fence) is int and fence>=expected
                and binding.get('schema')=='seraph.evidence-task-binding/1'
                and isinstance(job.get('payload'),dict) and type(job['payload'].get('evidence_epoch')) is int and job['payload']['evidence_epoch']==old
                and type(old) is int and type(current) is int and 0<=old<current<2**63)

    def _endpoint_review_superseded(self,job):
        binding=job.get('endpoint_review_binding') if isinstance(job,dict) else None
        if not isinstance(binding,dict):return False
        old=binding.get('bound_digest');current=binding.get('current_digest')
        def valid_digest(value):
            return type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value)
        expected=self._pending.get('fencing_token');fence=job.get('fencing_token')
        return (job.get('id')==self._pending['job_id'] and job.get('kind')=='knowledge.'+self.STAGE
            and job.get('state')=='superseded' and 'result' in job and job['result'] is None
            and 'lease_until' in job and job['lease_until'] is None
            and type(expected) is int and type(fence) is int and 0<expected<=fence<2**63
            and binding.get('schema')=='seraph.endpoint-review-task-binding/1'
            and isinstance(job.get('payload'),dict) and job['payload'].get('endpoint_review_digest')==old
            and valid_digest(old) and valid_digest(current) and old!=current)

    def _initial_review_superseded(self,job):
        # A native terminal record with no result in this exact lease generation
        # proves this initial report was not applied. Do not infer a particular
        # cause, accept another owner's generation, or broaden other task kinds.
        if not isinstance(job,dict):return False
        payload=job.get('payload');expected=self._pending.get('fencing_token')
        if (not isinstance(payload,dict) or payload.get('trigger')!='initial_extraction_review/v1'
                or job.get('id')!=self._pending.get('job_id') or job.get('kind')!='knowledge.'+self.STAGE
                or job.get('state')!='superseded' or 'result' not in job or job['result'] is not None
                or 'lease_until' not in job or job['lease_until'] is not None
                or type(expected) is not int or expected<1 or type(job.get('fencing_token')) is not int
                or job['fencing_token']!=expected):return False
        if self.APPLY_ASSESSMENT and (not isinstance(payload.get('report_job_id'),str) or not payload['report_job_id']):return False
        for field,minimum in (('assertion_revision',1),('review_revision',0),('automation_policy_revision',0)):
            if type(payload.get(field)) is not int or payload[field]<minimum:return False
        key=payload.get('assertion_id');versions=job.get('input_versions')
        return (isinstance(key,str) and bool(key) and isinstance(versions,list)
            and any(isinstance(ref,dict) and ref.get('type')=='assertion' and ref.get('id')==key
                and type(ref.get('revision')) is int and ref['revision']==payload['assertion_revision'] for ref in versions))

    def _confirmation_superseded(self,job):
        p=job.get('payload');binding=job.get('confirmation_binding');old=self._pending.get('fencing_token')
        if (not isinstance(p,dict) or p.get('trigger')!='pending_evidence_confirmation/v1' or not isinstance(binding,dict)
                or binding.get('schema')!='seraph.evidence-confirmation-binding/1' or binding.get('scope_id')!=self.client.scope_id
                or job.get('id')!=self._pending.get('job_id') or job.get('kind')!='knowledge.'+self.STAGE
                or job.get('state')!='superseded' or job.get('result','missing') is not None or job.get('lease_until','missing') is not None
                or type(old) is not int or old<1 or type(job.get('fencing_token')) is not int or job['fencing_token']<old
                or binding.get('inputs_current') is not False or binding.get('assertion_id')!=p.get('assertion_id')):return False
        fields=(('policy_revision','evidence_policy_revision',1),('automation_revision','automation_policy_revision',0),('assertion_revision','assertion_revision',1),('review_revision','review_revision',0))
        changed=False
        for label,key,minimum in fields:
            bound=binding.get('bound_'+label);current=binding.get('current_'+label)
            if type(bound) is not int or bound<minimum or bound!=p.get(key) or type(current) is not int or current<minimum:return False
            changed=changed or current>bound
        bound=binding.get('bound_support_digest');current=binding.get('current_support_digest')
        valid=lambda value:type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value)
        if not valid(bound) or bound!=p.get('canonical_support_digest') or current is not None and not valid(current):return False
        return changed or current!=bound

    def _input_superseded(self,job):
        return self._evidence_superseded(job) or self._endpoint_review_superseded(job) or self._initial_review_superseded(job) or self._confirmation_superseded(job)

    def _retire_resumed_generation(self,snapshot):
        job=snapshot['job'];proofs=snapshot.get('resumption_proofs',[])
        if not isinstance(proofs,list) or len(proofs)>100:raise ClientError('CLIENT_RESPONSE_INVALID')
        expected=self._pending.get('fencing_token')
        if (job.get('id')!=self._pending.get('job_id') or job.get('kind')!='knowledge.'+self.STAGE
                or type(expected) is not int or expected<1 or any(type(job.get(k)) is not int for k in ('fencing_token','max_attempts','attempts'))):return None
        matches=[]
        for proof in proofs:
            if not isinstance(proof,dict) or proof.get('previous_fencing_token')!=expected:continue
            if (proof.get('schema')!='seraph.resumed-verification-generation/1' or proof.get('job_id')!=job['id'] or proof.get('scope_id')!=self.client.scope_id
                    or proof.get('kind')!=job['kind'] or proof.get('input_digest')!=job.get('input_digest') or proof.get('native_receipt_checked') is not True
                    or proof.get('previous_generation_applied') is not False or proof.get('read_only') is not True):continue
            fields=('previous_fencing_token','fencing_token','attempts','previous_max_attempts','max_attempts')
            if any(type(proof.get(k)) is not int for k in fields):continue
            sha=proof.get('receipt_sha256');input_digest=proof.get('input_digest')
            if any(not isinstance(s,str) or len(s)!=64 or any(c not in '0123456789abcdef' for c in s) for s in (sha,input_digest)):continue
            if (not 0<=proof['attempts']<=proof['previous_max_attempts']<proof['max_attempts']<=100 or not 1<=proof['max_attempts']-proof['previous_max_attempts']<=10
                    or proof['previous_fencing_token']<proof['attempts'] or proof['fencing_token']!=expected+1 or proof['fencing_token']>job['fencing_token'] or proof['max_attempts']>job['max_attempts'] or proof['attempts']>job['attempts']):continue
            matches.append(proof)
        if len(matches)>1:raise ClientError('CLIENT_RESPONSE_INVALID')
        if not matches:return None
        summary=dict(state='retired',job_id=job['id'],job_state='resumed',assessment_applied=False)
        if self.delivery is not None:self.delivery.acknowledge(self._pending,summary)
        self._pending=None
        return summary

    def reconcile_input_change(self):
        return self.reconcile_evidence_change()

    def reconcile_evidence_change(self):
        """Only proven terminal input supersession retires an old local report; initial tasks require the exact lease generation."""
        if self._busy:raise ClientError('CLIENT_BUSY')
        if self._pending is None and self.delivery is not None:self._pending=self.delivery.pending_report()
        if self._pending is None:return {'state':'no_pending_report'}
        self._busy=True
        try:
            snapshot=self.client.call('verification_evidence_status',{'job_id':self._pending['job_id']})
            if not isinstance(snapshot,dict) or snapshot.get('schema')!='seraph.verification-evidence-status/1' or snapshot.get('read_only') is not True or not isinstance(snapshot.get('job'),dict):
                raise ClientError('CLIENT_RESPONSE_INVALID')
            retired=self._retire_resumed_generation(snapshot)
            if retired is not None:return retired
            job={**snapshot['job'],'evidence_binding':snapshot.get('evidence_binding'),
                 'endpoint_review_binding':snapshot.get('endpoint_review_binding'),'confirmation_binding':snapshot.get('confirmation_binding')}
            if not self._input_superseded(job):return {'state':'unconfirmed','reason':'NO_INPUT_SUPERSESSION_PROOF','job_id':self._pending['job_id']}
            return self._accept_receipt(job,allow_evidence_superseded=True)
        finally:self._busy=False

    def _accept_receipt(self,result,*,allow_evidence_superseded=False):
        expected={key:value for key,value in self._pending.items() if key not in ('job_id','fencing_token')}
        if (not isinstance(result,dict) or result.get('id')!=self._pending['job_id']
                or type(result.get('fencing_token')) is not int or result['fencing_token']<1
                or (result.get('fencing_token')!=self._pending['fencing_token'] and not (allow_evidence_superseded and self._input_superseded(result)))
                or result.get('state') not in ('succeeded','superseded')):
            raise ClientError('CLIENT_RESPONSE_INVALID')
        saved=result.get('result')
        if result['state']=='succeeded':
            if (not isinstance(saved,dict) or saved.get('applied') is not self.APPLY_ASSESSMENT
                    or not _same_json(saved.get('submission'),expected)):
                raise ClientError('CLIENT_RESPONSE_INVALID')
            if not self.APPLY_ASSESSMENT:
                if not isinstance(saved.get('adjudication_job_id'),str) or not saved['adjudication_job_id']:raise ClientError('CLIENT_RESPONSE_INVALID')
            else:
                payload=result.get('payload');review=saved.get('review')
                if (result.get('kind')!='knowledge.adjudicate' or not isinstance(payload,dict) or not isinstance(review,dict)
                        or review.get('assertion_id')!=payload.get('assertion_id')
                        or type(payload.get('assertion_revision')) is not int or payload['assertion_revision']<1
                        or type(review.get('assertion_revision')) is not int or review['assertion_revision']!=payload['assertion_revision']
                        or type(payload.get('review_revision')) is not int or payload['review_revision']<0
                        or type(review.get('review_revision')) is not int or review['review_revision']<=payload['review_revision']):
                    raise ClientError('CLIENT_RESPONSE_INVALID')
                status=review.get('status');confidence=review.get('confidence')
                if status not in (('verified','needs_review') if expected['outcome']=='verified' else ('rejected',)):
                    raise ClientError('CLIENT_RESPONSE_INVALID')
                if not (status=='needs_review' and confidence is None) and (type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1):
                    raise ClientError('CLIENT_RESPONSE_INVALID')
        elif saved is not None:raise ClientError('CLIENT_RESPONSE_INVALID')
        summary={'state':'reported' if result['state']=='succeeded' else 'superseded',
                 'job_id':result['id'],'job_state':result['state'],'assessment_applied':self.APPLY_ASSESSMENT and result['state']=='succeeded'}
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
            job=self.client.call('verification_claim',{'stage':self.STAGE,'lease_seconds':self.lease_seconds})
            if job is None:return {'state':'idle'}
            if not isinstance(job,dict) or job.get('kind')!='knowledge.'+self.STAGE:raise ClientError('CLIENT_RESPONSE_INVALID')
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
            if self.APPLY_ASSESSMENT:
                if proposal['outcome']=='uncertain':return retry('ADJUDICATION_UNCERTAIN')
                policy=self.client.call('automation_policy_get',{})
                threshold=policy.get('values',{}).get('verify_below') if isinstance(policy,dict) else None
                if type(threshold) not in (int,float) or not math.isfinite(threshold) or not 0<=threshold<=1:raise ClientError('CLIENT_RESPONSE_INVALID')
                if proposal['confidence']<threshold:return retry('ADJUDICATION_CONFIDENCE_LOW')
            self._pending={**identity,**copy.deepcopy(proposal),'reason':proposal['reason'].strip(),'apply_assessment':self.APPLY_ASSESSMENT}
            return self._submit()
        finally:self._busy=False


class AdjudicationConsumer(VerificationConsumer):
    """Explicit accept-authorized second-stage evaluator; never enabled by default."""
    STAGE='adjudicate'
    APPLY_ASSESSMENT=True
