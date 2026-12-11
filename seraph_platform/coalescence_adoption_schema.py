"""Exact additive routing registry schema, with immutable membership."""
import sqlite3
from contextlib import closing
from pathlib import Path
from functools import lru_cache
from .core import fail
TABLES=('coalescence_adoptions','coalescence_adoption_members')
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v87.sql').read_text())
  return dict(db.execute('SELECT name,sql FROM sqlite_master'))
def verify_schema(store):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN ('coalescence_adoptions','coalescence_adoption_members')"))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Coalescence adoption registry is missing or incompatible.')
