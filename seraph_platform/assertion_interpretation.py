"""Revision-bound endpoint meaning; no identity mutation or evidence authority.

Capture is an internal transaction primitive, deliberately absent from tools.
Readers return retained IDs literally, never resolve a retained ID again.
"""
import json
from .core import fail, digest, revision, text
from .entity_redirects import EntityRedirects
from .entity_split_support import _unique_pairs


class AssertionInterpretation:
    def __init__(self, store):
        self.store = store

    def _body(self, scope, assertion_id, version):
        row = self.store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                                   (scope, assertion_id, revision(version))).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Knowledge revision is unavailable.')
        if len(row[0].encode()) > 800000:
            fail('INTERPRETATION_LIMIT', 'Knowledge revision exceeds the interpretation budget.')
        try:
            body = json.loads(row[0], object_pairs_hook=_unique_pairs)
            if type(body) is not dict:
                raise ValueError()
            return body
        except (ValueError, TypeError, RecursionError):
            fail('MAPPING_INTEGRITY', 'Knowledge revision is invalid.')

    def _read(self, session, scope, assertion_id, version, *, resolution_cache=None):
        self.store._authorize(session, scope, 'read')
        return self._interpret_in_snapshot(scope, assertion_id, version, resolution_cache=resolution_cache)

    def _interpret_in_snapshot(self, scope, assertion_id, version, *, resolution_cache=None):
        # Internal only: a read or write command has authorized this scope.
        # Shared by read annotation and write-side uniqueness, never a tool.
        if not self.store.db.in_transaction or self.store._transaction_token is None:
            fail('INTERPRETATION_CONTEXT', 'Use a managed authorized snapshot.')
        body = self._body(scope, assertion_id, version)
        fingerprint = digest(body)
        anchors = {r['field']: r for r in self.store.db.execute(
            'SELECT * FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=?',
            (scope, assertion_id, version))}
        result = {}
        cache = {} if resolution_cache is None else resolution_cache
        for field in ('subject_id', 'object_entity_id'):
            if field not in body:
                if field in anchors:
                    fail('MAPPING_INTEGRITY', 'Interpretation endpoint is absent from its revision.')
                continue
            stored = body[field]
            if not isinstance(stored, str):
                fail('MAPPING_INTEGRITY', 'Knowledge endpoint must be an entity ID.')
            anchor = anchors.get(field)
            if anchor:
                if anchor['body_fingerprint'] != fingerprint or anchor['stored_entity_id'] != stored:
                    fail('MAPPING_INTEGRITY', 'Interpretation no longer matches its immutable revision.')
                canonical = anchor['retained_entity_id']
            else:
                if stored not in cache:
                    cache[stored] = EntityRedirects(self.store)._resolve_in_snapshot(scope, stored)['canonical_id']
                canonical = cache[stored]
            result[field] = dict(stored_entity_id=stored, interpreted_entity_id=canonical,
                                 pinned=anchor is not None)
        return dict(assertion_id=assertion_id, assertion_revision=version,
                    body_fingerprint=fingerprint, endpoints=result,
                    grants_acceptance=False, grants_independent_support=False)

    def read(self, session, scope, *, assertion_id, assertion_revision):
        with self.store.transaction(read_only=True):
            record = self.store.get_assertion(session, scope, assertion_id, assertion_revision)
            if record.get('content_suppressed'):
                return dict(assertion_id=assertion_id, assertion_revision=record['revision'],
                            endpoints={}, content_suppressed=True)
            return self._read(session, scope, assertion_id, assertion_revision)

    def _capture_in_transaction(self, session, scope, *, assertion_id, assertion_revision,
                                expected_body_fingerprint, basis_digest, operation_id):
        if (not self.store.db.in_transaction or self.store._transaction_token is None
                or self.store.db.execute('PRAGMA query_only').fetchone()[0]):
            fail('INTERPRETATION_CONTEXT', 'Capture requires a managed write transaction.')
        self.store._admin(session)
        for permission in ('read', 'write', 'accept'):
            self.store._authorize(session, scope, permission)
        basis_digest = text(basis_digest, 'basis_digest', 128)
        operation_id = text(operation_id, 'operation_id')
        current = self._read(session, scope, assertion_id, assertion_revision)
        if current['body_fingerprint'] != expected_body_fingerprint:
            fail('REVISION_CONFLICT', 'Knowledge changed before interpretation capture.')
        # Capture every endpoint before identity mutation, including unchanged
        # endpoints, so later redirects cannot silently reinterpret this version.
        for field, endpoint in current['endpoints'].items():
            if endpoint['pinned']:
                continue
            self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
                (scope, assertion_id, assertion_revision, field, endpoint['stored_entity_id'],
                 endpoint['interpreted_entity_id'], current['body_fingerprint'], basis_digest,
                 session.principal_id, operation_id))
        return self._read(session, scope, assertion_id, assertion_revision)
