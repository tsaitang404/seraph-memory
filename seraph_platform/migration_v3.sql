-- Review decisions overlay immutable import evidence; compensation appends revisions.
CREATE TABLE migration_decision_events (
 id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, scope_id TEXT NOT NULL,
 review_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 action TEXT NOT NULL CHECK(action IN ('bind_entity','supplement','historical','retract','compensated')),
 target_entity_id TEXT, previous_event_id TEXT,
 document_digest TEXT NOT NULL, decision_json TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), created_at REAL NOT NULL,
 UNIQUE(batch_id,review_id,revision), UNIQUE(id,batch_id,review_id),
 CHECK((action IN ('bind_entity','supplement') AND target_entity_id IS NOT NULL) OR
       (action NOT IN ('bind_entity','supplement') AND target_entity_id IS NULL)),
 FOREIGN KEY(previous_event_id,batch_id,review_id) REFERENCES migration_decision_events(id,batch_id,review_id),
 FOREIGN KEY(batch_id,scope_id) REFERENCES import_batches(id,scope_id),
 FOREIGN KEY(target_entity_id,scope_id) REFERENCES entities(id,scope_id)
);
CREATE TABLE migration_decision_heads (
 batch_id TEXT NOT NULL, review_id TEXT NOT NULL, event_id TEXT NOT NULL,
 PRIMARY KEY(batch_id,review_id),
 FOREIGN KEY(event_id,batch_id,review_id) REFERENCES migration_decision_events(id,batch_id,review_id)
);
CREATE TRIGGER migration_decision_events_no_update BEFORE UPDATE ON migration_decision_events
 BEGIN SELECT RAISE(ABORT,'immutable migration decision'); END;
CREATE TRIGGER migration_decision_events_no_delete BEFORE DELETE ON migration_decision_events
 BEGIN SELECT RAISE(ABORT,'immutable migration decision'); END;
