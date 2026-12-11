"""Transactional local decision overlay; imported evidence is never overwritten."""
import json
from .core import fail, identifier, encode
from .migration_decisions import validate, entries, fingerprint


class DecisionExecutor:
    def __init__(self, store):
        self.store = store

    def _batch(self, session, batch_id):
        principal = self.store._admin(session)
        batch = self.store.db.execute('SELECT * FROM import_batches WHERE id=? AND workspace_id=?',
                                      (batch_id, principal['workspace_id'])).fetchone()
        if not batch:
            fail('NOT_FOUND', 'Import batch is unavailable.')
        self.store._authorize(session, batch['scope_id'], 'write')
        return batch

    def _head(self, batch, key):
        return self.store.db.execute('SELECT e.* FROM migration_decision_heads h JOIN migration_decision_events e ON e.id=h.event_id WHERE h.batch_id=? AND h.review_id=?', (batch, key)).fetchone()

    def _append(self, session, batch, key, action, target, document, decision, expected, operation):
        old = self._head(batch['id'], key)
        if (old['id'] if old else None) != expected:
            fail('DECISION_CONFLICT', 'Decision changed; review the current revision.')
        if target is not None:
            from .entity_redirects import EntityRedirects
            if EntityRedirects(self.store)._resolve_in_snapshot(batch['scope_id'],target)['redirected']:
                fail('CANONICAL_IDENTITY_REVIEW_REQUIRED','Review the canonical entity before recording a new note identity decision.')
        event = identifier()
        revision = old['revision'] + 1 if old else 1
        self.store.db.execute('INSERT INTO migration_decision_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            (event, batch['id'], batch['scope_id'], key, revision, action, target,
             old['id'] if old else None, document, encode(decision), session.principal_id, self.store.clock()))
        self.store.db.execute('INSERT INTO migration_decision_heads VALUES (?,?,?) ON CONFLICT(batch_id,review_id) DO UPDATE SET event_id=excluded.event_id', (batch['id'], key, event))
        self.store._event(batch['scope_id'], 'migration_decision', event, revision, 'migration.decision', operation)
        return event

    def apply(self, session, batch_id, report, document, *, expected_heads, operation_id):
        # Detach mutable caller data before hashing and validation.
        report, document, expected_heads = json.loads(encode([report, document, expected_heads]))
        with self.store.transaction():
            batch = self._batch(session, batch_id)
            payload = {'batch': batch_id, 'report': report, 'document': document, 'expected_heads': expected_heads}
            def action():
                if report['audit']['instance'] != batch['instance_id']:
                    fail('DECISION_SOURCE', 'Source instance differs.')
                def resolve(instance, legacy):
                    rows = self.store.db.execute("SELECT e.id FROM legacy_refs r JOIN entities e ON e.id=r.entity_id AND e.scope_id=r.scope_id WHERE r.batch_id=? AND r.scope_id=? AND r.kind='entity' AND r.legacy_id=?", (batch_id, batch['scope_id'], legacy)).fetchall()
                    return rows[0]['id'] if len(rows) == 1 else None
                plan = validate(report, document, resolve)
                decisions = {d['review_id']: d for d in document['decisions']}
                rows = entries(report)
                active = {p['review_id'] for p in plan['items'] if p['action'] != 'pending'}
                if not isinstance(expected_heads, dict) or set(expected_heads) != active:
                    fail('DECISION_EXPECTATIONS', 'Supply an expected head for every active decision.')
                result = {}
                for item in plan['items']:
                    key, kind = item['review_id'], item['action']
                    if kind == 'pending':
                        continue
                    row = rows[key]
                    source_kind = row.get('kind', 'note')
                    legacy_id = row.get('legacy_id', row.get('note_id'))
                    ledger = self.store.db.execute('SELECT * FROM import_items WHERE batch_id=? AND kind=? AND legacy_id=? AND ordinal=?', (batch_id, source_kind, legacy_id, row.get('ledger_ordinal', row.get('source', {}).get('ledger_ordinal')))).fetchone()
                    expected_digest = row.get('record_sha256', row.get('source', {}).get('note_record_sha256'))
                    correct_key = ('note:' + str(legacy_id)) if key.startswith('note:') else ('invalid:' + source_kind + ':' + str(legacy_id))
                    if (key != correct_key or not ledger or ledger['record_digest'] != expected_digest
                            or fingerprint(json.loads(ledger['record_json'])) != expected_digest):
                        fail('DECISION_EVIDENCE', 'Decision does not match imported source evidence.')
                    if key.startswith('note:') and ledger['status'] != 'imported':
                        fail('DECISION_EVIDENCE', 'Unresolved import references require separate correction.')
                    if key.startswith('invalid:') and (ledger['status'] != 'review' or ledger['reason_code'] != row.get('reason')):
                        fail('DECISION_EVIDENCE', 'Invalid reference category differs from the ledger.')
                    if source_kind == 'note':
                        source = self.store.db.execute('SELECT s.current_revision FROM trilium_notes n JOIN sources s ON s.id=n.source_id AND s.scope_id=n.scope_id WHERE n.batch_id=? AND n.note_id=?', (batch_id, legacy_id)).fetchone()
                        if source and source['current_revision'] != 1:
                            fail('DECISION_SOURCE_CHANGED', 'Note source changed after the import snapshot.')
                    if kind == 'independent_entity':
                        fail('ENTITY_CREATION_REQUIRED', 'Create an evidenced entity through the core before binding.')
                    if item['target_entity_id']:
                        from .migration_quarantine import note_held
                        if note_held(self.store,batch_id,row['note_id']):
                            fail('MIGRATION_REVIEW_REQUIRED','Review and explicitly release the quarantined note before identity binding.')
                        existing = self.store.db.execute("SELECT target_id FROM trilium_bindings WHERE batch_id=? AND note_id=? AND target_kind='entity'", (batch_id, row['note_id'])).fetchall()
                        if any(r[0] != item['target_entity_id'] for r in existing):
                            fail('DECISION_BINDING_CONFLICT', 'Existing note identity must be explicitly corrected.')
                    result[key] = self._append(session, batch, key, kind, item['target_entity_id'],
                                              plan['decision_sha256'], decisions[key], expected_heads[key], operation_id)
                return {'events': result, 'pending': plan['pending'], 'applied': True}
            return self.store._command(session, batch['scope_id'], 'write', operation_id, 'migration.decisions.apply', payload, action)

    def compensate(self, session, batch_id, review_id, *, expected_head, reason, operation_id):
        with self.store.transaction():
            batch = self._batch(session, batch_id)
            payload = {'batch': batch_id, 'review_id': review_id, 'expected_head': expected_head, 'reason': reason}
            def action():
                if not isinstance(reason, str) or not reason.strip():
                    fail('INPUT_INVALID', 'A compensation reason is required.')
                head = self._head(batch_id, review_id)
                if not head or head['id'] != expected_head:
                    fail('DECISION_CONFLICT', 'Decision changed; compensation was not applied.')
                previous = self.store.db.execute('SELECT * FROM migration_decision_events WHERE id=?', (head['previous_event_id'],)).fetchone()
                event = self._append(session, batch, review_id,
                    previous['action'] if previous else 'compensated',
                    previous['target_entity_id'] if previous else None,
                    fingerprint(payload), {'compensates': expected_head, 'reason': reason}, expected_head, operation_id)
                return {'event_id': event, 'compensated': expected_head}
            return self.store._command(session, batch['scope_id'], 'write', operation_id, 'migration.decisions.compensate', payload, action)

    def note_bindings(self, session, batch_id, note_id):
        with self.store.transaction():
            batch = self.store.db.execute('SELECT * FROM import_batches WHERE id=?', (batch_id,)).fetchone()
            if not batch:
                fail('NOT_FOUND', 'Import batch is unavailable.')
            self.store._authorize(session, batch['scope_id'], 'read')
            if not self.store.db.execute('SELECT 1 FROM trilium_notes WHERE batch_id=? AND note_id=?', (batch_id, note_id)).fetchone():
                fail('NOT_FOUND', 'Note is unavailable.')
            from .migration_quarantine import note_held
            if note_held(self.store,batch_id,note_id):
                return {'action':'quarantined','entity_ids':[],'event_id':None}
            head = self._head(batch_id, 'note:' + note_id) or self._head(batch_id, 'invalid:note:' + note_id)
            if head and head['action'] != 'compensated':
                return {'action': head['action'], 'entity_ids': [head['target_entity_id']] if head['target_entity_id'] else [], 'event_id': head['id']}
            return {'action': 'imported', 'entity_ids': [r[0] for r in self.store.db.execute("SELECT entity_id FROM trilium_bindings WHERE batch_id=? AND note_id=? AND target_kind='entity'", (batch_id, note_id))], 'event_id': head['id'] if head else None}
