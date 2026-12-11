"""Persistent trigger mechanics on separate synthetic SQLite fixtures only."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3,unittest
from seraph_platform.read_mutation_tracking import OrdinaryMutationPlan


class OrdinaryMutationTrackingTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'artifacts/mutation-tracking-tests';root.mkdir(parents=True,exist_ok=True)
        self.temp=TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'fixture.db';self.db=sqlite3.connect(self.path,isolation_level=None);self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON');self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('CREATE TABLE parent(id INTEGER PRIMARY KEY,value TEXT); CREATE TABLE child(id INTEGER PRIMARY KEY,parent_id INTEGER REFERENCES parent(id) ON DELETE CASCADE); CREATE TABLE docs(text TEXT); CREATE VIRTUAL TABLE lexical_fts USING fts5(text,content=docs,content_rowid=rowid);')
        self.plan=OrdinaryMutationPlan.inspect(self.db)
        self.db.execute('BEGIN')
        for statement in self.plan.statements():self.db.execute(statement)
        self.db.commit()

    def events(self):return self.db.execute('SELECT table_name,operation FROM read_mutation_events ORDER BY sequence').fetchall()

    def test_plan_covers_ordinary_tables_but_never_claims_incremental_read_safety(self):
        report=self.plan.audit(self.db);self.assertTrue(report['ordinary_tracking_intact']);self.assertFalse(report['safe_for_incremental_reads'])
        self.assertEqual(set(self.plan.tables),{'parent','child','docs'})
        self.assertIn(('lexical_fts','virtual'),report['unsupported_objects']);self.assertTrue(any(kind=='shadow' for _,kind in report['unsupported_objects']))

    def test_other_connection_writes_use_main_journal_even_with_temp_name_shadow(self):
        with closing(sqlite3.connect(self.path,isolation_level=None)) as other:
            other.execute('CREATE TEMP TABLE read_mutation_events (table_name TEXT,operation TEXT)')
            other.execute("INSERT INTO parent VALUES (1,'synthetic')")
            self.assertEqual(other.execute('SELECT * FROM temp.read_mutation_events').fetchall(),[])
        self.assertEqual(self.events(),[('parent','INSERT')])

    def test_cascade_update_and_rollback_have_transactional_events(self):
        self.db.execute("INSERT INTO parent VALUES (1,'synthetic')");self.db.execute('INSERT INTO child VALUES (1,1)')
        before=self.events();self.db.execute('BEGIN');self.db.execute("UPDATE parent SET value='rolled back' WHERE id=1");self.db.rollback();self.assertEqual(self.events(),before)
        self.db.execute('DELETE FROM parent WHERE id=1');self.assertEqual(set(self.events()[len(before):]),{('parent','DELETE'),('child','DELETE')})

    def test_history_rejects_update_delete_and_replace_without_recursive_triggers(self):
        self.db.execute("INSERT INTO parent VALUES (1,'synthetic')");before=self.events();self.db.execute('PRAGMA recursive_triggers=OFF')
        for sql in ("UPDATE read_mutation_events SET operation='DELETE'",'DELETE FROM read_mutation_events',"INSERT OR REPLACE INTO read_mutation_events VALUES (1,'parent','DELETE')"):
            with self.assertRaises(sqlite3.IntegrityError):self.db.execute(sql)
        self.assertEqual(self.events(),before)

    def test_drop_redefine_or_unknown_tables_fail_coverage_audit(self):
        self.db.execute('CREATE TABLE unknown_fixture(value TEXT)');self.assertFalse(self.plan.audit(self.db)['ordinary_tracking_intact'])
        self.db.execute('DROP TABLE unknown_fixture');self.assertTrue(self.plan.audit(self.db)['ordinary_tracking_intact'])
        trigger='read_mutation_track_parent_insert';self.db.execute('DROP TRIGGER '+trigger)
        self.assertFalse(self.plan.audit(self.db)['ordinary_tracking_intact'])
        self.db.execute('CREATE TRIGGER '+trigger+' AFTER INSERT ON parent BEGIN SELECT 1; END');self.assertFalse(self.plan.audit(self.db)['ordinary_tracking_intact'])

    def test_quoted_table_names_are_safe_in_trigger_identifiers_and_values(self):
        # Rebuild a separate plan before installing it, never overwrite a plan.
        with closing(sqlite3.connect(':memory:',isolation_level=None)) as other:
            name='synthetic "quoted\' table';quoted='"'+name.replace('"','""')+'"'
            other.execute('CREATE TABLE '+quoted+' (value TEXT)');plan=OrdinaryMutationPlan.inspect(other)
            for statement in plan.statements():other.execute(statement)
            other.execute('INSERT INTO '+quoted+' VALUES (?)',('synthetic',))
            self.assertEqual(other.execute('SELECT table_name,operation FROM read_mutation_events').fetchall(),[(name,'INSERT')]);self.assertTrue(plan.audit(other)['ordinary_tracking_intact'])

    def test_current_trigger_audit_does_not_certify_a_past_gap(self):
        before=self.db.execute('PRAGMA schema_version').fetchone()[0]
        self.db.execute('DROP TRIGGER read_mutation_track_parent_insert')
        self.db.execute("INSERT INTO parent VALUES (1,'unobserved synthetic change')")
        original=next(sql for sql in self.plan.statements() if sql.startswith('CREATE TRIGGER "read_mutation_track_parent_insert" '))
        self.db.execute(original)
        self.assertTrue(self.plan.audit(self.db)['ordinary_tracking_intact']);self.assertEqual(self.events(),[])
        self.assertNotEqual(before,self.db.execute('PRAGMA schema_version').fetchone()[0])
        self.assertFalse(self.plan.audit(self.db)['safe_for_incremental_reads'])

    def test_schema_objects_using_reserved_trigger_prefix_are_not_hidden(self):
        self.db.execute('CREATE INDEX read_mutation_track_unexpected ON parent(value)')
        self.assertFalse(self.plan.audit(self.db)['ordinary_tracking_intact'])

    def test_failed_install_rolls_back_all_journal_and_trigger_objects(self):
        with closing(sqlite3.connect(':memory:',isolation_level=None)) as other:
            other.execute('CREATE TABLE fixture(value TEXT)');plan=OrdinaryMutationPlan.inspect(other)
            other.execute('BEGIN')
            try:
                for statement in plan.statements():other.execute(statement)
                other.execute('CREATE TABLE incomplete(')
            except sqlite3.OperationalError:other.rollback()
            self.assertEqual(other.execute('SELECT name FROM sqlite_master').fetchall(),[('fixture',)])
            self.assertFalse(plan.audit(other)['ordinary_tracking_intact'])

    def test_retention_is_bounded_and_pruned_sequence_cannot_be_reintroduced(self):
        from seraph_platform.read_mutation_tracking import RETENTION_EVENTS
        self.db.execute('BEGIN')
        self.db.executemany('INSERT INTO parent VALUES (?,?)',((i,'synthetic retention') for i in range(RETENTION_EVENTS+4)))
        self.db.commit()
        self.assertEqual(self.db.execute('SELECT count(*),min(sequence),max(sequence) FROM read_mutation_events').fetchone(),(RETENTION_EVENTS,5,RETENTION_EVENTS+4))
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("INSERT INTO read_mutation_events VALUES (1,'parent','INSERT')")
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute('DELETE FROM read_mutation_events')
        self.assertTrue(self.plan.audit(self.db)['ordinary_tracking_intact'])

    def test_native_current_schema_tracking_is_inspected_without_writing(self):
        from seraph_platform import PlatformStore
        with closing(PlatformStore(Path(self.temp.name)/'native.db')) as store:
            with closing(store.open_reader()) as reader,reader.transaction(read_only=True):
                before=reader.db.total_changes
                plan=OrdinaryMutationPlan.inspect(reader.db)
                expected={row[1] for row in reader.db.execute('PRAGMA main.table_list') if row[0]=='main' and row[2]=='table' and not row[1].startswith('sqlite_') and row[1] not in ('read_mutation_events','scope_mutation_epochs')}
                self.assertEqual(set(plan.tables),expected);self.assertGreater(len(plan.tables),100)
                self.assertTrue(plan.audit(reader.db)['ordinary_tracking_intact']);self.assertEqual(reader.db.total_changes,before)

    def test_journal_insert_does_not_replace_native_last_insert_rowid(self):
        self.db.execute("INSERT INTO parent VALUES (1,'synthetic')")
        for _ in range(5):self.db.execute('UPDATE parent SET value=value WHERE id=1')
        cursor=self.db.execute("INSERT INTO parent(value) VALUES ('second synthetic')")
        self.assertEqual(cursor.lastrowid,2);self.assertEqual(self.db.execute('SELECT last_insert_rowid()').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0],7)

    def test_reader_transaction_observes_atomic_persistent_journal_commits(self):
        self.db.execute('BEGIN');self.assertEqual(self.events(),[])
        with closing(sqlite3.connect(self.path,isolation_level=None)) as other:other.execute("INSERT INTO parent VALUES (1,'concurrent synthetic')")
        self.assertEqual(self.events(),[]);self.db.commit()
        self.assertEqual(self.events(),[('parent','INSERT')])

    def test_fts_writes_are_not_intercepted_or_treated_as_covered(self):
        self.db.execute("INSERT INTO lexical_fts(rowid,text) VALUES (999,'synthetic')")
        self.assertEqual(self.events(),[]);self.assertTrue(self.plan.audit(self.db)['ordinary_tracking_intact']);self.assertFalse(self.plan.audit(self.db)['safe_for_incremental_reads'])
