"""Versioned caller-private scheduling preferences, never a grant to run a model."""
import json
from .core import fail,revision,text,encode
from .privacy import credential_like

DEFAULTS={'enabled':False,'min_interval_seconds':300}

class ResidentPolicy:
    def __init__(self,store):self.store=store
    def get(self,session,scope_id,*,policy_revision=None):
        if policy_revision is not None:revision(policy_revision)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            if policy_revision is None:
                row=self.store.db.execute('SELECT r.* FROM resident_policy_heads h JOIN resident_policy_revisions r USING(scope_id,principal_id,revision) WHERE scope_id=? AND principal_id=?',(scope_id,session.principal_id)).fetchone()
            else:
                row=self.store.db.execute('SELECT * FROM resident_policy_revisions WHERE scope_id=? AND principal_id=? AND revision=?',(scope_id,session.principal_id,policy_revision)).fetchone()
                if row is None:fail('NOT_FOUND','Resident policy revision is unavailable.')
            return {'schema':'seraph.resident-policy/1','scope_id':scope_id,'revision':row['revision'] if row else 0,
                    'values':json.loads(row['policy_json']) if row else dict(DEFAULTS),'reason':row['reason'] if row else None,
                    'created_at':row['created_at'] if row else None,'read_only':True,'host_files_changed':False}
    def configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in scheduling reasons.')
        if not isinstance(values,dict) or set(values)!=set(DEFAULTS) or type(values['enabled']) is not bool or type(values['min_interval_seconds']) is not int or not 0<=values['min_interval_seconds']<=86400:
            fail('INPUT_INVALID','Use an enabled switch and an interval from 0 to 86400 seconds.')
        values=json.loads(encode(values));args=dict(values=values,expected_revision=expected_revision,reason=reason)
        def action():
            old=self.get(session,scope_id)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Resident policy changed; read its current revision.')
            ver=expected_revision+1
            self.store.db.execute('INSERT INTO resident_policy_revisions VALUES (?,?,?,?,?,?,?)',(scope_id,session.principal_id,ver,encode(values),reason,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO resident_policy_heads VALUES (?,?,?) ON CONFLICT(scope_id,principal_id) DO UPDATE SET revision=excluded.revision',(scope_id,session.principal_id,ver))
            self.store._event(scope_id,'resident_policy',session.principal_id,ver,'resident.policy_changed',operation_id)
            return {'revision':ver,'values':values,'policy_recorded':True,'model_called':False,'host_files_changed':False}
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self.store._command(session,scope_id,'write',operation_id,'resident_policy.configure',args,action)
