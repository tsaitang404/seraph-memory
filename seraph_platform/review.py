"""Revision-scoped feedback, explicit privileged assessments and verification jobs."""
import json
import math
from .core import fail, identifier, text, revision, encode
from .evidence_tasks import enqueue as enqueue_evidence


class KnowledgeReview:
    def __init__(self, store):
        self.store = store

    def _head(self, scope, assertion):
        return self.store.db.execute('SELECT r.* FROM review_heads h JOIN review_revisions r ON r.assertion_id=h.assertion_id AND r.revision=h.revision WHERE h.scope_id=? AND h.assertion_id=?', (scope,assertion)).fetchone()

    def get(self, session, scope_id, assertion_id, *, assertion_revision=None):
        with self.store.transaction():
            assertion = self.store.get_assertion(session, scope_id, assertion_id,assertion_revision)
            head = self._head(scope_id,assertion_id)
            # The global head is the optimistic concurrency token for the whole
            # audit stream. A hold on historical L3 evidence must not replace
            # the status/confidence of an independently reviewed current L2.
            current=self.store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
                (scope_id,assertion_id,assertion['revision'])).fetchone()
            result={'assertion_id':assertion_id,'assertion_revision':assertion['revision'],
                    'review_revision':head['revision'] if head else 0,
                    'status':current['status'] if current else 'unassessed',
                    'confidence':current['confidence'] if current else None}
            if assertion_revision is not None:result.update(current_assertion_revision=assertion['current_revision'],selected_review_revision=current['revision'] if current else 0)
            return result

    def _current(self, session, scope, assertion, expected):
        revision(expected)
        record = self.store.get_assertion(session,scope,assertion)
        if record['current_revision'] != expected:
            fail('REVISION_CONFLICT','Knowledge changed; review the new revision.')
        return record

    def _write(self, session, scope, assertion, assertion_revision, status, confidence, reason, evidence, operation):
        old = self._head(scope,assertion)
        rev = old['revision']+1 if old else 1
        self.store.db.execute('INSERT INTO review_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (assertion,scope,rev,assertion_revision,status,confidence,reason,encode(evidence),session.principal_id,operation,self.store.clock()))
        self.store.db.execute('INSERT INTO review_heads VALUES (?,?,?) ON CONFLICT(assertion_id) DO UPDATE SET revision=excluded.revision', (assertion,scope,rev))
        self.store._event(scope,'review',assertion,rev,'review.changed',operation)
        return rev

    def feedback(self, session, scope_id, assertion_id, *, assertion_revision, kind, reason, operation_id):
        if kind not in ('wrong','uncertain','helpful'):
            fail('INPUT_INVALID','Unknown feedback kind.')
        reason = text(reason,'reason',2000)
        payload = dict(assertion_id=assertion_id,assertion_revision=assertion_revision,kind=kind,reason=reason)
        def action():
            self._current(session,scope_id,assertion_id,assertion_revision)
            key = identifier()
            self.store.db.execute('INSERT INTO knowledge_feedback VALUES (?,?,?,?,?,?,?,?,?)',
                (key,scope_id,assertion_id,assertion_revision,kind,reason,session.principal_id,operation_id,self.store.clock()))
            self.store._event(scope_id,'assertion',assertion_id,assertion_revision,'feedback.recorded',operation_id)
            head = self._head(scope_id,assertion_id)
            job = None
            if kind in ('wrong','uncertain'):
                if not head or head['assertion_revision'] != assertion_revision or head['status'] != 'needs_review' or head['confidence'] is not None:
                    rev = self._write(session,scope_id,assertion_id,assertion_revision,'needs_review',None,reason,[],operation_id)
                else: rev = head['revision']
                job = enqueue_evidence(self.store,scope_id,kind='knowledge.verify',dedupe_key=f'verify:{assertion_id}:{rev}',
                    payload={'assertion_id':assertion_id,'assertion_revision':assertion_revision,'review_revision':rev},
                    input_versions=[{'type':'assertion','id':assertion_id,'revision':assertion_revision},
                                    {'type':'review','id':assertion_id,'revision':rev}])
            return {'feedback_id':key,'review':self.get(session,scope_id,assertion_id),'verification_job_id':job['id'] if job else None}
        return self.store._command(session,scope_id,'write',operation_id,'knowledge.feedback',payload,action)

    def assess(self, session, scope_id, assertion_id, *, assertion_revision, expected_review_revision,
               status, confidence, evidence, reason, operation_id):
        revision(expected_review_revision,zero=True)
        if status not in ('verified','rejected','needs_review') or type(confidence) not in (float,int) or not math.isfinite(confidence) or not 0<=confidence<=1:
            fail('INPUT_INVALID','Explicit finite confidence and review status are required.')
        if not isinstance(evidence,list) or not evidence or len(evidence)>100:
            fail('INPUT_INVALID','Attached source evidence is required.')
        evidence=json.loads(encode(evidence)); reason=text(reason,'reason',2000)
        payload=dict(assertion_id=assertion_id,assertion_revision=assertion_revision,expected_review_revision=expected_review_revision,
                     status=status,confidence=confidence,evidence=evidence,reason=reason)
        def action():
            record=self._current(session,scope_id,assertion_id,assertion_revision)
            head=self._head(scope_id,assertion_id)
            if (head['revision'] if head else 0) != expected_review_revision:
                fail('REVISION_CONFLICT','Review changed; reassess current evidence.')
            attached={(r['source_id'],r['source_revision']) for r in record['evidence']}
            for ref in evidence:
                if not isinstance(ref,dict) or set(ref)!={'source_id','source_revision'}:
                    fail('INPUT_INVALID','Invalid evidence reference.')
                if type(ref['source_revision']) is not int or not isinstance(ref['source_id'],str) or (ref['source_id'],ref['source_revision']) not in attached:
                    fail('EVIDENCE_REQUIRED','Evidence must belong to this knowledge revision.')
                current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(ref['source_id'],scope_id)).fetchone()
                if not current or current[0]!=ref['source_revision']:
                    fail('REVISION_CONFLICT','Source evidence changed.')
            review_revision = self._write(session,scope_id,assertion_id,assertion_revision,status,confidence,reason,evidence,operation_id)
            if status == 'needs_review':
                enqueue_evidence(self.store,scope_id,kind='knowledge.verify',dedupe_key=f'verify:{assertion_id}:{review_revision}',
                    payload={'assertion_id':assertion_id,'assertion_revision':assertion_revision,'review_revision':review_revision},
                    input_versions=[{'type':'assertion','id':assertion_id,'revision':assertion_revision},
                                    {'type':'review','id':assertion_id,'revision':review_revision}])
            if status == 'verified':
                from .automation import AutomationPolicy
                # Trusted policy gate may pause low-score knowledge, never raise its score.
                AutomationPolicy(self.store)._evaluate_one(session,scope_id,assertion_id,'accept')
            from .promotion import Promotion
            Promotion(self.store).apply(session,scope_id,assertion_id)
            return self.get(session,scope_id,assertion_id)
        return self.store._command(session,scope_id,'accept',operation_id,'knowledge.assess',payload,action)
