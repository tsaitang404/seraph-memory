"""Read-only old HTTP queue gate; never pretends archived rows are resumed jobs."""
from collections import Counter
from pathlib import Path
import sqlite3
from .core import fail

STATES=('pending','processing','done','failed')


def summarize_rows(rows):
    if not isinstance(rows,list):fail('IMPORT_QUEUE_FORMAT','Legacy queue must be an explicit list.')
    if len(rows)>100000:fail('IMPORT_QUEUE_TOO_LARGE','Legacy queue audit exceeds the bounded row limit.')
    counts=Counter();max_failures=0
    for row in rows:
        if (not isinstance(row,dict) or row.get('status') not in STATES or
                type(row.get('retries')) is not int or row['retries']<0):
            fail('IMPORT_QUEUE_FORMAT','Legacy queue state or recorded failure count needs review.')
        counts[row['status']]+=1;max_failures=max(max_failures,row['retries'])
    return {'rows':len(rows),'states':{state:counts[state] for state in STATES},
            'drained':all(row['status']=='done' for row in rows),
            'max_recorded_failures':max_failures,'retry_limit_inferred':False,
            'history_imported_as_jobs':False,'coverage':'this_local_snapshot_only',
            'ready_for_cutover':False}


def inspect_connection(db,tables=None):
    tables=({row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables is None else tables)
    if not {'facts','entities'}<=tables:fail('IMPORT_FORMAT','Source is not a supported legacy memory database.')
    if 'pending_extractions' not in tables:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_extractions'").fetchone():
            fail('IMPORT_QUEUE_FORMAT','Legacy queue is not a supported table.')
        return dict(summarize_rows([]),table_present=False)
    columns={row[1] for row in db.execute('PRAGMA table_info(pending_extractions)')}
    if not {'status','retries'}<=columns:fail('IMPORT_QUEUE_FORMAT','Legacy queue schema needs review.')
    rows=[{'status':row[0],'retries':row[1]} for row in db.execute('SELECT status,retries FROM pending_extractions LIMIT 100001')]
    return dict(summarize_rows(rows),table_present=True)


def require_drained(report):
    if not report['drained']:
        fail('IMPORT_QUEUE_NOT_DRAINED','Legacy queue contains pending, processing or failed work. '
             'This importer cannot resume it; drain or explicitly resolve it before taking the final snapshot. '
             'No task was retried and no target data was changed.')


def read_queue_audit(path):
    path=Path(path).absolute()
    if not path.is_file() or path.is_symlink():fail('IMPORT_QUEUE_SOURCE','Use an explicit existing regular snapshot.')
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        return inspect_connection(db)
    finally:db.rollback();db.close()
