"""Scope-authorized runtime identity lookup; never infer identity from a name."""
from .core import fail, text
from .decision_executor import DecisionExecutor


class LegacyAccess:
    def __init__(self, store):
        self.store = store

    def _batch(self, session, scope_id, instance_id):
        self.store._authorize(session, scope_id, 'read')
        row = self.store.db.execute("SELECT * FROM import_batches WHERE scope_id=? AND instance_id=? AND state='committed'", (scope_id, instance_id)).fetchone()
        if not row:
            fail('NOT_FOUND', 'Source mapping is unavailable.')
        return row

    def resolve(self, session, scope_id, *, instance_id, kind, legacy_id):
        instance_id = text(instance_id, 'instance_id')
        legacy_id = text(legacy_id, 'legacy_id')
        if kind not in ('entity', 'fact', 'relation'):
            fail('INPUT_INVALID', 'Only entity, fact or relation identity lookup is supported.')
        with self.store.transaction():
            batch = self._batch(session, scope_id, instance_id)
            refs = self.store.db.execute('SELECT part,entity_id,assertion_id FROM legacy_refs WHERE batch_id=? AND scope_id=? AND kind=? AND legacy_id=? ORDER BY part', (batch['id'], scope_id, kind, legacy_id)).fetchall()
            if kind=='fact':
                added=self.store.db.execute('SELECT part,NULL AS entity_id,assertion_id FROM legacy_tool_fact_parts WHERE scope_id=? AND instance_id=? AND CAST(fact_id AS TEXT)=? ORDER BY part',
                    (scope_id,instance_id,legacy_id)).fetchall()
                if refs and added:fail('MAPPING_INTEGRITY','Old and new fact aliases collide.')
                if added:refs=added
            fact_revision=1
            if kind=='fact':
                edit=self.store.db.execute('SELECT revision FROM legacy_fact_edits WHERE scope_id=? AND instance_id=? AND CAST(fact_id AS TEXT)=? ORDER BY revision DESC LIMIT 1',(scope_id,instance_id,legacy_id)).fetchone()
                if edit:
                    fact_revision=edit[0]
                    refs=self.store.db.execute('SELECT part,NULL AS entity_id,assertion_id FROM legacy_fact_edit_parts WHERE scope_id=? AND instance_id=? AND CAST(fact_id AS TEXT)=? AND revision=? ORDER BY part',(scope_id,instance_id,legacy_id,fact_revision)).fetchall()
            if not refs:
                fail('NOT_FOUND', 'Source mapping is unavailable.')
            targets = []
            for ref in refs:
                if ref['entity_id']:
                    record = self.store.get_entity(session, scope_id, ref['entity_id'])
                    targets.append({'part':ref['part'], 'kind':'entity', 'id':ref['entity_id'], 'revision':record['current_revision']})
                elif ref['assertion_id']:
                    record = self.store.get_assertion(session, scope_id, ref['assertion_id'])
                    acceptance = self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=? AND scope_id=?', (ref['assertion_id'],scope_id)).fetchone()
                    targets.append({'part':ref['part'], 'kind':'assertion', 'id':ref['assertion_id'],
                                    'revision':record['current_revision'], 'acceptance_status':acceptance['status'] if acceptance else 'candidate'})
                else:
                    fail('MAPPING_INTEGRITY', 'Runtime identity mapping has no native target.')
            return {'instance_id':instance_id,'kind':kind,'legacy_id':legacy_id,'targets':targets,
                    'identity_only':True,'retrieval_approved':False,'fact_revision':fact_revision if kind=='fact' else None,
                    'withdrawn':kind=='fact' and bool(self.store.db.execute('SELECT 1 FROM legacy_fact_withdrawals WHERE scope_id=? AND instance_id=? AND CAST(fact_id AS TEXT)=?',(scope_id,instance_id,legacy_id)).fetchone())}

    def note_targets(self, session, scope_id, *, instance_id, note_id):
        instance_id = text(instance_id, 'instance_id')
        note_id = text(note_id, 'note_id')
        with self.store.transaction():
            batch = self._batch(session, scope_id, instance_id)
            effective = DecisionExecutor(self.store).note_bindings(session, batch['id'], note_id)
            suppressed = effective['action'] in ('historical','retract','quarantined')
            assertions = [] if suppressed else [r[0] for r in self.store.db.execute("SELECT assertion_id FROM trilium_bindings WHERE batch_id=? AND scope_id=? AND note_id=? AND target_kind='assertion' ORDER BY assertion_id", (batch['id'], scope_id, note_id))]
            return {'instance_id':instance_id,'note_id':note_id,'disposition':effective['action'],
                    'event_id':effective['event_id'],'entity_ids':effective['entity_ids'],
                    'assertion_ids':assertions,'identity_only':True,'retrieval_approved':False}
