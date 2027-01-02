"""Record allowlisted metadata at the authenticated native MCP boundary."""
from contextlib import closing
from contextvars import ContextVar
from functools import lru_cache
import logging
from pathlib import Path
import sqlite3
from time import monotonic_ns

from .core import PlatformError, Session, fail, identifier, request_authority
from .source_blocks import blocked

TABLES = ('operations_mcp_events', 'operations_skill_outcomes', 'operations_memory_contributions')
MAX_CALLS_PER_SCOPE_DAY = 10_000
DAY = 86_400
SKILL_READS = frozenset({'get_skill', 'agent_skill_get', 'agent_skill_version_get'})
_skill_delivery: ContextVar[list[tuple[str, int, str]] | None] = ContextVar(
    'operational_skill_delivery', default=None)

ERROR_CLASSES = {
    'INPUT_INVALID': 'invalid_input', 'NOT_FOUND': 'unavailable',
    'REVISION_CONFLICT': 'conflict', 'OPERATION_REUSED': 'conflict',
    'LIMIT_EXCEEDED': 'capacity', 'SCOPE_FROZEN': 'maintenance',
    'MODEL_UNAVAILABLE': 'dependency', 'AGENT_SKILL_INTEGRITY': 'integrity',
    'INTERNAL': 'internal',
}


def _objects(db):
    return dict(db.execute('SELECT name,sql FROM sqlite_master WHERE tbl_name IN (?,?,?)', TABLES))


@lru_cache(maxsize=1)
def expected_schema_objects():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(Path(__file__).with_name('migration_v105.sql').read_text())
        return _objects(db)


def verify_schema(store):
    if _objects(store.db) != expected_schema_objects():
        fail('SCHEMA_VERSION', 'Operational observation storage is missing or incompatible.')


def note_skill_delivery(name, revision, instructions):
    captured = _skill_delivery.get()
    if captured is not None:
        captured.append((name, revision, 'instructions' if instructions else 'attachment'))


def observe_native_call(service, credential, tool, arguments, invoke):
    if not service.record_operational_observations or tool == 'observability_snapshot':
        return invoke()
    scope = next(iter(credential.scope_ids)) if tool == 'get_skill' else arguments.get('scope_id')
    if not isinstance(scope, str) or scope not in credential.scope_ids:
        return invoke()
    delivery = [] if tool in SKILL_READS else None
    token = _skill_delivery.set(delivery)
    started = monotonic_ns()
    failure = None
    succeeded = False
    try:
        result = invoke()
        succeeded = True
        return result
    except PlatformError as exc:
        if exc.code not in {'ACCESS_DENIED', 'FORBIDDEN', 'INSUFFICIENT_SCOPE', 'UNAUTHENTICATED'}:
            failure = ERROR_CLASSES.get(exc.code, 'tool_error')
        raise
    except Exception:
        failure = 'internal'
        raise
    finally:
        elapsed_ms = (monotonic_ns() - started) // 1_000_000
        _skill_delivery.reset(token)
        if succeeded or failure is not None:
            try:
                _record(service, credential, scope, tool, failure, elapsed_ms,
                        delivery[0] if succeeded and delivery else None)
            except Exception as exc:
                # Recording must preserve the original response or tool exception.
                logging.getLogger(__name__).debug('Operational observation skipped (%s)', type(exc).__name__)


def _record(service, credential, scope, tool, failure, elapsed_ms, delivery):
    from .tool_authority import REVIEWED
    requirement = REVIEWED.get(tool)
    if requirement is None or not credential.admits_native_tool(tool):
        return
    store = service.store
    session = Session(credential.principal_id)
    with store.transaction(), request_authority(credential.scope_ids, credential.permissions):
        service._recheck_credential(credential)
        if credential.binding_id is not None:
            from .instance_credentials import TOOLS
            if tool not in TOOLS:
                return
        for permission in set(requirement.permissions) | {'read'}:
            store._authorize(session, scope, permission)
        if requirement.admin:
            store._admin(session)
        if service.maintenance._read(scope)['frozen']:
            return
        instance = credential.instance_id if credential.binding_id is not None else None
        if instance is not None and not store.db.execute('''SELECT 1 FROM hermes_instances
            WHERE scope_id=? AND id=? AND principal_id=?''', (scope, instance, session.principal_id)).fetchone():
            return
        if delivery is not None:
            row = store.db.execute('''SELECT source_id,source_revision FROM agent_skill_versions
                WHERE scope_id=? AND name=? AND revision=?''', (scope, *delivery[:2])).fetchone()
            if row is None or blocked(store, scope, *row):
                return
        now = store.clock()
        day_start = (now // DAY) * DAY
        count = store.db.execute('''SELECT count(*) FROM (SELECT 1 FROM operations_mcp_events
            WHERE scope_id=? AND at>=? AND at<? LIMIT ?)''',
            (scope, day_start, day_start + DAY, MAX_CALLS_PER_SCOPE_DAY)).fetchone()[0]
        if count >= MAX_CALLS_PER_SCOPE_DAY:
            logging.getLogger(__name__).warning('Operational observation daily limit reached')
            return
        store.db.execute('INSERT INTO operations_mcp_events VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (identifier(), scope, session.principal_id, instance, tool, failure, elapsed_ms, now,
             *(delivery or (None, None, None))))
