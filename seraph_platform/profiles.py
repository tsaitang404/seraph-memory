"""Versioned user-maintained profile presets, independent from memory evidence.

Caller identity is always session-owned. Private files never enter generic sources,
operation receipts, events, model processing, or another caller's copied preset.
"""
import json,re,unicodedata
from .core import fail,text,revision,identifier
from .config_sync import document_text


def canonical(value):return unicodedata.normalize('NFKC',value).casefold()


class Profiles:
    def __init__(self,store):self.store=store

    def _preset(self,session,scope,key):
        self.store._authorize(session,scope,'read')
        row=self.store.db.execute('SELECT r.*,p.name_key FROM profile_presets p JOIN profile_preset_revisions r ON r.preset_id=p.id AND r.revision=p.revision WHERE p.scope_id=? AND p.id=?',(scope,key)).fetchone()
        if not row:fail('NOT_FOUND','Profile preset is unavailable.')
        return dict(row)

    def _file(self,session,scope,key,selected=None):
        self.store._authorize(session,scope,'read')
        head=self.store.db.execute('SELECT * FROM profile_files WHERE scope_id=? AND id=? AND (owner_id IS NULL OR owner_id=?)',(scope,key,session.principal_id)).fetchone()
        if not head:fail('NOT_FOUND','Profile file is unavailable.')
        ver=head['revision'] if selected is None else revision(selected)
        row=self.store.db.execute('SELECT * FROM profile_file_revisions WHERE file_id=? AND revision=?',(key,ver)).fetchone()
        if not row:fail('NOT_FOUND','Profile file revision is unavailable.')
        return {**dict(head),**dict(row),'current_revision':head['revision'],'enabled':bool(row['enabled']),'visibility':'private' if head['owner_id'] else 'shared','copied_from':json.loads(row['copied_from_json']) if row['copied_from_json'] else None}

    def _files(self,session,scope,preset):
        self._preset(session,scope,preset)
        rows=self.store.db.execute('SELECT id FROM profile_files WHERE scope_id=? AND preset_id=? AND (owner_id IS NULL OR owner_id=?) ORDER BY path_key,id LIMIT 1001',(scope,preset,session.principal_id)).fetchall()
        if len(rows)>1000:fail('PROFILE_LIMIT','Profile exceeds the bounded context size.')
        return [self._file(session,scope,r['id']) for r in rows]

    def list(self,session,scope_id,*,after='',limit=50):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a bounded profile page.')
        if not isinstance(after,str):fail('INPUT_INVALID','Invalid profile cursor.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT id FROM profile_presets WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,after,limit+1)).fetchall()
            return {'items':[self._preset(session,scope_id,r['id']) for r in rows[:limit]],'next_after':rows[limit-1]['id'] if len(rows)>limit else None}

    def get(self,session,scope_id,*,preset_id):
        with self.store.transaction():return {'preset':self._preset(session,scope_id,preset_id),'files':self._files(session,scope_id,preset_id)}

    def create(self,session,scope_id,*,name,description,operation_id,copy_from=None,expected_copy_revision=None):
        name=text(name,'name',100);description=text(description,'description',2000) if description!='' else ''
        document_text(name+'\n'+description)
        if (copy_from is None)!=(expected_copy_revision is None):fail('INPUT_INVALID','Copy requires an exact source preset revision.')
        if expected_copy_revision is not None:revision(expected_copy_revision);copy_from=text(copy_from,'copy_from')
        payload=dict(name=name,description=description,copy_from=copy_from,expected_copy_revision=expected_copy_revision)
        def action():
            if self.store.db.execute('SELECT 1 FROM profile_presets WHERE scope_id=? AND name_key=?',(scope_id,canonical(name))).fetchone():fail('PROFILE_EXISTS','Reuse the existing named preset.')
            copied=[]
            if copy_from:
                old=self._preset(session,scope_id,copy_from)
                if old['revision']!=expected_copy_revision:fail('REVISION_CONFLICT','Source preset changed before copying.')
                copied=self._files(session,scope_id,copy_from)
            key=identifier();self.store.db.execute('INSERT INTO profile_presets VALUES (?,?,?,1)',(key,scope_id,canonical(name)))
            self.store.db.execute('INSERT INTO profile_preset_revisions VALUES (?,?,1,?,?,?,?,?,?)',(key,scope_id,name,description,'preset creation',session.principal_id,operation_id,self.store.clock()))
            for f in copied:self._insert_file(session,scope_id,key,f['path'],f['category'],f['visibility'],f['content'],f['enabled'],f['load_order'],operation_id,{'file_id':f['id'],'revision':f['revision']})
            self.store._event(scope_id,'profile_preset',key,1,'profile.created',operation_id)
            return {'preset_id':key,'revision':1,'copied_files':len(copied)}
        return self.store._command(session,scope_id,'write',operation_id,'profile.create',payload,action)

    def edit(self,session,scope_id,*,preset_id,name,description,expected_revision,reason,operation_id):
        name=text(name,'name',100);description=text(description,'description',2000) if description!='' else '';reason=text(reason,'reason',1500);revision(expected_revision)
        document_text(name+'\n'+description+'\n'+reason)
        payload=dict(preset_id=preset_id,name=name,description=description,expected_revision=expected_revision,reason=reason)
        def action():
            old=self._preset(session,scope_id,preset_id)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Profile preset changed.')
            if self.store.db.execute('SELECT 1 FROM profile_presets WHERE scope_id=? AND name_key=? AND id!=?',(scope_id,canonical(name),preset_id)).fetchone():fail('PROFILE_EXISTS','Reuse the existing named preset.')
            ver=expected_revision+1
            self.store.db.execute('UPDATE profile_presets SET name_key=?,revision=? WHERE id=?',(canonical(name),ver,preset_id))
            self.store.db.execute('INSERT INTO profile_preset_revisions VALUES (?,?,?,?,?,?,?,?,?)',(preset_id,scope_id,ver,name,description,reason,session.principal_id,operation_id,self.store.clock()))
            self.store._event(scope_id,'profile_preset',preset_id,ver,'profile.updated',operation_id)
            return {'preset_id':preset_id,'revision':ver}
        return self.store._command(session,scope_id,'write',operation_id,'profile.edit',payload,action)

    def _touch(self,session,scope,preset,operation):
        old=self._preset(session,scope,preset);ver=old['revision']+1
        self.store.db.execute('UPDATE profile_presets SET revision=? WHERE id=?',(ver,preset))
        self.store.db.execute('INSERT INTO profile_preset_revisions VALUES (?,?,?,?,?,?,?,?,?)',(preset,scope,ver,old['name'],old['description'],'profile file changed',session.principal_id,operation,self.store.clock()))
        return ver

    def _validate_file(self,path,category,visibility,content,enabled,load_order):
        if not isinstance(path,str) or not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*\.md',path,re.I) or '..' in path or len(path)>128:fail('PROFILE_PATH','Use a single Markdown filename without directories.')
        if category not in ('identity','user','other') or visibility not in ('shared','private'):fail('INPUT_INVALID','Invalid profile category or visibility.')
        document_text(content)
        if type(enabled) is not bool or type(load_order) is not int or not 0<=load_order<=999:fail('INPUT_INVALID','Invalid enabled state or load order.')

    def _capacity(self,scope,preset,content,replace=None):
        row=self.store.db.execute('''SELECT count(*),COALESCE(sum(length(CAST(r.content AS BLOB))),0)
          FROM profile_files f JOIN profile_file_revisions r ON r.file_id=f.id AND r.revision=f.revision
          WHERE f.scope_id=? AND f.preset_id=? AND f.id!=?''',(scope,preset,replace or '')).fetchone()
        if row[0]>=100 or row[1]+len(content.encode())>1000000:fail('PROFILE_LIMIT','A preset supports at most 100 files and 1 MB of complete UTF-8 content.')

    def _insert_file(self,session,scope,preset,path,category,visibility,content,enabled,load_order,operation,copied=None,reason='file creation'):
        self._validate_file(path,category,visibility,content,enabled,load_order)
        self._capacity(scope,preset,content)
        owner=session.principal_id if visibility=='private' else None
        if self.store.db.execute('SELECT 1 FROM profile_files WHERE scope_id=? AND preset_id=? AND owner_id IS ? AND path_key=?',(scope,preset,owner,canonical(path))).fetchone():fail('PROFILE_FILE_EXISTS','Reuse the existing file in this visibility scope.')
        key=identifier();self.store.db.execute('INSERT INTO profile_files VALUES (?,?,?,?,?,?,?,1)',(key,scope,preset,owner,path,canonical(path),category))
        self.store.db.execute('INSERT INTO profile_file_revisions VALUES (?,?,1,?,?,?,?,?,?,?,?)',(key,scope,content,int(enabled),load_order,json.dumps(copied) if copied else None,reason,session.principal_id,operation,self.store.clock()))
        return {'file_id':key,'revision':1}

    def file_create(self,session,scope_id,*,preset_id,path,category,visibility,content,enabled,load_order,operation_id):
        self._validate_file(path,category,visibility,content,enabled,load_order)
        payload=dict(preset_id=preset_id,path=path,category=category,visibility=visibility,content=content,enabled=enabled,load_order=load_order)
        def action():
            self._preset(session,scope_id,preset_id)
            result=self._insert_file(session,scope_id,preset_id,path,category,visibility,content,enabled,load_order,operation_id)
            result['preset_revision']=self._touch(session,scope_id,preset_id,operation_id)
            self.store._event(scope_id,'profile_file',result['file_id'],1,'profile.file_created',operation_id)
            return result
        return self.store._command(session,scope_id,'write',operation_id,'profile.file_create',payload,action)

    def import_documents(self,session,scope_id,*,preset_id,documents,visibility,expected_revision,reason,operation_id):
        revision(expected_revision);reason=text(reason,'reason',1500);document_text(reason)
        if visibility not in ('shared','private') or not isinstance(documents,list) or not 1<=len(documents)<=2:fail('INPUT_INVALID','Select at most the existing SOUL and USER configuration bindings.')
        expected={'document_id','source_revision','document_revision'};seen=set()
        for ref in documents:
            if not isinstance(ref,dict) or set(ref)!=expected:fail('INPUT_INVALID','Use exact document and source revision references.')
            key=text(ref['document_id'],'document_id');revision(ref['source_revision']);revision(ref['document_revision'])
            if key in seen:fail('INPUT_INVALID','Do not repeat a document identity.')
            seen.add(key)
        payload=dict(preset_id=preset_id,documents=documents,visibility=visibility,expected_revision=expected_revision,reason=reason)
        def action():
            from .config_sync import ConfigDocuments
            old=self._preset(session,scope_id,preset_id)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Target preset changed before import.')
            imported=[]
            for ref in documents:
                d=ConfigDocuments(self.store).get(session,scope_id,document_id=ref['document_id'])
                if d['source']['revision']!=ref['source_revision'] or d['revision']!=ref['document_revision']:fail('REVISION_CONFLICT','Configuration document changed before import.')
                if d['relative_path'] not in ('SOUL.md','memories/USER.md'):fail('PROFILE_DOCUMENT','Import only SOUL or USER configuration, never the working memory cache or executable Skills.')
                if d['baseline']['state']!='synced' or d['source']['content']!=d['baseline']['content']:fail('DOCUMENT_BASELINE_CONFLICT','Reconcile the existing configuration binding before taking a profile snapshot.')
                soul=d['relative_path']=='SOUL.md'
                provenance={'document_id':d['id'],'profile_id':d['profile_id'],'source_id':d['source_id'],'source_revision':d['source']['revision'],'document_revision':d['revision']}
                imported.append(self._insert_file(session,scope_id,preset_id,'SOUL.md' if soul else 'USER.md','identity' if soul else 'user',visibility,d['source']['content'],True,10 if soul else 20,operation_id,provenance,reason=reason))
            ver=self._touch(session,scope_id,preset_id,operation_id)
            self.store._event(scope_id,'profile_preset',preset_id,ver,'profile.documents_imported',operation_id)
            return {'preset_id':preset_id,'revision':ver,'files':imported,'host_files_changed':False,'external_notes_created':0}
        return self.store._command(session,scope_id,'write',operation_id,'profile.import_documents',payload,action)

    def file_get(self,session,scope_id,*,file_id,file_revision=None):
        with self.store.transaction():return self._file(session,scope_id,file_id,file_revision)

    def file_edit(self,session,scope_id,*,file_id,content,enabled,load_order,expected_revision,reason,operation_id):
        revision(expected_revision);reason=text(reason,'reason',1500);document_text(reason)
        payload=dict(file_id=file_id,content=content,enabled=enabled,load_order=load_order,expected_revision=expected_revision,reason=reason)
        def action():
            old=self._file(session,scope_id,file_id)
            self._validate_file(old['path'],old['category'],old['visibility'],content,enabled,load_order)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Profile file changed.')
            self._capacity(scope_id,old['preset_id'],content,replace=file_id)
            ver=expected_revision+1
            self.store.db.execute('INSERT INTO profile_file_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',(file_id,scope_id,ver,content,int(enabled),load_order,old['copied_from_json'],reason,session.principal_id,operation_id,self.store.clock()))
            self.store.db.execute('UPDATE profile_files SET revision=? WHERE id=?',(ver,file_id))
            self.store._event(scope_id,'profile_file',file_id,ver,'profile.file_updated',operation_id)
            return {'file_id':file_id,'revision':ver,'preset_revision':self._touch(session,scope_id,old['preset_id'],operation_id)}
        return self.store._command(session,scope_id,'write',operation_id,'profile.file_edit',payload,action)

    def file_history(self,session,scope_id,*,file_id,before_revision=None,limit=25):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded history pages.')
        if before_revision is not None:revision(before_revision)
        with self.store.transaction():
            self._file(session,scope_id,file_id)
            rows=self.store.db.execute('SELECT revision,enabled,load_order,reason,principal_id,created_at FROM profile_file_revisions WHERE scope_id=? AND file_id=? AND revision<? ORDER BY revision DESC LIMIT ?',(scope_id,file_id,before_revision or 9223372036854775807,limit+1)).fetchall()
            return {'items':[dict(r) for r in rows[:limit]],'next_before':rows[limit-1]['revision'] if len(rows)>limit else None}

    def selection(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT preset_id,revision FROM profile_selections WHERE scope_id=? AND principal_id=?',(scope_id,session.principal_id)).fetchone()
            return dict(row) if row else {'preset_id':None,'revision':0}

    def select(self,session,scope_id,*,preset_id,expected_revision,expected_preset_revision,reason,operation_id):
        revision(expected_revision,zero=True);revision(expected_preset_revision);reason=text(reason,'reason',1500);document_text(reason)
        payload=dict(preset_id=preset_id,expected_revision=expected_revision,expected_preset_revision=expected_preset_revision,reason=reason)
        def action():
            old=self.selection(session,scope_id);preset=self._preset(session,scope_id,preset_id)
            if old['revision']!=expected_revision or preset['revision']!=expected_preset_revision:fail('REVISION_CONFLICT','Selection or preset changed.')
            ver=expected_revision+1
            self.store.db.execute('INSERT INTO profile_selections VALUES (?,?,?,?) ON CONFLICT(scope_id,principal_id) DO UPDATE SET preset_id=excluded.preset_id,revision=excluded.revision',(scope_id,session.principal_id,preset_id,ver))
            self.store.db.execute('INSERT INTO profile_selection_revisions VALUES (?,?,?,?,?,?,?,?)',(scope_id,session.principal_id,ver,preset_id,preset['revision'],reason,operation_id,self.store.clock()))
            self.store._event(scope_id,'profile_selection',session.principal_id,ver,'profile.selected',operation_id)
            return {'preset_id':preset_id,'revision':ver,'host_files_changed':False}
        return self.store._command(session,scope_id,'write',operation_id,'profile.select',payload,action)

    def context(self,session,scope_id,*,preset_id=None):
        with self.store.transaction():
            selection=self.selection(session,scope_id);key=selection['preset_id'] if preset_id is None else text(preset_id,'preset_id')
            if key is None:return {'selection':selection,'preset':None,'files':[],'host_delivery':'not_verified'}
            preset=self._preset(session,scope_id,key);chosen={}
            for f in self._files(session,scope_id,key):
                if f['path_key'] not in chosen or f['visibility']=='private':chosen[f['path_key']]=f
            files=sorted((f for f in chosen.values() if f['enabled']),key=lambda f:(f['load_order'],f['path_key']))
            deliveries=[r[0] for r in self.store.db.execute('''SELECT DISTINCT r.job_id FROM profile_binding_heads h
              JOIN profile_binding_revisions b USING(scope_id,document_id,revision)
              JOIN profile_delivery_requests r ON r.job_id=b.delivery_job_id
              WHERE h.scope_id=? AND r.principal_id=? AND r.preset_id=? ORDER BY r.job_id''',(scope_id,session.principal_id,key))]
            return {'selection':selection,'preset':preset,'files':files,'host_delivery':'delivery_status_required' if deliveries else 'not_verified','delivery_requests':deliveries,'agent_load_confirmed':False}
