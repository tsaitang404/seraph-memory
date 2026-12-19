"""Platform-owned file/document CAS synchronization over explicit existing bindings."""
import json,os,stat,tempfile,re
from pathlib import Path,PurePosixPath
from contextlib import contextmanager
from html import escape
from html.parser import HTMLParser
from .core import fail,text,revision,digest,encode,identifier,PlatformError
from .plugins import PluginRegistry
from .privacy import credential_like
from .queue import JobQueue
from .client import ClientError

KIND='plugin.document.sync/1'


def validate_path(relative):
    if not isinstance(relative,str):fail('PLUGIN_FILE_PATH','Use a relative configuration path.')
    p=PurePosixPath(relative)
    if (not p.parts or any(part.startswith('.') for part in p.parts) or str(p)!=relative or p.is_absolute() or '..' in p.parts
            or relative not in ('SOUL.md','memories/USER.md','memories/MEMORY.md') and not (p.parts[0]=='skills' and p.name=='SKILL.md' and len(p.parts)>=3)):
        fail('PLUGIN_FILE_PATH','Only explicitly bound profile and SKILL.md paths are permitted.')
    return relative


def document_text(value):
    if not isinstance(value,str) or len(value.encode())>200000:fail('DOCUMENT_SIZE','Use a complete bounded UTF-8 text document.')
    if credential_like(value):fail('CREDENTIAL_CONTENT','Do not synchronize secrets as configuration documents.')
    return value


def note_encode(value):return '<pre><code class="language-plaintext">'+escape(document_text(value))+'</code></pre>'


def note_decode(raw):
    if not isinstance(raw,str):fail('DOCUMENT_NOTE_FORMAT','Use an existing text note.')
    if not raw.lstrip().startswith('<'):return document_text(raw)
    class Reader(HTMLParser):
        def __init__(self):super().__init__(convert_charrefs=True);self.stack=[];self.parts=[];self.pre=0
        def handle_starttag(self,tag,attrs):
            if any(k.lower().startswith('on') for k,v in attrs):raise ValueError()
            if tag=='br' and self.stack:self.parts.append('\n');return
            if tag not in ('pre','code') or any(k.lower().startswith('on') for k,v in attrs):raise ValueError()
            if tag=='pre':
                if self.pre or self.stack:raise ValueError()
                self.pre+=1
            elif not self.stack or self.stack[-1]!='pre':raise ValueError()
            self.stack.append(tag)
        def handle_endtag(self,tag):
            if not self.stack or self.stack.pop()!=tag:raise ValueError()
        def handle_data(self,data):
            if self.stack:self.parts.append(data)
            elif data.strip():raise ValueError()
        def handle_comment(self,data):raise ValueError()
    try:
        parser=Reader();parser.feed(raw);parser.close()
        if parser.stack or parser.pre!=1:raise ValueError()
        return document_text(''.join(parser.parts))
    except (ValueError,AssertionError):fail('DOCUMENT_NOTE_FORMAT','Review rich-text conversion explicitly; no content was flattened or discarded.')


class HermesFiles:
    """Explicit canonical home only; uses Hermes' actual cooperative file lock."""
    def __init__(self,home,*,lock):
        self.home=Path(home).absolute();self.lock=lock
        info=self.home.stat()
        if self.home.resolve()!=self.home or info.st_uid!=os.getuid() or info.st_mode&0o077 or not callable(lock):fail('PLUGIN_FILE_HOME','Use the owned private canonical Hermes home.')
    def path(self,relative):
        validate_path(relative)
        path=self.home/relative
        if path.resolve()!=path:fail('PLUGIN_FILE_PATH','Symlink files or parents require separate explicit handling.')
        return path
    @contextmanager
    def locked(self,relative):
        path=self.path(relative)
        with self.lock(path):yield self
    def read(self,relative):
        path=self.path(relative);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            before=os.fstat(f.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_uid!=os.getuid() or before.st_nlink!=1 or before.st_mode&0o022 or before.st_size>200000:fail('PLUGIN_FILE_PRIVATE','Use a bounded owned regular file without group/world write permission.')
            data=f.read(200001);after=os.fstat(f.fileno());current=path.lstat()
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns,after.st_ino) or (current.st_dev,current.st_ino)!=(before.st_dev,before.st_ino):fail('PLUGIN_FILE_CHANGED','File changed during observation.')
        try:return document_text(data.decode())
        except UnicodeError:fail('PLUGIN_FILE_ENCODING','Configuration files must be UTF-8.')
    def list_files(self,relative,*,limit=256):
        """List owned regular files below one private Hermes home directory."""
        if not isinstance(relative,str):fail('PLUGIN_FILE_PATH','Use a relative Hermes directory path.')
        directory=PurePosixPath(relative)
        if (not directory.parts or any(part.startswith('.') for part in directory.parts)
                or str(directory)!=relative or directory.is_absolute() or '..' in directory.parts):
            fail('PLUGIN_FILE_PATH','Hermes directories must stay inside the configured home.')
        root=self.home/relative
        if root.resolve()!=root or not root.is_dir() or root.is_symlink():fail('PLUGIN_FILE_PATH','The configured Hermes directory is unavailable.')
        found=[]
        for current,dirs,files in os.walk(root,followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(current)/d).is_symlink())
            for name in sorted(files):
                path=Path(current)/name
                if path.is_symlink():fail('PLUGIN_FILE_PATH','Symlink files require separate explicit handling.')
                if len(found)>=limit:fail('PLUGIN_WORKLOAD_TOO_LARGE','The configured Hermes directory exceeds its bounded file limit.')
                relative_path=path.relative_to(self.home).as_posix()
                info=path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o022:
                    fail('PLUGIN_FILE_PRIVATE','Hermes files must be owned private regular files.')
                found.append(relative_path)
        return found

    def replace(self,relative,expected,value):
        path=self.path(relative);value=document_text(value)
        if self.read(relative)!=expected:fail('PLUGIN_FILE_CHANGED','Local file changed; preserve both versions.')
        mode=stat.S_IMODE(path.stat().st_mode);fd,name=tempfile.mkstemp(prefix='.seraph_',dir=path.parent)
        try:
            os.fchmod(fd,mode)
            with os.fdopen(fd,'wb') as f:f.write(value.encode());f.flush();os.fsync(f.fileno())
            if self.read(relative)!=expected:fail('PLUGIN_FILE_CHANGED','Local file changed before replacement.')
            os.replace(name,path);directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(directory)
            finally:os.close(directory)
        finally:
            if os.path.exists(name):os.unlink(name)


class ConfigDocuments:
    def __init__(self,store):self.store=store;self.plugins=PluginRegistry(store);self.queue=JobQueue(store)
    def _row(self,session,scope,key):
        self.store._authorize(session,scope,'read')
        r=self.store.db.execute('SELECT * FROM plugin_documents WHERE id=? AND scope_id=?',(key,scope)).fetchone()
        if not r:fail('NOT_FOUND','Configuration document is unavailable.')
        return r
    def get(self,session,scope_id,*,document_id):
        with self.store.transaction():
            row=self._row(session,scope_id,document_id)
            base=self.store.db.execute('SELECT * FROM plugin_document_baselines WHERE document_id=? AND revision=?',(document_id,row['revision'])).fetchone()
            head=self.store.db.execute('SELECT current_revision FROM sources WHERE id=?',(row['source_id'],)).fetchone()[0]
            return {**dict(row),'baseline':dict(base),'source':self.store.get_source(session,scope_id,row['source_id'],head)}
    def list(self,session,scope_id,*,after='',limit=50):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a bounded page size.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT id,instance_id,profile_id,relative_path,note_id,revision FROM plugin_documents WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,after,limit+1)).fetchall()
            return dict(items=[dict(r) for r in rows[:limit]],has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None)
    def _baseline(self,session,row,content,local,remote,blob,state,operation):
        rev=row['revision']+1
        self.store.db.execute('INSERT INTO plugin_document_baselines VALUES (?,?,?,?,?,?,?,?,?,?,?)',(row['id'],row['scope_id'],rev,content,local,remote,blob,state,session.principal_id,operation,self.store.clock()))
        self.store.db.execute('UPDATE plugin_documents SET revision=? WHERE id=?',(rev,row['id']))
        self.store._event(row['scope_id'],'plugin_document',row['id'],rev,'plugin.document_synced' if state=='synced' else 'plugin.document_review',operation)
    def _hermes(self,session,scope_id,instance_id=None,write=False,worker=False):
        h=self.plugins.require(session,scope_id,'hermes','files.read',*(['files.write'] if write else []))
        if instance_id is None:return h
        from .hermes_instances import HermesInstances
        registry=HermesInstances(self.store)
        instance=registry.active_for_worker(session,scope_id,instance_id=instance_id) if worker else registry.get(session,scope_id,instance_id=instance_id)
        if instance['status']!='active':fail('HERMES_INSTANCE_NOT_ACTIVE','The Hermes instance is not active.')
        h=dict(h);h['instance_id']=instance_id;h['config']={**h['config'],'profile_id':instance['profile_id'],'home':instance['home']}
        return h

    def bind(self,session,scope_id,*,profile_id,relative_path,note_id,local_content,remote_content,remote_blob_id,adopt_local=False,cache_id=None,instance_id=None,reason,operation_id):
        local=document_text(local_content);remote=note_decode(remote_content);note_id=text(note_id,'note_id',64);remote_blob_id=text(remote_blob_id,'remote_blob_id',200);reason=text(reason,'reason',1500)
        if not re.fullmatch('[A-Za-z0-9]{1,64}',note_id):fail('INPUT_INVALID','Use an exact existing Trilium note identity.')
        if type(adopt_local) is not bool or not adopt_local and local!=remote:fail('DOCUMENT_BASELINE_CONFLICT','Different initial contents require an explicit adoption decision.')
        payload=dict(instance_id=instance_id,profile_id=profile_id,relative_path=relative_path,note_id=note_id,local=local,remote=remote_content,blob=remote_blob_id,adopt_local=adopt_local,cache_id=cache_id,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def apply():
                h=self._hermes(session,scope_id,instance_id);self.plugins.require(session,scope_id,'trilium','notes.read')
                if h['config']['profile_id']!=profile_id:fail('PLUGIN_PROFILE','Use the configured profile.')
                # Path validation without reading the filesystem in this transaction.
                validate_path(relative_path)
                if self.store.db.execute('SELECT 1 FROM plugin_documents WHERE scope_id=? AND ((profile_id=? AND relative_path=?) OR note_id=?)',(scope_id,profile_id,relative_path,note_id)).fetchone():fail('DOCUMENT_BINDING_EXISTS','Reuse the existing document binding.')
                # A Trilium note has one role in a scope. Knowledge mappings are
                # shared canonical content; profile documents are instance-private.
                # Never let a profile binding take over a knowledge note.
                if self.store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE scope_id=? AND note_id=? LIMIT 1',(scope_id,note_id)).fetchone():
                    fail('TRILIUM_NOTE_ROLE_CONFLICT','A shared knowledge note cannot be bound as an instance profile document.')
                key=identifier()
                if relative_path.startswith('memories/'):
                    if not cache_id:fail('DOCUMENT_CACHE_REQUIRED','Reuse the existing complete L1 cache for a memory file.')
                    from .cache import MemoryCache
                    cached=MemoryCache(self.store).get(session,scope_id,cache_id)
                    if cached['content']!=local or not cached['name'].endswith('/'+PurePosixPath(relative_path).name):fail('DOCUMENT_CACHE_CONFLICT','Verify the exact existing cache and full file before binding.')
                    source={'source_id':cached['source_id']}
                else:
                    if cache_id is not None:fail('DOCUMENT_CACHE_REQUIRED','Only memory files may reuse a cache.')
                    source=self.store.record_source(session,scope_id,system='agent.config/1',external_id=key,content=local,operation_id='config-source:'+digest(operation_id))
                self.store.db.execute('INSERT INTO plugin_documents (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id) VALUES (?,?,?,?,?,?,?,?,?,?)',(key,scope_id,'hermes',profile_id,relative_path,note_id,source['source_id'],0,cache_id,instance_id))
                self._baseline(session,self._row(session,scope_id,key),local,local,remote_content,remote_blob_id,'adopt_local' if adopt_local else 'synced',operation_id)
                return {'document_id':key,'revision':1,'state':'adopt_local' if adopt_local else 'synced'}
            return self.store._command(session,scope_id,'admin',operation_id,'plugin.document_bind',payload,apply)
    def write(self,session,scope_id,*,document_id,content,expected_revision,reason,operation_id):
        document_text(content);reason=text(reason,'reason',1500);revision(expected_revision)
        payload=dict(document_id=document_id,content=content,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            def apply():
                row=self._row(session,scope_id,document_id)
                return self._write(session,row,content,expected_revision,reason,'document-source:'+digest(operation_id))
            return self.store._command(session,scope_id,'write',operation_id,'plugin.document_write',payload,apply)
    def _write(self,session,row,content,expected_revision,reason,operation_id):
        if row['cache_id']:
            from .cache import MemoryCache
            cache=MemoryCache(self.store);current=cache.get(session,row['scope_id'],row['cache_id'])
            if current['source_revision']!=expected_revision:fail('REVISION_CONFLICT','Memory cache changed during synchronization.')
            return cache.write(session,row['scope_id'],row['cache_id'],content=content,expected_revision=current['current_revision'],reason=reason,operation_id=operation_id)
        return self.store.record_source(session,row['scope_id'],system='agent.config/1',external_id=row['id'],content=content,expected_revision=expected_revision,operation_id=operation_id)

    def resolve(self,session,scope_id,*,document_id,expected_revision,expected_source_revision,choice,reason,operation_id):
        if choice not in ('local','remote','platform'):fail('INPUT_INVALID','Choose one preserved side explicitly.')
        reason=text(reason,'reason',1500)
        payload=dict(document_id=document_id,expected_revision=expected_revision,expected_source_revision=expected_source_revision,choice=choice,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def apply():
                current=self.get(session,scope_id,document_id=document_id);base=current['baseline']
                if current['revision']!=expected_revision or current['source']['revision']!=expected_source_revision:fail('REVISION_CONFLICT','Read the current document and conflict before resolving.')
                if base['state']!='conflict':fail('DOCUMENT_NOT_CONFLICTED','Only an explicit conflict may be resolved.')
                chosen=base['local_content'] if choice=='local' else note_decode(base['remote_content']) if choice=='remote' else current['source']['content']
                self._write(session,current,chosen,expected_source_revision,reason,'document-resolve-source:'+digest(operation_id))
                self._baseline(session,current,chosen,base['local_content'],base['remote_content'],base['remote_blob_id'],'adopt_local',operation_id)
                return {'document_id':document_id,'revision':current['revision']+1,'choice':choice,'requires_endpoint_revalidation':True}
            return self.store._command(session,scope_id,'admin',operation_id,'plugin.document_resolve',payload,apply)


class DocumentSync:
    """Durable desired-state delivery. Existing files/notes only, no creations."""
    def __init__(self,store,*,files,remote,instance_id=None):
        self.store=store;self.files=files;self.remote=remote;self.instance_id=instance_id;self.docs=ConfigDocuments(store);self.plugins=self.docs.plugins;self.queue=self.docs.queue
    def _authority(self,session,scope,instance_id=None,write=False):
        if instance_id is None:instance_id=self.instance_id
        self.store._admin(session);self.store._authorize(session,scope,'write')
        h=self.docs._hermes(session,scope, instance_id, write=write, worker=instance_id is not None)
        t=self.plugins.require(session,scope,'trilium','notes.read',*(['notes.write'] if write else []))
        if str(self.files.home)!=h['config']['home']:fail('PLUGIN_PROFILE','The host file adapter is bound to another home.')
        from .trilium_connector import TriliumConnector
        c=t['config'];expected=TriliumConnector(c['endpoint'],c['instance_id'],c['credential_ref'],lambda _:None)
        if self.remote.binding_id!=expected.binding_id:fail('PLUGIN_REMOTE','The host note adapter is bound to another endpoint.')
        return h,t
    def enqueue(self,session,scope_id,*,document_id):
        with self.store.transaction():
            h,t=self._authority(session,scope_id,self.instance_id);document=self.docs.get(session,scope_id,document_id=document_id)
            if document['profile_id']!=h['config']['profile_id'] or (self.instance_id is not None and document['instance_id']!=self.instance_id):fail('PLUGIN_PROFILE','This document belongs to another Hermes instance.')
        relative=document['relative_path']
        with self.files.locked(relative):
            local=self.files.read(relative);observation=self.remote.observe(document['note_id']);remote=note_decode(observation.content)
            with self.store.transaction():
                self._authority(session,scope_id,self.instance_id)
                current=self.docs.get(session,scope_id,document_id=document_id)
                if current!=document:fail('REVISION_CONFLICT','Document changed while observing endpoints.')
                unresolved=self.store.db.execute('SELECT a.job_id FROM plugin_sync_attempts a LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.document_id=? AND r.attempt_id IS NULL ORDER BY a.created_at LIMIT 1',(document_id,)).fetchone()
                if unresolved:return self.queue.get(session,scope_id,unresolved[0])
                base=document['baseline'];platform=document['source']['content']
                if base['state']=='conflict':return {'state':'conflict','document_id':document_id}
                if base['state']=='adopt_local':
                    changed=local!=base['local_content'] or observation.content!=base['remote_content'] or platform!=base['content']
                    targets=set() if changed else {platform}
                else:targets={v for v in (local,remote,platform) if v!=base['content']};changed=False
                if len(targets)>1 or changed:
                    self.docs._baseline(session,current,base['content'],local,observation.content,observation.blob_id,'conflict','document-conflict:'+digest([document_id,local,observation.content,platform]))
                    return {'state':'conflict','document_id':document_id}
                target=next(iter(targets),base['content']);document_text(target)
                if base['state']=='synced' and local==remote==platform==base['content']:return {'state':'unchanged','document_id':document_id}
                key=identifier();payload=dict(attempt_id=key,instance_id=self.instance_id or document['instance_id'])
                job=self.queue.enqueue(session,scope_id,kind=KIND,dedupe_key='document:'+key,payload=payload,max_attempts=3)
                self.store.db.execute('INSERT INTO plugin_sync_attempts (id,document_id,scope_id,document_revision,configuration_digest,target_content,local_content,remote_content,remote_blob_id,platform_source_revision,principal_id,operation_id,created_at,job_id,instance_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,document_id,scope_id,current['revision'],digest([h['revision'],t['revision']]),target,local,observation.content,observation.blob_id,document['source']['revision'],session.principal_id,'plugin-sync:'+key,self.store.clock(),job['id'],self.instance_id or document['instance_id']))
                return job
    def reconcile(self,session,scope_id,*,attempt_id):
        """Recover an exhausted attempt only after the exact target is observed."""
        with self.store.transaction():
            self._authority(session,scope_id,self.instance_id,True)
            row=self.store.db.execute('SELECT * FROM plugin_sync_attempts WHERE id=? AND scope_id=?',(attempt_id,scope_id)).fetchone()
            if not row or row['principal_id']!=session.principal_id:fail('NOT_FOUND','Delivery attempt is unavailable.')
            attempt=dict(row);document=self.docs.get(session,scope_id,document_id=row['document_id'])
            previous=self.store.db.execute('SELECT state FROM plugin_sync_results WHERE attempt_id=?',(attempt_id,)).fetchone()
            if previous:return {'state':previous['state'],'already_reconciled':True}
        def guard():
            with self.store.transaction():
                h,t=self._authority(session,scope_id,self.instance_id,True)
                current=self.docs.get(session,scope_id,document_id=attempt['document_id'])
                from .profile_bindings import ProfileBindings
                ProfileBindings(self.store).guard(session,scope_id,current)
                job=self.queue.get(session,scope_id,attempt['job_id'])
                if job['state']=='running' and job['lease_until']>self.store.clock():fail('PLUGIN_DELIVERY_ACTIVE','Drain the active delivery before reconciliation.')
                if (current['profile_id']!=h['config']['profile_id'] or digest([h['revision'],t['revision']])!=attempt['configuration_digest']
                        or current['revision']!=attempt['document_revision'] or current['source']['revision']!=attempt['platform_source_revision']):
                    fail('REVISION_CONFLICT','Delivery inputs changed; retain the original attempt for review.')
                return current
        with self.files.locked(document['relative_path']):
            guard();observed=self.remote.observe(document['note_id']);target=attempt['target_content']
            if observed.content!=note_encode(target):return {'state':'unconfirmed','attempt_id':attempt_id}
            local=self.files.read(document['relative_path'])
            if local not in (attempt['local_content'],target):fail('DOCUMENT_CONFLICT','Preserve the changed local file.')
            guard()
            if local!=target:self.files.replace(document['relative_path'],local,target)
            with self.store.transaction():
                current=guard()
                self.docs._write(session,current,target,attempt['platform_source_revision'],'Reconciled recorded desired state',attempt['operation_id'])
                self.docs._baseline(session,current,target,target,observed.content,observed.blob_id,'synced','reconcile:'+attempt_id)
                self.store.db.execute('INSERT INTO plugin_sync_results VALUES (?,?,?,?,?,?)',(attempt_id,scope_id,'synced',encode({'blob_id':observed.blob_id,'reconciled':True,'original_job_preserved':True}),session.principal_id,self.store.clock()))
                return {'state':'synced','reconciled':True,'original_job_preserved':True}

    def process_one(self,session,scope_id):
        with self.store.transaction():
            self._authority(session,scope_id,self.instance_id,True)
            job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=120,instance_id=self.instance_id)
            if job is None:return {'state':'idle'}
            attempt=self.store.db.execute('SELECT * FROM plugin_sync_attempts WHERE id=? AND scope_id=?',(job['payload'].get('attempt_id'),scope_id)).fetchone()
            if not attempt or attempt['job_id']!=job['id'] or attempt['principal_id']!=session.principal_id:fail('PLUGIN_QUEUE_UNTRUSTED','Only the trusted host may execute its document attempts.')
            document=self.docs.get(session,scope_id,document_id=attempt['document_id'])
        def guard():
            with self.store.transaction():
                h,t=self._authority(session,scope_id,self.instance_id,True)
                self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                current=self.docs.get(session,scope_id,document_id=attempt['document_id'])
                from .profile_bindings import ProfileBindings
                ProfileBindings(self.store).guard(session,scope_id,current)
                if current['profile_id']!=h['config']['profile_id']:fail('PLUGIN_PROFILE','The active profile changed during delivery.')
                if current['revision']!=attempt['document_revision'] or current['source']['revision']!=attempt['platform_source_revision'] or digest([h['revision'],t['revision']])!=attempt['configuration_digest']:fail('REVISION_CONFLICT','Document or plugin changed during delivery.')
                return current
        try:
            with self.files.locked(document['relative_path']):
                guard();local=self.files.read(document['relative_path']);observed=self.remote.observe(document['note_id']);target=attempt['target_content']
                # Recovery accepts only the recorded old state or the exact desired state.
                if local not in (attempt['local_content'],target) or observed.content not in (attempt['remote_content'],note_encode(target)):
                    fail('DOCUMENT_CONFLICT','An endpoint changed after the delivery intent.')
                if observed.content!=note_encode(target):
                    guard()
                    self.remote.compare_replace(note_id=document['note_id'],expected_blob_id=attempt['remote_blob_id'],expected_content=attempt['remote_content'],content=note_encode(target),before_write=guard)
                observed=self.remote.observe(document['note_id'])
                if note_decode(observed.content)!=target:fail('DOCUMENT_CONFLICT','Remote desired state was not confirmed.')
                guard()
                if local!=target:self.files.replace(document['relative_path'],local,target)
                guard()
                if self.files.read(document['relative_path'])!=target:fail('DOCUMENT_CONFLICT','Local desired state was not confirmed.')
                def effect():
                    current=guard()
                    self.docs._write(session,current,target,attempt['platform_source_revision'],'Bound configuration synchronization',attempt['operation_id'])
                    self.docs._baseline(session,current,target,target,observed.content,observed.blob_id,'synced',attempt['operation_id'])
                    self.store.db.execute('INSERT INTO plugin_sync_results VALUES (?,?,?,?,?,?)',(attempt['id'],scope_id,'synced',encode({'blob_id':observed.blob_id}),session.principal_id,self.store.clock()))
                    return {'document_id':document['id'],'state':'synced'}
                return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result={'attempt_id':attempt['id']},effect=effect)
        except (PlatformError,ClientError) as exc:
            if exc.code=='STALE_LEASE':raise
            retryable=exc.code in ('TRILIUM_TRANSPORT_ERROR','TRILIUM_REMOTE_ERROR','TRILIUM_RESPONSE_INVALID')
            # Network ambiguity is reconciled from the same durable intent on retry.
            if not retryable:
                with self.store.transaction():
                    self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                    self.store.db.execute('INSERT OR IGNORE INTO plugin_sync_results VALUES (?,?,?,?,?,?)',(attempt['id'],scope_id,'conflict',encode({'error_code':exc.code}),session.principal_id,self.store.clock()))
                    current=self.docs.get(session,scope_id,document_id=document['id'])
                    self.docs._baseline(session,current,current['baseline']['content'],locals().get('local',attempt['local_content']),observed.content if 'observed' in locals() else attempt['remote_content'],observed.blob_id if 'observed' in locals() else attempt['remote_blob_id'],'conflict','delivery-conflict:'+attempt['id'])
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=exc.code,retryable=retryable)
