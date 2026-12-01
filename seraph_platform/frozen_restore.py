"""Explicit local restore to a new private directory, preserving frozen identity.

No service activation, original target replacement, schema downgrade or merge of
post-cutover writes. OS access to the private bundle is the operator boundary.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from .core import PlatformStore,fail,text
from .privacy import credential_like
from .frozen_export import verify,inventory,file_sha,canonical,_private,DB,MANIFEST

SCHEMA='seraph.frozen-restore/1'
RECEIPT='restore.json'
PENDING='.restore.pending'


def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


class FrozenRestore:
    def _copy(self,source,database):
        fd=os.open(database,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1',uri=True)) as reader,closing(sqlite3.connect(database)) as writer:
            reader.backup(writer)
            if writer.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower()!='delete':
                fail('RESTORE_SIDECAR','Restored target must initially be standalone.')
        fd=os.open(database,os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)

    def _check_target(self,connection,manifest):
        if inventory(connection)!=manifest['inventory']:fail('RESTORE_TARGET_CHANGED','Target contents differ from the verified source snapshot.')
        if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or connection.execute('PRAGMA foreign_key_check').fetchall():
            fail('RESTORE_INTEGRITY','Restored target integrity or foreign keys failed.')

    def restore(self,*,bundle,output_dir,restore_id,confirm_restore=False):
        if confirm_restore is not True:fail('RESTORE_CONFIRMATION_REQUIRED','Explicit local restore authorization is required.')
        restore_id=text(restore_id,'restore_id')
        if credential_like(restore_id):fail('CREDENTIAL_CONTENT','Do not put credentials in restore metadata.')
        source=Path(bundle).absolute();target=Path(output_dir).absolute()
        if target.parent.resolve()!=target.parent:fail('EXPORT_PRIVATE_PATH','Use a canonical private destination parent.')
        _private(target.parent,directory=True)
        verified=verify(source);manifest=json.loads((source/MANIFEST).read_bytes())
        if file_sha(source/MANIFEST)!=verified['manifest_sha256']:fail('RESTORE_SOURCE_CHANGED','Source manifest changed after verification.')
        if manifest['schema_version']!=PlatformStore.SCHEMA_VERSION:
            fail('RESTORE_SCHEMA_UNSUPPORTED','Use a matching platform version; restore does not migrate schemas.')
        identity={'schema':SCHEMA,'restore_id':restore_id,'source_manifest_sha256':verified['manifest_sha256'],
            'source_database_sha256':verified['database_sha256'],'maintenance_revisions':verified['maintenance_revisions'],
            'schema_version':manifest['schema_version'],'workspace_id':manifest['workspace_id']}
        if target.exists():
            _private(target,directory=True);names={path.name for path in target.iterdir()}
            if any(name in names for name in (DB+'-wal',DB+'-shm',DB+'-journal')):
                fail('RESTORE_TARGET_ACTIVE','Target has been opened or is active; never replay restoration over it.')
            if not {DB,RECEIPT}<=names or names-{DB,RECEIPT,PENDING}:
                fail('RESTORE_INCOMPLETE','Preserve existing or incomplete destination; do not overwrite it.')
            _private(target/DB);_private(target/RECEIPT)
            def unique(pairs):
                values={}
                for key,value in pairs:
                    if key in values:raise ValueError('Duplicate restore receipt key')
                    values[key]=value
                return values
            receipt_digest=file_sha(target/RECEIPT)
            try:receipt=json.loads((target/RECEIPT).read_bytes(),object_pairs_hook=unique,
                parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Nonfinite receipt')))
            except (ValueError,UnicodeError):fail('RESTORE_INCOMPLETE','Restore receipt is incomplete.')
            if (not isinstance(receipt,dict) or set(receipt)!=set(identity)|{'target_database_sha256'}
                    or canonical({key:receipt[key] for key in identity})!=canonical(identity)):
                fail('RESTORE_RECEIPT_MISMATCH','Existing restoration belongs to a different source or request.')
            if file_sha(target/DB)!=receipt['target_database_sha256']:
                fail('RESTORE_TARGET_CHANGED','Target changed after restoration; preserve all subsequent writes.')
            # Lock the real target, rather than reading immutable=1 while a
            # concurrent process might have started a WAL writer after lstat.
            with closing(sqlite3.connect(target/DB,isolation_level=None)) as reader:
                reader.execute('BEGIN IMMEDIATE')
                try:
                    current_names={path.name for path in target.iterdir()}
                    if any(name in current_names for name in (DB+'-wal',DB+'-shm',DB+'-journal')):
                        fail('RESTORE_TARGET_ACTIVE','Target was opened during restore replay.')
                    if current_names-{DB,RECEIPT,PENDING}:fail('RESTORE_INCOMPLETE','Destination acquired unrelated files.')
                    self._check_target(reader,manifest)
                    if file_sha(target/DB)!=receipt['target_database_sha256'] or file_sha(target/RECEIPT)!=receipt_digest:
                        fail('RESTORE_TARGET_CHANGED','Restored files changed during replay verification.')
                    source_now=verify(source)
                    if source_now['manifest_sha256']!=verified['manifest_sha256'] or source_now['database_sha256']!=verified['database_sha256']:
                        fail('RESTORE_SOURCE_CHANGED','Source changed during replay verification.')
                    if PENDING in current_names:
                        _private(target/PENDING)
                        if (target/PENDING).stat().st_ino!=(target/RECEIPT).stat().st_ino:
                            fail('RESTORE_INCOMPLETE','Unexpected pending receipt.')
                        (target/PENDING).unlink();sync_directory(target)
                finally:reader.rollback()
            return self._result(target,receipt,True,verified['recovery_dependencies'])
        target.mkdir(mode=0o700)
        # Unpublished failures remain private, with no success receipt. Replays
        # never erase or replace this potentially valuable recovery evidence.
        self._copy(source/DB,target/DB)
        with closing(sqlite3.connect(target/DB,isolation_level=None)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            try:
                self._check_target(writer,manifest)
                current=verify(source)
                if (current['database_sha256']!=verified['database_sha256'] or current['manifest_sha256']!=verified['manifest_sha256']):
                    fail('RESTORE_SOURCE_CHANGED','Source changed during restoration.')
                receipt={**identity,'target_database_sha256':file_sha(target/DB)}
                fd=os.open(target/PENDING,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as stream:stream.write(canonical(receipt));stream.flush();os.fsync(stream.fileno())
                (target/PENDING).chmod(0o400)
                os.link(target/PENDING,target/RECEIPT)
                (target/PENDING).unlink();sync_directory(target)
            finally:writer.rollback() # No target data mutations in validation.
        return self._result(target,receipt,False,verified['recovery_dependencies'])

    @staticmethod
    def _result(target,receipt,reused,dependencies):
        return {'restored':True,'reused':reused,'restore_id':receipt['restore_id'],
            'database':str(target/DB),'database_sha256':receipt['target_database_sha256'],
            'source_manifest_sha256':receipt['source_manifest_sha256'],'maintenance_revisions':receipt['maintenance_revisions'],
            'frozen_at_restore':True,'identities_and_grants_preserved':True,'identity_preservation_scope':'core_database_only',
            'recovery_dependencies':dependencies,'requires_target_validation':True,
            'ready_for_cutover':False,'service_activation_performed':False,'post_cutover_merge_performed':False}
