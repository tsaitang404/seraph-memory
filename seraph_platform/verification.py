"""Agent verification leases and evidence reports; proposals do not grant trust."""
import json
import math
from .core import fail, text, encode, digest
from .queue import JobQueue
from .review import KnowledgeReview


class Verification:
    KINDS = ('knowledge.verify','knowledge.adjudicate')

    def __init__(self, store):
        self.store = store
        self.queue = JobQueue(store)
        self.review = KnowledgeReview(store)

    def _job(self, session, scope, job_id):
        self.store._authorize(session,scope,'read')
        job = self.queue.get(session,scope,job_id)
        if job['kind'] not in self.KINDS:
            fail('NOT_FOUND','Verification task is unavailable.')
        return job

    def get(self, session, scope_id, job_id):
        with self.store.transaction():
            return self._job(session,scope_id,job_id)

    def evidence_status(self,session,scope_id,job_id):
        """Live evidence status is separate from stored task/receipt dictionaries."""
        with self.store.transaction(read_only=True):
            job=self._job(session,scope_id,job_id);binding=None;endpoint_binding=None
            if isinstance(job['payload'],dict) and 'evidence_epoch' in job['payload']:
                from .evidence_tasks import epoch,target_revision
                version=target_revision(job['kind'],job['payload'])
                binding={'schema':'seraph.evidence-task-binding/1','bound_epoch':job['payload']['evidence_epoch'],
                    'current_epoch':None if version is None else epoch(self.store,scope_id,job['payload'].get('assertion_id'),version)}
            if isinstance(job['payload'],dict) and 'endpoint_review_digest' in job['payload']:
                from .evidence_tasks import review_digest,target_revision
                version=target_revision(job['kind'],job['payload'])
                endpoint_binding={'schema':'seraph.endpoint-review-task-binding/1','bound_digest':job['payload']['endpoint_review_digest'],
                    'current_digest':None if version is None else review_digest(self.store,scope_id,job['payload'].get('assertion_id'),version)}
            from .evidence_confirmation import status as confirmation_status
            confirmation=confirmation_status(self.store,scope_id,job['payload'])
            result={'schema':'seraph.verification-evidence-status/1','job':job,'evidence_binding':binding,
                'endpoint_review_binding':endpoint_binding,'read_only':True}
            if confirmation is not None:result['confirmation_binding']=confirmation
            from .verification_resume_proof import resumptions
            proofs=resumptions(self.store,scope_id,job)
            if proofs:result['resumption_proofs']=proofs
            return result

    def summary(self, session, scope_id):
        """Stored queue counts only; never infer executor health from a lease."""
        states=('queued','running','retry_wait','succeeded','failed','cancelled','superseded')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            now=self.store.clock()
            stages={stage:{'counts':dict.fromkeys(states,0),'due_waiting':0,'expired_leases':0,'total':0,
                'oldest_due_at':None,'oldest_expired_lease_at':None}
                for stage in ('verify','adjudicate')}
            rows=self.store.db.execute('''SELECT kind,state,count(*) AS count,
                sum(CASE WHEN state IN ('queued','retry_wait') AND run_after<=? THEN 1 ELSE 0 END) AS due,
                sum(CASE WHEN state='running' AND lease_until<=? THEN 1 ELSE 0 END) AS expired,
                min(CASE WHEN state IN ('queued','retry_wait') AND run_after<=? THEN run_after END) AS oldest_due,
                min(CASE WHEN state='running' AND lease_until<=? THEN lease_until END) AS oldest_expired
                FROM jobs WHERE scope_id=? AND kind IN ('knowledge.verify','knowledge.adjudicate')
                GROUP BY kind,state''',(now,now,now,now,scope_id)).fetchall()
            for row in rows:
                stage=stages[row['kind'].removeprefix('knowledge.')]
                stage['counts'][row['state']]=row['count'];stage['total']+=row['count']
                stage['due_waiting']+=row['due'];stage['expired_leases']+=row['expired']
                for field,column in (('oldest_due_at','oldest_due'),('oldest_expired_lease_at','oldest_expired')):
                    value=row[column]
                    if value is not None and (stage[field] is None or value<stage[field]):stage[field]=value
            for stage in stages.values():
                stage['oldest_due_age_seconds']=None if stage['oldest_due_at'] is None else now-stage['oldest_due_at']
                stage['oldest_expired_lease_age_seconds']=None if stage['oldest_expired_lease_at'] is None else now-stage['oldest_expired_lease_at']
            return {'observed_at':now,'stages':stages,'stored_counts_only':True,
                'current_inputs_checked':False,'executor_observed':False,'local_delivery_status':'not_observed'}

    def list(self, session, scope_id, *, assertion_id=None, stage=None, state=None, after=None, limit=25):
        """Read task summaries, without leasing or exposing report/evidence bodies."""
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List at most 100 tasks.')
        if stage is not None and stage not in ('verify','adjudicate'):fail('INPUT_INVALID','Unknown verification stage.')
        if state is not None and state not in ('queued','running','retry_wait','succeeded','failed','cancelled','superseded'):fail('INPUT_INVALID','Unknown task state.')
        if assertion_id is not None:assertion_id=text(assertion_id,'assertion_id')
        if after is not None:after=text(after,'after')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            clauses=["scope_id=?", "kind IN ('knowledge.verify','knowledge.adjudicate')", 'id>?']
            args=[scope_id,after or '']
            if assertion_id is not None:
                self.store.get_assertion(session,scope_id,assertion_id)
                clauses.append("json_extract(payload_json,'$.assertion_id')=?");args.append(assertion_id)
            if stage is not None:clauses.append('kind=?');args.append('knowledge.'+stage)
            if state is not None:clauses.append('state=?');args.append(state)
            rows=self.store.db.execute('SELECT id,kind,state,attempts,created_at,updated_at,payload_json FROM jobs WHERE '+ ' AND '.join(clauses)+' ORDER BY id LIMIT ?',(*args,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                payload=json.loads(row['payload_json'])
                items.append({**{key:row[key] for key in ('id','kind','state','attempts','created_at','updated_at')},
                    'assertion_id':payload.get('assertion_id'),'assertion_revision':payload.get('assertion_revision'),
                    'review_revision':payload.get('review_revision'),'trigger':payload['trigger'] if payload.get('trigger') in ('structural_conflict/v1','initial_extraction_review/v1','pending_evidence_confirmation/v1') else 'review_request'})
            return {'items':items,'has_more':len(rows)>limit,'next_after':rows[limit-1]['id'] if len(rows)>limit else None,
                    'ordering':'id_ascending','current_inputs_checked':False}

    def context(self, session, scope_id, job_id):
        """Current bounded inspection, never a lease or an assessment."""
        from .promotion_conflicts import PromotionConflicts
        with self.store.transaction():
            job=self._job(session,scope_id,job_id)
            payload=job['payload']
            record=self.store.get_assertion(session,scope_id,payload['assertion_id'])
            review=self.review.get(session,scope_id,payload['assertion_id'])
            matches=(record['current_revision']==payload['assertion_revision']
                     and review['review_revision']==payload['review_revision']
                     and self.queue._input_current(scope_id,job['kind'],payload,job['input_versions']))
            structural=PromotionConflicts(self.store).check(session,scope_id,record)
            from .retrieval_identity import identity_epoch,annotate_page
            has_identity=identity_epoch(self.store,scope_id) is not None
            if has_identity:record=annotate_page(self.store,scope_id,[record],session=session)[0]
            counterparts=[];used=0;complete=structural['complete'] and not structural['truncated']
            for item in structural['conflicts']:
                counterpart={'reason':item['reason'],'record':self.store.get_assertion(session,scope_id,item['assertion_id'],item['assertion_revision'])}
                if has_identity:counterpart['record']=annotate_page(self.store,scope_id,[counterpart['record']],session=session)[0]
                used+=len(encode(counterpart).encode())
                if used>524288:complete=False;break
                counterparts.append(counterpart)
            records=[record]+[item['record'] for item in counterparts]
            heads=[]
            for key in sorted({item['assertion_id'] for item in records}):
                current=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
                reviewer=self.store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope_id,key)).fetchone()
                acceptance=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,key)).fetchone()
                heads.append([key,current[0],reviewer[0] if reviewer else 0,acceptance[0] if acceptance else 0])
            refs=sorted({(ref['source_id'],ref['source_revision']) for item in records for ref in item['evidence']})
            sources=[]
            for key,version in refs[:98]:
                current=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,key)).fetchone()
                attestation=self.store.db.execute('SELECT revision FROM source_attestation_heads WHERE scope_id=? AND source_id=?',(scope_id,key)).fetchone()
                blocked=self.store.db.execute('SELECT 1 FROM forgetting_source_blocks WHERE scope_id=? AND source_id=? AND source_revision=?',(scope_id,key,version)).fetchone()
                sources.append([key,version,current[0] if current else None,attestation[0] if attestation else 0,bool(blocked)])
            binding_complete=len(refs)<=98
            snapshot=digest({'method':'visible-direct-heads/v1','job_id':job_id,'fencing_token':job['fencing_token'],
                'assertion':record,'review':review,'structural':structural,'counterparts':counterparts,
                'counterparts_complete':complete,'heads':heads,'sources':sources,'binding_complete':binding_complete})
            return {'job_id':job_id,'state':job['state'],
                    'task_versions_current':matches,'assertion':record,'review':review,
                    'structural_conflicts':structural,'counterparts':counterparts,'counterpart_snapshot_complete':complete,
                    'context_digest':snapshot,'context_digest_method':'visible-direct-heads/v1','context_binding_complete':binding_complete,
                    'verified_contradiction':False,
                    'guidance':'Inspect archived evidence and current counterparts; this snapshot does not claim truth, grant a lease, approve an assessment or resolve conflicts. Report only under the current task lease; stale tasks cannot apply an assessment.'}

    def _enqueue_structural(self, session, scope, report):
        """Trusted promotion path; does not change review status or scores."""
        from .automation import AutomationPolicy
        from .predicate_policy import PredicatePolicy
        policy=AutomationPolicy(self.store)._read(scope)
        conflict=report['structural_conflicts']
        if not policy['values']['auto_verify']:return {'state':'not_requested','reason':'AUTO_VERIFY_DISABLED'}
        if not conflict['complete']:return {'state':'not_requested','reason':'CONFLICT_CHECK_INCOMPLETE'}
        if conflict['truncated']:return {'state':'not_requested','reason':'CONFLICT_SNAPSHOT_TRUNCATED'}
        if not conflict['conflicts']:return {'state':'not_requested','reason':'NO_STRUCTURAL_CONFLICT'}
        key=report['assertion_id']
        state=self.review.get(session,scope,key)
        refs={('assertion',key):state['assertion_revision']}
        if state['review_revision']:refs[('review',key)]=state['review_revision']
        for item in conflict['conflicts']:
            other=item['assertion_id']
            current=self.store.get_assertion(session,scope,other)
            refs[('assertion',other)]=current['current_revision']
            review=self.review.get(session,scope,other)
            if review['review_revision']:refs[('review',other)]=review['review_revision']
            acceptance=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,other)).fetchone()
            if acceptance:refs[('acceptance',other)]=acceptance[0]
        # Bind source heads for both current knowledge and historical accepted evidence.
        # Oversized snapshots are not silently shortened into seemingly complete tasks.
        for (kind,identity),version in list(refs.items()):
            if kind!='assertion':continue
            records=[self.store.get_assertion(session,scope,identity)]
            accepted=self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,identity)).fetchone()
            if accepted:records.append(self.store.get_assertion(session,scope,identity,accepted[0]))
            for record in records:
                for source in record['evidence']:
                    head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,source['source_id'])).fetchone()
                    if head:refs[('source',source['source_id'])]=head[0]
                    if len(refs)>98:return {'state':'not_requested','reason':'INPUT_VERSION_BUDGET','limit':98,'observed_at_least':len(refs)}
        heads=[]
        for identity in sorted({identity for kind,identity in refs if kind=='assertion'}):
            for kind,table in (('review','review_heads'),('acceptance','acceptances')):
                if kind=='acceptance' and identity==key:continue
                row=self.store.db.execute(f'SELECT revision FROM {table} WHERE scope_id=? AND assertion_id=?',(scope,identity)).fetchone()
                heads.append({'type':kind,'id':identity,'revision':row[0] if row else 0})
        payload={'assertion_id':key,'assertion_revision':state['assertion_revision'],
                 'review_revision':state['review_revision'],'trigger':'structural_conflict/v1','structural_heads':heads,
                 'structural_policy_revision':PredicatePolicy(self.store)._read(scope)['revision'],
                 'automation_policy_revision':policy['revision'],'structural_conflicts':conflict}
        versions=[{'type':kind,'id':identity,'revision':version} for (kind,identity),version in sorted(refs.items())]
        from .evidence_tasks import enqueue
        job=enqueue(self.store,scope,kind='knowledge.verify',dedupe_key='structural-verify:'+digest([payload,versions]),payload=payload,input_versions=versions)
        return {'state':'task','job_id':job['id'],'job_state':job['state'],'reason':'STRUCTURAL_CONFLICT'}

    def claim(self, session, scope_id, *, stage='verify', lease_seconds=60):
        if stage not in ('verify','adjudicate'):
            fail('INPUT_INVALID','Unknown verification stage.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            if stage == 'adjudicate': self.store._authorize(session,scope_id,'accept')
            return self.queue.claim(session,scope_id,kinds=['knowledge.'+stage],lease_seconds=lease_seconds)

    def heartbeat(self, session, scope_id, job_id, fencing_token, *, lease_seconds=60):
        with self.store.transaction():
            job=self._job(session,scope_id,job_id)
            if job['kind']=='knowledge.adjudicate': self.store._authorize(session,scope_id,'accept')
            return self.queue.heartbeat(session,scope_id,job_id,fencing_token,lease_seconds=lease_seconds)

    def retry(self, session, scope_id, job_id, fencing_token, *, error_code, retryable=True):
        with self.store.transaction():
            job=self._job(session,scope_id,job_id)
            if job['kind']=='knowledge.adjudicate': self.store._authorize(session,scope_id,'accept')
            return self.queue.retry(session,scope_id,job_id,fencing_token,error_code=error_code,retryable=retryable)

    def report(self, session, scope_id, job_id, fencing_token, *, outcome, confidence,
               evidence, reason, apply_assessment=False, model_provenance=None):
        if outcome not in ('verified','rejected','uncertain') or type(apply_assessment) is not bool:
            fail('INPUT_INVALID','Invalid verification outcome or application mode.')
        if type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1:
            fail('INPUT_INVALID','Explicit finite confidence is required.')
        if not isinstance(evidence,list) or not evidence or len(evidence)>98:
            fail('EVIDENCE_REQUIRED','Archived evidence references are required.')
        evidence=json.loads(encode(evidence)); reason=text(reason,'reason',2000)
        submission={'outcome':outcome,'confidence':confidence,'evidence':evidence,'reason':reason,'apply_assessment':apply_assessment}
        if model_provenance is not None:
            from .verification_provenance import valid_model_provenance
            if not valid_model_provenance(model_provenance):fail('INPUT_INVALID','Invalid model provenance.')
            model_provenance=json.loads(encode(model_provenance));submission['model_provenance']=model_provenance
        with self.store.transaction():
            job=self._job(session,scope_id,job_id)
            if apply_assessment or job['kind']=='knowledge.adjudicate':
                self.store._authorize(session,scope_id,'accept')
            if job['kind']=='knowledge.adjudicate' and not apply_assessment:
                fail('INPUT_INVALID','Adjudication must explicitly apply its reviewed assessment.')
            def effect():
                if model_provenance is not None:
                    from .models import ModelConfiguration
                    if ModelConfiguration(self.store)._get(scope_id)['revision']!=model_provenance['model_revision']:
                        fail('REVISION_CONFLICT','Model configuration changed before report commit.')
                    if 'skill' in model_provenance:
                        from .skills import SkillRegistry
                        from .verification_model import instructions_for_skill
                        import hashlib
                        pin=model_provenance['skill'];skill=SkillRegistry(self.store).get(session,scope_id,pin['skill_id'],skill_revision=pin['revision'])
                        if (skill['manifest']['purpose']!='verify' or skill['content_digest']!=pin['content_digest']
                                or hashlib.sha256(instructions_for_skill(skill['manifest'],model_provenance['recipe']).encode()).hexdigest()!=model_provenance['instructions_sha256']):
                            fail('SKILL_INTEGRITY','Verification Skill provenance differs from the published release.')
                if model_provenance is not None and 'context_digest' in model_provenance:
                    current_context=self.context(session,scope_id,job_id)
                    if not current_context['context_binding_complete']:fail('CONTEXT_INPUT_LIMIT','Visible context exceeds the input binding budget.')
                    if current_context['context_digest']!=model_provenance['context_digest']:
                        fail('REVISION_CONFLICT','Verification context changed before report commit.')
                payload=job['payload']
                record=self.store.get_assertion(session,scope_id,payload['assertion_id'])
                attached={(r['source_id'],r['source_revision']) for r in record['evidence']}
                seen=set()
                for ref in evidence:
                    if (not isinstance(ref,dict) or set(ref)!={'source_id','source_revision'}
                            or not isinstance(ref['source_id'],str) or type(ref['source_revision']) is not int):
                        fail('INPUT_INVALID','Invalid evidence reference.')
                    key=(ref['source_id'],ref['source_revision'])
                    if key not in attached or key in seen:
                        fail('EVIDENCE_REQUIRED','Evidence must uniquely reference the task knowledge revision.')
                    seen.add(key)
                    current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(key[0],scope_id)).fetchone()
                    if not current or current[0]!=key[1]: fail('REVISION_CONFLICT','Evidence changed during verification.')
                result={'submission':submission,'reporter_id':session.principal_id,'applied':False}
                if model_provenance is not None:result['model_provenance_origin']='reporter_declared/v1'
                if apply_assessment:
                    result['review']=self.review.assess(session,scope_id,payload['assertion_id'],
                        assertion_revision=payload['assertion_revision'],expected_review_revision=payload['review_revision'],
                        status='needs_review' if outcome=='uncertain' else outcome,confidence=confidence,evidence=evidence,reason=reason,
                        operation_id=f'verification:{job_id}:{fencing_token}')
                    from .automatic_review_binding import bind
                    bind(self.store,session,scope_id,job,result['review'],submission)
                    result['applied']=True
                else:
                    inputs=list(job['input_versions'])
                    bound={(ref['type'],ref['id']) for ref in inputs}
                    inputs += [{'type':'source','id':r['source_id'],'revision':r['source_revision']} for r in evidence if ('source',r['source_id']) not in bound]
                    if self.store.db.execute('SELECT 1 FROM jobs WHERE scope_id=? AND kind=? AND dedupe_key=?',(scope_id,'knowledge.adjudicate',f'adjudicate:{job_id}:{digest(submission)}')).fetchone():
                        fail('MAPPING_INTEGRITY','An occupied adjudication task cannot be adopted as a new report followup.')
                    followup=self.queue._enqueue(scope_id,kind='knowledge.adjudicate',dedupe_key=f'adjudicate:{job_id}:{digest(submission)}',
                        payload={**payload,'report_job_id':job_id,'proposal':submission,'reporter_id':session.principal_id},input_versions=inputs)
                    result['adjudication_job_id']=followup['id']
                    from .verification_followup_binding import bind as bind_followup
                    bind_followup(self.store,session,scope_id,job,followup)
                from .verification_report_binding import bind as bind_report
                bind_report(self.store,session,scope_id,job,result)
                self.store._event(scope_id,'verification',job_id,fencing_token,'verification.reported',f'verification:{job_id}:{fencing_token}')
                return result
            return self.queue.complete(session,scope_id,job_id,fencing_token,result=submission,effect=effect)
