"""Scoped operational totals for the shared Web and read-only MCP snapshot."""
from collections import Counter
from math import ceil

from .core import PlatformError, _authority, fail

MAX_EVENTS = 25_000
MAX_GROUPS = 30

# Each query aliases its principal and scope as `e`. The caller supplies these
# parameters after the outer snapshot has checked the current instance scope.
VISIBLE = 'e.scope_id=:scope AND (:admin OR e.principal_id=:principal)'
IN_PERIOD = 'e.at>=:start AND e.at<:end'
UNSTOPPED = '''NOT EXISTS (SELECT 1 FROM forgetting_source_blocks b
    WHERE b.scope_id={version}.scope_id AND b.source_id={version}.source_id
    AND b.source_revision={version}.source_revision)'''


def _rows(store, sql, params):
    rows = store.db.execute(sql + ' LIMIT :limit', params).fetchall()
    if len(rows) > MAX_EVENTS:
        fail('LIMIT_EXCEEDED', 'Narrow the period for this operational metric.')
    return rows


def _rate(errors, total):
    return {'numerator': errors, 'denominator': total, 'value': errors / total if total else None}


def _latency(milliseconds):
    values = sorted(value for value in milliseconds if value is not None)
    count = len(values)
    return {'samples': count, 'p50_ms': values[ceil(count * .5) - 1] if count else None,
            'p95_ms': values[ceil(count * .95) - 1] if count else None}


def _native(store, params):
    return _rows(store, f'''SELECT e.principal_id,e.instance_id,e.tool,e.failure_class,e.elapsed_ms,
            e.skill_name,e.skill_revision,e.skill_file_kind
        FROM operations_mcp_events e LEFT JOIN agent_skill_versions v
          ON v.scope_id=e.scope_id AND v.name=e.skill_name AND v.revision=e.skill_revision
        WHERE {VISIBLE} AND {IN_PERIOD}
          AND (:instance IS NULL OR e.instance_id=:instance)
          AND (e.skill_name IS NULL OR (v.name IS NOT NULL AND {UNSTOPPED.format(version='v')}))''', params)


def _gateway(store, params):
    if params['instance'] is not None:
        return None
    rows = _rows(store, f'''SELECT CASE WHEN a.issued_at<:end THEN 1 ELSE 0 END AS issued,
          CASE WHEN r.recorded_at<:end THEN r.outcome END AS outcome,
          CASE WHEN r.recorded_at<:end AND a.issued_at>=0 AND r.recorded_at>=a.issued_at
               AND r.outcome IN ('success','tool_error')
               THEN CAST(round((r.recorded_at-a.issued_at)*1000) AS INTEGER) END AS elapsed_ms
        FROM gateway_calls e LEFT JOIN gateway_call_attempts a ON a.call_id=e.id
          LEFT JOIN gateway_call_results r ON r.call_id=e.id
        WHERE {VISIBLE} AND e.created_at>=:start AND e.created_at<:end''', params)
    if not rows:
        return None
    counts = Counter(row['outcome'] for row in rows)
    return {'requests': len(rows), 'issued': sum(row['issued'] for row in rows),
            'successes': counts['success'], 'tool_errors': counts['tool_error'],
            'unknown': counts['unknown'], 'pending': counts[None],
            'not_sent': counts['not_sent'], 'cancelled': counts['cancelled'],
            'error_rate': _rate(counts['tool_error'], counts['tool_error'] + counts['success']),
            'latency': _latency(row['elapsed_ms'] for row in rows)}


def _skills(store, params, native):
    outcomes = [] if params['instance'] is not None else _rows(store, f'''SELECT e.name,e.revision,e.outcome
        FROM operations_skill_outcomes e JOIN agent_skill_versions v
          ON v.scope_id=e.scope_id AND v.name=e.name AND v.revision=e.revision
        WHERE {VISIBLE} AND {IN_PERIOD} AND {UNSTOPPED.format(version='v')}''', params)
    delivered = Counter((row['skill_name'], row['skill_revision'], row['skill_file_kind'])
                        for row in native if row['skill_name'] is not None)
    reported = Counter((row['name'], row['revision'], row['outcome']) for row in outcomes)
    groups = sorted({(name, rev) for name, rev, _ in delivered.keys() | reported.keys()})
    return {
        'deliveries': {'instructions': sum(n for (*_, kind), n in delivered.items() if kind == 'instructions'),
                       'attachments': sum(n for (*_, kind), n in delivered.items() if kind == 'attachment')}
                      if native else None,
        'reported_outcomes': ({status: sum(n for (*_, outcome), n in reported.items() if outcome == status)
                               for status in ('succeeded','failed','unknown')} if outcomes else None),
        'version_count': len(groups),
        'versions': [{'name': name, 'revision': rev,
                      'instructions': delivered[(name, rev, 'instructions')] if native else None,
                      'attachments': delivered[(name, rev, 'attachment')] if native else None,
                      'reports': sum(reported[(name, rev, key)] for key in ('succeeded','failed','unknown'))
                                 if outcomes else None}
                     for name, rev in groups[:MAX_GROUPS]],
    }


def _contributions(store, params):
    if params['instance'] is not None:
        return None
    memory = dict(store.db.execute(f'''SELECT e.kind,count(*) FROM operations_memory_contributions e
        WHERE {VISIBLE} AND {IN_PERIOD} AND {UNSTOPPED.format(version='e')} GROUP BY e.kind''', params))
    releases = store.db.execute(f'''SELECT count(*) FROM agent_skill_versions e
        WHERE {VISIBLE} AND e.created_at>=:start AND e.created_at<:end AND {UNSTOPPED.format(version='e')}''', params).fetchone()[0]
    proposals = store.db.execute(f'''SELECT count(*) FROM agent_skill_proposals e
        JOIN agent_skill_versions v ON v.scope_id=e.scope_id AND v.name=e.name AND v.revision=e.base_revision
        JOIN agent_skills s ON s.scope_id=e.scope_id AND s.name=e.name
        JOIN plugin_documents d ON d.scope_id=e.scope_id AND d.id=s.document_id
        LEFT JOIN agent_skill_versions t ON t.scope_id=e.scope_id AND t.name=e.name AND t.revision=e.target_revision
        WHERE {VISIBLE} AND e.created_at>=:start AND e.created_at<:end
          AND {UNSTOPPED.format(version='v')} AND {UNSTOPPED.format(version='t')}
          AND NOT EXISTS (SELECT 1 FROM forgetting_source_blocks b WHERE b.scope_id=e.scope_id
                          AND b.source_id=d.source_id AND b.source_revision=e.source_revision)''', params).fetchone()[0]
    feedback = store.db.execute(f'''SELECT count(*) FROM agent_skill_feedback e JOIN agent_skill_versions v
        ON v.scope_id=e.scope_id AND v.name=e.name AND v.revision=e.revision
        WHERE {VISIBLE} AND e.created_at>=:start AND e.created_at<:end AND {UNSTOPPED.format(version='v')}''', params).fetchone()[0]
    return {'memory_saved': memory.get('save', 0) if memory else None,
            'memory_updated': memory.get('update', 0) if memory else None,
            'skill_releases': releases, 'skill_proposals': proposals, 'skill_feedback': feedback}


def _native_metrics(rows):
    if not rows:
        return None, None
    tools = Counter(row['tool'] for row in rows)
    failures = Counter((row['tool'], row['failure_class']) for row in rows if row['failure_class'] is not None)
    error_count = failures.total()
    ranked = sorted(failures.items(), key=lambda entry: (-entry[1], entry[0]))
    repeated = [(key, count) for key, count in ranked if count > 1]
    recurrence = {'recurrence_rate': _rate(sum(n - 1 for _, n in repeated), error_count),
                  'candidate_count': len(repeated),
                  'candidates': [{'tool': tool, 'failure_class': category, 'occurrences': count}
                                 for (tool, category), count in repeated[:MAX_GROUPS]]}
    return {'calls': len(rows), 'actors': len({row['principal_id'] for row in rows}),
            'unattributed_calls': sum(row['instance_id'] is None for row in rows),
            'error_rate': _rate(error_count, len(rows)), 'latency': _latency(row['elapsed_ms'] for row in rows),
            'tools': [{'tool': tool, 'calls': count} for tool, count in sorted(tools.items(),
                          key=lambda entry: (-entry[1], entry[0]))[:MAX_GROUPS]],
            'tool_count': len(tools)}, recurrence


def snapshot(store, session, scope, *, admin, instance_id, start, end):
    ceiling = _authority.get()
    scope_totals = admin and (ceiling is None or 'admin' in ceiling[1])
    params = {'scope': scope, 'admin': scope_totals, 'principal': session.principal_id, 'instance': instance_id,
              'start': 0 if start is None else start, 'end': 1e12 if end is None else end, 'limit': MAX_EVENTS + 1}
    unavailable = []

    def bounded(metric, name, *args):
        try:
            return metric(store, params, *args)
        except PlatformError as exc:
            if exc.code != 'LIMIT_EXCEEDED':
                raise
            unavailable.append(name)
            return None

    native_rows = bounded(_native, 'native_mcp')
    native, experience = _native_metrics(native_rows) if native_rows is not None else (None, None)
    skills = bounded(_skills, 'skills', native_rows or [])
    gateway = bounded(_gateway, 'gateway_mcp')
    return {'native_mcp': native, 'gateway_mcp': gateway, 'skills': skills,
            'contributions': _contributions(store, params), 'experience': experience,
            'unavailable': unavailable}
