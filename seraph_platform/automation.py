"""Persisted scope policy and automatic low-confidence verification gate.

No model self-score, implicit promotion or name-based identity adjustment.
"""
import json
import math
from .core import fail, revision, text, encode
from .review import KnowledgeReview

DEFAULTS = {'auto_verify':True, 'verify_below':.65}


class AutomationPolicy:
    def __init__(self, store):
        self.store = store

    def _read(self, scope):
        row=self.store.db.execute('SELECT r.* FROM automation_policy_heads h JOIN automation_policy_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
        return {'revision':row['revision'],'values':json.loads(row['policy_json']),'origin':'configured'} if row else {'revision':0,'values':dict(DEFAULTS),'origin':'defaults-v1'}

    def get(self, session, scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self._read(scope_id)

    def configure(self, session, scope_id, *, values, expected_revision, reason, operation_id):
        revision(expected_revision,zero=True)
        reason=text(reason,'reason',2000)
        if not isinstance(values,dict) or set(values)!=set(DEFAULTS):
            fail('INPUT_INVALID','Supply the complete supported policy fields.')
        if type(values['auto_verify']) is not bool or type(values['verify_below']) not in (int,float) or not math.isfinite(values['verify_below']) or not 0<=values['verify_below']<=1:
            fail('INPUT_INVALID','Invalid automatic verification policy.')
        values=json.loads(encode(values))
        payload=dict(values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                old=self._read(scope_id)
                if old['revision']!=expected_revision:
                    fail('REVISION_CONFLICT','Policy changed; read its current revision.')
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO automation_policy_revisions VALUES (?,?,?,?,?,?,?)',
                    (scope_id,rev,encode(values),session.principal_id,operation_id,reason,self.store.clock()))
                self.store.db.execute('INSERT INTO automation_policy_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,rev))
                self.store._event(scope_id,'automation_policy',scope_id,rev,'automation.policy_changed',operation_id)
                return self._read(scope_id)
            return self.store._command(session,scope_id,'write',operation_id,'automation.configure',payload,action)

    def evaluate_one(self, session, scope_id, assertion_id):
        return self._evaluate_one(session,scope_id,assertion_id,'write')

    def _evaluate_one(self, session, scope_id, assertion_id, permission):
        with self.store.transaction():
            self.store._authorize(session,scope_id,permission)
            policy=self._read(scope_id)
            review=KnowledgeReview(self.store)
            state=review.get(session,scope_id,assertion_id)
            if not policy['values']['auto_verify']:
                return {'action':'disabled','policy_revision':policy['revision'],'review':state}
            if state['status']=='unassessed' and permission=='write':
                from .initial_verification import enqueue as enqueue_initial
                job=enqueue_initial(self.store,session,scope_id,assertion_id)
                if job:return {'action':'initial_verify','policy_revision':policy['revision'],'verification_job_id':job['id'],'review':state}
            if state['status']!='verified' or state['confidence'] is None or state['confidence']>=policy['values']['verify_below']:
                return {'action':'unchanged','policy_revision':policy['revision'],'review':state}
            operation=f"auto-verify:{scope_id}:{policy['revision']}:{assertion_id}:{state['assertion_revision']}:{state['review_revision']}"
            reason=f"Automatic policy {policy['origin']} revision {policy['revision']}: score below verification threshold."
            rev=review._write(session,scope_id,assertion_id,state['assertion_revision'],'needs_review',None,reason,[],operation)
            from .evidence_tasks import enqueue
            job=enqueue(self.store,scope_id,kind='knowledge.verify',dedupe_key=f'verify:{assertion_id}:{rev}',
                payload={'assertion_id':assertion_id,'assertion_revision':state['assertion_revision'],'review_revision':rev},
                input_versions=[{'type':'assertion','id':assertion_id,'revision':state['assertion_revision']},
                                {'type':'review','id':assertion_id,'revision':rev}])
            return {'action':'verify','policy_revision':policy['revision'],'verification_job_id':job['id'],'review':review.get(session,scope_id,assertion_id)}

    def evaluate(self, session, scope_id, *, after=None, limit=100):
        if after is not None: after=text(after,'after')
        if type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Policy scan limit must be 1 to 100.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'write')
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT id FROM assertions WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,after or '',limit+1)).fetchall()
            results=[{'assertion_id':r['id'],**self.evaluate_one(session,scope_id,r['id'])} for r in rows[:limit]]
            return {'items':results,'has_more':len(rows)>limit,'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
