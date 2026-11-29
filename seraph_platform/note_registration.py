"""Explicitly authorized note identity registration over immutable import evidence.

A proposal in a decision document is never implicit creation permission. This
separate operation defaults closed, reuses a stable scoped note key, and records
the effective binding in the existing compensatable decision overlay.
"""
import json
from .core import fail,encode,digest,text
from .decision_executor import DecisionExecutor
from .migration_decisions import validate,entries,fingerprint
from .identity_review import note_identity
from .privacy import credential_like


class NoteIdentityRegistration:
    NAMESPACE='trilium.note/1'

    def __init__(self,store):self.store=store

    def register(self,session,batch_id,report,document,*,review_id,expected_head,operation_id,allow_create=False):
        report,document=json.loads(encode([report,document]))
        review_id=text(review_id,'review_id',500)
        if allow_create is not True:
            fail('ENTITY_CREATION_CONFIRMATION_REQUIRED','Explicit creation authorization is required in addition to a reviewed proposal.')
        executor=DecisionExecutor(self.store)
        with self.store.transaction():
            batch=executor._batch(session,batch_id)
            from .migration_quarantine import note_held
            row=self.store.db.execute("SELECT note_id FROM trilium_notes WHERE batch_id=? AND ? IN ('note:'||note_id,'invalid:note:'||note_id)",(batch_id,review_id)).fetchone()
            if row and note_held(self.store,batch_id,row['note_id']):
                fail('MIGRATION_REVIEW_REQUIRED','Quarantined notes cannot create or bind entities before explicit review release.')
            if batch['state']!='committed':fail('DECISION_SOURCE','Use one active committed import batch.')
            payload=dict(batch_id=batch_id,report=report,document=document,review_id=review_id,
                expected_head=expected_head,allow_create=True)
            def action():
                if report['audit']['instance']!=batch['instance_id']:fail('DECISION_SOURCE','Source instance differs.')
                def resolve(instance,legacy):
                    refs=self.store.db.execute("SELECT entity_id FROM legacy_refs WHERE scope_id=? AND batch_id=? AND kind='entity' AND legacy_id=?",
                        (batch['scope_id'],batch_id,legacy)).fetchall()
                    return refs[0][0] if len(refs)==1 else None
                plan=validate(report,document,resolve)
                known=entries(report)
                decisions={item['review_id']:item for item in document['decisions']}
                decision=decisions.get(review_id)
                if not decision or decision['action']!='independent_entity' or not review_id.startswith('note:'):
                    fail('ENTITY_REGISTRATION_REVIEW_REQUIRED','Only an explicit reviewed independent note proposal can be registered.')
                row=known[review_id];note_id=row.get('note_id')
                if not isinstance(note_id,str) or review_id!='note:'+note_id:
                    fail('DECISION_EVIDENCE','Review identity does not match its note.')
                old_head=executor._head(batch_id,review_id)
                if (old_head['id'] if old_head else None)!=expected_head:
                    fail('DECISION_CONFLICT','Decision changed before registration.')
                ledger=self.store.db.execute("SELECT * FROM import_items WHERE batch_id=? AND kind='note' AND legacy_id=? AND ordinal=?",
                    (batch_id,note_id,row.get('source',{}).get('ledger_ordinal'))).fetchone()
                expected=row.get('source',{}).get('note_record_sha256')
                if (not ledger or ledger['status']!='imported' or ledger['record_digest']!=expected
                        or fingerprint(json.loads(ledger['record_json']))!=expected):
                    fail('DECISION_EVIDENCE','Note proposal differs from the exact imported evidence.')
                raw=json.loads(ledger['record_json'])
                source=self.store.db.execute('''SELECT s.current_revision,r.content FROM trilium_notes n
                    JOIN sources s ON s.id=n.source_id AND s.scope_id=n.scope_id
                    JOIN source_revisions r ON r.source_id=s.id AND r.scope_id=s.scope_id AND r.revision=1
                    WHERE n.batch_id=? AND n.scope_id=? AND n.note_id=?''',(batch_id,batch['scope_id'],note_id)).fetchone()
                if not source or source['current_revision']!=1:fail('DECISION_SOURCE_CHANGED','Note source changed or is unavailable.')
                if fingerprint(json.loads(source['content']))!=expected:fail('DECISION_EVIDENCE','Retained note source differs from its ledger.')
                if raw.get('isProtected') or raw.get('type')!='text' or not isinstance(raw.get('content'),str):
                    fail('ENTITY_REGISTRATION_SOURCE_UNSUPPORTED','Use an unprotected textual note with complete imported content.')
                identity=note_identity(raw)
                if identity['label_conflicts'] or identity['type_source_conflict'] or identity['type']=='unknown':
                    fail('ENTITY_IDENTITY_REVIEW_REQUIRED','Resolve the note type or conflicting labels before registration.')
                name=text(raw.get('title'),'note title')
                if credential_like(name):fail('CREDENTIAL_CONTENT','Do not use credentials as an entity name.')
                if self.store.db.execute("SELECT 1 FROM trilium_bindings WHERE batch_id=? AND scope_id=? AND note_id=? AND target_kind='entity'",
                        (batch_id,batch['scope_id'],note_id)).fetchone():
                    fail('DECISION_BINDING_CONFLICT','The note already has an imported entity identity; reuse or explicitly reconcile it.')
                external_key=digest([batch['instance_id'],note_id])
                existing=self.store.db.execute('SELECT entity_id FROM entity_keys WHERE scope_id=? AND namespace=? AND external_key=?',
                    (batch['scope_id'],self.NAMESPACE,external_key)).fetchone()
                if old_head and old_head['target_entity_id'] and (not existing or old_head['target_entity_id']!=existing[0]):
                    fail('DECISION_BINDING_CONFLICT','A different effective identity already exists; reconcile it explicitly.')
                registered=self.store.create_entity(session,batch['scope_id'],namespace=self.NAMESPACE,external_key=external_key,
                    type_key=identity['type'],name=name,operation_id='note-registration:'+digest(operation_id))
                event=executor._append(session,batch,review_id,'bind_entity',registered['entity_id'],plan['decision_sha256'],
                    decision,expected_head,operation_id)
                return {'review_id':review_id,'entity_id':registered['entity_id'],'event_id':event,
                    'created':existing is None,'reused':existing is not None,'registered':True,
                    'other_decisions_applied':False,'source_history_preserved':True,'promoted':False}
            return self.store._command(session,batch['scope_id'],'write',operation_id,'migration.note_register',payload,action)
