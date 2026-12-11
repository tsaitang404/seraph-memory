"""Historical, revision-bound Agent evidence proposals; never current assessment."""
import json
import math
import re
from .core import fail, text, revision, digest, encode, PlatformError
from .queue import JobQueue
from .assertion_interpretation import AssertionInterpretation
from .entity_redirects import EntityRedirects
from .evidence_tasks import enqueue, epoch
from .privacy import credential_like

KIND = 'knowledge.reconcile'
EXPECTED_STALE = {'NOT_FOUND','RECONCILIATION_NOT_REQUIRED','HISTORICAL_INTERPRETATION_REQUIRED',
                  'SOURCE_USE_BLOCKED','MIGRATION_REVIEW_REQUIRED'}


def payload_shape(payload):
    return (type(payload) is dict and set(payload) in ({'assertion_id','assertion_revision','binding','evidence_epoch'},
            {'assertion_id','assertion_revision','binding','evidence_epoch','endpoint_review_digest'})
        and type(payload['assertion_id']) is str and bool(payload['assertion_id'])
        and type(payload['assertion_revision']) is int and payload['assertion_revision']>0
        and type(payload['evidence_epoch']) is int and payload['evidence_epoch']>=0
        and type(payload['binding']) is dict and payload['binding'].get('schema')=='seraph.historical-review-binding/1')


def binding(store, scope, assertion_id, version, *, required_status='needs_review'):
    """Internal caller owns scope authority and a managed snapshot."""
    version=revision(version)
    current=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion_id)).fetchone()
    if not current:fail('NOT_FOUND','Historical knowledge is unavailable.')
    if version>=current[0]:fail('RECONCILIATION_NOT_REQUIRED','Use the existing current L2 verification protocol.')
    review=store.db.execute('SELECT revision,status FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
        (scope,assertion_id,version)).fetchone()
    if not review or review['status']!=required_status:fail('RECONCILIATION_NOT_REQUIRED','This historical version is not in the required review state.')
    from .source_blocks import assertion_blocked
    if assertion_blocked(store,scope,assertion_id,version):fail('SOURCE_USE_BLOCKED','Historical evidence is stopped.')
    if not store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',
        (scope,assertion_id,version)).fetchone():fail('HISTORICAL_INTERPRETATION_REQUIRED','Pin the exact historical meaning before requesting reconciliation.')
    api=AssertionInterpretation(store);meaning=api._interpret_in_snapshot(scope,assertion_id,version)
    live={key:EntityRedirects(store)._resolve_in_snapshot(scope,value['stored_entity_id']) for key,value in meaning['endpoints'].items()}
    refs=store.db.execute('''SELECT v.source_id,v.source_revision,s.current_revision,
        coalesce(h.revision,0) attestation_revision FROM active_assertion_evidence v
        JOIN sources s ON s.id=v.source_id AND s.scope_id=v.scope_id
        LEFT JOIN source_attestation_heads h ON h.source_id=v.source_id AND h.scope_id=v.scope_id
        WHERE v.scope_id=? AND v.assertion_id=? AND v.assertion_revision=? ORDER BY v.source_id,v.source_revision LIMIT 99''',
        (scope,assertion_id,version)).fetchall()
    if len(refs)>98:fail('RECONCILIATION_INPUT_LIMIT','Complete historical evidence exceeds its snapshot budget.')
    from .trust import EvidenceTrust
    from .migration_quarantine import source_held
    trust=EvidenceTrust(store);ancestors=set();lineages=[]
    for ref in refs:
        lineage=trust.lineage(scope,ref['source_id'],ref['source_revision'])
        ancestors.update(lineage['visited'])
        lineages.append([ref['source_id'],ref['source_revision'],digest({k:sorted(v) if type(v) is set else v for k,v in lineage.items()})])
        if len(ancestors)>1024:fail('RECONCILIATION_INPUT_LIMIT','Complete historical ancestry exceeds its budget.')
    if any(source_held(store,scope,key) for key in ancestors):fail('MIGRATION_REVIEW_REQUIRED','Historical evidence still requires migration review.')
    heads=[tuple(store.db.execute('''SELECT s.id,s.current_revision,coalesce(h.revision,0) FROM sources s
        LEFT JOIN source_attestation_heads h ON h.source_id=s.id AND h.scope_id=s.scope_id WHERE s.scope_id=? AND s.id=?''',
        (scope,key)).fetchone()) for key in sorted(ancestors)]
    acceptance=store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',
        (scope,assertion_id)).fetchone()
    return dict(schema='seraph.historical-review-binding/1',assertion_id=assertion_id,assertion_revision=version,
        current_assertion_revision=current[0],selected_review_revision=review['revision'],
        acceptance=dict(acceptance) if acceptance else None,body_fingerprint=meaning['body_fingerprint'],
        interpretation_digest=digest([meaning,live]),evidence_digest=digest([dict(r) for r in refs]),
        ancestry_digest=digest([heads,lineages]),evidence_epoch=epoch(store,scope,assertion_id,version))


def inputs_current(store,scope,payload):
    if not payload_shape(payload):return False
    with store.transaction(read_only=True):
        try:actual=binding(store,scope,payload['assertion_id'],payload['assertion_revision'])
        except PlatformError as error:
            if error.code in EXPECTED_STALE:return False
            raise
        return encode(actual)==encode(payload['binding']) and actual['evidence_epoch']==payload['evidence_epoch']


class HistoricalReconciliation:
    def __init__(self,store):self.store=store;self.queue=JobQueue(store)

    def _request(self,session,scope,assertion_id,version,*,dedupe_prefix=None):
        snapshot=binding(self.store,scope,assertion_id,version)
        versions=[dict(type='assertion',id=assertion_id,revision=snapshot['current_assertion_revision'])]
        if snapshot['acceptance']:
            versions.append(dict(type='acceptance',id=assertion_id,revision=snapshot['acceptance']['revision']))
        key='reconcile:'+digest(snapshot)
        if dedupe_prefix is not None:key=text(dedupe_prefix,'dedupe_prefix',200)+':'+key
        return enqueue(self.store,scope,kind=KIND,dedupe_key=key,
            payload=dict(assertion_id=assertion_id,assertion_revision=version,binding=snapshot),input_versions=versions)

    def request(self,session,scope_id,*,assertion_id,assertion_revision,expected_review_revision,expected_acceptance_revision,operation_id):
        assertion_id=text(assertion_id,'assertion_id');revision(assertion_revision);revision(expected_review_revision)
        revision(expected_acceptance_revision,zero=True)
        payload=dict(assertion_id=assertion_id,assertion_revision=assertion_revision,expected_review_revision=expected_review_revision,
            expected_acceptance_revision=expected_acceptance_revision)
        with self.store.transaction():
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            def effect():
                state=binding(self.store,scope_id,assertion_id,assertion_revision)
                if state['selected_review_revision']!=expected_review_revision or (state['acceptance']['revision'] if state['acceptance'] else 0)!=expected_acceptance_revision:
                    fail('REVISION_CONFLICT','Historical review or acceptance changed; inspect this version again.')
                job=self._request(session,scope_id,assertion_id,assertion_revision)
                return dict(job_id=job['id'],state=job['state'],knowledge_changed=False,report_only=True)
            return self.store._command(session,scope_id,'write',operation_id,'historical.review_request',payload,effect)

    def _job(self,session,scope,job_id):
        job=self.queue.get(session,scope,job_id)
        if job['kind']!=KIND:fail('NOT_FOUND','Historical reconciliation task is unavailable.')
        if not payload_shape(job['payload']):fail('HISTORICAL_TASK_INVALID','Historical task binding is invalid; inspect native queue metadata.')
        return job

    def get(self,session,scope_id,job_id):
        with self.store.transaction(read_only=True):
            job=self._job(session,scope_id,job_id)
            if job['result'] is not None and type(job['result']) is not dict:
                return dict(job,result=dict(invalid_report_shape=True,archived_report_retained=True))
            from .source_blocks import assertion_blocked,blocked
            quoted=job['result'].get('submission',{}).get('citations',[]) if job['result'] else []
            p=job['payload']
            stopped=self.store.db.execute('''SELECT 1 FROM assertion_evidence e JOIN forgetting_source_blocks b
                ON b.scope_id=e.scope_id AND b.source_id=e.source_id AND b.source_revision=e.source_revision
                WHERE e.scope_id=? AND e.assertion_id=? AND e.assertion_revision=? LIMIT 1''',
                (scope_id,p['assertion_id'],p['assertion_revision'])).fetchone()
            if job['result'] and (assertion_blocked(self.store,scope_id,job['payload']['assertion_id'],job['payload']['assertion_revision'])
                    or stopped or any(blocked(self.store,scope_id,c['source_id'],c['source_revision']) for c in quoted)):
                job=dict(job,result=dict(content_suppressed=True,archived_report_retained=True))
            return job

    def list(self,session,scope_id,*,after=None,limit=25,assertion_id=None):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List at most 100 historical tasks.')
        if after is not None:after=text(after,'after')
        if assertion_id is not None:assertion_id=text(assertion_id,'assertion_id')
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            clause=" AND json_extract(payload_json,'$.assertion_id')=?" if assertion_id is not None else ''
            args=[scope_id,KIND,after or '']+([assertion_id] if assertion_id is not None else [])+[limit+1]
            rows=self.store.db.execute('''SELECT id,state,payload_json FROM jobs WHERE scope_id=? AND kind=? AND id>?'''+clause+
                ' ORDER BY id LIMIT ?',args).fetchall()
            items=[]
            for row in rows[:limit]:
                p=json.loads(row['payload_json']);valid=payload_shape(p)
                items.append(dict(job_id=row['id'],state=row['state'],assertion_id=p['assertion_id'] if valid else None,
                    assertion_revision=p['assertion_revision'] if valid else None,task_payload_valid=valid))
            return dict(items=items,has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None,
                current_inputs_checked=False,reports_are_proposals=True)

    def resolution_preview(self,session,scope_id,job_id):
        """Inspect disposition prerequisites without converting a report into truth."""
        with self.store.transaction(read_only=True):
            job=self.get(session,scope_id,job_id)
            report=job['result'];blockers=[]
            complete=(job['state']=='succeeded' and type(report) is dict
                and report.get('schema')=='seraph.historical-review-report/1'
                and type(report.get('submission')) is dict)
            if not complete:blockers.append('REPORT_UNAVAILABLE')
            if type(report) is dict and report.get('content_suppressed'):
                blockers.append('SOURCE_USE_BLOCKED')
            current=self.queue._input_current(scope_id,KIND,job['payload'],job['input_versions'])
            if not current:blockers.append('HISTORICAL_INPUTS_CHANGED')
            # A model/Agent report, including verified/1, must never satisfy
            # the separate explicit assessment authorization gate.
            blockers.append('INDEPENDENT_RESOLUTION_REQUIRED')
            state=dict(job_id=job_id,fencing_token=job['fencing_token'],
                report_digest=digest(report) if complete else None,
                review_head_revision=self.store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',
                    (scope_id,job['payload']['assertion_id'])).fetchone()[0],
                binding=job['payload']['binding'],task_versions_current=current,
                blockers=blockers)
            return dict(**state,preview_digest=digest(state),read_only=True,
                historical_assertion_revision=job['payload']['assertion_revision'],
                proposal_outcome=report['submission'].get('outcome') if complete else None,
                execution_available=False,explicit_resolution_supported=True,knowledge_changed=False,
                acceptance_restored=False,current_l2_changed=False,
                guidance='Inspect historical evidence separately from current L2. A report score is not an assessment or authorization. Changed inputs require a fresh review generation. historical_review_resolve requires a separate principal with read/write/accept and an explicit assessment; this preview grants no authority.')

    def resolve(self,session,scope_id,job_id,*,preview_digest,status,confidence,evidence,reason,operation_id):
        """Explicit independent assessment of a pinned historical revision only."""
        preview_digest=text(preview_digest,'preview_digest',64)
        if not re.fullmatch('[0-9a-f]{64}',preview_digest):fail('INPUT_INVALID','Use an exact disposition preview digest.')
        if status not in ('verified','rejected') or type(confidence) not in (float,int) or not math.isfinite(confidence) or not 0<=confidence<=1:
            fail('INPUT_INVALID','Explicit historical assessment and finite confidence are required.')
        reason=text(reason,'reason',1500)
        if type(evidence) is not list or not 1<=len(evidence)<=98:fail('INPUT_INVALID','Provide exact attached evidence references.')
        evidence=json.loads(encode(evidence));seen=set()
        for ref in evidence:
            if type(ref) is not dict or set(ref)!={'source_id','source_revision'}:fail('INPUT_INVALID','Use source ID and revision references.')
            text(ref['source_id'],'source_id');revision(ref['source_revision'])
            key=(ref['source_id'],ref['source_revision'])
            if key in seen:fail('INPUT_INVALID','Duplicate assessment evidence.')
            seen.add(key)
        if credential_like(encode([reason,evidence])):fail('CREDENTIAL_CONTENT','Do not store credentials in assessment.')
        payload=dict(job_id=job_id,preview_digest=preview_digest,status=status,confidence=confidence,evidence=evidence,reason=reason)
        with self.store.transaction():
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            def action():
                job=self.get(session,scope_id,job_id)
                if job['lease_owner']==session.principal_id:fail('INDEPENDENT_RESOLUTION_REQUIRED','The report author cannot resolve their own proposal.')
                preview=self.resolution_preview(session,scope_id,job_id)
                if preview['preview_digest']!=preview_digest:fail('REVISION_CONFLICT','Disposition snapshot changed; inspect a fresh preview.')
                if preview['blockers']!=['INDEPENDENT_RESOLUTION_REQUIRED']:fail('HISTORICAL_RESOLUTION_BLOCKED','Report or historical inputs are unavailable or changed.')
                p=job['payload'];record=self.store.get_assertion(session,scope_id,p['assertion_id'],p['assertion_revision'])
                attached={(r['source_id'],r['source_revision']) for r in record['evidence']}
                if not seen<=attached:fail('EVIDENCE_REQUIRED','Assessment evidence must belong to this historical revision.')
                for source_id,version in seen:
                    self.store.get_source(session,scope_id,source_id,version)
                    head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,source_id)).fetchone()
                    if not head or head[0]!=version:fail('REVISION_CONFLICT','Assessment source changed.')
                from .review import KnowledgeReview
                review_revision=KnowledgeReview(self.store)._write(session,scope_id,p['assertion_id'],p['assertion_revision'],
                    status,confidence,reason,evidence,operation_id)
                self.store._event(scope_id,'verification',job_id,job['fencing_token'],'historical.review_resolved',operation_id)
                return dict(job_id=job_id,assertion_id=p['assertion_id'],assertion_revision=p['assertion_revision'],
                    review_revision=review_revision,status=status,confidence=confidence,report_digest=preview['report_digest'],
                    restoration_binding=binding(self.store,scope_id,p['assertion_id'],p['assertion_revision'],required_status='verified') if status=='verified' else None,
                    assessment_applied=True,acceptance_restored=False,current_l2_changed=False,receipt_is_historical=True)
            return self.store._command(session,scope_id,'accept',operation_id,'historical.review_resolve',payload,action)

    def acceptance_preview(self,session,scope_id,job_id):
        """Read a resolution receipt and its still-disputed acceptance boundary."""
        with self.store.transaction(read_only=True):
            job=self.get(session,scope_id,job_id);p=job['payload'];blockers=[]
            selected=self.store.db.execute('''SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=?
                AND assertion_revision=? ORDER BY revision DESC LIMIT 1''',(scope_id,p['assertion_id'],p['assertion_revision'])).fetchone()
            receipt=None
            if selected:
                row=self.store.db.execute('''SELECT o.result_json FROM operations o JOIN principals a
                    ON a.id=o.principal_id AND a.workspace_id=o.workspace_id
                    WHERE o.principal_id=? AND o.operation_id=?''',(selected['principal_id'],selected['operation_id'])).fetchone()
                if row:receipt=json.loads(row[0])
            valid=(type(receipt) is dict and receipt.get('job_id')==job_id and receipt.get('assertion_id')==p['assertion_id']
                and receipt.get('assertion_revision')==p['assertion_revision'] and receipt.get('review_revision')==selected['revision']
                and receipt.get('assessment_applied') is True and receipt.get('status')=='verified'
                and type(receipt.get('restoration_binding')) is dict)
            if not valid:blockers.append('VERIFIED_HISTORICAL_RESOLUTION_REQUIRED')
            snapshot=None
            try:snapshot=binding(self.store,scope_id,p['assertion_id'],p['assertion_revision'],required_status='verified')
            except PlatformError as error:
                if error.code not in EXPECTED_STALE:raise
                blockers.append(error.code)
            if snapshot and valid and encode(snapshot)!=encode(receipt['restoration_binding']):blockers.append('RESOLUTION_INPUTS_CHANGED')
            acceptance=snapshot['acceptance'] if snapshot else None
            if not acceptance or acceptance['status']!='disputed' or acceptance['accepted_revision']!=p['assertion_revision']:
                blockers.append('DISPUTED_HISTORICAL_ACCEPTANCE_REQUIRED')
            if type(job['result']) is dict and job['result'].get('content_suppressed'):blockers.append('SOURCE_USE_BLOCKED')
            state=dict(job_id=job_id,binding=snapshot,resolution_digest=digest(receipt) if valid else None,blockers=sorted(set(blockers)))
            return dict(**state,preview_digest=digest(state),ready=not blockers,read_only=True,
                automatic_restoration=False,current_l2_changed=False,
                guidance='Explicit privileged restoration only. Requires the exact unchanged independent verified historical resolution and an existing disputed acceptance of that same version. This does not promote a newer L2 candidate.')

    def restore_acceptance(self,session,scope_id,job_id,*,preview_digest,reason,operation_id):
        preview_digest=text(preview_digest,'preview_digest',64);reason=text(reason,'reason',1500)
        if not re.fullmatch('[0-9a-f]{64}',preview_digest):fail('INPUT_INVALID','Use the exact acceptance preview digest.')
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in restoration reasons.')
        payload=dict(job_id=job_id,preview_digest=preview_digest,reason=reason)
        with self.store.transaction():
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            def action():
                job=self.get(session,scope_id,job_id)
                if job['lease_owner']==session.principal_id:fail('INDEPENDENT_RESOLUTION_REQUIRED','The report author cannot restore its acceptance.')
                preview=self.acceptance_preview(session,scope_id,job_id)
                if preview['preview_digest']!=preview_digest:fail('REVISION_CONFLICT','Historical restoration inputs changed.')
                if not preview['ready']:fail('HISTORICAL_RESTORATION_BLOCKED','Inspect and resolve historical restoration blockers.')
                b=preview['binding']
                if self.store.db.execute('SELECT 1 FROM operations WHERE principal_id=? AND operation_id=?',
                        (session.principal_id,operation_id+':accept')).fetchone():
                    fail('OPERATION_REUSED','The child acceptance operation is already occupied; use a fresh parent operation.')
                result=self.store.accept(session,scope_id,b['assertion_id'],assertion_revision=b['assertion_revision'],
                    expected_assertion_revision=b['current_assertion_revision'],expected_acceptance_revision=b['acceptance']['revision'],
                    reason=reason,operation_id=operation_id+':accept')
                self.store._event(scope_id,'verification',job_id,job['fencing_token'],'historical.acceptance_restored',operation_id)
                return dict(job_id=job_id,acceptance=result,resolution_digest=preview['resolution_digest'],
                    acceptance_restored=True,current_l2_changed=False,receipt_is_historical=True)
            return self.store._command(session,scope_id,'accept',operation_id,'historical.acceptance_restore',payload,action)

    def claim(self,session,scope_id,*,lease_seconds=60):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=lease_seconds)

    def heartbeat(self,session,scope_id,job_id,fencing_token,*,lease_seconds=60):
        if type(lease_seconds) is not int or not 1<=lease_seconds<=3600:fail('INPUT_INVALID','Lease must be 1–3600 seconds.')
        with self.store.transaction():
            self._job(session,scope_id,job_id)
            row=self.queue._owned(session,scope_id,job_id,fencing_token);self.queue._running(row)
            if not self.queue._input_current(scope_id,KIND,json.loads(row['payload_json']),json.loads(row['input_versions_json'])):
                self.store.db.execute("UPDATE jobs SET state='superseded',fencing_token=fencing_token+1,lease_until=NULL,updated_at=? WHERE id=?",
                    (self.store.clock(),job_id))
                return self.queue._read(scope_id,job_id)
            return self.queue.heartbeat(session,scope_id,job_id,fencing_token,lease_seconds=lease_seconds)

    def context(self,session,scope_id,job_id):
        with self.store.transaction(read_only=True):
            job=self._job(session,scope_id,job_id);p=job['payload']
            record=self.store.get_assertion(session,scope_id,p['assertion_id'],p['assertion_revision'])
            from .retrieval_identity import annotate_page
            record=annotate_page(self.store,scope_id,[record],session=session)[0]
            from .review import KnowledgeReview
            review=KnowledgeReview(self.store).get(session,scope_id,p['assertion_id'],assertion_revision=p['assertion_revision'])
            snapshot=dict(job_id=job_id,fencing_token=job['fencing_token'],assertion=record,
                selected_review_revision=review['selected_review_revision'],selected_review_status=review['status'],binding=p['binding'])
            return dict(**snapshot,context_digest=digest(snapshot),task_versions_current=self.queue._input_current(scope_id,KIND,p,job['input_versions']),
                read_only=True,report_only=True,automatic_assessment_available=False,
                guidance='Inspect this exact archived revision and retained endpoint meaning. Evidence reports are proposals, not truth, acceptance restoration or changes to current L2. Use the current lease and context digest; renew via historical_review_heartbeat. Separate authorized resolution remains required.')

    def report(self,session,scope_id,job_id,fencing_token,*,context_digest,outcome,confidence,citations,reason):
        revision(fencing_token);context_digest=text(context_digest,'context_digest',64)
        if not re.fullmatch('[0-9a-f]{64}',context_digest):fail('INPUT_INVALID','Use the exact historical context digest.')
        if outcome not in ('verified','rejected','uncertain') or type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1:
            fail('INPUT_INVALID','Submit a finite proposal score and supported outcome.')
        reason=text(reason,'reason',1500)
        if type(citations) is not list or not 0<=len(citations)<=4:fail('INPUT_INVALID','Cite at most four exact archived sources.')
        if not citations and (outcome!='uncertain' or confidence!=0):fail('EVIDENCE_INVALID','An uncited report must remain uncertain with score zero.')
        citations=json.loads(encode(citations))
        for cite in citations:
            if type(cite) is not dict or set(cite)!={'source_id','source_revision','quote'}:fail('INPUT_INVALID','Use exact source/version/quote citations.')
            text(cite['source_id'],'source_id');revision(cite['source_revision'])
            if not isinstance(cite['quote'],str) or not cite['quote'].strip() or len(cite['quote'])>256:fail('INPUT_INVALID','Quote one to 256 literal source characters.')
        if credential_like(encode([reason,citations])):fail('CREDENTIAL_CONTENT','Do not store credentials in a historical report.')
        submitted=dict(context_digest=context_digest,outcome=outcome,confidence=confidence,citations=citations,reason=reason)
        with self.store.transaction():
            self._job(session,scope_id,job_id)
            def effect():
                context=self.context(session,scope_id,job_id)
                if context['context_digest']!=context_digest or not context['task_versions_current']:
                    fail('REVISION_CONFLICT','Historical context changed; use a fresh task generation.')
                allowed={(r['source_id'],r['source_revision']) for r in context['assertion']['evidence']};seen=set()
                for cite in citations:
                    key=(cite['source_id'],cite['source_revision'])
                    if key not in allowed or key in seen:fail('EVIDENCE_INVALID','Cite each attached historical source once.')
                    seen.add(key);source=self.store.get_source(session,scope_id,*key)
                    if cite['quote'] not in source['content']:fail('EVIDENCE_INVALID','Quote must occur verbatim in the archived source.')
                self.store._event(scope_id,'verification',job_id,fencing_token,'historical.review_reported','historical-report:'+job_id+':'+str(fencing_token))
                return dict(schema='seraph.historical-review-report/1',submission=submitted,report_only=True,
                    assessment_applied=False,acceptance_restored=False,current_knowledge_changed=False,resolution_required=True)
            self.queue.complete(session,scope_id,job_id,fencing_token,result=submitted,effect=effect)
            return self.get(session,scope_id,job_id)
