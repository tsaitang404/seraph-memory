"""Versioned owner-only global index scheduling policy; no service activation."""
import json
from .core import fail,revision,text,encode
from .privacy import credential_like
from .lexical_jobs import LexicalMaintenanceJobs

DEFAULTS={'enabled':False,'min_interval_seconds':300}

class LexicalSchedulePolicy:
    def __init__(self,store):
        self.store=store;self.jobs=LexicalMaintenanceJobs(store)

    def get(self,session,scope,*,policy_revision=None):
        if policy_revision is not None:revision(policy_revision)
        with self.store.transaction():
            self.jobs._authorize(session,scope)
            if policy_revision is None:
                row=self.store.db.execute('SELECT r.* FROM lexical_policy_heads h JOIN lexical_policy_revisions r USING(scope_id,revision) WHERE scope_id=?',(scope,)).fetchone()
            else:
                row=self.store.db.execute('SELECT * FROM lexical_policy_revisions WHERE scope_id=? AND revision=?',(scope,policy_revision)).fetchone()
                if row is None:fail('NOT_FOUND','Lexical policy revision is unavailable.')
            return {'schema':'seraph.lexical-policy/1','scope_id':scope,'revision':row['revision'] if row else 0,
                    'values':json.loads(row['policy_json']) if row else dict(DEFAULTS),
                    'principal_id':row['principal_id'] if row else None,'reason':row['reason'] if row else None,
                    'created_at':row['created_at'] if row else None,'read_only':True}

    def configure(self,session,scope,*,values,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in scheduling reasons.')
        if not isinstance(values,dict) or set(values)!=set(DEFAULTS) or type(values['enabled']) is not bool or type(values['min_interval_seconds']) is not int or not 0<=values['min_interval_seconds']<=86400:
            fail('INPUT_INVALID','Use an enabled switch and an interval from 0 to 86400 seconds.')
        values=json.loads(encode(values));args=dict(values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.jobs._authorize(session,scope)
            principal=self.store._principal(session)
            if self.jobs._anchor(principal['workspace_id']) is None:
                fail('LEXICAL_INDEX_ANCHOR_UNCONFIGURED','Configure only the existing maintenance queue anchor.')
            def action():
                if self.get(session,scope)['revision']!=expected_revision:
                    fail('REVISION_CONFLICT','Lexical scheduling policy changed; reread before editing.')
                ver=expected_revision+1
                self.store.db.execute('INSERT INTO lexical_policy_revisions VALUES (?,?,?,?,?,?,?)',
                    (scope,ver,encode(values),session.principal_id,reason,operation_id,self.store.clock()))
                self.store.db.execute('INSERT INTO lexical_policy_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope,ver))
                self.store._event(scope,'lexical_policy',scope,ver,'lexical.policy_changed',operation_id)
                return {'revision':ver,'values':values,'policy_recorded':True,'worker_started':False,'retrieval_enabled':False}
            return self.store._command(session,scope,'maintenance',operation_id,'lexical_policy.configure',args,action)
