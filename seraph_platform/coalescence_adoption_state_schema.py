"""Exact immutable adoption-lifecycle schema; no dynamic installation."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail
TABLES=('coalescence_adoption_states','coalescence_adoption_state_heads')
@lru_cache(maxsize=1)
def expected_objects():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v88.sql').read_text());return dict(db.execute('SELECT name,sql FROM sqlite_master'))
def verify_schema(store):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN ('coalescence_adoption_states','coalescence_adoption_state_heads')"))
 if actual!=expected_objects():fail('SCHEMA_VERSION','Adoption lifecycle schema is missing or incompatible.')
