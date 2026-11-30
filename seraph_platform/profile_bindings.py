"""Native plugin bridge between shared profile variants and existing documents."""
from .core import fail,digest,text
from .profiles import Profiles
from .config_sync import ConfigDocuments,note_decode,document_text

class ProfileBindings:
    def __init__(self,store):self.store=store
    def _read(self,scope,document):
        return self.store.db.execute('''SELECT r.* FROM profile_binding_heads h JOIN profile_binding_revisions r
          USING(scope_id,document_id,revision) WHERE h.scope_id=? AND h.document_id=?''',(scope,document)).fetchone()
    def _file(self,session,scope,binding):
        profiles=Profiles(self.store);f=profiles.file_get(session,scope,file_id=binding['file_id'])
        req=self.store.db.execute('SELECT * FROM profile_delivery_requests WHERE job_id=? AND scope_id=?',(binding['delivery_job_id'],scope)).fetchone()
        if not req or req['principal_id']!=session.principal_id or f['visibility']!='shared' or f['preset_id']!=req['preset_id']:fail('PROFILE_BINDING_UNTRUSTED','Existing profile binding is outside the host identity.')
        context=profiles.context(session,scope,preset_id=req['preset_id'])
        if not any(item['id']==f['id'] for item in context['files']):fail('PROFILE_ACTIVE_CONTEXT_CHANGED','Applied profile slot was disabled or overridden; review it explicitly.')
        return f
    def guard(self,session,scope,document):
        binding=self._read(scope,document['id'])
        if not binding:return
        f=self._file(session,scope,binding)
        original=Profiles(self.store).file_get(session,scope,file_id=f['id'],file_revision=binding['file_revision'])
        if f['content']!=original['content'] and not (document['source']['content']==f['content'] and document['baseline']['state']=='adopt_local'):
            fail('PROFILE_ACTIVE_CHANGED','Profile changed after the document intent; preserve both versions.')
    def _append(self,session,scope,binding,doc,f,reason):
        ver=binding['revision']+1
        self.store.db.execute('INSERT INTO profile_binding_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(scope,doc['id'],ver,binding['delivery_job_id'],f['id'],f['revision'],doc['source_id'],doc['source']['revision'],doc['revision'],session.principal_id,reason,self.store.clock()))
        self.store.db.execute('UPDATE profile_binding_heads SET revision=? WHERE scope_id=? AND document_id=?',(ver,scope,doc['id']))
    def conflict_preview(self,session,scope_id,*,document_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            binding=self._read(scope_id,document_id)
            if not binding:fail('NOT_FOUND','No applied profile binding exists.')
            f=self._file(session,scope_id,binding)
            doc=ConfigDocuments(self.store).get(session,scope_id,document_id=document_id)
            base=doc['baseline']
            if base['state']!='conflict':fail('DOCUMENT_NOT_CONFLICTED','Read an explicit preserved conflict first.')
            pending=self.store.db.execute('SELECT 1 FROM plugin_sync_attempts a LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.document_id=? AND r.attempt_id IS NULL',(document_id,)).fetchone()
            result={'document_id':document_id,'file_id':f['id'],'path':f['path'],
                'binding_revision':binding['revision'],'file_revision':f['revision'],
                'document_revision':doc['revision'],'source_revision':doc['source']['revision'],
                'sides':{'profile':f['content'],'document':doc['source']['content'],
                    'local':base['local_content'],'remote':note_decode(base['remote_content'])},
                'endpoint_observations_are_historical':True,'requires_endpoint_revalidation':True,
                'blocked':bool(pending),'agent_load_confirmed':False}
            return {**result,'conflict_digest':digest(result)}

    def conflict_resolve(self,session,scope_id,*,document_id,conflict_digest,choice,reason,operation_id):
        if choice not in ('profile','document','local','remote'):fail('INPUT_INVALID','Choose a preserved side explicitly.')
        reason=text(reason,'reason',1500);document_text(reason)
        payload=dict(document_id=document_id,conflict_digest=conflict_digest,choice=choice,reason=reason)
        def action():
            self.store._admin(session)
            plan=self.conflict_preview(session,scope_id,document_id=document_id)
            if plan['conflict_digest']!=conflict_digest:fail('REVISION_CONFLICT','Conflict inputs changed; read them again.')
            if plan['blocked']:fail('PLUGIN_DELIVERY_ACTIVE','Reconcile the previous delivery before resolving.')
            chosen=plan['sides'][choice];document_text(chosen)
            profiles=Profiles(self.store);f=profiles.file_get(session,scope_id,file_id=plan['file_id'])
            if f['content']!=chosen:
                profiles.file_edit(session,scope_id,file_id=f['id'],content=chosen,enabled=f['enabled'],load_order=f['load_order'],expected_revision=f['revision'],reason=reason,operation_id='profile-conflict-file:'+digest(operation_id))
                f=profiles.file_get(session,scope_id,file_id=f['id'])
            docs=ConfigDocuments(self.store);doc=docs.get(session,scope_id,document_id=document_id);base=doc['baseline']
            if doc['source']['content']!=chosen:
                docs._write(session,doc,chosen,doc['source']['revision'],reason,'profile-conflict-source:'+digest(operation_id))
            docs._baseline(session,doc,chosen,base['local_content'],base['remote_content'],base['remote_blob_id'],'adopt_local','profile-conflict-baseline:'+digest(operation_id))
            doc=docs.get(session,scope_id,document_id=document_id)
            self._append(session,scope_id,self._read(scope_id,document_id),doc,f,reason)
            return {'document_id':document_id,'file_id':f['id'],'file_revision':f['revision'],
                'state':'platform_staged','choice':choice,'requires_endpoint_revalidation':True,'agent_load_confirmed':False}
        return self.store._command(session,scope_id,'write',operation_id,'profile.conflict_resolve',payload,action)

    def reconcile(self,session,scope,document_id):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope,'write')
            binding=self._read(scope,document_id)
            if not binding:return {'state':'unbound','blocked':False}
            f=self._file(session,scope,binding);docs=ConfigDocuments(self.store);doc=docs.get(session,scope,document_id=document_id)
            if doc['source_id']!=binding['source_id']:fail('PROFILE_BINDING_UNTRUSTED','Document source identity changed.')
            if doc['baseline']['state']=='conflict':return {'state':'conflict','blocked':True}
            file_changed=f['revision']!=binding['file_revision'];doc_changed=doc['source']['revision']!=binding['source_revision']
            confirmed=doc['baseline']['state']=='synced' and doc['baseline']['content']==doc['source']['content']
            if f['content']==doc['source']['content']:
                if confirmed and (file_changed or doc_changed or doc['revision']!=binding['document_revision']):self._append(session,scope,binding,doc,f,'Confirmed matching profile and configuration')
                return {'state':'files_confirmed' if confirmed else 'pending','blocked':False}
            if file_changed and doc_changed:
                base=doc['baseline']
                docs._baseline(session,doc,base['content'],base['local_content'],base['remote_content'],base['remote_blob_id'],'conflict','profile-variant-conflict:'+digest([document_id,f['revision'],doc['source']['revision']]))
                return {'state':'conflict','blocked':True}
            if doc_changed:
                if not confirmed:return {'state':'document_pending','blocked':False}
                Profiles(self.store).file_edit(session,scope,file_id=f['id'],content=doc['source']['content'],enabled=f['enabled'],load_order=f['load_order'],expected_revision=f['revision'],reason='Confirmed native configuration revision '+str(doc['source']['revision']),operation_id='profile-pull:'+document_id+':'+str(binding['revision'])+':'+str(doc['source']['revision']))
                f=Profiles(self.store).file_get(session,scope,file_id=f['id']);self._append(session,scope,binding,doc,f,'Confirmed endpoint revision returned to existing variant')
                return {'state':'pulled','blocked':False}
            if file_changed:
                pending=self.store.db.execute('SELECT 1 FROM plugin_sync_attempts a LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.document_id=? AND r.attempt_id IS NULL',(document_id,)).fetchone()
                if not confirmed or pending:return {'state':'previous_delivery_pending','blocked':True}
                docs.write(session,scope,document_id=document_id,content=f['content'],expected_revision=doc['source']['revision'],reason='Applied shared profile variant changed',operation_id='profile-push:'+document_id+':'+str(binding['revision'])+':'+str(f['revision']))
                doc=docs.get(session,scope,document_id=document_id);self._append(session,scope,binding,doc,f,'Existing variant desired state queued for native synchronization')
                return {'state':'profile_staged','blocked':False}
            return {'state':'conflict','blocked':True}
