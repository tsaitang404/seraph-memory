"""Scoped lookup and operational schema migration integrity."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.retrieval import Retrieval,_canonical_query
from test_schema_fixture import (
    without_scope_current_lookup, assert_current_schema, INSTANCE_TABLES, INSTANCE_OBJECTS,
    EXTRACTION_EVENT_OBJECTS, RECALL_TABLES, AGENT_SKILL_TABLES, OPERATIONS_TABLES,
    OPERATIONS_OBJECTS, without_operations_schema,
)
import test_retrieval as fixtures

NAME='assertions_scope_current'


class ScopeCurrentMigrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.claim,self.source=self.f.add('memory original')

    def tables(self,db):
        return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name.replace('"','""')+'"'))
                for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='platform_meta'")}

    def old_copy(self):
        path=self.f.store.path.parent/'core93.db';path.touch(mode=0o600,exist_ok=False)
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_scope_current_lookup(db)
            db.execute("UPDATE platform_meta SET value='93' WHERE key='schema_version'");db.commit()
        return path

    def test_93_upgrade_preserves_every_table_and_only_adds_declared_index(self):
        path=self.old_copy()
        with closing(sqlite3.connect(path)) as raw:
            before=self.tables(raw);objects={r[0] for r in raw.execute('SELECT name FROM sqlite_master')}
            last=raw.execute('SELECT MAX(sequence) FROM read_mutation_events').fetchone()[0]
            sequences=dict(raw.execute('SELECT name,seq FROM sqlite_sequence'))
        # Each forward migration records a digest and advances schema_version.
        mutation_count=2*(int(PlatformStore.SCHEMA_VERSION)-93)
        expected=dict(before)
        expected['read_mutation_events']=sorted(before['read_mutation_events']+
            [repr((last+offset,'platform_meta',op)) for offset in range(1,mutation_count+1)
             for op in (('INSERT',) if offset%2 else ('UPDATE',))])
        sequences['read_mutation_events']+=mutation_count
        expected['sqlite_sequence']=sorted(repr(pair) for pair in sequences.items())
        expected.update({table:[] for table in INSTANCE_TABLES})
        expected['extraction_job_events']=[]
        expected.update({table:[] for table in RECALL_TABLES})
        expected.update({'instance_credentials':[],'instance_credential_events':[]})
        expected.update({table:[] for table in (*AGENT_SKILL_TABLES, *OPERATIONS_TABLES)})
        for attempt in range(2):
            with closing(PlatformStore(path,clock=self.f.store.clock)) as store:
                assert_current_schema(self,store)
                self.assertEqual(self.tables(store.db),expected)
                self.assertEqual({r[0] for r in store.db.execute('SELECT name FROM sqlite_master')}-objects,{NAME}|INSTANCE_OBJECTS|EXTRACTION_EVENT_OBJECTS)
                self.assertEqual([r[2] for r in store.db.execute('PRAGMA index_info('+NAME+')')],['scope_id','id','current_revision'])
                with closing(store.open_reader()) as reader,reader.transaction(read_only=True):
                    before_changes=reader.db.total_changes
                    plan=[r[3] for r in reader.db.execute('EXPLAIN QUERY PLAN '+_canonical_query('L2'),(self.f.scope,))]
                    self.assertTrue(any('COVERING INDEX '+NAME in step and 'scope_id=?' in step for step in plan))
                    self.assertEqual(Retrieval(reader).search(self.f.agent,self.f.scope,query='memory')['total'],1)
                    self.assertEqual(reader.db.total_changes,before_changes)

    def test_interrupted_migration_rolls_back_index_metadata_and_every_row(self):
        path=self.old_copy();native=Path.read_text;attempted=[]
        with closing(sqlite3.connect(path)) as raw:before=list(raw.iterdump())
        def broken(path,*args,**kwargs):
            text=native(path,*args,**kwargs)
            if path.name=='migration_v94.sql':attempted.append(True);return text+'\nCREATE TABLE incomplete_scope_index('
            return text
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertTrue(attempted);self.assertIn('Incomplete migration statement',str(error.exception))
        with closing(sqlite3.connect(path)) as raw:self.assertEqual(list(raw.iterdump()),before)

    def test_operational_migration_rolls_back_and_preserves_existing_data(self):
        path = self.f.store.path.parent / 'core104.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db)
            without_operations_schema(db)
            db.execute("UPDATE platform_meta SET value='104' WHERE key='schema_version'")
            db.commit()
            before = list(db.iterdump())
            tables = self.tables(db)
            objects = {row[0] for row in db.execute('SELECT name FROM sqlite_master')}

        read = Path.read_text

        def interrupt(path, *args, **kwargs):
            source = read(path, *args, **kwargs)
            if path.name == 'migration_v105.sql':
                return source + '\nCREATE TABLE incomplete_operational_migration('
            return source

        with patch.object(Path, 'read_text', interrupt), self.assertRaises(PlatformError) as error:
            PlatformStore(path)
        self.assertIn('Incomplete migration statement', str(error.exception))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(list(db.iterdump()), before)

        for _ in range(2):
            with closing(PlatformStore(path)) as upgraded:
                assert_current_schema(self, upgraded)
                after = self.tables(upgraded.db)
                preserved = set(tables) - {'read_mutation_events', 'sqlite_sequence'}
                self.assertEqual({name: after[name] for name in preserved}, {name: tables[name] for name in preserved})
                self.assertTrue(all(after[name] == [] for name in OPERATIONS_TABLES))
                self.assertEqual({row[0] for row in upgraded.db.execute('SELECT name FROM sqlite_master')}
                                 - objects, OPERATIONS_OBJECTS)
                self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_preexisting_matching_or_wrong_index_is_not_adopted_or_replaced(self):
        path=self.old_copy()
        for columns in ('id','scope_id,id,current_revision'):
            with closing(sqlite3.connect(path)) as raw:
                raw.execute('CREATE INDEX '+NAME+' ON assertions('+columns+')');raw.commit();before=list(raw.iterdump())
            with self.assertRaises(PlatformError) as error:PlatformStore(path)
            self.assertEqual(error.exception.code,'SCHEMA_VERSION')
            self.assertIn('Untracked assertion-head lookup',str(error.exception))
            with closing(sqlite3.connect(path)) as raw:
                self.assertEqual(list(raw.iterdump()),before);raw.execute('DROP INDEX '+NAME);raw.commit()

    def test_native_revision_update_keeps_covering_head_current(self):
        f=self.f
        f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body={'text':'memory corrected'},
                                 source_id=self.source['source_id'],source_revision=1,expected_revision=1,
                                 reason='Synthetic update',operation_id='scope-current-update')
        row=f.store.db.execute('SELECT current_revision FROM assertions INDEXED BY '+NAME+' WHERE scope_id=? AND id=?',
                               (f.scope,self.claim['assertion_id'])).fetchone()
        self.assertEqual(row[0],2);self.assertEqual(f.search()['items'][0]['body']['text'],'memory corrected')

    def test_unrelated_scope_does_not_add_linear_head_scan_work_or_access(self):
        f=self.f;sql=_canonical_query('L2')
        def observed():
            count=[0]
            with closing(f.store.open_reader()) as reader,reader.transaction(read_only=True):
                reader.db.set_progress_handler(lambda:count.__setitem__(0,count[0]+1) or 0,1)
                try:rows=[tuple(row) for row in reader.db.execute(sql,(f.scope,))]
                finally:reader.db.set_progress_handler(None,0)
            return rows,count[0]
        expected,steps=observed();other=f.store.create_scope(f.admin,'Unrelated synthetic scope')
        source=f.store.record_source(f.admin,other,system='synthetic',external_id='unrelated',content='Synthetic only',operation_id='scope-source')
        with f.store.transaction():
            for i in range(500):
                f.store.create_assertion(f.admin,other,body={'text':'unrelated synthetic '+str(i)},source_id=source['source_id'],
                                         source_revision=1,operation_id='scope-unrelated-'+str(i))
        actual,after=observed();self.assertEqual(actual,expected);self.assertLessEqual(after,steps+100)
        with self.assertRaises(PlatformError):f.retrieval.search(f.agent,other,query='synthetic')
