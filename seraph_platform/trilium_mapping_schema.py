"""Pinned parent-table rebuild, confined to primary-store initialization.

No schema repair or FK relaxation is available to application read/write tools.
"""
import hashlib
import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail

TRIGGERS=frozenset(('read_mutation_track_trilium_sync_maps_insert','read_mutation_track_trilium_sync_maps_update',
 'read_mutation_track_trilium_sync_maps_delete','trilium_identity_review_insert','trilium_identity_review_attempt_insert',
 'trilium_identity_review_confirmation_insert','trilium_note_selection_context'))


def rebuild_hint(db):
 """Optimization only. The locked migration independently verifies all inputs."""
 tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
 if not tables:return True
 if 'platform_meta' not in tables:return False
 row=db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
 return bool(row and row[0] in {str(i) for i in range(1,71)})


def _related(db):
 rows=db.execute('''SELECT name,sql FROM sqlite_master WHERE name='trilium_sync_maps' OR tbl_name='trilium_sync_maps'
  OR (type IN ('trigger','view') AND instr(lower(sql),'trilium_sync_maps')>0)''').fetchall()
 from .scope_mutation_tracking import without_owned_hooks
 return {name:(sql.replace('CREATE TABLE "trilium_sync_maps"','CREATE TABLE trilium_sync_maps',1) if sql and name=='trilium_sync_maps' else sql) for name,sql in without_owned_hooks(rows).items()}


def _empty_predecessor():
 directory=Path(__file__).parent
 db=sqlite3.connect(':memory:')
 try:
  # ALTER TABLE validates unrelated schema references too; build the complete
  # trusted empty predecessor rather than weakening that validation.
  db.executescript((directory/'schema.sql').read_text())
  for version in range(2,71):db.executescript((directory/f'migration_v{version}.sql').read_text())
  return db
 except BaseException:db.close();raise


@lru_cache(maxsize=1)
def predecessor_schema():
 with closing(_empty_predecessor()) as db:return _related(db)


@lru_cache(maxsize=1)
def target_schema():
 with closing(_empty_predecessor()) as db:
  # Independent target contract: do not certify migration71 by executing that
  # same file again. Exactly one old constraint changes; all seven established
  # dependent guards must retain their original definitions.
  old=_related(db);table=old['trilium_sync_maps']
  if table.count('UNIQUE(scope_id,instance_id,entity_id), ')!=1:fail('SCHEMA_VERSION','Unexpected predecessor mapping identity contract.')
  for name in sorted(TRIGGERS):db.execute('DROP TRIGGER "'+name+'"')
  db.execute(table.replace('CREATE TABLE trilium_sync_maps','CREATE TABLE trilium_sync_maps_candidate',1).replace('UNIQUE(scope_id,instance_id,entity_id), ','',1))
  db.execute('DROP TABLE trilium_sync_maps')
  db.execute('ALTER TABLE trilium_sync_maps_candidate RENAME TO trilium_sync_maps')
  db.execute('CREATE INDEX trilium_sync_map_entities ON trilium_sync_maps(scope_id,instance_id,entity_id)')
  for name in sorted(TRIGGERS):db.execute(old[name])
  return _related(db)


def inventory(db):
 if db.execute('''SELECT 1 FROM trilium_sync_maps WHERE
  length(CAST(id AS BLOB))+length(CAST(scope_id AS BLOB))+length(CAST(batch_id AS BLOB))+
  length(CAST(instance_id AS BLOB))+length(CAST(entity_id AS BLOB))+length(CAST(note_id AS BLOB))>20000 LIMIT 1''').fetchone():
  fail('TRILIUM_MAPPING_SCHEMA_UNREVIEWED','Mapping identity exceeds the native metadata contract.')
 fingerprint=hashlib.sha256();count=0
 for row in db.execute('SELECT id,scope_id,batch_id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps ORDER BY id'):
  if any(not isinstance(value,str) or not value for value in row[:6]) or type(row[6]) is not int or row[6]<1:
   fail('TRILIUM_MAPPING_SCHEMA_UNREVIEWED','Mapping metadata requires an explicit format review.')
  raw=json.dumps(list(row),ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
  fingerprint.update(len(raw).to_bytes(8,'big'));fingerprint.update(raw);count+=1
 return count,fingerprint.hexdigest()


def _verify_parent_keys(db,code):
 tables=db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 513").fetchall()
 if len(tables)>512:fail(code,'Mapping dependency schema exceeds its complete table budget.')
 preserved={frozenset(('id',)),frozenset(('id','scope_id')),frozenset(('scope_id','instance_id','note_id'))}
 for table, in tables:
  groups={}
  for row in db.execute('PRAGMA foreign_key_list("'+table.replace('"','""')+'")'):
   if row[2].casefold()=='trilium_sync_maps':groups.setdefault(row[0],[]).append(row)
  for group in groups.values():
   group.sort(key=lambda row:row[1]);columns=[row[4].casefold() if row[4] is not None else 'id' for row in group]
   if len(set(columns))!=len(columns) or frozenset(columns) not in preserved:
    fail(code,'A mapping dependent requires a parent key removed by this migration; explicit review is required.')


def preflight(store):
 if not store.db.in_transaction or store.db.execute('PRAGMA foreign_keys').fetchone()[0]!=0:
  fail('MIGRATION_RESTART_REQUIRED','The mapping rebuild requires a controlled startup transaction.')
 if _related(store.db)!=predecessor_schema():fail('TRILIUM_MAPPING_SCHEMA_UNREVIEWED','Existing mapping schema or dependents differ from the audited migration.')
 if store.db.execute("SELECT 1 FROM sqlite_master WHERE name='trilium_sync_maps_candidate'").fetchone():
  fail('TRILIUM_MAPPING_SCHEMA_UNREVIEWED','A competing mapping rebuild object already exists.')
 _verify_parent_keys(store.db,'TRILIUM_MAPPING_SCHEMA_UNREVIEWED')
 return inventory(store.db)


def verify_target(store):
 if _related(store.db)!=target_schema():fail('SCHEMA_VERSION','Mapping multiplicity schema or dependent guards are missing or incompatible.')
 _verify_parent_keys(store.db,'SCHEMA_VERSION')


def verify_inventory(store,expected):
 if inventory(store.db)!=expected:fail('MIGRATION_DATA_CHANGED','Mapping rows changed during the schema-only rebuild.')
