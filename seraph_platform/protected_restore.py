"""Publish a restored Core only after every exported scope has a pinned read gate.

OS access to the private bundle/destination is the local operator authority.
Never activates services, replays journals, authenticates a catalog's origin, or
claims that operator-supplied catalogs describe the source's latest state.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from .core import PlatformStore,Session,digest,fail,text
from .privacy import credential_like
from .frozen_export import verify,_private,DB,MANIFEST,file_sha,canonical
from .frozen_restore import FrozenRestore,sync_directory
from .forgetting_catalog import ForgettingCatalog

RECEIPT='protected-restore.json'
PREPARING='.protected-restore.pending'
PENDING='.protected-receipt.pending'
SCHEMA='seraph.protected-restore/1'


class ProtectedRestore:
    def restore(self,*,bundle,output_dir,restore_id,catalogs,confirm_restore=False,confirm_read_barrier=False):
        if confirm_restore is not True or confirm_read_barrier is not True:
            fail('RESTORE_CONFIRMATION_REQUIRED','Confirm a local restoration with persistent ordinary-read barriers')
        restore_id=text(restore_id,'restore_id')
        if credential_like(restore_id):fail('CREDENTIAL_CONTENT','Do not put credentials in restoration metadata')
        source=Path(bundle).absolute();target=Path(output_dir).absolute()
        if target.parent.resolve()!=target.parent:fail('EXPORT_PRIVATE_PATH','Use a canonical private destination parent')
        _private(target.parent,directory=True)
        verified=verify(source);manifest=json.loads((source/MANIFEST).read_bytes())
        if file_sha(source/MANIFEST)!=verified['manifest_sha256']:fail('RESTORE_SOURCE_CHANGED','Source changed after verification')
        if manifest['schema_version']!=PlatformStore.SCHEMA_VERSION:fail('RESTORE_SCHEMA_UNSUPPORTED','Use a matching platform version')
        scopes=set(verified['maintenance_revisions'])
        try:
            if not isinstance(catalogs,list) or not 1<=len(catalogs)<=100 or len(canonical(catalogs))>1000000:raise ValueError()
        except (ValueError,TypeError,RecursionError):
            fail('RESTORE_CATALOG_COVERAGE','Supply a bounded complete catalog for each exported scope')
        pins={}
        for item in catalogs:
            if not isinstance(item,dict) or set(item)!={'catalog','catalog_digest'} or not isinstance(item['catalog'],dict):
                fail('RESTORE_CATALOG_COVERAGE','Use exact catalog and catalog_digest pairs')
            scope=item['catalog'].get('scope_id')
            if not isinstance(scope,str) or scope not in scopes or scope in pins:fail('RESTORE_CATALOG_COVERAGE','Do not omit, duplicate or add exported scopes')
            ForgettingCatalog._validate(item['catalog'],item['catalog_digest'],scope)
            if item['catalog']['workspace_id']!=manifest['workspace_id']:fail('RECOVERY_CATALOG_IDENTITY','Catalog workspace does not match this backup')
            pins[scope]=item
        if set(pins)!=scopes:fail('RESTORE_CATALOG_COVERAGE','Every exported scope requires an explicit pinned catalog, including empty catalogs')
        identity={'schema':SCHEMA,'restore_id':restore_id,'source_manifest_sha256':verified['manifest_sha256'],
            'source_database_sha256':verified['database_sha256'],'workspace_id':manifest['workspace_id'],
            'schema_version':manifest['schema_version'],'catalogs_digest':digest([pins[s] for s in sorted(pins)]),
            'catalog_pins':{s:pins[s]['catalog_digest'] for s in sorted(pins)},'maintenance_revisions':verified['maintenance_revisions']}
        if target.exists():return self._reuse(target,identity,verified['recovery_dependencies'])
        target.mkdir(mode=0o700)
        # No canonical Core database is present before all gates commit and the
        # temporary connection closes. Failure evidence is never auto-replaced.
        work=target/PREPARING;work.mkdir(mode=0o700)
        staged=work/'core'
        FrozenRestore().restore(bundle=source,output_dir=staged,restore_id=restore_id,confirm_restore=True)
        store=PlatformStore(staged/DB)
        try:
            api=ForgettingCatalog(store);session=Session(manifest['principal_id'])
            with store.transaction():
                for scope in sorted(pins):
                    item=pins[scope]
                    api.arm(session,scope,catalog=item['catalog'],expected_catalog_digest=item['catalog_digest'],
                        reason='Pinned local restoration requirements',operation_id='protected-restore-'+scope,confirm_read_barrier=True)
                for scope in sorted(pins):
                    if not api.status(session,scope)['ordinary_reads_blocked']:fail('RESTORE_BARRIER_MISSING','Every restored scope must have an armed gate')
                if store.db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or store.db.execute('PRAGMA foreign_key_check').fetchall():
                    fail('RESTORE_INTEGRITY','Protected restoration failed integrity verification')
        finally:store.close()
        with closing(sqlite3.connect(staged/DB)) as connection:
            if connection.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower()!='delete':
                fail('RESTORE_SIDECAR','Protected publication requires a standalone database')
        if any((staged/(DB+suffix)).exists() for suffix in ('-wal','-shm','-journal')):fail('RESTORE_TARGET_ACTIVE','Staged Core still has active sidecars')
        current=verify(source)
        if current['manifest_sha256']!=identity['source_manifest_sha256'] or current['database_sha256']!=identity['source_database_sha256']:
            fail('RESTORE_SOURCE_CHANGED','Source changed before publication')
        receipt={**identity,'target_database_sha256':file_sha(staged/DB)}
        self._publish(target,staged/DB,receipt)
        return self._result(target,receipt,False,verified['recovery_dependencies'])

    def _publish(self,target,database,receipt):
        fd=os.open(database,os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
        pending=target/PENDING
        fd=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(canonical(receipt));stream.flush();os.fsync(stream.fileno())
        pending.chmod(0o400)
        # Hard links are no-replace publications on the same filesystem.
        os.link(database,target/DB);sync_directory(target)
        database.unlink();sync_directory(database.parent)
        os.link(pending,target/RECEIPT);pending.unlink();sync_directory(target)
        # Keep only preparation metadata after success, never two SQLite paths
        # to the same inode with potentially independent WAL files. Interrupted
        # publication evidence is not recursively deleted or overwritten.

    def _reuse(self,target,identity,dependencies):
        _private(target,directory=True)
        names={p.name for p in target.iterdir()}
        if any(DB+suffix in names for suffix in ('-wal','-shm','-journal')):fail('RESTORE_TARGET_ACTIVE','Never replay over an active restored Core')
        if names!={DB,RECEIPT,PREPARING}:fail('RESTORE_INCOMPLETE','Preserve incomplete or unrelated destination files')
        _private(target/DB);_private(target/RECEIPT);_private(target/PREPARING,directory=True)
        raw=(target/RECEIPT).read_bytes()
        if len(raw)>100000:fail('RESTORE_RECEIPT_MISMATCH','Restore receipt exceeds its bounded metadata budget')
        try:
            receipt=json.loads(raw)
            if canonical(receipt)!=raw or set(receipt)!=set(identity)|{'target_database_sha256'} or any(receipt[k]!=v for k,v in identity.items()):raise ValueError()
        except (ValueError,TypeError,KeyError,UnicodeError):fail('RESTORE_RECEIPT_MISMATCH','Existing restoration belongs to a different request or catalog set')
        if file_sha(target/DB)!=receipt['target_database_sha256']:fail('RESTORE_TARGET_CHANGED','Never overwrite subsequent writes')
        with closing(sqlite3.connect((target/DB).as_uri()+'?mode=rw',uri=True,isolation_level=None)) as reader:
            reader.execute('BEGIN IMMEDIATE')
            try:
                if any((target/(DB+s)).exists() for s in ('-wal','-shm','-journal')):fail('RESTORE_TARGET_ACTIVE','Restoration has become active')
                if {p.name for p in target.iterdir()}!={DB,RECEIPT,PREPARING}:fail('RESTORE_INCOMPLETE','Destination acquired unrelated files')
                if file_sha(target/DB)!=receipt['target_database_sha256'] or (target/RECEIPT).read_bytes()!=raw:fail('RESTORE_TARGET_CHANGED','Files changed during verification')
            finally:reader.rollback()
        return self._result(target,receipt,True,dependencies)

    def _result(self,target,receipt,reused,dependencies):
        return {'restored':True,'reused':reused,'restore_id':receipt['restore_id'],'database':str(target/DB),
            'database_sha256':receipt['target_database_sha256'],'catalogs_digest':receipt['catalogs_digest'],
            'catalog_pins':receipt['catalog_pins'],'all_exported_scopes_read_gated_at_publication':True,
            'frozen_at_restore':True,'source_latest_state_verified':False,'source_origin_authenticated':False,
            'requires_target_validation':True,'ready_for_cutover':False,'service_activation_performed':False,
            'journals_replayed':False,'physical_deletion_performed':False,'recovery_dependencies':dependencies,
            'preparation_evidence':str(target/PREPARING)}
