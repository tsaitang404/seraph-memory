"""Validate extraction history storage without silently repairing it."""
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import sqlite3

from .core import fail


@lru_cache(maxsize=1)
def expected_objects():
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE jobs(id,scope_id,kind,state,attempts,created_at,updated_at,error_code)')
        db.execute('CREATE TABLE read_mutation_events(table_name,operation)')
        db.executescript(Path(__file__).with_name('migration_v101.sql').read_text())
        return dict(db.execute("""SELECT name,sql FROM sqlite_master
            WHERE tbl_name='extraction_job_events'
               OR name IN ('extraction_job_event_insert','extraction_job_event_transition')"""))


def verify_schema(store):
    actual = dict(store.db.execute("""SELECT name,sql FROM sqlite_master
        WHERE tbl_name='extraction_job_events'
           OR name IN ('extraction_job_event_insert','extraction_job_event_transition')"""))
    if actual != expected_objects():
        fail('SCHEMA_VERSION', 'Extraction event storage is missing or incompatible.')
