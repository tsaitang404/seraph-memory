"""Bounded immutable ancestry retention contract for private identity mutations."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import PlatformError,fail,digest
from .evidence_inheritance import _Reader,MAX_ROOTS

EVIDENCE_IDENTITY_TABLES=frozenset(('evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals'))

@lru_cache(maxsize=1)
def _schema():
 # Migration67 creates only these three tables and their own guards. SQLite
 # permits forward FK references here; no data or production connection is used.
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v67.sql').read_text())
  return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL"))


def evidence_identity_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect inheritance in an authorized snapshot.')
 expected=_schema();actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))
 schema_ok=all(actual.get(k)==v for k,v in expected.items())
 reasons=[];count=0;complete=schema_ok
 if not schema_ok:reasons.append('EVIDENCE_IDENTITY_SCHEMA_UNREVIEWED')
 else:
  reader=_Reader(store,scope)
  try:
   rows=store.db.execute('SELECT contribution_id FROM evidence_identity_derivations WHERE scope_id=? ORDER BY contribution_id LIMIT ?',(scope,MAX_ROOTS+1)).fetchall()
   if len(rows)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Inheritance history exceeds the complete scope budget.')
   for row in rows:reader.state(row[0])
   for table in ('evidence_identity_roots','evidence_identity_seals'):
    if store.db.execute('SELECT 1 FROM '+table+' r LEFT JOIN evidence_identity_derivations h ON h.contribution_id=r.contribution_id AND h.scope_id=r.scope_id WHERE r.scope_id=? AND h.contribution_id IS NULL LIMIT 1',(scope,)).fetchone():
     fail('EVIDENCE_INHERITANCE_INTEGRITY','Inheritance history contains an orphaned row.')
   count=len(rows)
  except PlatformError as error:reasons.append(error.code);complete=False
 return dict(schema='seraph.evidence-identity-retention/1',supported=not reasons,complete=complete,reason_codes=sorted(set(reasons)),
  policy_fingerprint=digest(expected),validated_derivations=count if complete else None,history_rewritten=False)
