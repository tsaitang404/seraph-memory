"""Versioned lookup indexes never replace exact append receipt validation."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail
NAMES=('coalescence_extension_application_events','coalescence_extension_application_receipts')
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript('CREATE TABLE outbox(scope_id,aggregate_id,aggregate_revision,sequence,operation_id,aggregate_type,event_type); CREATE TABLE operations(workspace_id,operation_id,principal_id,result_json);')
  db.executescript(Path(__file__).with_name('migration_v90.sql').read_text())
  return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='index'"))
def verify_schema(store):
 actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE name IN (?,?)',NAMES))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Native evidence-append lookup indexes are missing or incompatible.')
