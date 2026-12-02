"""Formal Core54 migration on nonempty synthetic Core53, including rollback."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import test_lexical_schema_candidate as fixtures
from seraph_platform import PlatformStore, PlatformError
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.retrieval import Retrieval


class LexicalMigrationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.LexicalSchemaCandidateTests();self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.path=self.h.store.path.parent/'historical53.db'
        with closing(sqlite3.connect(self.path)) as db:self.h.store.db.backup(db)

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            return {name:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+name+'"')) for name in names}

    def test_migration_preserves_nonempty_data_and_requires_explicit_certification(self):
        before=self.snapshot();inode=self.path.stat().st_ino
        with closing(PlatformStore(self.path)) as store:
            self.assertEqual(store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'61')
            self.assertEqual(self.path.stat().st_ino,inode)
            self.assertEqual(tuple(store.db.execute('SELECT state,normalization FROM lexical_index_meta').fetchone()),('building',''))
            self.assertEqual(tuple(store.db.execute('SELECT generation,queue_scope_id FROM lexical_canonical_generation').fetchone()),(0,None))
            self.assertEqual(store.db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],0)
            index=CanonicalLexicalIndex(store)
            slow=Retrieval(store);fast=Retrieval(store,candidate_index=index)
            for layer,query in [('L2','replacement'),('L3','original'),('L3','current-host')]:
                self.assertEqual(fast.search(self.h.owner,self.h.scope,query=query,layer=layer),slow.search(self.h.owner,self.h.scope,query=query,layer=layer))
            self.assertTrue(index.rebuild()['coverage_matches'])
            self.assertEqual(fast.search(self.h.owner,self.h.scope,query='original',layer='L3')['items'][0]['revision'],1)
            self.assertEqual(fast.search(self.h.owner,self.h.scope,query='replacement',layer='L2')['items'][0]['revision'],2)
            self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        after=self.snapshot()
        self.assertEqual({name:after[name] for name in before if name!='platform_meta'},
                         {name:rows for name,rows in before.items() if name!='platform_meta'})

    def test_failed_or_unsupported_migration_rolls_back_every_change(self):
        before=self.snapshot();read=Path.read_text
        for failure in ('CREATE TABLE partial54(id TEXT);\nCREATE TABLE unfinished(',
                        read(Path(__file__).resolve().parents[1]/'seraph_platform/migration_v54.sql').replace('USING fts5(text,','USING unavailable_fts_module(text,')):
            def broken(path,*args,**kwargs):
                return failure if path.name=='migration_v54.sql' else read(path,*args,**kwargs)
            with patch.object(Path,'read_text',broken):
                with self.assertRaises((PlatformError,sqlite3.OperationalError)):PlatformStore(self.path)
            self.assertEqual(self.snapshot(),before)

    def test_existing_experimental_index_is_not_replaced(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE lexical_index_meta(private_payload TEXT)')
            db.execute("INSERT INTO lexical_index_meta VALUES('synthetic preserved data')")
            db.commit()
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:PlatformStore(self.path)
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_PROTOTYPE_MIGRATION')
        self.assertEqual(self.snapshot(),before)

    def test_formal_ddl_matches_reviewed_candidate_body(self):
        root=Path(__file__).resolve().parents[1]
        candidate='\n'.join((root/'prototype/lexical-index-schema.sql').read_text().splitlines()[2:])
        formal='\n'.join((root/'seraph_platform/migration_v54.sql').read_text().splitlines()[1:])
        self.assertEqual(formal,candidate)

    def test_ready_index_survives_frozen_export_and_protected_restore(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport, DB, file_sha
        from seraph_platform.protected_restore import ProtectedRestore
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        with closing(PlatformStore(self.path)) as store:
            CanonicalLexicalIndex(store).rebuild()
            owner=self.h.owner;scope=self.h.scope
            ScopeMaintenance(store).configure(owner,scope,frozen=True,expected_revision=0,
                reason='Synthetic index export',operation_id='freeze')
            catalog=ForgettingCatalog(store).export(owner,scope)
            bundle=self.path.parent/'export';target=self.path.parent/'restored'
            FrozenExport(store).create(owner,output_dir=bundle,
                expected_maintenance_revisions={scope:1},export_id='index-export')
            fingerprint=file_sha(bundle/DB)
        ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='index-restore',
            catalogs=[{key:catalog[key] for key in ('catalog','catalog_digest')}],
            confirm_restore=True,confirm_read_barrier=True)
        with closing(PlatformStore(target/DB)) as restored:
            api=CanonicalLexicalIndex(restored);retrieval=Retrieval(restored,candidate_index=api)
            with self.assertRaises(PlatformError) as error:
                retrieval.search(owner,scope,query='original',layer='L3')
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            ScopeMaintenance(restored).configure(owner,scope,frozen=False,expected_revision=1,
                reason='Synthetic index resume',operation_id='resume')
            self.assertTrue(api.audit()['coverage_matches'])
            self.assertEqual(retrieval.search(owner,scope,query='original',layer='L3')['items'][0]['revision'],1)
            self.assertEqual(retrieval.search(owner,scope,query='replacement',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(file_sha(bundle/DB),fingerprint)
