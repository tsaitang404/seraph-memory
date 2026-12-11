"""Durable per-scope mutation fences, with synthetic native SQLite data only."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch
from pathlib import Path
from seraph_platform import PlatformStore, PlatformError
from seraph_platform.scope_mutation_tracking import capture, audit
from test_schema_fixture import without_scope_mutation_schema
import test_reader_version as fixtures


class ScopeMutationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.s=self.f.store;self.scope=self.f.scope

    def guard(self, scope=None, store=None):
        store=store or self.s
        with store.transaction(read_only=True):return capture(store,scope or self.scope)

    def source(self,scope,operation='source'):
        return self.s.record_source(self.f.owner,scope,system='synthetic',external_id=operation,
            content='Synthetic scope fence evidence',operation_id=operation)

    def test_other_scope_source_writes_do_not_change_original_guard(self):
        before=self.guard();other=self.s.create_scope(self.f.owner,'Other')
        self.source(other)
        self.assertEqual(before,self.guard())
        self.assertGreater(self.guard(other)['revision'],1)

    def test_same_scope_raw_sql_aba_still_advances_durable_epoch(self):
        self.source(self.scope);before=self.guard()
        with self.s.transaction():
            self.s.db.execute('UPDATE sources SET system=system WHERE scope_id=?',(self.scope,))
        self.assertGreater(self.guard()['revision'],before['revision'])
        with closing(PlatformStore(self.s.path)) as reopened:
            self.assertEqual(self.guard(),self.guard(store=reopened))

    def test_rolled_back_business_mutation_rolls_back_epoch(self):
        before=self.guard()
        with self.assertRaises(RuntimeError),self.s.transaction():
            self.source(self.scope);raise RuntimeError('Synthetic rollback')
        self.assertEqual(before,self.guard())

    def test_scope_ownership_move_marks_old_and_new_scope(self):
        other=self.s.create_scope(self.f.owner,'Other');self.source(self.scope)
        # Use a schema-valid scope-grant move; both owners must be fenced.
        a=self.guard();b=self.guard(other)
        with self.s.transaction():
            self.s.db.execute('UPDATE scope_grants SET scope_id=? WHERE scope_id=? AND principal_id=?',
                (other,self.scope,self.f.agent.principal_id))
        self.assertGreater(self.guard()['revision'],a['revision'])
        self.assertGreater(self.guard(other)['revision'],b['revision'])

    def test_control_changes_remain_globally_fenced(self):
        before=self.guard()
        with self.s.transaction():self.s.db.execute('UPDATE principals SET name=name WHERE id=?',(self.f.owner.principal_id,))
        after=self.guard();self.assertEqual(before['revision'],after['revision'])
        self.assertGreater(after['global_control_frontier'],before['global_control_frontier'])

    def test_unscoped_child_follows_both_foreign_key_owners(self):
        from seraph_platform.queue import JobQueue
        other=self.s.create_scope(self.f.owner,'Other');self.source(other)
        event=self.s.db.execute('SELECT event_id FROM outbox WHERE scope_id=? LIMIT 1',(other,)).fetchone()[0]
        job=JobQueue(self.s).enqueue(self.f.owner,self.scope,kind='synthetic.scope-test',dedupe_key='scope-child',payload={})
        a=self.guard();b=self.guard(other)
        with self.s.transaction():self.s.db.execute('INSERT INTO outbox_deliveries VALUES (?,?,?)',(event,'synthetic',job['id']))
        self.assertGreater(self.guard()['revision'],a['revision'])
        self.assertGreater(self.guard(other)['revision'],b['revision'])

    def test_counter_delete_rewind_and_replace_are_rejected(self):
        before=self.guard()
        for sql in ('DELETE FROM scope_mutation_epochs WHERE scope_id=?',
                    'UPDATE scope_mutation_epochs SET revision=revision-1 WHERE scope_id=?',
                    'INSERT OR REPLACE INTO scope_mutation_epochs(scope_id,revision) VALUES (?,1)'):
            with self.subTest(sql=sql),self.assertRaises(sqlite3.IntegrityError),self.s.transaction():
                self.s.db.execute(sql,(self.scope,))
        self.assertEqual(before,self.guard())

    def test_reader_guard_is_readonly_and_repeatable(self):
        before=self.f.reader.db.total_changes
        self.assertEqual(self.guard(),self.guard(store=self.f.reader))
        self.assertEqual(before,self.f.reader.db.total_changes)

    def test_existing_extension_is_retained_and_globally_fenced(self):
        from seraph_platform.read_mutation_tracking import OrdinaryMutationPlan
        other=self.s.create_scope(self.f.owner,'Other')
        with self.s.transaction():
            self.s.db.execute('CREATE TABLE synthetic_extension(scope_ref TEXT REFERENCES scopes(id),value TEXT)')
            for statement in OrdinaryMutationPlan.inspect(self.s.db).statements():
                if ' ON "synthetic_extension" ' in statement:self.s.db.execute(statement)
        with closing(PlatformStore(self.s.path)) as reopened:
            before=self.guard(store=reopened)
            with reopened.transaction():reopened.db.execute('INSERT INTO synthetic_extension VALUES (?,?)',(other,'Synthetic extension'))
            after=self.guard(store=reopened)
            self.assertEqual(before['revision'],after['revision'])
            self.assertGreater(after['global_control_frontier'],before['global_control_frontier'])

    def test_derived_orphan_does_not_create_an_imaginary_scope_epoch(self):
        before=self.guard()
        with self.s.transaction():self.s.db.execute("INSERT INTO read_evidence_payloads VALUES ('synthetic-missing-scope','orphan',1,0,NULL,NULL)")
        self.assertEqual(before['revision'],self.guard()['revision'])
        self.assertIsNone(self.s.db.execute("SELECT 1 FROM scope_mutation_epochs WHERE scope_id='synthetic-missing-scope'").fetchone())

    def test_missing_observer_is_rejected_live_and_after_reopen(self):
        with self.s.transaction():self.s.db.execute('DROP TRIGGER scope_mutation_track_sources_update')
        self.assertFalse(audit(self.s)['intact'])
        with self.assertRaises(PlatformError):self.guard()
        with self.assertRaises(PlatformError):PlatformStore(self.s.path)

    def historical(self):
        path=self.s.path.parent/'historical76.db'
        with closing(sqlite3.connect(path)) as db:
            self.s.db.backup(db);without_scope_mutation_schema(db)
            db.execute("UPDATE platform_meta SET value='76' WHERE key='schema_version'");db.commit()
        return path

    def test_populated_upgrade_preserves_business_rows_and_initializes_all_scopes(self):
        other=self.s.create_scope(self.f.owner,'Other');self.source(self.scope);self.source(other,'other')
        path=self.historical();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:before=db.execute('SELECT * FROM sources ORDER BY id').fetchall()
        with closing(PlatformStore(path)) as upgraded:
            self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM sources ORDER BY id')],before)
            self.assertEqual({r[0] for r in upgraded.db.execute('SELECT revision FROM scope_mutation_epochs')},{1})
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            guard=self.guard(store=upgraded)
        with closing(PlatformStore(path)) as reopened:self.assertEqual(guard,self.guard(store=reopened))

    def test_failed_upgrade_rolls_back_all_new_objects(self):
        path=self.historical();read=Path.read_text
        with closing(sqlite3.connect(path)) as db:before=db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall()
        def broken(file,*args,**kwargs):
            return read(file,*args,**kwargs)+('\nCREATE TABLE incomplete(' if file.name=='migration_v77.sql' else '')
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall(),before)
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'76')
