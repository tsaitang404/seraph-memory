"""Durable reviewed intent, explicitly separate from approval and erasure."""
import json
from .core import fail,text,revision,digest,encode,identifier
from .privacy import credential_like
from .forgetting_plan import ForgettingPlans


class ForgettingRequests:
    def __init__(self,store,plans=None):self.store=store;self.plans=plans or ForgettingPlans(store)
    def _reason(self,reason,operation):
        reason=text(reason,'reason',2000)
        if not isinstance(operation,str) or operation!=operation.strip():fail('INPUT_INVALID','Use a stable non-secret operation ID')
        operation=text(operation,'operation_id')
        if credential_like(reason) or credential_like(operation):fail('INPUT_INVALID','Do not put credentials in request history')
        return reason,operation
    def get(self,session,scope_id,*,request_id,include_snapshot=False,check_current=False):
        request_id=text(request_id,'request_id')
        if type(include_snapshot) is not bool or type(check_current) is not bool:fail('INPUT_INVALID','Use boolean history options')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            row=self.store.db.execute('''SELECT q.id request_id,q.source_id,q.snapshot_digest,q.principal_id,q.created_at,
                h.revision current_revision,r.state FROM forgetting_requests q JOIN forgetting_request_heads h
                ON h.request_id=q.id AND h.scope_id=q.scope_id JOIN forgetting_request_revisions r
                ON r.request_id=q.id AND r.revision=h.revision AND r.scope_id=q.scope_id
                WHERE q.scope_id=? AND q.id=?''',(scope_id,request_id)).fetchone()
            if not row:fail('NOT_FOUND','Forgetting request is unavailable in this space')
            result=dict(row)
            result['targets']=[dict(r) for r in self.store.db.execute('SELECT source_id,source_revision FROM forgetting_request_targets WHERE scope_id=? AND request_id=? ORDER BY source_id,source_revision',(scope_id,request_id))]
            result['history']=[dict(r) for r in self.store.db.execute('SELECT revision,state,reason,principal_id,created_at FROM forgetting_request_revisions WHERE scope_id=? AND request_id=? ORDER BY revision',(scope_id,request_id))]
            if include_snapshot:result['snapshot']=json.loads(self.store.db.execute('SELECT snapshot_json FROM forgetting_requests WHERE scope_id=? AND id=?',(scope_id,request_id)).fetchone()[0])
            if check_current:result['matches_current_metadata']=digest(self.plans._snapshot(session,scope_id,row['source_id']))==row['snapshot_digest']
            stop=self.store.db.execute('SELECT principal_id,reason,created_at,receipt_json FROM forgetting_local_stops WHERE request_id=? AND scope_id=?',(request_id,scope_id)).fetchone()
            result['local_source_use_blocked']=bool(stop)
            if stop:result['local_stop']={'principal_id':stop['principal_id'],'reason':stop['reason'],'created_at':stop['created_at'],'receipt':json.loads(stop['receipt_json'])}
            result.update(execution_available=False,deletion_authorized=False,knowledge_withdrawn=False,physical_deletion_performed=False)
            return result
    def list(self,session,scope_id,*,after='',limit=25):
        if not isinstance(after,str) or len(after)>200 or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded request pagination')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance')
            rows=[dict(r) for r in self.store.db.execute('''SELECT q.id request_id,q.source_id,q.created_at,h.revision current_revision,r.state,
                EXISTS(SELECT 1 FROM forgetting_local_stops s WHERE s.request_id=q.id AND s.scope_id=q.scope_id) local_source_use_blocked
                FROM forgetting_requests q JOIN forgetting_request_heads h ON h.request_id=q.id AND h.scope_id=q.scope_id
                JOIN forgetting_request_revisions r ON r.request_id=q.id AND r.revision=h.revision AND r.scope_id=q.scope_id
                WHERE q.scope_id=? AND q.id>? ORDER BY q.id LIMIT ?''',(scope_id,after,limit+1))]
            for row in rows:row['local_source_use_blocked']=bool(row['local_source_use_blocked'])
            return {'items':rows[:limit],'next_after':rows[limit-1]['request_id'] if len(rows)>limit else None,'execution_available':False}
    def record(self,session,scope_id,*,review,reason,operation_id,confirm_record_only):
        if confirm_record_only is not True:fail('FORGETTING_RECORD_CONFIRMATION','Confirm recording intent only; this does not delete or stop knowledge use')
        reason,operation_id=self._reason(reason,operation_id)
        try:
            if not isinstance(review,dict) or len(encode(review))>500000:raise ValueError()
            review_digest=digest(review)
        except (ValueError,TypeError,RecursionError):fail('FORGETTING_REVIEW_INVALID','Use the original signed metadata review')
        payload={'review_digest':review_digest,'reason':reason,'confirm_record_only':True}
        def action():
            checked=self.plans.check(session,scope_id,review=review)
            if not checked['matches_current_metadata']:fail('REVISION_CONFLICT','Metadata changed; review the current scope again')
            if checked['current_blockers']:fail('FORGETTING_PLAN_INCOMPLETE','Complete the bounded reference inventory before recording this intent')
            snapshot=review['snapshot'];targets=snapshot['targets']
            overlap=self.store.db.execute('''SELECT 1 FROM forgetting_request_targets t JOIN forgetting_request_heads h
                ON h.request_id=t.request_id AND h.scope_id=t.scope_id JOIN forgetting_request_revisions r
                ON r.request_id=h.request_id AND r.revision=h.revision AND r.scope_id=h.scope_id
                WHERE t.scope_id=? AND r.state='recorded' AND EXISTS(SELECT 1 FROM json_each(?) j
                    WHERE json_extract(j.value,'$.source_id')=t.source_id AND json_extract(j.value,'$.source_revision')=t.source_revision) LIMIT 1''',(scope_id,encode(targets))).fetchone()
            if overlap:fail('FORGETTING_REQUEST_EXISTS','A recorded request already covers a selected revision; inspect and reuse it')
            key=identifier();now=self.store.clock()
            self.store.db.execute('INSERT INTO forgetting_requests VALUES (?,?,?,?,?,?,?,?)',(key,scope_id,snapshot['source_id'],review['snapshot_digest'],encode(snapshot),session.principal_id,operation_id,now))
            self.store.db.executemany('INSERT INTO forgetting_request_targets VALUES (?,?,?,?)',[(key,scope_id,t['source_id'],t['source_revision']) for t in targets])
            self.store.db.execute('INSERT INTO forgetting_request_revisions VALUES (?,?,1,?,?,?,?,?)',(key,scope_id,'recorded',reason,session.principal_id,operation_id,now))
            self.store.db.execute('INSERT INTO forgetting_request_heads VALUES (?,?,1)',(key,scope_id))
            self.store._event(scope_id,'forgetting_request',key,1,'forgetting.request.recorded',operation_id)
            return {'request_id':key,'revision':1,'state':'recorded','execution_available':False,'deletion_authorized':False}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.request.record',payload,action)
            return {'receipt':receipt,'current':self.get(session,scope_id,request_id=receipt['request_id'])}
    def cancel(self,session,scope_id,*,request_id,expected_revision,reason,operation_id):
        revision(expected_revision);reason,operation_id=self._reason(reason,operation_id)
        payload=dict(request_id=request_id,expected_revision=expected_revision,reason=reason)
        def action():
            current=self.get(session,scope_id,request_id=request_id)
            if current['local_source_use_blocked']:fail('FORGETTING_LOCAL_STOP_APPLIED','Cancellation does not reverse a committed local source stop')
            if current['current_revision']!=expected_revision:fail('REVISION_CONFLICT','Request changed; inspect current history')
            if current['state']!='recorded':fail('FORGETTING_REQUEST_CANCELLED','This request is already cancelled')
            rev=expected_revision+1
            self.store.db.execute('INSERT INTO forgetting_request_revisions VALUES (?,?,?,?,?,?,?,?)',(request_id,scope_id,rev,'cancelled',reason,session.principal_id,operation_id,self.store.clock()))
            self.store.db.execute('UPDATE forgetting_request_heads SET revision=? WHERE request_id=? AND scope_id=?',(rev,request_id,scope_id))
            self.store._event(scope_id,'forgetting_request',request_id,rev,'forgetting.request.cancelled',operation_id)
            return {'request_id':request_id,'revision':rev,'state':'cancelled','execution_available':False,'deletion_authorized':False}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.request.cancel',payload,action)
            return {'receipt':receipt,'current':self.get(session,scope_id,request_id=request_id)}
