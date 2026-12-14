"""Local Linux flock ownership. Never infer process death from PID or elapsed time."""
from contextlib import contextmanager
import ctypes,hashlib,json,os,re,sqlite3,stat
try:
    import fcntl
except ImportError:
    fcntl=None
from pathlib import Path
from .core import PlatformError,fail,digest,text
from .privacy import credential_like
from .gateway_routing import GatewayRouting


class ExecutionLease:
    def __init__(self,host,key,fd,directory,metadata):self.host=host;self.key=key;self.fd=fd;self.directory=directory;self.metadata=metadata
    def check(self):
        try:current=self.host._identity(self.key,self.fd,self.directory)
        except OSError:fail('GATEWAY_EXECUTOR_IDENTITY','Original execution guard disappeared; do not send or recover.')
        if current!=self.metadata:fail('GATEWAY_EXECUTOR_IDENTITY','Execution guard identity changed; do not send or recover.')


class GatewayExecutors:
    def __init__(self,store):
        self.store=store;self.root=store.path.parent/('.'+store.path.name+'.gateway-executors')
    def _filesystem_magic(self):
        # Linux statfs begins with native __fsword_t f_type; an oversized buffer
        # avoids depending on the remaining architecture-specific layout.
        function=ctypes.CDLL(None,use_errno=True).statfs;function.argtypes=[ctypes.c_char_p,ctypes.c_void_p];function.restype=ctypes.c_int
        buffer=ctypes.create_string_buffer(512)
        if function(os.fsencode(self.store.path),buffer)!=0:fail('GATEWAY_EXECUTOR_FILESYSTEM','Unable to verify the actual local filesystem type.')
        return ctypes.c_long.from_buffer(buffer).value&0xffffffff
    def _filesystem(self):
        if fcntl is None or os.name!='posix':fail('GATEWAY_EXECUTOR_FILESYSTEM','Execution ownership requires a supported local Linux filesystem.')
        # Linux UAPI include/uapi/linux/magic.h. Query the mounted object itself,
        # not mountinfo device numbers (Btrfs subvolumes can differ).
        types={0xEF53:'ext',0x58465342:'xfs',0x9123683E:'btrfs',0x01021994:'tmpfs',0x794c7630:'overlay',0xF2F52010:'f2fs'}
        kind=types.get(self._filesystem_magic())
        if kind is None:fail('GATEWAY_EXECUTOR_FILESYSTEM','Execution ownership requires a supported local Linux filesystem, not network/FUSE/shared storage.')
        return kind
    def _identity(self,key,fd,directory):
        info=os.fstat(fd);parent=os.fstat(directory);visible=os.stat(key,dir_fd=directory,follow_symlinks=False);root=self.root.lstat();database=self.store.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1
            or (info.st_dev,info.st_ino)!=(visible.st_dev,visible.st_ino) or (root.st_dev,root.st_ino)!=(parent.st_dev,parent.st_ino)
            or not stat.S_ISDIR(root.st_mode) or root.st_uid!=os.getuid() or stat.S_IMODE(root.st_mode)!=0o700
            or not stat.S_ISREG(database.st_mode) or database.st_uid!=os.getuid() or database.st_nlink!=1 or database.st_mode&0o022 or self.root.resolve()!=self.root):fail('GATEWAY_EXECUTOR_IDENTITY','Use the original private local execution guard and database.')
        nonce=os.pread(fd,33,0)
        if len(nonce)!=32:fail('GATEWAY_EXECUTOR_IDENTITY','Execution guard content is incomplete or was replaced.')
        machine=Path('/etc/machine-id').read_text().strip()
        if not re.fullmatch('[0-9a-f]{32}',machine):fail('GATEWAY_EXECUTOR_IDENTITY','A stable Linux host identity is required for local recovery.')
        return {'protocol':'linux-flock/1','filesystem':self._filesystem(),'host':hashlib.sha256(machine.encode()).hexdigest(),'database':str(self.store.path),'database_device':str(database.st_dev),'database_inode':str(database.st_ino),
            'directory_device':str(parent.st_dev),'directory_inode':str(parent.st_ino),'file_device':str(info.st_dev),'file_inode':str(info.st_ino),'nonce_digest':hashlib.sha256(nonce).hexdigest()}
    def _retirable(self,key,create):
        with self.store._lock:
            call=self.store.db.execute('SELECT id FROM gateway_calls WHERE id=?',(key,)).fetchone()
            done=self.store.db.execute('SELECT 1 FROM gateway_call_results WHERE call_id=?',(key,)).fetchone()
            return not self.store.db.in_transaction and (done or create and call is None)
    @contextmanager
    def lease(self,key,*,create=False,expected=None):
        if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',key):fail('GATEWAY_EXECUTOR_IDENTITY','Use an existing exact call identifier.')
        fd=directory=metadata=None
        try:
            try:
                self._filesystem()
                if self.root.parent.resolve()!=self.root.parent:fail('GATEWAY_EXECUTOR_IDENTITY','Execution parent must not contain symbolic links.')
                if create:
                    try:self.root.mkdir(mode=0o700)
                    except FileExistsError:pass
                    else:
                        parentfd=os.open(self.root.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
                        try:os.fsync(parentfd)
                        finally:os.close(parentfd)
                directory=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
                parent=os.fstat(directory)
                if parent.st_uid!=os.getuid() or stat.S_IMODE(parent.st_mode)!=0o700 or self.root.resolve()!=self.root:fail('GATEWAY_EXECUTOR_IDENTITY','Execution directory must be private, owned and free of symbolic links.')
                fd=os.open(key,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC|(os.O_CREAT|os.O_EXCL if create else 0),0o600,dir_fd=directory)
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1:fail('GATEWAY_EXECUTOR_IDENTITY','Use the original private regular guard file.')
                try:
                    if fcntl is None:fail('GATEWAY_EXECUTOR_FILESYSTEM','Execution ownership requires a supported local Linux filesystem.')
                    assert fcntl is not None
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:fail('GATEWAY_EXECUTOR_ACTIVE','An executor still owns this call; waiting longer does not authorize recovery.')
                if create:
                    if os.write(fd,os.urandom(32))!=32:fail('GATEWAY_EXECUTOR_IDENTITY','Unable to persist the execution guard.')
                    os.fsync(fd);os.fsync(directory)
                metadata=self._identity(key,fd,directory)
                if not create and metadata!=expected:fail('GATEWAY_EXECUTOR_IDENTITY','Execution guard differs from the recorded original; never recreate or infer ownership.')
            except OSError:fail('GATEWAY_EXECUTOR_IDENTITY','Original execution guard is unavailable; no recovery or network replay.')
            yield ExecutionLease(self,key,fd,directory,metadata)
        finally:
            # Once a terminal receipt is durable, the original call can never
            # execute again. Retire only its verified locked inode, not a scan.
            if fd is not None and metadata is not None:
                try:
                    if self._retirable(key,create) and self._identity(key,fd,directory)==metadata:
                        os.unlink(key,dir_fd=directory);os.fsync(directory)
                except (OSError,sqlite3.Error,PlatformError):pass
            if fd is not None:os.close(fd)
            if directory is not None:os.close(directory)


class GatewayRecovery:
    def __init__(self,store,executors):self.store=store;self.executors=executors;self.routing=GatewayRouting(store)
    def _owner(self,call_id):
        row=self.store.db.execute('SELECT guard_json FROM gateway_call_executors WHERE call_id=?',(call_id,)).fetchone()
        if row is None:fail('GATEWAY_RECOVERY_UNPROTECTED','This legacy call has no recorded execution guard; do not invent ownership proof.')
        try:return json.loads(row[0])
        except (ValueError,TypeError):fail('GATEWAY_EXECUTOR_IDENTITY','Recorded execution identity is invalid.')
    def _plan(self,session,scope_id,call_id,owner):
        self.store._admin(session);self.store._authorize(session,scope_id,'write');status=self.routing.call_status(session,scope_id,call_id=call_id)
        if status['result'] is not None:fail('GATEWAY_CALL_COMPLETED','This call already has a terminal receipt; recovery never overwrites it.')
        result={'call_id':call_id,'scope_id':scope_id,'operation_id':status['operation_id'],'caller_principal_id':status['principal_id'],'may_have_been_sent':status['may_have_been_sent'],
            'recovered_outcome':'unknown' if status['may_have_been_sent'] else 'not_sent','executor_fingerprint':digest(owner),'provenance':'executor_recovery','remote_execution_confirmed':False,'network_request_made':False}
        return {**result,'plan_digest':digest(result)}
    def preview(self,session,scope_id,*,call_id):
        with self.store.transaction():
            self.store._admin(session);status=self.routing.call_status(session,scope_id,call_id=call_id)
            if status['result'] is not None:fail('GATEWAY_CALL_COMPLETED','This call already has a terminal receipt; recovery never overwrites it.')
            owner=self._owner(call_id)
            with self.executors.lease(call_id,expected=owner):return self._plan(session,scope_id,call_id,owner)
    def apply(self,session,scope_id,*,call_id,plan_digest,reason,operation_id):
        self.store._admin(session);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('GATEWAY_METADATA_SECRET','Do not put credentials in recovery reasons.')
        def action():
            self.store._admin(session);status=self.routing.call_status(session,scope_id,call_id=call_id)
            if status['result'] is not None:fail('GATEWAY_CALL_COMPLETED','This call already has a terminal receipt; recovery never overwrites it.')
            owner=self._owner(call_id)
            with self.executors.lease(call_id,expected=owner) as lease:
                plan=self._plan(session,scope_id,call_id,owner)
                if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the current exact abandoned call and guard identity.')
                lease.check();self.store.db.execute('INSERT INTO gateway_call_results VALUES (?,?,?,?,?,?,?)',(call_id,plan['recovered_outcome'],'GATEWAY_EXECUTOR_RECOVERED',None,self.store.clock(),session.principal_id,reason))
                return self.routing.call_status(session,scope_id,call_id=call_id)
        result=self.store._command(session,scope_id,'write',operation_id,'gateway.recover',dict(call_id=call_id,plan_digest=plan_digest,reason=reason),action)
        # Never retire ownership inside the command's uncommitted transaction.
        try:
            with self.store._lock:owner=self._owner(call_id)
            with self.executors.lease(call_id,expected=owner):pass
        except (PlatformError,OSError,sqlite3.Error):pass
        return result
