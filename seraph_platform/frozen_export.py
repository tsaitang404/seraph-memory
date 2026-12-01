"""Local sealed whole-database exports with committed maintenance barriers.

This is a private snapshot, not a deployment, source freeze for legacy Hermes,
restore command, new-write rollback implementation or cross-system transaction.
"""
import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from .core import fail,text,revision
from .maintenance import ScopeMaintenance
from .privacy import credential_like
from .recovery_dependencies import inventory as recovery_inventory

SCHEMA='seraph.frozen-export/1'
DB='platform.db'
MANIFEST='manifest.json'
PENDING='.manifest.pending'


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(value):return hashlib.sha256(canonical(value)).hexdigest()
def file_sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):digest.update(chunk)
    return digest.hexdigest()


def _private(path,directory=False):
    info=path.lstat()
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or info.st_mode&0o077 or info.st_uid not in (os.getuid(),0)):
        fail('EXPORT_PRIVATE_PATH','Use a private owned directory and regular files; links are not accepted.')


def inventory(connection):
    connection.row_factory=sqlite3.Row
    schema=[dict(row) for row in connection.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name')]
    result={}
    for entry in schema:
        if entry['type']!='table':continue
        name=entry['name']
        if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',name):fail('EXPORT_SCHEMA_UNSUPPORTED','Unexpected table identifier.')
        fingerprints=[]
        for row in connection.execute('SELECT * FROM "'+name+'"'):
            values={key:({'$blob':base64.b64encode(value).decode()} if isinstance(value,bytes) else value) for key,value in dict(row).items()}
            fingerprints.append(sha(values))
        result[name]={'rows':len(fingerprints),'sha256':sha(sorted(fingerprints))}
    return {'schema_sha256':sha(schema),'tables':result}


def verify(bundle):
    """Offline integrity only. Never opens PlatformStore or changes the bundle."""
    bundle=Path(bundle).absolute();_private(bundle,directory=True)
    names={path.name for path in bundle.iterdir()}
    if not {DB,MANIFEST}<=names or names-{DB,MANIFEST,PENDING}:
        fail('EXPORT_INCOMPLETE','Sealed database and manifest are required, without sidecar or unrelated files.')
    database,manifest=bundle/DB,bundle/MANIFEST
    _private(database);_private(manifest)
    if manifest.stat().st_size>1000000:fail('EXPORT_MANIFEST_INVALID','Manifest exceeds the supported bound.')
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:fail('EXPORT_MANIFEST_INVALID','Duplicate manifest key.')
            out[key]=value
        return out
    try:
        manifest_bytes=manifest.read_bytes()
        manifest_digest=hashlib.sha256(manifest_bytes).hexdigest()
        data=json.loads(manifest_bytes,object_pairs_hook=unique,
            parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Nonfinite JSON')))
        if set(data)!={'schema','sealed','export_id','principal_id','workspace_id','maintenance_revisions','schema_version','database_file','database_sha256','inventory','created_at'}:
            fail('EXPORT_MANIFEST_INVALID','Unexpected manifest fields.')
        if data['schema']!=SCHEMA or data['database_file']!=DB or data['sealed'] is not True:
            fail('EXPORT_MANIFEST_INVALID','Unexpected manifest contract.')
        if data['database_sha256']!=file_sha(database):fail('EXPORT_DATABASE_CHANGED','Sealed database bytes changed.')
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro&immutable=1',uri=True)) as connection:
            if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or connection.execute('PRAGMA foreign_key_check').fetchall():
                fail('EXPORT_INTEGRITY','Export integrity or foreign keys failed.')
            actual=inventory(connection)
            if actual!=data['inventory']:fail('EXPORT_INTEGRITY','Export table or schema fingerprints differ.')
            meta=dict(connection.execute('SELECT key,value FROM platform_meta'))
            if meta['schema_version']!=data['schema_version']:fail('EXPORT_INTEGRITY','Export schema version differs.')
            workspaces=connection.execute('SELECT id FROM workspaces').fetchall()
            principal=connection.execute('SELECT workspace_id,admin,disabled FROM principals WHERE id=?',(data['principal_id'],)).fetchone()
            if len(workspaces)!=1 or workspaces[0][0]!=data['workspace_id'] or not principal or principal[0]!=data['workspace_id'] or not principal[1] or principal[2]:
                fail('EXPORT_INTEGRITY','Export identity/workspace metadata differs from the snapshot.')
            scopes=connection.execute("SELECT s.id FROM scopes s WHERE NOT EXISTS (SELECT 1 FROM import_batches b WHERE b.scope_id=s.id AND b.state='rolled_back')").fetchall()
            if {row[0] for row in scopes}!=set(data['maintenance_revisions']):fail('EXPORT_INTEGRITY','Export scope coverage differs.')
            for scope,expected in data['maintenance_revisions'].items():
                if type(expected) is not int or expected<1:fail('EXPORT_MANIFEST_INVALID','Frozen revisions must be positive integers.')
                state=connection.execute('SELECT r.frozen,r.revision FROM scope_maintenance_heads h JOIN scope_maintenance_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
                if not state or not state[0] or state[1]!=expected:fail('EXPORT_INTEGRITY','Exported scope barrier differs.')
            dependencies=recovery_inventory(connection)
        pending=bundle/PENDING
        if PENDING in names:
            _private(pending)
            if pending.stat().st_ino!=manifest.stat().st_ino:fail('EXPORT_INCOMPLETE','Unexpected pending publication file.')
        if file_sha(database)!=data['database_sha256'] or file_sha(manifest)!=manifest_digest:
            fail('EXPORT_DATABASE_CHANGED','Sealed files changed during verification.')
        return {'sealed':True,'export_id':data['export_id'],'schema_version':data['schema_version'],
            'database_sha256':data['database_sha256'],'manifest_sha256':manifest_digest,
            'maintenance_revisions':data['maintenance_revisions'],'table_count':len(actual['tables']),
            'rows':sum(table['rows'] for table in actual['tables'].values()),
            'requires_source_revalidation':True,'ready_for_cutover':False,'pending_publication_cleanup':pending.exists(),
            'recovery_dependencies':dependencies}
    except (KeyError,TypeError,ValueError,UnicodeError,sqlite3.Error):
        fail('EXPORT_MANIFEST_INVALID','Manifest or exported database could not be verified.')


class FrozenExport:
    def __init__(self,store):self.store=store

    def _workspace(self,session):
        principal=self.store._admin(session)
        workspaces=self.store.db.execute('SELECT id FROM workspaces').fetchall()
        if len(workspaces)!=1 or workspaces[0][0]!=principal['workspace_id']:
            fail('EXPORT_WORKSPACE_COVERAGE','Whole-database export requires one authorized workspace.')
        return principal

    def _scopes(self):
        return [row[0] for row in self.store.db.execute("SELECT id FROM scopes s WHERE NOT EXISTS (SELECT 1 FROM import_batches b WHERE b.scope_id=s.id AND b.state='rolled_back') ORDER BY id")]

    def plan(self,session):
        with self.store.transaction():
            principal=self._workspace(session);maintenance=ScopeMaintenance(self.store)
            scopes=[maintenance.get(session,scope) for scope in self._scopes()]
            return {'workspace_id':principal['workspace_id'],'scopes':scopes,
                'all_active_scopes_frozen':all(scope['frozen'] for scope in scopes),
                'whole_database':True,'fresh_validation_required':True,'ready_for_cutover':False,
                'recovery_dependencies':recovery_inventory(self.store.db)}

    def _barriers(self,session,expected):
        maintenance=ScopeMaintenance(self.store)
        if not isinstance(expected,dict) or set(expected)!=set(self._scopes()):
            fail('EXPORT_SCOPE_COVERAGE','Provide the current frozen revision of every active scope in this database.')
        for scope,version in expected.items():
            revision(version)
            state=maintenance.get(session,scope)
            if not state['frozen']:fail('SCOPE_FROZEN_REQUIRED','Freeze every active scope before exporting the whole database.')
            if state['revision']!=version:fail('REVISION_CONFLICT','A maintenance barrier changed; do not reuse an old receipt.')
            maintenance._remote_quiet(scope)

    def _copy(self,database):
        descriptor=os.open(database,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(descriptor)
        with closing(sqlite3.connect(self.store.path.as_uri()+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(database)) as target:
            source.backup(target)
            if target.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower()!='delete':
                fail('EXPORT_SIDECAR','Export must be a standalone database.')
        database.chmod(0o400)
        fd=os.open(database,os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)

    def create(self,session,*,output_dir,expected_maintenance_revisions,export_id):
        export_id=text(export_id,'export_id')
        if credential_like(export_id):fail('CREDENTIAL_CONTENT','Do not put credentials in export metadata.')
        if self.store._depth:fail('EXPORT_TRANSACTION_ACTIVE','Commit source and barrier changes before exporting.')
        expected=json.loads(canonical(expected_maintenance_revisions));bundle=Path(output_dir).absolute()
        if bundle.parent.resolve()!=bundle.parent:fail('EXPORT_PRIVATE_PATH','Use an existing canonical private parent directory.')
        _private(bundle.parent,directory=True)
        with self.store.transaction():
            principal=self._workspace(session);self._barriers(session,expected)
            before=inventory(self.store.db)
            if bundle.exists():
                result=verify(bundle);manifest=json.loads((bundle/MANIFEST).read_bytes())
                if (manifest['export_id']!=export_id or manifest['principal_id']!=principal['id']
                        or manifest['workspace_id']!=principal['workspace_id'] or manifest['maintenance_revisions']!=expected):
                    fail('EXPORT_EXISTS_DIFFERENT','Existing export identity differs; preserve it rather than overwrite.')
                if manifest['inventory']!=before:fail('EXPORT_SOURCE_CHANGED','Current database differs from the sealed export; preserve both states.')
                if result['pending_publication_cleanup']:
                    (bundle/PENDING).unlink();result['pending_publication_cleanup']=False
                    fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
                return {**result,'reused':True,'source_checked_at_export':True}
            bundle.mkdir(mode=0o700)
            # Failed/unpublished output remains private and explicitly incomplete.
            # Do not delete or replace uncertain filesystem results on a retry.
            self._copy(bundle/DB)
            with closing(sqlite3.connect((bundle/DB).as_uri()+'?mode=ro&immutable=1',uri=True)) as connection:
                if inventory(connection)!=before:fail('EXPORT_SOURCE_CHANGED','Copied database differs from the source transaction.')
                if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or connection.execute('PRAGMA foreign_key_check').fetchall():
                    fail('EXPORT_INTEGRITY','Copied database failed validation.')
            self._barriers(session,expected)
            if inventory(self.store.db)!=before:fail('EXPORT_SOURCE_CHANGED','Source changed during export.')
            manifest={'schema':SCHEMA,'sealed':True,'export_id':export_id,'principal_id':principal['id'],
                'workspace_id':principal['workspace_id'],'maintenance_revisions':expected,'schema_version':self.store.SCHEMA_VERSION,
                'database_file':DB,'database_sha256':file_sha(bundle/DB),'inventory':before,'created_at':self.store.clock()}
            fd=os.open(bundle/PENDING,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(canonical(manifest));stream.flush();os.fsync(stream.fileno())
            (bundle/PENDING).chmod(0o400)
            os.link(bundle/PENDING,bundle/MANIFEST) # Atomic publication, never replacement.
            (bundle/PENDING).unlink()
            fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
            return {**verify(bundle),'reused':False,'source_checked_at_export':True}
