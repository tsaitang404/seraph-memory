-- Type changes share the entity's revision clock. Existing revisions keep the
-- previously fixed type; sparse later entries record explicit type changes.
CREATE TABLE entity_type_revisions (
 entity_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 type_key TEXT NOT NULL CHECK(length(type_key)>0),
 PRIMARY KEY(entity_id,revision),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(entity_id,revision) REFERENCES entity_revisions(entity_id,revision)
);
INSERT INTO entity_type_revisions(entity_id,scope_id,revision,type_key)
 SELECT id,scope_id,1,type_key FROM entities;
CREATE TRIGGER immutable_entity_type_revisions_update BEFORE UPDATE ON entity_type_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
CREATE TRIGGER immutable_entity_type_revisions_delete BEFORE DELETE ON entity_type_revisions
BEGIN
 SELECT RAISE(ABORT, 'immutable record');
END;
