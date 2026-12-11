from test_schema_fixture import POST_84_TABLES
"""Native startup-only parent rebuild with data checks and FK restoration."""
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
from test_schema_fixture import without_mapping_multiplicity_schema
import test_trilium_note_selection_storage as fixtures


class MappingMultiplicityMigrationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.store=self.h.store
  self.h.record()
 def historical(self):
  path=self.store.path.parent/'historical70-mapping.db'
  with closing(sqlite3.connect(path)) as db:
   self.store.db.backup(db);without_mapping_multiplicity_schema(db);db.execute("UPDATE platform_meta SET value='70' WHERE key='schema_version'");db.commit()
  return path
 def snapshot(self,path):
  with closing(sqlite3.connect(path)) as db:
   schema=list(db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name'))
   rows={table:list(db.execute('SELECT * FROM "'+table.replace('"','""')+'"')) for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}
   return schema,rows
 def trace_open(self,path,**kwargs):
  trace=[];migrate=PlatformStore._migrate_locked
  def traced(store):store.db.set_trace_callback(trace.append);return migrate(store)
  with patch.object(PlatformStore,'_migrate_locked',traced):
   with closing(PlatformStore(path,**kwargs)) as store:return trace,store.db.execute('PRAGMA foreign_keys').fetchone()[0]
 def test_nonempty70_upgrade_keeps_all_business_rows_grants_ids_and_inode(self):
  path=self.historical();before=self.snapshot(path);inode=path.stat().st_ino
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);assert_empty_alias_table(self,store);self.assertEqual(path.stat().st_ino,inode)
   after=self.snapshot(path)
   excluded={'scope_mutation_epochs','platform_meta','read_mutation_events','assertion_interpretations'}|ALIAS_TABLES|POST_84_TABLES|{'read_evidence_generation'}
   self.assertEqual(set(after[1])-set(before[1]),{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES|{'assertion_interpretations'})
   for table in POST_84_TABLES:self.assertEqual(after[1][table],[])
   self.assertEqual(after[1]['read_evidence_generation'],[(1,before[1]['read_evidence_generation'][0][1]+1)])  # Core86 invalidation
   self.assertEqual({k:v for k,v in before[1].items() if k not in excluded},{k:v for k,v in after[1].items() if k not in excluded})
   self.assertEqual(store.db.execute('PRAGMA foreign_keys').fetchone()[0],1);self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
   self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
   self.assertEqual(store.db.execute('SELECT count(*) FROM trilium_note_selection_revisions').fetchone()[0],1)
   for mapping in self.h.h.maps:self.assertFalse(TriliumSyncIdentity(store).get(self.h.session,self.h.scope,mapping_id=mapping)['resume_eligible'])
  stable=self.snapshot(path);trace,flag=self.trace_open(path)
  self.assertEqual(self.snapshot(path),stable);self.assertEqual(flag,1);self.assertNotIn('PRAGMA foreign_keys=OFF',trace)
 def test_partial71_failure_rolls_back_original_parent_schema_and_metadata(self):
  path=self.historical();before=self.snapshot(path);native=Path.read_text;trace=[];migrate=PlatformStore._migrate_locked
  def broken(p,*args,**kwargs):
   value=native(p,*args,**kwargs);return value+'\nCREATE TABLE incomplete_mapping_rebuild(' if p.name=='migration_v71.sql' else value
  def traced(store):store.db.set_trace_callback(trace.append);return migrate(store)
  with patch.object(Path,'read_text',broken),patch.object(PlatformStore,'_migrate_locked',traced),self.assertRaises(PlatformError):PlatformStore(path)
  self.assertIn('DROP TABLE trilium_sync_maps;',trace);self.assertIn('PRAGMA foreign_keys=ON',trace)
  self.assertEqual(self.snapshot(path),before)
 def test_changed_mapping_row_fails_independent_inventory_check(self):
  path=self.historical();before=self.snapshot(path);native=Path.read_text
  def broken(p,*args,**kwargs):
   value=native(p,*args,**kwargs);return value+'\nUPDATE trilium_sync_maps SET revision=revision+1;\n' if p.name=='migration_v71.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'MIGRATION_DATA_CHANGED');self.assertEqual(self.snapshot(path),before)
 def test_new_child_orphan_is_rejected_before_any_migration_commit(self):
  path=self.historical();before=self.snapshot(path);native=Path.read_text
  poison="\nINSERT INTO trilium_sync_baselines SELECT 'synthetic-orphan-map',revision,scope_id,document_json,remote_revision,manual_hash,principal_id,'synthetic-orphan-baseline',created_at FROM trilium_sync_baselines LIMIT 1;\n"
  def broken(p,*args,**kwargs):
   value=native(p,*args,**kwargs);return value+poison if p.name=='migration_v71.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'MIGRATION_FOREIGN_KEYS');self.assertEqual(self.snapshot(path),before)
 def test_preexisting_orphan_is_not_silently_repaired_or_migrated(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:db.execute("UPDATE trilium_sync_maps SET entity_id='synthetic-missing-entity' WHERE id=?",(self.h.h.maps[0],));db.commit()
  before=self.snapshot(path)
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'DATABASE_FOREIGN_KEYS');self.assertEqual(self.snapshot(path),before)
 def test_unknown_index_is_preserved_and_blocks_destructive_migration(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:db.execute('CREATE INDEX external_mapping_index ON trilium_sync_maps(note_id)');db.commit()
  before=self.snapshot(path)
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'TRILIUM_MAPPING_SCHEMA_UNREVIEWED');self.assertEqual(self.snapshot(path),before)
 def test_dependent_on_removed_entity_key_blocks_before_rebuild(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:
   db.execute('CREATE TABLE extra_entity_mapping_refs(scope_ref TEXT,instance_ref TEXT,entity_ref TEXT,FOREIGN KEY(scope_ref,instance_ref,entity_ref) REFERENCES trilium_sync_maps(scope_id,instance_id,entity_id))')
   db.execute('INSERT INTO extra_entity_mapping_refs SELECT scope_id,instance_id,entity_id FROM trilium_sync_maps LIMIT 1');db.commit()
   self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
  before=self.snapshot(path)
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'TRILIUM_MAPPING_SCHEMA_UNREVIEWED');self.assertEqual(self.snapshot(path),before)
 def test_safe_composite_id_scope_dependent_is_preserved(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:
   db.execute('CREATE TABLE extra_safe_mapping_refs(mapping_ref TEXT,scope_ref TEXT,FOREIGN KEY(mapping_ref,scope_ref) REFERENCES trilium_sync_maps(id,scope_id))')
   db.execute('INSERT INTO extra_safe_mapping_refs SELECT id,scope_id FROM trilium_sync_maps LIMIT 1');db.commit();before=list(db.execute('SELECT * FROM extra_safe_mapping_refs'))
  with closing(PlatformStore(path)) as store:
   self.assertEqual([tuple(row) for row in store.db.execute('SELECT * FROM extra_safe_mapping_refs')],before)
   self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertEqual(store.db.execute('PRAGMA foreign_keys').fetchone()[0],1)
 def test_stale_startup_hint_cannot_rebuild_with_foreign_keys_enabled(self):
  path=self.historical();before=self.snapshot(path)
  with patch('seraph_platform.trilium_mapping_schema.rebuild_hint',return_value=False),self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'MIGRATION_RESTART_REQUIRED');self.assertEqual(self.snapshot(path),before)
 def test_duplicate_entity_is_allowed_but_note_identity_and_foreign_keys_are_enforced(self):
  db=self.store.db;first,second=db.execute('SELECT id,entity_id,note_id FROM trilium_sync_maps ORDER BY id').fetchall()
  with self.store.transaction():db.execute('UPDATE trilium_sync_maps SET entity_id=? WHERE id=?',(first['entity_id'],second['id']))
  with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():db.execute('UPDATE trilium_sync_maps SET note_id=? WHERE id=?',(first['note_id'],second['id']))
  with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():db.execute("UPDATE trilium_sync_maps SET entity_id='synthetic-missing-entity' WHERE id=?",(first['id'],))
  self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0],1);self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
 def test_missing_target_index_on_current71_is_not_repaired_on_startup(self):
  path=self.store.path.parent/'damaged71-mapping-index.db'
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);db.execute('DROP INDEX trilium_sync_map_entities');db.commit()
  before=self.snapshot(path)
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(self.snapshot(path),before)
 def test_independent_contract_rejects_weakened_migration_even_with_cold_cache(self):
  from seraph_platform.trilium_mapping_schema import target_schema
  native=Path.read_text
  for fault in ('missing_guard','missing_note_identity'):
   with self.subTest(fault=fault):
    path=self.historical();before=self.snapshot(path)
    def broken(p,*args,**kwargs):
     value=native(p,*args,**kwargs)
     if p.name!='migration_v71.sql':return value
     return value+'\nDROP TRIGGER trilium_identity_review_confirmation_insert;\n' if fault=='missing_guard' else value.replace('UNIQUE(scope_id,instance_id,note_id), ','')
    target_schema.cache_clear()
    try:
     with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError) as error:PlatformStore(path)
     self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(self.snapshot(path),before)
    finally:target_schema.cache_clear()
