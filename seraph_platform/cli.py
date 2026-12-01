#!/usr/bin/env python3
"""Local-only legacy migration. No network connections or online service changes."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

from . import PlatformStore, Session, PlatformError, __version__
from .importer import OfflineImporter, read_legacy_sqlite


def load_json(path):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise PlatformError('IMPORT_FORMAT','Duplicate JSON object keys are not supported.')
            out[k]=v
        return out
    return json.loads(Path(path).read_text(),object_pairs_hook=unique)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version=f'%(prog)s {__version__}')
    subs=parser.add_subparsers(dest='command',required=True)
    queue_audit=subs.add_parser('queue-audit',help='Read-only old HTTP queue counts; not proof of live drain or task resumption')
    queue_audit.add_argument('--legacy-db',required=True,type=Path)
    init=subs.add_parser('init',help='Explicitly initialize a NEW local target')
    init.add_argument('--database',required=True,type=Path)
    init.add_argument('--workspace',required=True);init.add_argument('--owner',required=True);init.add_argument('--scope',required=True)
    for name in ('hermes-files-plan','hermes-files-import'):
        cmd=subs.add_parser(name,help='Preview/import both complete Hermes L1 files; never modifies Agent files')
        cmd.add_argument('--database',type=Path,required=True);cmd.add_argument('--principal',required=True)
        cmd.add_argument('--scope',required=True);cmd.add_argument('--instance',required=True)
        cmd.add_argument('--memories-dir',type=Path,required=True)
        cmd.add_argument('--bindings-json',type=Path,help='Explicit verified memory/user cache IDs; never auto-adopt by name')
        if name=='hermes-files-import':
            cmd.add_argument('--expected-plan-digest',required=True);cmd.add_argument('--operation-id',required=True)
    for name in ('plan','import'):
        cmd=subs.add_parser(name)
        inputs=cmd.add_mutually_exclusive_group(required=True)
        inputs.add_argument('--legacy-db',type=Path);inputs.add_argument('--export-json',type=Path)
        cmd.add_argument('--notes-json',type=Path)
        cmd.add_argument('--fact-note-root',action='append',default=[],help='Existing legacy fact directory note ID; used only for explicit syncKey classification')
        cmd.add_argument('--entity-note-root',action='append',default=[],help='Existing legacy entity directory note ID')
        cmd.add_argument('--instance',required=True,help='Stable source database instance identity; reuse on retry')
        if name=='plan':cmd.add_argument('--scratch-dir',type=Path,help='Existing temporary parent directory; defaults to system temporary storage')
        if name=='import':
            cmd.add_argument('--database',required=True,type=Path);cmd.add_argument('--principal',required=True);cmd.add_argument('--scope',required=True)
    for name in ('reconcile','rollback','items'):
        cmd=subs.add_parser(name)
        cmd.add_argument('--database',required=True,type=Path);cmd.add_argument('--principal',required=True);cmd.add_argument('--batch',required=True)
        if name=='items':cmd.add_argument('--after',type=int,default=-1);cmd.add_argument('--limit',type=int,default=100)
    register=subs.add_parser('register-note',help='Explicitly register one reviewed independent note identity; never automatic')
    register.add_argument('--database',required=True,type=Path);register.add_argument('--principal',required=True)
    register.add_argument('--batch',required=True);register.add_argument('--report',required=True,type=Path)
    register.add_argument('--decisions',required=True,type=Path);register.add_argument('--review-id',required=True)
    register.add_argument('--expected-head');register.add_argument('--operation-id',required=True)
    register.add_argument('--allow-create',action='store_true',help='Authorize this specific reviewed registration; proposal alone is insufficient')
    for name in ('maintenance-get','maintenance-set'):
        cmd=subs.add_parser(name,help='Read or explicitly change the persistent local scoped maintenance barrier')
        cmd.add_argument('--database',required=True,type=Path);cmd.add_argument('--principal',required=True);cmd.add_argument('--scope',required=True)
        if name=='maintenance-set':
            cmd.add_argument('--state',choices=['frozen','active'],required=True)
            cmd.add_argument('--expected-revision',type=int,required=True);cmd.add_argument('--reason',required=True)
            cmd.add_argument('--operation-id',required=True)
    for name in ('export-plan','export-create'):
        cmd=subs.add_parser(name,help='Plan or explicitly seal a private whole-database frozen export; no deployment')
        cmd.add_argument('--database',required=True,type=Path);cmd.add_argument('--principal',required=True)
        if name=='export-create':
            cmd.add_argument('--expected-revisions',type=Path,required=True,help='JSON map of every active scope ID to its committed frozen maintenance revision')
            cmd.add_argument('--output-dir',type=Path,required=True);cmd.add_argument('--export-id',required=True)
    verify=subs.add_parser('export-verify',help='Read-only offline integrity check of a sealed bundle; does not check live source')
    verify.add_argument('--bundle',type=Path,required=True)
    restore=subs.add_parser('export-restore',help='Explicitly restore a verified frozen bundle to a NEW private target; does not activate services')
    restore.add_argument('--bundle',type=Path,required=True);restore.add_argument('--output-dir',type=Path,required=True)
    restore.add_argument('--restore-id',required=True);restore.add_argument('--confirm-restore',action='store_true')
    protected=subs.add_parser('export-restore-protected',help='Restore to a NEW private target with pinned read gates on every exported scope; no service activation')
    protected.add_argument('--bundle',type=Path,required=True);protected.add_argument('--output-dir',type=Path,required=True)
    protected.add_argument('--restore-id',required=True);protected.add_argument('--catalogs-json',type=Path,required=True)
    protected.add_argument('--confirm-restore',action='store_true');protected.add_argument('--confirm-read-barrier',action='store_true')
    diff=subs.add_parser('export-diff',help='Read-only accounting between verified frozen bundles; never merge or roll back')
    diff.add_argument('--baseline',type=Path,required=True);diff.add_argument('--current',type=Path,required=True)
    diff.add_argument('--output',type=Path,required=True);diff.add_argument('--verify-existing',action='store_true')
    args=parser.parse_args(argv)
    try:
        if args.command=='queue-audit':
            from .legacy_queue_audit import read_queue_audit
            output=read_queue_audit(args.legacy_db)
        elif args.command in ('hermes-files-plan','hermes-files-import'):
            from .hermes_file_import import HermesFileImport,read_files
            database=args.database.absolute()
            if not database.is_file() or database.is_symlink():
                raise PlatformError('TARGET_NOT_FOUND','Use an existing target; L1 preview/import never initializes a database.')
            with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as check:
                schema=check.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
                if schema is None or schema[0]!=PlatformStore.SCHEMA_VERSION:
                    raise PlatformError('SCHEMA_VERSION','Upgrade the explicit target separately before L1 preview/import.')
            contents=read_files(args.memories_dir)
            bindings={} if args.bindings_json is None else load_json(args.bindings_json)
            store=PlatformStore(database)
            try:
                importer=HermesFileImport(store);session=Session(args.principal)
                values=dict(instance=args.instance,contents=contents,bindings=bindings)
                if args.command=='hermes-files-plan':output=importer.preview(session,args.scope,**values)
                else:output=importer.apply(session,args.scope,**values,
                    expected_plan_digest=args.expected_plan_digest,operation_id=args.operation_id)
            finally:store.close()
        elif args.command=='init':
            if args.database.exists():raise PlatformError('TARGET_EXISTS','Reuse existing local identities; initialization requires a new path.')
            store=PlatformStore(args.database)
            try:
                identity=store.bootstrap(args.workspace,args.owner)
                identity['scope_id']=store.create_scope(Session(identity['principal_id']),args.scope)
                output=identity
            finally:store.close()
        elif args.command=='export-diff':
            import os
            from .export_diff import compare
            from .frozen_export import _private
            if args.output.parent.resolve()!=args.output.absolute().parent:raise PlatformError('EXPORT_PRIVATE_PATH','Use a canonical private report parent.')
            _private(args.output.parent,directory=True)
            if args.output.exists() and not args.verify_existing:raise PlatformError('DIFF_REPORT_EXISTS','Preserve existing evidence; use verify-existing without replacement.')
            if args.verify_existing and not args.output.is_file():raise PlatformError('DIFF_REPORT_MISSING','Existing report required.')
            result=compare(args.baseline,args.current)
            if args.verify_existing:
                _private(args.output)
                if load_json(args.output)!=result:raise PlatformError('DIFF_REPORT_CHANGED','Recomputed evidence differs; do not replace the existing report.')
            else:
                fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'w') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
            output={**result['summary'],'report_verified_existing':args.verify_existing,'automatic_merge_performed':False,'ready_for_rollback':False}
        elif args.command=='export-restore-protected':
            from .protected_restore import ProtectedRestore
            output=ProtectedRestore().restore(bundle=args.bundle,output_dir=args.output_dir,restore_id=args.restore_id,
                catalogs=load_json(args.catalogs_json),confirm_restore=args.confirm_restore,confirm_read_barrier=args.confirm_read_barrier)
        elif args.command=='export-restore':
            from .frozen_restore import FrozenRestore
            output=FrozenRestore().restore(bundle=args.bundle,output_dir=args.output_dir,
                restore_id=args.restore_id,confirm_restore=args.confirm_restore)
        elif args.command=='export-verify':
            from .frozen_export import verify
            output=verify(args.bundle)
        elif args.command in ('export-plan','export-create'):
            if not args.database.is_file():raise PlatformError('TARGET_NOT_FOUND','Initialize an explicit local target first.')
            from .frozen_export import FrozenExport
            store=PlatformStore(args.database)
            try:
                exporter=FrozenExport(store);session=Session(args.principal)
                if args.command=='export-plan':output=exporter.plan(session)
                else:output=exporter.create(session,output_dir=args.output_dir,
                    expected_maintenance_revisions=load_json(args.expected_revisions),export_id=args.export_id)
            finally:store.close()
        elif args.command in ('maintenance-get','maintenance-set'):
            if not args.database.is_file():raise PlatformError('TARGET_NOT_FOUND','Initialize an explicit local target first.')
            from .maintenance import ScopeMaintenance
            store=PlatformStore(args.database)
            try:
                maintenance=ScopeMaintenance(store);session=Session(args.principal)
                if args.command=='maintenance-get':output=maintenance.get(session,args.scope)
                else:output=maintenance.configure(session,args.scope,frozen=args.state=='frozen',expected_revision=args.expected_revision,
                    reason=args.reason,operation_id=args.operation_id)
            finally:store.close()
        elif args.command=='register-note':
            if not args.database.is_file():raise PlatformError('TARGET_NOT_FOUND','Initialize an explicit local target first.')
            from .note_registration import NoteIdentityRegistration
            report,document=load_json(args.report),load_json(args.decisions)
            store=PlatformStore(args.database)
            try:
                output=NoteIdentityRegistration(store).register(Session(args.principal),args.batch,report,document,
                    review_id=args.review_id,expected_head=args.expected_head,operation_id=args.operation_id,allow_create=args.allow_create)
            finally:store.close()
        elif args.command in ('plan','import'):
            notes=load_json(args.notes_json) if args.notes_json else None
            if isinstance(notes,dict) and 'notes' in notes:notes=notes['notes']
            data=read_legacy_sqlite(args.legacy_db,notes) if args.legacy_db else load_json(args.export_json)
            if args.export_json and notes is not None:data['notes']=notes
            if args.fact_note_root or args.entity_note_root:
                roles={'fact_roots':sorted(set(args.fact_note_root)),'entity_roots':sorted(set(args.entity_note_root))}
                if data.get('trilium_roles') not in (None,roles):raise PlatformError('IMPORT_ROLE_CONFLICT','Explicit directory roles conflict with export metadata.')
                data['trilium_roles']=roles
            if args.command=='plan':
                with tempfile.TemporaryDirectory(prefix='seraph-import-',dir=args.scratch_dir) as tmp:
                    store=PlatformStore(Path(tmp)/'plan.db')
                    try:
                        identity=store.bootstrap('Offline plan','Local assessor');session=Session(identity['principal_id'])
                        scope=store.create_scope(session,'isolated-plan')
                        importer=OfflineImporter(store)
                        output=importer.import_data(session,scope,instance_id=args.instance,data=data)
                        rolled=importer.rollback(session,output['batch_id'])
                        output['temporary_batch_id']=output.pop('batch_id')
                        output.update(state='planned',dry_run=True,target_temporary=True,rollback_verified=rolled['state']=='rolled_back')
                    finally:store.close()
            else:
                if not args.database.is_file():raise PlatformError('TARGET_NOT_FOUND','Initialize an explicit local target first.')
                store=PlatformStore(args.database)
                try:output=OfflineImporter(store).import_data(Session(args.principal),args.scope,instance_id=args.instance,data=data)
                finally:store.close()
        else:
            if not args.database.is_file():raise PlatformError('TARGET_NOT_FOUND','Target database does not exist.')
            store=PlatformStore(args.database)
            try:
                importer=OfflineImporter(store);session=Session(args.principal)
                if args.command=='items':output=importer.items(session,args.batch,after=args.after,limit=args.limit)
                else:output=getattr(importer,args.command)(session,args.batch)
            finally:store.close()
        print(json.dumps(output,ensure_ascii=False,indent=2))
        return 0
    except PlatformError as exc:
        print(json.dumps({'code':exc.code,'message':str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    except (OSError,sqlite3.Error,ValueError,TypeError):
        print(json.dumps({'code':'LOCAL_INPUT_ERROR','message':'Local file, database or export format was not usable.'}),file=sys.stderr)
        return 2


if __name__=='__main__':raise SystemExit(main())
