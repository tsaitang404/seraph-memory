"""Exact append-only pending-evidence schema; no implicit evidence adoption."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail
TABLE='coalescence_evidence_extensions'
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v89.sql').read_text());return dict(db.execute('SELECT name,sql FROM sqlite_master'))
def verify_schema(store):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='coalescence_evidence_extensions'"))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Pending coalescence evidence schema is missing or incompatible.')
