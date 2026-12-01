"""Private native OAuth vault. Never part of knowledge exports or tool results.

Reversible tokens are stored in an owner-only local SQLite file, not encrypted.
A permanent exact-inode flock binds each reference; refresh intent is durable
before network admission. No timeout/PID-based takeover or automatic replay.
"""
from contextlib import contextmanager,ExitStack
import hashlib,hmac,json,math,os,re,sqlite3,stat,threading,time
from pathlib import Path
from .core import Session,PlatformError,fail,identifier,digest,encode
from .gateway_executors import GatewayExecutors
from .upstream_oauth import UpstreamTokens,PendingAuthorization,bearer,opaque,scopes,challenge_verifier
from urllib.parse import urlencode

class _VaultGuards(GatewayExecutors):
    def __init__(self,store):super().__init__(store);self.root=store.path.parent/('.'+store.path.name+'.upstream-oauth-locks')
    def _retirable(self,key,create):return False

class UpstreamVault:
    def __init__(self,path,platform,*,owner_principal_id,clock=time.time):
        self.path=Path(path).absolute();self.platform=platform;self.owner=owner_principal_id;self.clock=clock;self._lock=threading.RLock()
        with platform._lock:self.workspace=platform._admin(Session(self.owner))['workspace_id']
        parent=self.path.parent.stat()
        if self.path.parent.resolve()!=self.path.parent or parent.st_uid!=os.getuid() or stat.S_IMODE(parent.st_mode)&0o077:raise ValueError('Use an existing private local vault directory')
        if not self.path.exists():
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
        self._file_identity=None;self._check_file();self.db=sqlite3.connect(self.path,isolation_level=None,check_same_thread=False,timeout=5);self.db.row_factory=sqlite3.Row
        self.guards=_VaultGuards(self);definition=Path(__file__).with_name('upstream_vault.sql').read_text();expected={'format':'upstream-oauth-vault/1','schema':hashlib.sha256(definition.encode()).hexdigest(),'owner':self.owner,'workspace':self.workspace}
        try:
            self.guards._filesystem()
            version=self.db.execute('PRAGMA user_version').fetchone()[0]
            if version not in (0,1,2):raise ValueError('Unknown upstream vault version')
            if version==0 and self.db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table','view') LIMIT 1").fetchone():raise ValueError('Do not reinterpret an unrelated database as a vault')
            if version in (1,2):
                try:metadata=dict(self.db.execute('SELECT key,value FROM vault_metadata'))
                except sqlite3.Error:raise ValueError('Use an existing verified vault') from None
                if metadata!=expected:raise ValueError('Reuse the original vault owner/workspace/schema')
            self.db.create_function('seraph_upstream_grants_writer',0,lambda:1)
            self.db.execute('PRAGMA foreign_keys=ON');self.db.execute('PRAGMA synchronous=FULL');self.db.execute('PRAGMA journal_mode=DELETE');self.db.execute('PRAGMA secure_delete=ON')
            with self.transaction():
                version=self.db.execute('PRAGMA user_version').fetchone()[0]
                if version==0:
                    statement=''
                    for line in definition.splitlines(True):
                        statement+=line
                        if sqlite3.complete_statement(statement):self.db.execute(statement);statement=''
                    if statement.strip():raise ValueError('Incomplete vault schema')
                    self.db.executemany('INSERT INTO vault_metadata VALUES (?,?)',expected.items());self.db.execute('PRAGMA user_version=1')
                elif version not in (1,2):raise ValueError('Unknown upstream vault version')
                if dict(self.db.execute('SELECT key,value FROM vault_metadata'))!=expected:raise ValueError('Reuse the original vault owner/workspace/schema')
                self._initialize_grants()
        except BaseException:self.db.close();raise
    def _initialize_grants(self):
        definition=Path(__file__).with_name('upstream_grants.sql').read_text();expected={'format':'upstream-grants/1','schema':hashlib.sha256(definition.encode()).hexdigest()}
        exists=self.db.execute("SELECT 1 FROM sqlite_master WHERE name='upstream_grants_metadata'").fetchone()
        if self.db.execute('PRAGMA user_version').fetchone()[0]==2 and not exists:raise ValueError('Grant schema is missing; do not recreate identities')
        if not exists:
            if self.db.execute("SELECT 1 FROM upstream_credentials WHERE state IN ('refreshing','authorizing')").fetchone() or self.db.execute("SELECT 1 FROM upstream_refresh_attempts WHERE state='pending'").fetchone():raise ValueError('Finish or recover the original operation before upgrading')
            statement=''
            for line in definition.splitlines(True):
                statement+=line
                if sqlite3.complete_statement(statement):self.db.execute(statement);statement=''
            if statement.strip():raise ValueError('Incomplete grant identity schema')
            self.db.executemany('INSERT INTO upstream_grants_metadata VALUES (?,?)',expected.items())
        if dict(self.db.execute('SELECT key,value FROM upstream_grants_metadata'))!=expected:raise ValueError('Unknown grant identity schema')
        self.db.execute('PRAGMA user_version=2')
    def _grant_id(self,reference):
        row=self.db.execute('SELECT generation FROM upstream_grant_heads WHERE reference=?',(reference,)).fetchone()
        return None if row is None else row['generation']
    def _new_grant(self,reference,credential_revision):
        generation=identifier()
        self.db.execute('INSERT INTO upstream_grant_revisions VALUES (?,?,?,?)',(generation,reference,credential_revision,self.clock()))
        self.db.execute('INSERT INTO upstream_grant_heads VALUES (?,?) ON CONFLICT(reference) DO UPDATE SET generation=excluded.generation',(reference,generation))
        return generation
    def _adoption_plan(self,reference,lease):
        row=self._bound_row(reference,lease)
        if self._grant_id(reference) is not None or row['state']!='ready' or not bearer(row['access_value']):fail('GATEWAY_OAUTH_GRANT_ADOPTION','Only an existing unbound ready grant can be reviewed')
        if self.db.execute("SELECT 1 FROM upstream_refresh_attempts WHERE reference=? AND state='pending'",(reference,)).fetchone():fail('GATEWAY_OAUTH_RECOVERY_REQUIRED','Resolve the original unfinished operation first')
        plan={'reference':reference,'credential_revision':row['revision'],'binding':json.loads(row['binding_json']),'guard_digest':digest(lease.metadata),'activates_gateway':False}
        return {**plan,'plan_digest':digest(plan)}
    def grant_adoption_preview(self,session,reference):
        self._owner(session)
        with self._lease(reference,time.monotonic(),wait=False) as lease,self.transaction():return self._adoption_plan(reference,lease)
    def grant_adoption_apply(self,session,reference,*,plan_digest):
        self._owner(session)
        with self._lease(reference,time.monotonic(),wait=False) as lease,self.transaction():
            plan=self._adoption_plan(reference,lease)
            if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the original grant and guard again')
            self._new_grant(reference,plan['credential_revision']);self._event(reference,'grant_identity_adopted')
        return self.status(session,reference)
    def __repr__(self):return '<private upstream OAuth vault>'
    def _check_file(self):
        info=self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1:raise ValueError('Use the original owner-only vault file')
        current=(info.st_dev,info.st_ino)
        if self._file_identity is not None and current!=self._file_identity:fail('GATEWAY_OAUTH_VAULT_IDENTITY','Vault file identity changed; do not continue')
        self._file_identity=current
    def close(self):
        with self._lock:self.db.close()
    @contextmanager
    def transaction(self):
        with self._lock:
            self._check_file();self.db.execute('BEGIN IMMEDIATE')
            try:yield;self.db.commit()
            except BaseException:self.db.rollback();raise
    def _owner(self,session):
        with self.platform._lock:
            self.platform._admin(session)
            if session.principal_id!=self.owner:fail('FORBIDDEN','Only the original vault owner may manage this authorization')
    def _live_owner(self):
        with self.platform._lock:
            p=self.platform._principal(Session(self.owner))
            if not p['admin'] or p['workspace_id']!=self.workspace:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','Vault ownership is no longer valid')
    def _row(self,reference):
        row=self.db.execute('SELECT * FROM upstream_credentials WHERE reference=?',(reference,)).fetchone()
        if row is None:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','No authorization exists for this reference')
        return row
    def _bound_row(self,reference,lease):
        row=self._row(reference);lease.check()
        if row['guard_id']!=lease.key or json.loads(row['guard_json'])!=lease.metadata:fail('GATEWAY_EXECUTOR_IDENTITY','Credential no longer names the exact held guard')
        return row
    def _event(self,reference,kind):self.db.execute('INSERT INTO upstream_vault_events VALUES (?,?,?,?)',(identifier(),reference,kind,self.clock()))
    @contextmanager
    def _lease(self,reference,deadline,*,wait=True):
        with self.transaction():row=dict(self._row(reference))
        with ExitStack() as stack:
            while True:
                try:lease=stack.enter_context(self.guards.lease(row['guard_id'],expected=json.loads(row['guard_json'])));break
                except PlatformError as error:
                    if error.code!='GATEWAY_EXECUTOR_ACTIVE' or not wait:raise
                    remaining=deadline-time.monotonic()
                    if remaining<=0:fail('GATEWAY_DEADLINE','Upstream credential guard is busy; no refresh was sent')
                    time.sleep(min(.01,remaining))
            yield lease
    def _check_tokens(self,client,tokens):
        if type(tokens) is not UpstreamTokens or tokens.binding!=client.binding() or not bearer(tokens.access_token) or tokens.refresh_token is not None and not opaque(tokens.refresh_token) or type(tokens.expires_at) not in (int,float) or not math.isfinite(tokens.expires_at) or tokens.expires_at<=self.clock():fail('GATEWAY_OAUTH_RESPONSE','Use a valid new grant for this exact existing client')
        scopes(tokens.scopes)
    def _create_entry(self,reference,client,tokens=None):
        key=identifier()
        with self.guards.lease(key,create=True) as lease:
            try:
                with self.transaction():
                    if self.db.execute('SELECT 1 FROM upstream_credentials WHERE reference=?',(reference,)).fetchone():fail('REVISION_CONFLICT','Reuse the existing authorization')
                    if tokens is not None and tokens.binding!=client.binding():fail('GATEWAY_OAUTH_BINDING','Existing client context changed')
                    self.db.execute('INSERT INTO upstream_credentials VALUES (?,?,?,?,1,?,?,?,?,?)',(reference,key,encode(client.binding()),encode(lease.metadata),'ready' if tokens else 'reauth_required',None if tokens is None else tokens.access_token,None if tokens is None else tokens.refresh_token,0 if tokens is None else tokens.expires_at,encode(() if tokens is None else tokens.scopes)));self._event(reference,'reserved' if tokens is None else 'installed')
                    if tokens is not None:self._new_grant(reference,1)
            except BaseException:
                with self._lock:bound=self.db.execute('SELECT 1 FROM upstream_credentials WHERE guard_id=?',(key,)).fetchone()
                if not bound and lease.host._identity(key,lease.fd,lease.directory)==lease.metadata:os.unlink(key,dir_fd=lease.directory);os.fsync(lease.directory)
                raise
    def reserve(self,session,reference,client,*,expected_revision):
        self._owner(session)
        if not isinstance(reference,str) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',reference) or type(expected_revision) is not int or client.metadata is None:fail('INPUT_INVALID','Use a reviewed existing client and exact reference')
        with self.transaction():old=self.db.execute('SELECT * FROM upstream_credentials WHERE reference=?',(reference,)).fetchone()
        if old is None:
            if expected_revision!=0:fail('REVISION_CONFLICT','Authorization revision changed')
            self._create_entry(reference,client)
        elif old['revision']!=expected_revision or old['binding_json']!=encode(client.binding()):fail('REVISION_CONFLICT','Reuse the existing exact binding')
        return self.status(session,reference)
    def install(self,session,reference,client,tokens,*,expected_revision):
        self._owner(session);self._check_tokens(client,tokens)
        if not isinstance(reference,str) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',reference) or type(expected_revision) is not int or expected_revision<0:fail('INPUT_INVALID','Use an exact existing reference and revision')
        with self.transaction():old=self.db.execute('SELECT * FROM upstream_credentials WHERE reference=?',(reference,)).fetchone();old=None if old is None else dict(old)
        if old is None:
            if expected_revision!=0:fail('REVISION_CONFLICT','Authorization revision changed')
            self._create_entry(reference,client,tokens)
        else:
            with self._lease(reference,time.monotonic()+1) as lease,self.transaction():
                row=self._bound_row(reference,lease)
                if row['revision']!=expected_revision or row['binding_json']!=encode(tokens.binding):fail('REVISION_CONFLICT','Reuse and review the existing binding')
                if self.db.execute("SELECT 1 FROM upstream_refresh_attempts WHERE reference=? AND state='pending'",(reference,)).fetchone():fail('GATEWAY_OAUTH_RECOVERY_REQUIRED','Recover the exact unfinished attempt before installing a new grant')
                self.db.execute("UPDATE upstream_credentials SET revision=revision+1,state='ready',access_value=?,refresh_value=?,expires_at=?,scopes_json=? WHERE reference=?",(tokens.access_token,tokens.refresh_token,tokens.expires_at,encode(tokens.scopes),reference));self._event(reference,'reauthorized');self._new_grant(reference,expected_revision+1)
        return self.status(session,reference)
    def _authorization_result(self,row,client):
        query={'response_type':'code','client_id':client.client_id,'redirect_uri':row['callback'],'state':row['state_value'],'code_challenge':challenge_verifier(row['verifier']),'code_challenge_method':'S256','resource':client.resource}
        rights=json.loads(row['scopes_json'])
        if rights:query['scope']=' '.join(rights)
        return {'pending_id':row['id'],'authorization_url':client.metadata['authorization_endpoint']+'?'+urlencode(query),'expires_at':row['expires_at']}
    def begin_authorization(self,session,reference,client,*,callback,requested_scopes,expected_revision):
        self._owner(session);pending,url=client.begin(callback,requested_scopes)
        with self._lease(reference,time.monotonic()+1) as lease,self.transaction():
            row=self._bound_row(reference,lease)
            if row['revision']!=expected_revision or row['binding_json']!=encode(client.binding()):fail('REVISION_CONFLICT','Existing authorization binding changed')
            if row['state'] in ('refreshing','authorizing'):fail('GATEWAY_OAUTH_RECOVERY_REQUIRED','Resolve the exact unfinished operation first')
            self.db.execute("UPDATE upstream_authorizations SET state='expired',verifier='',state_value='',finished_at=? WHERE reference=? AND state='pending' AND expires_at<=?",(self.clock(),reference,self.clock()))
            old=self.db.execute("SELECT * FROM upstream_authorizations WHERE reference=? AND state='pending'",(reference,)).fetchone()
            if old:
                if old['credential_revision']!=expected_revision or old['metadata_digest']!=digest(client.metadata) or old['callback']!=callback or old['scopes_json']!=encode(pending.scopes):fail('REVISION_CONFLICT','Reuse or explicitly cancel the existing pending authorization')
                return self._authorization_result(old,client)
            key=identifier();self.db.execute("INSERT INTO upstream_authorizations VALUES (?,?,?,?,?,?,?,?,?,?,'pending',NULL)",(key,reference,expected_revision,encode(client.binding()),digest(client.metadata),callback,encode(pending.scopes),pending.verifier,pending.state,pending.expires_at));self._event(reference,'authorization_pending')
            return {'pending_id':key,'authorization_url':url,'expires_at':pending.expires_at}
    def cancel_authorization(self,session,pending_id):
        self._owner(session)
        with self.transaction():
            row=self.db.execute('SELECT reference FROM upstream_authorizations WHERE id=?',(pending_id,)).fetchone()
            if row is None:fail('GATEWAY_OAUTH_STATE','No exact pending authorization exists')
            reference=row['reference']
        with self._lease(reference,time.monotonic()+1) as lease,self.transaction():
            lease.check();row=self.db.execute('SELECT state FROM upstream_authorizations WHERE id=?',(pending_id,)).fetchone()
            if row['state']!='pending':fail('GATEWAY_OAUTH_STATE','An admitted or completed exchange cannot be cancelled')
            self.db.execute("UPDATE upstream_authorizations SET state='cancelled',verifier='',state_value='',finished_at=? WHERE id=?",(self.clock(),pending_id));self._event(reference,'authorization_cancelled')
        return self.status(session,reference)
    def complete_authorization(self,session,pending_id,client,reply,*,deadline):
        self._owner(session)
        with self.transaction():
            pending_row=self.db.execute('SELECT * FROM upstream_authorizations WHERE id=?',(pending_id,)).fetchone()
            if pending_row is None:fail('GATEWAY_OAUTH_STATE','No exact pending authorization exists')
            saved=dict(pending_row)
        if saved['state']!='pending' or saved['expires_at']<=self.clock() or saved['binding_json']!=encode(client.binding()) or saved['metadata_digest']!=digest(client.metadata):fail('GATEWAY_OAUTH_STATE','Pending authorization is expired, consumed or changed')
        reference=saved['reference'];pending=PendingAuthorization.__new__(PendingAuthorization)
        pending.owner=client;pending.binding=tuple(json.loads(saved['binding_json']));pending.callback=saved['callback'];pending.scopes=tuple(json.loads(saved['scopes_json']));pending.verifier=saved['verifier'];pending.state=saved['state_value'];pending.expires_at=saved['expires_at'];pending.used=False;pending.lock=threading.RLock()
        with self._lease(reference,deadline) as lease:
            admitted=False
            def guarded():
                self._owner(session);lease.check()
                if saved['binding_json']!=encode(client.binding()) or saved['metadata_digest']!=digest(client.metadata):fail('GATEWAY_OAUTH_BINDING','Reviewed authorization metadata changed')
            def marker():
                nonlocal admitted
                guarded()
                with self.transaction():
                    row=self._bound_row(reference,lease);current=self.db.execute('SELECT * FROM upstream_authorizations WHERE id=?',(pending_id,)).fetchone()
                    if row['revision']!=saved['credential_revision'] or row['state'] in ('refreshing','authorizing') or current['state']!='pending' or current['expires_at']<=self.clock():fail('REVISION_CONFLICT','Authorization changed before exchange')
                    self.db.execute("UPDATE upstream_authorizations SET state='exchanging' WHERE id=?",(pending_id,));self.db.execute("UPDATE upstream_credentials SET state='authorizing',revision=revision+1 WHERE reference=?",(reference,));self._event(reference,'code_exchange_admitted')
                admitted=True
            try:
                value=client.complete(pending,reply,deadline=deadline,before_send=marker,execution_fd=(lease.fd,));self._check_tokens(client,value);guarded()
                with self.transaction():
                    row=self._bound_row(reference,lease)
                    if row['revision']!=saved['credential_revision']+1 or row['state']!='authorizing':fail('REVISION_CONFLICT','Authorization outcome cannot overwrite changed state')
                    self.db.execute("UPDATE upstream_credentials SET access_value=?,refresh_value=?,expires_at=?,scopes_json=?,state='ready',revision=revision+1 WHERE reference=?",(value.access_token,value.refresh_token,value.expires_at,encode(value.scopes),reference))
                    self.db.execute("UPDATE upstream_authorizations SET state='succeeded',verifier='',state_value='',finished_at=? WHERE id=?",(self.clock(),pending_id));self._event(reference,'authorized');self._new_grant(reference,saved['credential_revision']+2)
            except BaseException as error:
                if admitted:
                    with self.transaction():
                        row=self._row(reference)
                        if row['revision']!=saved['credential_revision']+1 or row['state']!='authorizing':fail('REVISION_CONFLICT','Authorization failure cannot overwrite changed state')
                        self.db.execute("UPDATE upstream_credentials SET state='uncertain',revision=revision+1 WHERE reference=?",(reference,));self.db.execute("UPDATE upstream_authorizations SET state='uncertain',verifier='',state_value='',finished_at=? WHERE id=?",(self.clock(),pending_id));self._event(reference,'authorization_uncertain')
                elif isinstance(error,PlatformError) and error.code=='GATEWAY_OAUTH_DENIED':
                    with self.transaction():self.db.execute("UPDATE upstream_authorizations SET state='denied',verifier='',state_value='',finished_at=? WHERE id=? AND state='pending'",(self.clock(),pending_id));self._event(reference,'authorization_denied')
                raise
        return self.status(session,reference)
    def summary(self,session,reference):
        """Owner metadata only: no token columns or unbounded audit history."""
        self._owner(session)
        with self.transaction():
            row=self.db.execute('SELECT c.state,c.revision,h.generation AS grant_id FROM upstream_credentials c LEFT JOIN upstream_grant_heads h USING(reference) WHERE c.reference=?',(reference,)).fetchone()
            if row is None:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','No authorization exists for this reference')
            return dict(row)
    @contextmanager
    def original_guard_check(self,session,reference):
        """Metadata-only observation under the exact existing nonblocking lock.

        No token columns, refresh, recovery writes, or replacement guard. This
        observation never authorizes service resumption or proves remote state.
        """
        self._owner(session)
        def read():
            row=self.db.execute('SELECT c.guard_id,c.guard_json,c.binding_json,c.state,c.revision,c.expires_at,h.generation AS grant_id FROM upstream_credentials c LEFT JOIN upstream_grant_heads h USING(reference) WHERE c.reference=?',(reference,)).fetchone()
            if row is None:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','No original authorization exists for this reference')
            return dict(row)
        with self.transaction():before=read()
        with self.guards.lease(before['guard_id'],expected=json.loads(before['guard_json'])) as lease:
            with self.transaction():
                current=read();lease.check()
                if current!=before:fail('REVISION_CONFLICT','Original authorization changed during the check')
                refreshes=self.db.execute("SELECT count(*) FROM upstream_refresh_attempts WHERE reference=? AND state='pending'",(reference,)).fetchone()[0]
                authorizations=self.db.execute("SELECT count(*) FROM upstream_authorizations WHERE reference=? AND state IN ('pending','exchanging')",(reference,)).fetchone()[0]
                result={'state':current['state'],'credential_revision':current['revision'],'grant_id':current['grant_id'],
                    'client_binding_digest':digest(json.loads(current['binding_json'])),'guard_digest':digest(lease.metadata),
                    'access_expired':current['expires_at']<=self.clock(),'pending_refreshes':refreshes,'pending_authorizations':authorizations,
                    'original_guard_verified_at_check':True,'token_columns_read':False}
            # Keep only the original file lease while the caller observes Core;
            # never hold private SQL while acquiring the Core SQL transaction.
            yield result
            lease.check()

    def status(self,session,reference):
        self._owner(session)
        with self.transaction():
            row=self._row(reference);attempts=[dict(v) for v in self.db.execute('SELECT id,credential_revision,state,created_at,finished_at FROM upstream_refresh_attempts WHERE reference=? ORDER BY created_at,id',(reference,))]
            return {'reference':reference,'grant_id':self._grant_id(reference),'revision':row['revision'],'state':row['state'],'binding':json.loads(row['binding_json']),'expires_at':row['expires_at'],'scopes':json.loads(row['scopes_json']),'attempts':attempts,'authorizations':[dict(v) for v in self.db.execute('SELECT id,state,expires_at,finished_at FROM upstream_authorizations WHERE reference=? ORDER BY id',(reference,))]}
    def resolver(self,client,reference,*,expected_grant=None):return VaultResolver(self,client,reference,expected_grant=expected_grant)
    def _refresh_failed(self,reference,attempt,revision,state):
        with self.transaction():
            row=self._row(reference)
            if row['revision']!=revision or row['state']!='refreshing':fail('REVISION_CONFLICT','Refresh state changed; do not overwrite it')
            self.db.execute('UPDATE upstream_refresh_attempts SET state=?,finished_at=? WHERE id=? AND reference=? AND state=\'pending\'',(state,self.clock(),attempt,reference))
            self.db.execute('UPDATE upstream_credentials SET state=?,revision=revision+1 WHERE reference=?',(state,reference));self._event(reference,state)
    def recovery_preview(self,session,reference):
        self._owner(session)
        with self._lease(reference,time.monotonic(),wait=False) as lease,self.transaction():return self._recovery_plan(reference,lease)
    def _recovery_plan(self,reference,lease):
        row=self._bound_row(reference,lease)
        if row['state']=='refreshing':attempt=self.db.execute("SELECT id FROM upstream_refresh_attempts WHERE reference=? AND state='pending'",(reference,)).fetchone();kind='refresh'
        elif row['state']=='authorizing':attempt=self.db.execute("SELECT id FROM upstream_authorizations WHERE reference=? AND state='exchanging'",(reference,)).fetchone();kind='authorization'
        else:attempt=None;kind=None
        if attempt is None:fail('GATEWAY_OAUTH_RECOVERY_REQUIRED','No exact unfinished operation exists')
        plan={'reference':reference,'revision':row['revision'],'attempt_id':attempt['id'],'kind':kind,'guard_digest':digest(lease.metadata),'proposed_state':'uncertain','remote_result_known':False}
        return {**plan,'plan_digest':digest(plan)}
    def recovery_apply(self,session,reference,*,plan_digest):
        self._owner(session)
        with self._lease(reference,time.monotonic(),wait=False) as lease,self.transaction():
            plan=self._recovery_plan(reference,lease)
            if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Refresh recovery plan changed')
            if plan['kind']=='refresh':self.db.execute("UPDATE upstream_refresh_attempts SET state='uncertain',finished_at=? WHERE id=?",(self.clock(),plan['attempt_id']))
            else:self.db.execute("UPDATE upstream_authorizations SET state='uncertain',verifier='',state_value='',finished_at=? WHERE id=?",(self.clock(),plan['attempt_id']))
            self.db.execute("UPDATE upstream_credentials SET state='uncertain',revision=revision+1 WHERE reference=?",(reference,));self._event(reference,'recovered_uncertain')
        return self.status(session,reference)

class VaultResolver:
    def __init__(self,vault,client,reference,*,expected_grant=None):
        if expected_grant is not None and (not isinstance(expected_grant,str) or not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',expected_grant)):raise ValueError('Use an exact reviewed grant identity')
        self.vault=vault;self.client=client;self.reference=reference;self.expected_grant=expected_grant
    def _check_grant(self):
        if self.expected_grant is not None and self.vault._grant_id(self.reference)!=self.expected_grant:fail('GATEWAY_OAUTH_GRANT_CHANGED','The upstream login identity changed; review discovery and tool approvals again')
    def __repr__(self):return '<durable upstream OAuth resolver>'
    def resolve_for_gateway(self,reference,resource,*,deadline,allow_refresh,before_send,execution_fd=None):
        if reference!=self.reference or resource!=self.client.resource:fail('GATEWAY_OAUTH_BINDING','This authorization belongs to another upstream')
        v=self.vault;v._live_owner();before_send()
        with v._lease(reference,deadline) as lease:
            with v.transaction():
                row=dict(v._bound_row(reference,lease));self._check_grant()
            if row['binding_json']!=encode(self.client.binding()):fail('GATEWAY_OAUTH_BINDING','Existing issuer/client/resource binding differs')
            if row['state']!='ready':fail('GATEWAY_OAUTH_RECOVERY_REQUIRED' if row['state'] in ('refreshing','authorizing') else 'GATEWAY_OAUTH_REAUTH_REQUIRED','Existing authorization cannot be replayed')
            tokens=UpstreamTokens(row['access_value'],row['refresh_value'],row['expires_at'],tuple(json.loads(row['scopes_json'])),tuple(json.loads(row['binding_json'])))
            if tokens.expires_at>v.clock()+(15 if allow_refresh else 0):v._live_owner();before_send();lease.check();return tokens.access_token
            if not allow_refresh:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','Cleanup cannot refresh expired authorization')
            attempt=identifier();admitted=False
            def guarded():
                v._live_owner();before_send();lease.check()
                if row['binding_json']!=encode(self.client.binding()):fail('GATEWAY_OAUTH_BINDING','Reviewed client binding changed')
            def marker():
                nonlocal admitted
                guarded()
                with v.transaction():
                    current=v._bound_row(reference,lease)
                    if current['revision']!=row['revision'] or current['state']!='ready':fail('REVISION_CONFLICT','Credential changed before refresh')
                    v.db.execute("INSERT INTO upstream_refresh_attempts VALUES (?,?,?,'pending',?,NULL)",(attempt,reference,row['revision'],v.clock()))
                    v.db.execute("UPDATE upstream_credentials SET state='refreshing',revision=revision+1 WHERE reference=?",(reference,));v._event(reference,'refresh_admitted')
                admitted=True
            fds=tuple(dict.fromkeys((*(execution_fd if isinstance(execution_fd,tuple) else () if execution_fd is None else (execution_fd,)),lease.fd)))
            try:
                value=self.client.refresh(tokens,deadline=deadline,before_send=marker,execution_fd=fds);v._check_tokens(self.client,value);guarded()
                with v.transaction():
                    current=v._bound_row(reference,lease)
                    if current['revision']!=row['revision']+1 or current['state']!='refreshing':fail('REVISION_CONFLICT','Refresh outcome cannot overwrite changed credentials')
                    v.db.execute("UPDATE upstream_credentials SET access_value=?,refresh_value=?,expires_at=?,scopes_json=?,state='ready',revision=revision+1 WHERE reference=?",(value.access_token,value.refresh_token,value.expires_at,encode(value.scopes),reference))
                    v.db.execute("UPDATE upstream_refresh_attempts SET state='succeeded',finished_at=? WHERE id=? AND state='pending'",(v.clock(),attempt));v._event(reference,'refreshed')
                return value.access_token
            except BaseException as error:
                if admitted:
                    state='reauth_required' if isinstance(error,PlatformError) and error.code in ('GATEWAY_OAUTH_INVALID_GRANT','GATEWAY_OAUTH_INVALID_CLIENT') else 'uncertain'
                    v._refresh_failed(reference,attempt,row['revision']+1,state)
                raise
    @contextmanager
    def request_guard(self,reference,resource,token,*,deadline):
        if reference!=self.reference or resource!=self.client.resource:fail('GATEWAY_OAUTH_BINDING','This request belongs to another upstream')
        v=self.vault;v._live_owner()
        with v._lease(reference,deadline) as lease:
            with v.transaction():
                row=v._bound_row(reference,lease);self._check_grant()
                if row['state']!='ready' or row['binding_json']!=encode(self.client.binding()) or not isinstance(token,str) or not isinstance(row['access_value'],str) or not hmac.compare_digest(token,row['access_value']):fail('GATEWAY_OAUTH_GRANT_CHANGED','Credential changed before request admission; do not replay the request')
            yield lease
    def reject_for_gateway(self,reference,resource,rejected_token):
        if reference!=self.reference or resource!=self.client.resource:fail('GATEWAY_OAUTH_BINDING','This rejection belongs to another upstream')
        v=self.vault;v._live_owner()
        with v._lease(reference,time.monotonic()+1) as lease,v.transaction():
            row=v._bound_row(reference,lease)
            if self.expected_grant is not None and v._grant_id(reference)!=self.expected_grant:return
            if row['state']!='ready' or not isinstance(rejected_token,str) or not hmac.compare_digest(rejected_token,row['access_value']):return
            v.db.execute("UPDATE upstream_credentials SET state='reauth_required',revision=revision+1 WHERE reference=?",(reference,));v._event(reference,'access_rejected')
