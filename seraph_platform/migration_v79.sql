-- Nonunique name candidates; no alias is a strong identity key.
-- Every historical row belongs to the immutable versioned alias source.
CREATE TABLE entity_aliases (
 entity_id TEXT NOT NULL,
 scope_id TEXT NOT NULL,
 source_id TEXT NOT NULL,
 source_revision INTEGER NOT NULL,
 normalized_alias TEXT NOT NULL CHECK(length(normalized_alias)>0),
 display_alias TEXT NOT NULL CHECK(length(display_alias)>0),
 PRIMARY KEY(source_id,source_revision,normalized_alias),
 FOREIGN KEY(entity_id,scope_id) REFERENCES entities(id,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id)
);
CREATE INDEX entity_alias_candidates ON entity_aliases(scope_id,normalized_alias,entity_id,source_id,source_revision);
CREATE TRIGGER entity_alias_no_replace BEFORE INSERT ON entity_aliases WHEN EXISTS(SELECT 1 FROM entity_aliases WHERE source_id=NEW.source_id AND source_revision=NEW.source_revision AND normalized_alias=NEW.normalized_alias) BEGIN SELECT RAISE(ABORT,'Retain historical aliases.'); END;
CREATE TRIGGER entity_alias_no_update BEFORE UPDATE ON entity_aliases BEGIN SELECT RAISE(ABORT,'Retain historical aliases.'); END;
CREATE TRIGGER entity_alias_no_delete BEFORE DELETE ON entity_aliases BEGIN SELECT RAISE(ABORT,'Retain historical aliases.'); END;
CREATE TRIGGER entity_alias_bound_insert BEFORE INSERT ON entity_aliases WHEN NOT EXISTS (
 SELECT 1 FROM sources s JOIN source_revisions r ON r.source_id=s.id AND r.scope_id=s.scope_id
 JOIN json_each(r.content) j
 WHERE s.system='platform.entity-aliases/1' AND s.external_id=NEW.entity_id AND s.scope_id=NEW.scope_id
 AND s.id=NEW.source_id AND r.revision=NEW.source_revision
 AND json_extract(j.value,'$.normalized_alias')=NEW.normalized_alias
 AND json_extract(j.value,'$.display_alias')=NEW.display_alias
) BEGIN SELECT RAISE(ABORT,'Alias must match its exact source.'); END;
CREATE TRIGGER entity_alias_source_index AFTER INSERT ON source_revisions
 WHEN EXISTS(SELECT 1 FROM sources WHERE id=NEW.source_id AND system='platform.entity-aliases/1')
 BEGIN
 INSERT INTO entity_aliases(entity_id,scope_id,source_id,source_revision,normalized_alias,display_alias)
 SELECT s.external_id,NEW.scope_id,NEW.source_id,NEW.revision,
 json_extract(j.value,'$.normalized_alias'),json_extract(j.value,'$.display_alias')
 FROM sources s JOIN json_each(NEW.content) j WHERE s.id=NEW.source_id;
 END;

-- Keep ordinary read and scoped mutation fences complete for the new index.
CREATE TRIGGER "scope_mutation_track_entity_aliases_insert" AFTER INSERT ON "entity_aliases" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_aliases_update" BEFORE UPDATE ON "entity_aliases" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_aliases_delete" BEFORE DELETE ON "entity_aliases" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "read_mutation_track_entity_aliases_insert" AFTER INSERT ON "entity_aliases" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_aliases','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_aliases_update" AFTER UPDATE ON "entity_aliases" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_aliases','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_aliases_delete" AFTER DELETE ON "entity_aliases" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_aliases','DELETE'); END;
