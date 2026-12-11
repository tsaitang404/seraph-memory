"""Versioned caller-private fixed L3 references; selection is not knowledge acceptance."""
import json
from .core import fail,text,revision,encode
from .privacy import credential_like
from .retrieval import Retrieval


class ContextPins:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,selection_revision=None):
        if selection_revision is not None:revision(selection_revision)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            if selection_revision is None:
                row=self.store.db.execute('''SELECT r.* FROM context_pin_heads h JOIN context_pin_revisions r
                  USING(scope_id,principal_id,revision) WHERE scope_id=? AND principal_id=?''',(scope_id,session.principal_id)).fetchone()
            else:
                row=self.store.db.execute('SELECT * FROM context_pin_revisions WHERE scope_id=? AND principal_id=? AND revision=?',(scope_id,session.principal_id,selection_revision)).fetchone()
                if row is None:fail('NOT_FOUND','Context selection revision is unavailable.')
            if row is None:return {'revision':0,'references':[],'read_only':True,'current_eligibility_checked':False}
            return {'revision':row['revision'],'references':json.loads(row['references_json']),'reason':row['reason'],
                'created_at':row['created_at'],'read_only':True,'current_eligibility_checked':False}

    def inspect(self,session,scope_id):
        """One scoped snapshot of the caller selection and live eligible text only."""
        with self.store.transaction():
            selected=self.get(session,scope_id);resolved=self.resolve(session,scope_id)
            return {'schema':'seraph.context-pins/1','scope_id':scope_id,'revision':selected['revision'],
                'references':selected['references'],'items':[{
                    'reference':{'assertion_id':r['assertion_id'],'assertion_revision':r['revision'],'acceptance_revision':r['acceptance_revision']},
                    'text':r['body']['text'],'confidence':r['confidence'],'current_revision':r['current_revision'],
                    **({'entity_resolution':r['entity_resolution'],'requires_identity_review':True} if r.get('requires_identity_review') else {})
                } for r in resolved['items']],'omitted':resolved['omitted'],
                'read_only':True,'current_eligibility_checked':True,'knowledge_changed':False,'host_files_changed':False}

    def _eligible(self,session,scope,ref):
        rows=Retrieval(self.store)._eligible(session,scope,'L3',None,_assertion_id=ref['assertion_id'])
        if not rows:return None
        row=rows[0]
        return row if row['revision']==ref['assertion_revision'] and row['acceptance_revision']==ref['acceptance_revision'] else None

    def set(self,session,scope_id,*,references,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in context selection reasons.')
        if not isinstance(references,list) or len(references)>20:fail('INPUT_INVALID','Select at most 20 accepted knowledge references.')
        refs=[];seen=set()
        for ref in references:
            if not isinstance(ref,dict) or set(ref)!={'assertion_id','assertion_revision','acceptance_revision'}:fail('INPUT_INVALID','Use exact knowledge and acceptance revisions.')
            key=text(ref['assertion_id'],'assertion_id');revision(ref['assertion_revision']);revision(ref['acceptance_revision'])
            if key in seen:fail('INPUT_INVALID','Select each knowledge identity once.')
            seen.add(key);refs.append({**ref,'assertion_id':key})
        payload=dict(references=refs,expected_revision=expected_revision,reason=reason)
        def action():
            old=self.get(session,scope_id)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Context selection changed.')
            if any(self._eligible(session,scope_id,ref) is None for ref in refs):fail('CONTEXT_PIN_UNAVAILABLE','A selected accepted version is stale or unavailable for recall.')
            ver=expected_revision+1
            self.store.db.execute('INSERT INTO context_pin_revisions VALUES (?,?,?,?,?,?,?)',(scope_id,session.principal_id,ver,encode(refs),reason,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO context_pin_heads VALUES (?,?,?) ON CONFLICT(scope_id,principal_id) DO UPDATE SET revision=excluded.revision',(scope_id,session.principal_id,ver))
            self.store._event(scope_id,'context_pins',session.principal_id,ver,'context.pins_updated',operation_id)
            return {'revision':ver,'references':refs,'selection_recorded':True,'knowledge_changed':False,'host_files_changed':False}
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            return self.store._command(session,scope_id,'write',operation_id,'context.pins_set',payload,action)

    def resolve(self,session,scope_id):
        with self.store.transaction():
            selected=self.get(session,scope_id);items=[];omitted=[]
            for ref in selected['references']:
                item=self._eligible(session,scope_id,ref)
                if item is None:omitted.append({'section':'L3','ref':{'assertion_id':ref['assertion_id'],'revision':ref['assertion_revision']},'reason':'PIN_STALE_OR_UNAVAILABLE'})
                else:items.append(item)
            from .retrieval_identity import annotate_page
            items=annotate_page(self.store,scope_id,items,session=session)
            return {'revision':selected['revision'],'items':items,'omitted':omitted,'current_eligibility_checked':True}
