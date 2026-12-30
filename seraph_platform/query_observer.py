"""Host-only metadata recording after successful first-page tool retrieval.

The native retrieval method and reader connections stay read-only. This optional
service effect is separate from caller write authority: it accepts only validated
result IDs, never query text, caller labels, bodies or an inferred instance.
"""
import logging
import sqlite3

from .core import PlatformError, Session, encode, fail, identifier

# Historical observations remain immutable. Bound tool ingestion per UTC day
# rather than disabling a host forever when its lifetime total reaches a cap.
# This bounds ingestion rate; it is not an automatic retention/deletion policy.
MAX_TOOL_RUNS_PER_SCOPE = 10_000
UTC_DAY_SECONDS = 86_400


def record_result(service, credential, scope, *, layer, k, items):
    store = service.store
    try:
        with store.transaction():
            service._recheck_credential(credential)
            store._authorize(Session(credential.principal_id), scope, 'read')
            # A maintenance barrier freezes telemetry too. This host effect does
            # not borrow a caller's write grant or bypass a frozen scope.
            if service.maintenance._read(scope)['frozen']:
                return False
            now = store.clock()
            day_start = (now // UTC_DAY_SECONDS) * UTC_DAY_SECONDS
            # Reuse the (scope,created_at,id) index, restrict to this UTC day,
            # and stop counting at the budget. Never return the scope-wide
            # quota state to a caller who may not see other principals' runs.
            count = store.db.execute('''SELECT COUNT(*) FROM (
                SELECT 1 FROM recall_observation_runs WHERE scope_id=? AND origin='tool'
                AND created_at>=? AND created_at<? LIMIT ?)''',
                (scope, day_start, day_start+UTC_DAY_SECONDS, MAX_TOOL_RUNS_PER_SCOPE)).fetchone()[0]
            if count >= MAX_TOOL_RUNS_PER_SCOPE:
                fail('LIMIT_EXCEEDED', 'Daily query observation capacity reached.')
            ids = list(dict.fromkeys(item['assertion_id'] for item in items))
            # The response was produced before this write transaction. Recheck
            # the whole result set against current caller-visible evidence; a
            # revoked/mixed item must not be persisted as a partial sample.
            if ids:
                from .recall_observations import _cohort
                visible = _cohort(store, Session(credential.principal_id), scope, None)
                if not set(ids) <= visible:
                    fail('OBSERVATION_INVISIBLE', 'Query result visibility changed.')
            key = identifier()
            store.db.execute('''INSERT INTO recall_observation_runs
                (id,scope_id,principal_id,instance_id,kind,dataset_version,manifest_digest,
                 k,layer,created_at,operation_id,origin)
                VALUES (?,?,?,NULL,'online',NULL,NULL,?,?,?,?,'tool')''',
                (key, scope, credential.principal_id, k, layer, now, 'tool:'+key))
            store.db.execute('INSERT INTO recall_observation_samples VALUES (?,?,0,NULL,?)',
                             (key, scope, encode(ids)))
        return True
    except (PlatformError, sqlite3.Error) as error:
        # A failed observer cannot change a completed native search into a
        # failed query. Log only an error class; never arguments or result text.
        code = error.code if isinstance(error, PlatformError) else type(error).__name__
        logging.getLogger(__name__).warning('Query observation not recorded (%s)', code)
        return False
