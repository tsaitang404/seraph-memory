-- Offline candidate only; not registered as a Core migration.
-- Empty normalization + building state require an explicit certified rebuild.
CREATE TABLE lexical_documents (
        rowid INTEGER PRIMARY KEY, scope_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('assertion','entity')),
        object_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
        subject_id TEXT, object_entity_id TEXT, text TEXT NOT NULL,
        UNIQUE(scope_id,kind,object_id,revision));

CREATE INDEX lexical_subject ON lexical_documents(scope_id,kind,subject_id);

CREATE INDEX lexical_object ON lexical_documents(scope_id,kind,object_entity_id);

CREATE VIRTUAL TABLE lexical_fts USING fts5(text,
        content='lexical_documents', content_rowid='rowid',
        tokenize='trigram case_sensitive 1');

CREATE TRIGGER lexical_insert AFTER INSERT ON lexical_documents BEGIN
        INSERT INTO lexical_fts(rowid,text) VALUES(new.rowid,new.text); END;

CREATE TRIGGER lexical_delete AFTER DELETE ON lexical_documents BEGIN
        INSERT INTO lexical_fts(lexical_fts,rowid,text) VALUES('delete',old.rowid,old.text); END;

CREATE TABLE lexical_index_meta (
        id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('building','ready')),
        watermark INTEGER NOT NULL CHECK(watermark>=0), normalization TEXT NOT NULL);

INSERT INTO lexical_index_meta VALUES(1,1,'building',0,'');

CREATE TABLE lexical_canonical_generation (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL CHECK(generation>=0), queue_scope_id TEXT REFERENCES scopes(id));

INSERT INTO lexical_canonical_generation(id,generation) VALUES(1,0);

CREATE TRIGGER lexical_canonical_assertion_revisions_insert AFTER INSERT ON assertion_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_assertion_revisions_update AFTER UPDATE ON assertion_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_assertion_revisions_delete AFTER DELETE ON assertion_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entities_insert AFTER INSERT ON entities BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entities_update AFTER UPDATE ON entities BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entities_delete AFTER DELETE ON entities BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entity_revisions_insert AFTER INSERT ON entity_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entity_revisions_update AFTER UPDATE ON entity_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;

CREATE TRIGGER lexical_canonical_entity_revisions_delete AFTER DELETE ON entity_revisions BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END;
