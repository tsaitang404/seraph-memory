"""Fail closed when metadata-only recall observation storage changes."""
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import sqlite3

from .core import fail

TABLES = ('recall_observation_runs', 'recall_observation_samples', 'recall_observation_feedback')


@lru_cache(maxsize=1)
def expected_objects():
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE read_mutation_events(table_name,operation)')
        db.executescript(Path(__file__).with_name('migration_v102.sql').read_text())
        return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN (?,?,?)", TABLES))


def verify_schema(store):
    actual = dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN (?,?,?)", TABLES))
    if actual != expected_objects():
        fail('SCHEMA_VERSION', 'Recall observation storage is missing or incompatible.')
