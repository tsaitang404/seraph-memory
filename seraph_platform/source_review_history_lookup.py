"""Exact versioned history lookup; never install or repair from a read call."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail
NAME='evidence_source_review_history_events'
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.execute('CREATE TABLE outbox(scope_id,aggregate_id,sequence,operation_id,aggregate_type,event_type)')
  db.executescript(Path(__file__).with_name('migration_v93.sql').read_text())
  return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='index'"))
def verify_schema(store):
 actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE name=?',(NAME,)))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Native source-review history lookup is missing or incompatible.')
