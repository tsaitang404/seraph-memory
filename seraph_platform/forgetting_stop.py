"""Explicit local stop-use transition; no content purge or external deletion."""
from .core import fail,revision,digest,encode
from .source_blocks import fence_jobs


class ForgettingStop:
    def __init__(self,requests):self.requests=requests;self.store=requests.store;self.plans=requests.plans
    def apply(self,session,scope_id,*,request_id,expected_revision,review,reason,operation_id,confirm_local_stop):
        if confirm_local_stop is not True:fail('FORGETTING_STOP_CONFIRMATION','Confirm local source-use suppression only; retained data and external copies are not erased')
        revision(expected_revision);reason,operation_id=self.requests._reason(reason,operation_id)
        try:
            if not isinstance(review,dict) or len(encode(review))>500000:raise ValueError()
            fingerprint=digest(review)
        except (ValueError,TypeError,RecursionError):fail('FORGETTING_REVIEW_INVALID','Use the original current metadata review')
        payload=dict(request_id=request_id,expected_revision=expected_revision,review_digest=fingerprint,reason=reason,confirm_local_stop=True)
        def action():
            current=self.requests.get(session,scope_id,request_id=request_id)
            if current['current_revision']!=expected_revision or current['state']!='recorded':fail('REVISION_CONFLICT','Request changed; inspect current intent')
            if current['local_source_use_blocked']:fail('FORGETTING_LOCAL_STOP_APPLIED','Reuse the existing local stop receipt')
            checked=self.plans.check(session,scope_id,review=review)
            if not checked['matches_current_metadata'] or checked['current_blockers'] or review['snapshot_digest']!=current['snapshot_digest']:fail('REVISION_CONFLICT','Review the current complete original target scope again')
            for target in current['targets']:
                self.store.db.execute('INSERT INTO forgetting_source_blocks VALUES (?,?,?,?)',(scope_id,target['source_id'],target['source_revision'],request_id))
                self.store._event(scope_id,'source',target['source_id'],target['source_revision'],'source.use_blocked',operation_id)
            fenced=fence_jobs(self.store,scope_id)
            result={'request_id':request_id,'local_source_use_blocked':True,'source_revisions':len(current['targets']),'jobs_superseded':fenced,
                'physical_deletion_performed':False,'external_deletion_performed':False,'in_flight_remote_calls_cancelled':False,'backups_erased':False}
            self.store.db.execute('INSERT INTO forgetting_local_stops VALUES (?,?,?,?,?,?,?,?)',(request_id,scope_id,expected_revision,session.principal_id,reason,operation_id,self.store.clock(),encode(result)))
            return result
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.local_stop',payload,action)
            return {'receipt':receipt,'current':self.requests.get(session,scope_id,request_id=request_id)}
