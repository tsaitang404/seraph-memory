"""Exact scanner schema/index pin; no dynamic installation or repair."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail
TABLE='evidence_append_scan_states'
INDEX='evidence_append_pending_events'
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.execute('CREATE TABLE outbox(scope_id,sequence,aggregate_id,aggregate_type,event_type)')
  db.executescript(Path(__file__).with_name('migration_v91.sql').read_text())
  return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='evidence_append_scan_states' OR name='evidence_append_pending_events'"))
def verify_schema(store):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='evidence_append_scan_states' OR name='evidence_append_pending_events'"))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Evidence append scanner schema or lookup is missing or incompatible.')
