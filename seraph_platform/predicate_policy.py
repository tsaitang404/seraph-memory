"""Explicit scoped cardinality declarations, not semantic truth or adjudication."""
import json
from .core import fail,text,revision,encode
from .privacy import credential_like


class PredicatePolicy:
    def __init__(self,store):self.store=store
    def _read(self,scope):
        row=self.store.db.execute('SELECT r.* FROM predicate_policy_heads h JOIN predicate_policy_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
        return {'revision':row['revision'],'values':json.loads(row['policy_json']),'origin':'configured'} if row else {'revision':0,'values':{'predicates':{}},'origin':'unspecified-defaults/v1'}
    def get(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');return self._read(scope_id)
    def configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',2000)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in cardinality policy metadata')
        if not isinstance(values,dict) or set(values)!={'predicates'} or not isinstance(values['predicates'],dict) or len(values['predicates'])>100:
            fail('INPUT_INVALID','Supply a complete bounded predicates mapping')
        for key,cardinality in values['predicates'].items():
            if text(key,'predicate',100)!=key or cardinality not in ('single','multiple') or not isinstance(cardinality,str):fail('INPUT_INVALID','Use exact predicate names and single/multiple declarations')
            if credential_like(key):fail('CREDENTIAL_CONTENT','Do not put credentials in predicate names')
        values=json.loads(encode(values));payload=dict(values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                old=self._read(scope_id)
                if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Read the current predicate policy before updating')
                if old['values']==values:return {**old,'changed':False}
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO predicate_policy_revisions VALUES (?,?,?,?,?,?,?)',(scope_id,rev,encode(values),session.principal_id,operation_id,reason,self.store.clock()))
                self.store.db.execute('INSERT INTO predicate_policy_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,rev))
                self.store._event(scope_id,'predicate_policy',scope_id,rev,'predicate.policy_changed',operation_id)
                return {**self._read(scope_id),'changed':True}
            return self.store._command(session,scope_id,'write',operation_id,'predicate.policy_configure',payload,action)
    def history(self,session,scope_id,*,before_revision=None,limit=25):
        if before_revision is not None:revision(before_revision)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a history limit from 1 to 100')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT * FROM predicate_policy_revisions WHERE scope_id=? AND revision<? ORDER BY revision DESC LIMIT ?',(scope_id,before_revision if before_revision is not None else 9223372036854775807,limit+1)).fetchall()
            return {'items':[{**{k:row[k] for k in ('revision','principal_id','operation_id','reason','created_at')},'values':json.loads(row['policy_json'])} for row in rows[:limit]],'has_more':len(rows)>limit,'next_before':rows[limit-1]['revision'] if len(rows)>limit else None,'current_revision':self._read(scope_id)['revision']}
