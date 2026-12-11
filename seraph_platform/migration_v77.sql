-- Durable per-scope mutation epochs. Operations remain the immutable receipt ledger.
CREATE TABLE scope_mutation_epochs (
 scope_id TEXT NOT NULL PRIMARY KEY REFERENCES scopes(id),
 revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=1)
);

CREATE TRIGGER scope_epoch_no_replace BEFORE INSERT ON scope_mutation_epochs WHEN NEW.revision<>1 OR EXISTS(SELECT 1 FROM scope_mutation_epochs WHERE scope_id=NEW.scope_id) BEGIN SELECT RAISE(ABORT,'Scope epochs only initialize once.'); END;

CREATE TRIGGER scope_epoch_monotonic BEFORE UPDATE ON scope_mutation_epochs WHEN NEW.scope_id<>OLD.scope_id OR typeof(NEW.revision)<>'integer' OR NEW.revision<>OLD.revision+1 BEGIN SELECT RAISE(ABORT,'Scope epochs only advance.'); END;

CREATE TRIGGER scope_epoch_no_delete BEFORE DELETE ON scope_mutation_epochs BEGIN SELECT RAISE(ABORT,'Retain scope epoch.'); END;

INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT id,1 FROM scopes;

CREATE TRIGGER "scope_mutation_track_acceptance_history_insert" AFTER INSERT ON "acceptance_history" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_acceptance_history_update" BEFORE UPDATE ON "acceptance_history" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_acceptance_history_delete" BEFORE DELETE ON "acceptance_history" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_acceptances_insert" AFTER INSERT ON "acceptances" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_acceptances_update" BEFORE UPDATE ON "acceptances" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_acceptances_delete" BEFORE DELETE ON "acceptances" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_evidence_insert" AFTER INSERT ON "assertion_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_evidence_update" BEFORE UPDATE ON "assertion_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_evidence_delete" BEFORE DELETE ON "assertion_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_interpretations_insert" AFTER INSERT ON "assertion_interpretations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_interpretations_update" BEFORE UPDATE ON "assertion_interpretations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_interpretations_delete" BEFORE DELETE ON "assertion_interpretations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_keys_insert" AFTER INSERT ON "assertion_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_keys_update" BEFORE UPDATE ON "assertion_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_keys_delete" BEFORE DELETE ON "assertion_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_revisions_insert" AFTER INSERT ON "assertion_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_revisions_update" BEFORE UPDATE ON "assertion_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_revisions_delete" BEFORE DELETE ON "assertion_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_vectors_insert" AFTER INSERT ON "assertion_vectors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_vectors_update" BEFORE UPDATE ON "assertion_vectors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertion_vectors_delete" BEFORE DELETE ON "assertion_vectors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertions_insert" AFTER INSERT ON "assertions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertions_update" BEFORE UPDATE ON "assertions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_assertions_delete" BEFORE DELETE ON "assertions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_revisions" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_heads_insert" AFTER INSERT ON "automation_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_heads_update" BEFORE UPDATE ON "automation_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_heads_delete" BEFORE DELETE ON "automation_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_revisions_insert" AFTER INSERT ON "automation_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_revisions_update" BEFORE UPDATE ON "automation_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_automation_policy_revisions_delete" BEFORE DELETE ON "automation_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_compressions_insert" AFTER INSERT ON "cache_compressions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_compressions_update" BEFORE UPDATE ON "cache_compressions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."cache_id" AND scope_parent_0."revision"=NEW."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_compressions_delete" BEFORE DELETE ON "cache_compressions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."to_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."cache_id" AND scope_parent_0."revision"=OLD."from_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_revisions_insert" AFTER INSERT ON "cache_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_revisions_update" BEFORE UPDATE ON "cache_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_cache_revisions_delete" BEFORE DELETE ON "cache_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_heads_insert" AFTER INSERT ON "context_pin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_heads_update" BEFORE UPDATE ON "context_pin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_heads_delete" BEFORE DELETE ON "context_pin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_revisions_insert" AFTER INSERT ON "context_pin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_revisions_update" BEFORE UPDATE ON "context_pin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_context_pin_revisions_delete" BEFORE DELETE ON "context_pin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entities_insert" AFTER INSERT ON "entities" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entities_update" BEFORE UPDATE ON "entities" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entities_delete" BEFORE DELETE ON "entities" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_keys_insert" AFTER INSERT ON "entity_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_keys_update" BEFORE UPDATE ON "entity_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_keys_delete" BEFORE DELETE ON "entity_keys" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_heads_insert" AFTER INSERT ON "entity_redirect_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_heads_update" BEFORE UPDATE ON "entity_redirect_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_heads_delete" BEFORE DELETE ON "entity_redirect_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_revisions_insert" AFTER INSERT ON "entity_redirect_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_revisions_update" BEFORE UPDATE ON "entity_redirect_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_redirect_revisions_delete" BEFORE DELETE ON "entity_redirect_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_revisions_insert" AFTER INSERT ON "entity_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_revisions_update" BEFORE UPDATE ON "entity_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_revisions_delete" BEFORE DELETE ON "entity_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_type_revisions_insert" AFTER INSERT ON "entity_type_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_type_revisions_update" BEFORE UPDATE ON "entity_type_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_entity_type_revisions_delete" BEFORE DELETE ON "entity_type_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contribution_withdrawals_insert" AFTER INSERT ON "evidence_contribution_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contribution_withdrawals_update" BEFORE UPDATE ON "evidence_contribution_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contribution_withdrawals_delete" BEFORE DELETE ON "evidence_contribution_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contributions_insert" AFTER INSERT ON "evidence_contributions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."assertion_revision"=NEW."assertion_revision" AND scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."source_revision"=NEW."source_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."assertion_revision"=NEW."assertion_revision" AND scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."source_revision"=NEW."source_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contributions_update" BEFORE UPDATE ON "evidence_contributions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."assertion_revision"=OLD."assertion_revision" AND scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."source_revision"=OLD."source_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."assertion_revision"=NEW."assertion_revision" AND scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."source_revision"=NEW."source_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."assertion_revision"=OLD."assertion_revision" AND scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."source_revision"=OLD."source_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."assertion_revision"=NEW."assertion_revision" AND scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."source_revision"=NEW."source_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_contributions_delete" BEFORE DELETE ON "evidence_contributions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."assertion_revision"=OLD."assertion_revision" AND scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."source_revision"=OLD."source_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "assertion_evidence" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."assertion_revision"=OLD."assertion_revision" AND scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."source_revision"=OLD."source_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_derivations_insert" AFTER INSERT ON "evidence_identity_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_derivations_update" BEFORE UPDATE ON "evidence_identity_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_derivations_delete" BEFORE DELETE ON "evidence_identity_derivations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_roots_insert" AFTER INSERT ON "evidence_identity_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_roots_update" BEFORE UPDATE ON "evidence_identity_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_roots_delete" BEFORE DELETE ON "evidence_identity_roots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."root_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_seals_insert" AFTER INSERT ON "evidence_identity_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_seals_update" BEFORE UPDATE ON "evidence_identity_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_identity_seals_delete" BEFORE DELETE ON "evidence_identity_seals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_producer_bindings_insert" AFTER INSERT ON "evidence_producer_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_producer_bindings_update" BEFORE UPDATE ON "evidence_producer_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=NEW."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_evidence_producer_bindings_delete" BEFORE DELETE ON "evidence_producer_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "evidence_contributions" scope_parent_0 WHERE scope_parent_0."id"=OLD."contribution_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_claims_insert" AFTER INSERT ON "extraction_claims" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_claims_update" BEFORE UPDATE ON "extraction_claims" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_claims_delete" BEFORE DELETE ON "extraction_claims" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_events_insert" AFTER INSERT ON "extraction_review_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_events_update" BEFORE UPDATE ON "extraction_review_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_events_delete" BEFORE DELETE ON "extraction_review_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_resolutions_insert" AFTER INSERT ON "extraction_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_resolutions_update" BEFORE UPDATE ON "extraction_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_extraction_review_resolutions_delete" BEFORE DELETE ON "extraction_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_local_stops_insert" AFTER INSERT ON "forgetting_local_stops" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_local_stops_update" BEFORE UPDATE ON "forgetting_local_stops" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_local_stops_delete" BEFORE DELETE ON "forgetting_local_stops" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_heads_insert" AFTER INSERT ON "forgetting_recovery_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_heads_update" BEFORE UPDATE ON "forgetting_recovery_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_heads_delete" BEFORE DELETE ON "forgetting_recovery_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_revisions_insert" AFTER INSERT ON "forgetting_recovery_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_revisions_update" BEFORE UPDATE ON "forgetting_recovery_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_recovery_revisions_delete" BEFORE DELETE ON "forgetting_recovery_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_heads_insert" AFTER INSERT ON "forgetting_request_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_heads_update" BEFORE UPDATE ON "forgetting_request_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_heads_delete" BEFORE DELETE ON "forgetting_request_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_revisions_insert" AFTER INSERT ON "forgetting_request_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_revisions_update" BEFORE UPDATE ON "forgetting_request_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_revisions_delete" BEFORE DELETE ON "forgetting_request_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_targets_insert" AFTER INSERT ON "forgetting_request_targets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_targets_update" BEFORE UPDATE ON "forgetting_request_targets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_request_targets_delete" BEFORE DELETE ON "forgetting_request_targets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_requests_insert" AFTER INSERT ON "forgetting_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_requests_update" BEFORE UPDATE ON "forgetting_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_requests_delete" BEFORE DELETE ON "forgetting_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_source_blocks_insert" AFTER INSERT ON "forgetting_source_blocks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_source_blocks_update" BEFORE UPDATE ON "forgetting_source_blocks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_forgetting_source_blocks_delete" BEFORE DELETE ON "forgetting_source_blocks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_reconciliations_insert" AFTER INSERT ON "gateway_approval_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=NEW."call_id" AND scope_parent_0."revision"=NEW."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=NEW."call_id" AND scope_parent_0."revision"=NEW."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_reconciliations_update" BEFORE UPDATE ON "gateway_approval_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=OLD."call_id" AND scope_parent_0."revision"=OLD."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=NEW."call_id" AND scope_parent_0."revision"=NEW."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=OLD."call_id" AND scope_parent_0."revision"=OLD."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=NEW."call_id" AND scope_parent_0."revision"=NEW."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_reconciliations_delete" BEFORE DELETE ON "gateway_approval_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=OLD."call_id" AND scope_parent_0."revision"=OLD."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_reconciliations" scope_parent_0 WHERE scope_parent_0."call_id"=OLD."call_id" AND scope_parent_0."revision"=OLD."reconciliation_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_uses_insert" AFTER INSERT ON "gateway_approval_uses" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_uses_update" BEFORE UPDATE ON "gateway_approval_uses" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_approval_uses_delete" BEFORE DELETE ON "gateway_approval_uses" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_authorization_bindings_insert" AFTER INSERT ON "gateway_authorization_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_authorization_bindings_update" BEFORE UPDATE ON "gateway_authorization_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_authorization_bindings_delete" BEFORE DELETE ON "gateway_authorization_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_approvals_insert" AFTER INSERT ON "gateway_call_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_approvals_update" BEFORE UPDATE ON "gateway_call_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_approvals_delete" BEFORE DELETE ON "gateway_call_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_attempts_insert" AFTER INSERT ON "gateway_call_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_attempts_update" BEFORE UPDATE ON "gateway_call_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_attempts_delete" BEFORE DELETE ON "gateway_call_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_executors_insert" AFTER INSERT ON "gateway_call_executors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_executors_update" BEFORE UPDATE ON "gateway_call_executors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_executors_delete" BEFORE DELETE ON "gateway_call_executors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_reconciliations_insert" AFTER INSERT ON "gateway_call_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_reconciliations_update" BEFORE UPDATE ON "gateway_call_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_reconciliations_delete" BEFORE DELETE ON "gateway_call_reconciliations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_results_insert" AFTER INSERT ON "gateway_call_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_results_update" BEFORE UPDATE ON "gateway_call_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_call_results_delete" BEFORE DELETE ON "gateway_call_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_calls_insert" AFTER INSERT ON "gateway_calls" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_calls_update" BEFORE UPDATE ON "gateway_calls" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=NEW."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_calls_delete" BEFORE DELETE ON "gateway_calls" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_call_approvals" scope_parent_0 WHERE scope_parent_0."id"=OLD."approval_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_observations_insert" AFTER INSERT ON "gateway_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_observations_update" BEFORE UPDATE ON "gateway_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_observations_delete" BEFORE DELETE ON "gateway_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_requests_insert" AFTER INSERT ON "gateway_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_requests_update" BEFORE UPDATE ON "gateway_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_requests_delete" BEFORE DELETE ON "gateway_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_heads_insert" AFTER INSERT ON "gateway_route_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_heads_update" BEFORE UPDATE ON "gateway_route_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_heads_delete" BEFORE DELETE ON "gateway_route_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_revisions_insert" AFTER INSERT ON "gateway_route_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_revisions_update" BEFORE UPDATE ON "gateway_route_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_route_revisions_delete" BEFORE DELETE ON "gateway_route_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_session_cleanups_insert" AFTER INSERT ON "gateway_session_cleanups" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_session_cleanups_update" BEFORE UPDATE ON "gateway_session_cleanups" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=NEW."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_session_cleanups_delete" BEFORE DELETE ON "gateway_session_cleanups" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_calls" scope_parent_0 WHERE scope_parent_0."id"=OLD."call_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_heads_insert" AFTER INSERT ON "gateway_upstream_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_heads_update" BEFORE UPDATE ON "gateway_upstream_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_heads_delete" BEFORE DELETE ON "gateway_upstream_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_revisions_insert" AFTER INSERT ON "gateway_upstream_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_revisions_update" BEFORE UPDATE ON "gateway_upstream_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_upstream_revisions_delete" BEFORE DELETE ON "gateway_upstream_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_verifications_insert" AFTER INSERT ON "gateway_verifications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_verifications_update" BEFORE UPDATE ON "gateway_verifications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_gateway_verifications_delete" BEFORE DELETE ON "gateway_verifications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "gateway_observations" scope_parent_0 JOIN "gateway_requests" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."discovery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "gateway_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_approvals_insert" AFTER INSERT ON "git_publication_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_approvals_update" BEFORE UPDATE ON "git_publication_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_approvals_delete" BEFORE DELETE ON "git_publication_approvals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempt_results_insert" AFTER INSERT ON "git_publication_attempt_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempt_results_update" BEFORE UPDATE ON "git_publication_attempt_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=NEW."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempt_results_delete" BEFORE DELETE ON "git_publication_attempt_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publication_tasks" scope_parent_1 ON scope_parent_1."job_id"=scope_parent_0."task_job_id" JOIN "jobs" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."job_id" WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempts_insert" AFTER INSERT ON "git_publication_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempts_update" BEFORE UPDATE ON "git_publication_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_attempts_delete" BEFORE DELETE ON "git_publication_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."task_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_check_results_insert" AFTER INSERT ON "git_publication_check_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_check_results_update" BEFORE UPDATE ON "git_publication_check_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=NEW."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_check_results_delete" BEFORE DELETE ON "git_publication_check_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_2."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publication_attempts" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."target_attempt_id" JOIN "git_publications" scope_parent_2 ON scope_parent_2."id"=scope_parent_1."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_tasks" scope_parent_0 JOIN "jobs" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."job_id" WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_confirmations_insert" AFTER INSERT ON "git_publication_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_confirmations_update" BEFORE UPDATE ON "git_publication_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_confirmations_delete" BEFORE DELETE ON "git_publication_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_preparations_insert" AFTER INSERT ON "git_publication_preparations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_preparations_update" BEFORE UPDATE ON "git_publication_preparations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_preparations_delete" BEFORE DELETE ON "git_publication_preparations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_tasks_insert" AFTER INSERT ON "git_publication_tasks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_tasks_update" BEFORE UPDATE ON "git_publication_tasks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=NEW."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publication_tasks_delete" BEFORE DELETE ON "git_publication_tasks" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_1."scope_id" AS scope_id FROM "git_publication_attempts" scope_parent_0 JOIN "git_publications" scope_parent_1 ON scope_parent_1."id"=scope_parent_0."publication_id" WHERE scope_parent_0."id"=OLD."target_attempt_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publications" scope_parent_0 WHERE scope_parent_0."id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publications_insert" AFTER INSERT ON "git_publications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."base_observation_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."base_observation_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publications_update" BEFORE UPDATE ON "git_publications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."base_observation_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."base_observation_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."base_observation_job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."base_observation_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_publications_delete" BEFORE DELETE ON "git_publications" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."base_observation_job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."base_observation_job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_observations_insert" AFTER INSERT ON "git_repository_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_observations_update" BEFORE UPDATE ON "git_repository_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_observations_delete" BEFORE DELETE ON "git_repository_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_requests_insert" AFTER INSERT ON "git_repository_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_requests_update" BEFORE UPDATE ON "git_repository_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_git_repository_requests_delete" BEFORE DELETE ON "git_repository_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestation_heads_insert" AFTER INSERT ON "identity_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestation_heads_update" BEFORE UPDATE ON "identity_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestation_heads_delete" BEFORE DELETE ON "identity_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestations_insert" AFTER INSERT ON "identity_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."entity_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."entity_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestations_update" BEFORE UPDATE ON "identity_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."entity_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."entity_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."entity_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=NEW."entity_id" AND scope_parent_0."revision"=NEW."entity_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_identity_attestations_delete" BEFORE DELETE ON "identity_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."entity_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entity_revisions" scope_parent_0 WHERE scope_parent_0."entity_id"=OLD."entity_id" AND scope_parent_0."revision"=OLD."entity_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_batches_insert" AFTER INSERT ON "import_batches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_batches_update" BEFORE UPDATE ON "import_batches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_batches_delete" BEFORE DELETE ON "import_batches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_items_insert" AFTER INSERT ON "import_items" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_items_update" BEFORE UPDATE ON "import_items" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_import_items_delete" BEFORE DELETE ON "import_items" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_jobs_insert" AFTER INSERT ON "jobs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_jobs_update" BEFORE UPDATE ON "jobs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_jobs_delete" BEFORE DELETE ON "jobs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_knowledge_feedback_insert" AFTER INSERT ON "knowledge_feedback" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_knowledge_feedback_update" BEFORE UPDATE ON "knowledge_feedback" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_knowledge_feedback_delete" BEFORE DELETE ON "knowledge_feedback" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_l1_archives_insert" AFTER INSERT ON "l1_archives" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_l1_archives_update" BEFORE UPDATE ON "l1_archives" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_l1_archives_delete" BEFORE DELETE ON "l1_archives" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edit_parts_insert" AFTER INSERT ON "legacy_fact_edit_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edit_parts_update" BEFORE UPDATE ON "legacy_fact_edit_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edit_parts_delete" BEFORE DELETE ON "legacy_fact_edit_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edits_insert" AFTER INSERT ON "legacy_fact_edits" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edits_update" BEFORE UPDATE ON "legacy_fact_edits" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_edits_delete" BEFORE DELETE ON "legacy_fact_edits" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_entity_links_insert" AFTER INSERT ON "legacy_fact_entity_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_entity_links_update" BEFORE UPDATE ON "legacy_fact_entity_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_entity_links_delete" BEFORE DELETE ON "legacy_fact_entity_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_superseded_sources_insert" AFTER INSERT ON "legacy_fact_superseded_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_superseded_sources_update" BEFORE UPDATE ON "legacy_fact_superseded_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_superseded_sources_delete" BEFORE DELETE ON "legacy_fact_superseded_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawal_sources_insert" AFTER INSERT ON "legacy_fact_withdrawal_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawal_sources_update" BEFORE UPDATE ON "legacy_fact_withdrawal_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawal_sources_delete" BEFORE DELETE ON "legacy_fact_withdrawal_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawals_insert" AFTER INSERT ON "legacy_fact_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawals_update" BEFORE UPDATE ON "legacy_fact_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_fact_withdrawals_delete" BEFORE DELETE ON "legacy_fact_withdrawals" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_heads_insert" AFTER INSERT ON "legacy_http_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_heads_update" BEFORE UPDATE ON "legacy_http_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_heads_delete" BEFORE DELETE ON "legacy_http_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_revisions_insert" AFTER INSERT ON "legacy_http_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_revisions_update" BEFORE UPDATE ON "legacy_http_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_http_revisions_delete" BEFORE DELETE ON "legacy_http_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_refs_insert" AFTER INSERT ON "legacy_refs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_refs_update" BEFORE UPDATE ON "legacy_refs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_refs_delete" BEFORE DELETE ON "legacy_refs" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_fact_parts_insert" AFTER INSERT ON "legacy_tool_fact_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_fact_parts_update" BEFORE UPDATE ON "legacy_tool_fact_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_fact_parts_delete" BEFORE DELETE ON "legacy_tool_fact_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_facts_insert" AFTER INSERT ON "legacy_tool_facts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_facts_update" BEFORE UPDATE ON "legacy_tool_facts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_legacy_tool_facts_delete" BEFORE DELETE ON "legacy_tool_facts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_documents_insert" AFTER INSERT ON "lexical_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_documents_update" BEFORE UPDATE ON "lexical_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_documents_delete" BEFORE DELETE ON "lexical_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_heads_insert" AFTER INSERT ON "lexical_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_heads_update" BEFORE UPDATE ON "lexical_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_heads_delete" BEFORE DELETE ON "lexical_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_revisions_insert" AFTER INSERT ON "lexical_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_revisions_update" BEFORE UPDATE ON "lexical_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_policy_revisions_delete" BEFORE DELETE ON "lexical_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_schedule_state_insert" AFTER INSERT ON "lexical_schedule_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_schedule_state_update" BEFORE UPDATE ON "lexical_schedule_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_lexical_schedule_state_delete" BEFORE DELETE ON "lexical_schedule_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_memory_caches_insert" AFTER INSERT ON "memory_caches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_memory_caches_update" BEFORE UPDATE ON "memory_caches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_memory_caches_delete" BEFORE DELETE ON "memory_caches" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "cache_revisions" scope_parent_0 WHERE scope_parent_0."cache_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_events_insert" AFTER INSERT ON "migration_decision_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_events_update" BEFORE UPDATE ON "migration_decision_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_events_delete" BEFORE DELETE ON "migration_decision_events" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_heads_insert" AFTER INSERT ON "migration_decision_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."event_id" AND scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."event_id" AND scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_heads_update" BEFORE UPDATE ON "migration_decision_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."event_id" AND scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."event_id" AND scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."event_id" AND scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."event_id" AND scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_decision_heads_delete" BEFORE DELETE ON "migration_decision_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."event_id" AND scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."event_id" AND scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_holds_insert" AFTER INSERT ON "migration_review_holds" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_holds_update" BEFORE UPDATE ON "migration_review_holds" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_holds_delete" BEFORE DELETE ON "migration_review_holds" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_resolutions_insert" AFTER INSERT ON "migration_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_resolutions_update" BEFORE UPDATE ON "migration_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=NEW."batch_id" AND scope_parent_0."review_id"=NEW."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_migration_review_resolutions_delete" BEFORE DELETE ON "migration_review_resolutions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_review_holds" scope_parent_0 WHERE scope_parent_0."batch_id"=OLD."batch_id" AND scope_parent_0."review_id"=OLD."review_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configuration_heads_insert" AFTER INSERT ON "model_configuration_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configuration_heads_update" BEFORE UPDATE ON "model_configuration_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configuration_heads_delete" BEFORE DELETE ON "model_configuration_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configurations_insert" AFTER INSERT ON "model_configurations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configurations_update" BEFORE UPDATE ON "model_configurations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_model_configurations_delete" BEFORE DELETE ON "model_configurations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_insert" AFTER INSERT ON "outbox" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_update" BEFORE UPDATE ON "outbox" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_delete" BEFORE DELETE ON "outbox" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_deliveries_insert" AFTER INSERT ON "outbox_deliveries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=NEW."event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=NEW."event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_deliveries_update" BEFORE UPDATE ON "outbox_deliveries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=OLD."event_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=NEW."event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=OLD."event_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=NEW."event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_outbox_deliveries_delete" BEFORE DELETE ON "outbox_deliveries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=OLD."event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "outbox" scope_parent_0 WHERE scope_parent_0."event_id"=OLD."event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_pipeline_cursors_insert" AFTER INSERT ON "pipeline_cursors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_pipeline_cursors_update" BEFORE UPDATE ON "pipeline_cursors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_pipeline_cursors_delete" BEFORE DELETE ON "pipeline_cursors" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_document_baselines_insert" AFTER INSERT ON "plugin_document_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_document_baselines_update" BEFORE UPDATE ON "plugin_document_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_document_baselines_delete" BEFORE DELETE ON "plugin_document_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_documents_insert" AFTER INSERT ON "plugin_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=NEW."cache_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=NEW."cache_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_documents_update" BEFORE UPDATE ON "plugin_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=OLD."cache_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=NEW."cache_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=OLD."cache_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=NEW."cache_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_documents_delete" BEFORE DELETE ON "plugin_documents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=OLD."cache_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "memory_caches" scope_parent_0 WHERE scope_parent_0."id"=OLD."cache_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_heads_insert" AFTER INSERT ON "plugin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_heads_update" BEFORE UPDATE ON "plugin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_heads_delete" BEFORE DELETE ON "plugin_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_revisions_insert" AFTER INSERT ON "plugin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_revisions_update" BEFORE UPDATE ON "plugin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_revisions_delete" BEFORE DELETE ON "plugin_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_runtime_state_insert" AFTER INSERT ON "plugin_runtime_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_runtime_state_update" BEFORE UPDATE ON "plugin_runtime_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_runtime_state_delete" BEFORE DELETE ON "plugin_runtime_state" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_heads_insert" AFTER INSERT ON "plugin_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_heads_update" BEFORE UPDATE ON "plugin_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_heads_delete" BEFORE DELETE ON "plugin_state_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_revisions_insert" AFTER INSERT ON "plugin_state_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_revisions_update" BEFORE UPDATE ON "plugin_state_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_state_revisions_delete" BEFORE DELETE ON "plugin_state_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_attempts_insert" AFTER INSERT ON "plugin_sync_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_attempts_update" BEFORE UPDATE ON "plugin_sync_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_attempts_delete" BEFORE DELETE ON "plugin_sync_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_results_insert" AFTER INSERT ON "plugin_sync_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_results_update" BEFORE UPDATE ON "plugin_sync_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_plugin_sync_results_delete" BEFORE DELETE ON "plugin_sync_results" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_sync_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_heads_insert" AFTER INSERT ON "predicate_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_heads_update" BEFORE UPDATE ON "predicate_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_heads_delete" BEFORE DELETE ON "predicate_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_revisions_insert" AFTER INSERT ON "predicate_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_revisions_update" BEFORE UPDATE ON "predicate_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_predicate_policy_revisions_delete" BEFORE DELETE ON "predicate_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_heads_insert" AFTER INSERT ON "profile_binding_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_heads_update" BEFORE UPDATE ON "profile_binding_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_heads_delete" BEFORE DELETE ON "profile_binding_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_revisions_insert" AFTER INSERT ON "profile_binding_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."revision"=NEW."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=NEW."file_id" AND scope_parent_0."revision"=NEW."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."revision"=NEW."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=NEW."file_id" AND scope_parent_0."revision"=NEW."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_revisions_update" BEFORE UPDATE ON "profile_binding_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."revision"=OLD."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=OLD."file_id" AND scope_parent_0."revision"=OLD."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."revision"=NEW."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=NEW."file_id" AND scope_parent_0."revision"=NEW."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."revision"=OLD."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=OLD."file_id" AND scope_parent_0."revision"=OLD."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."source_id" AND scope_parent_0."revision"=NEW."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=NEW."file_id" AND scope_parent_0."revision"=NEW."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=NEW."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_binding_revisions_delete" BEFORE DELETE ON "profile_binding_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."revision"=OLD."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=OLD."file_id" AND scope_parent_0."revision"=OLD."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."source_id" AND scope_parent_0."revision"=OLD."source_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_file_revisions" scope_parent_0 WHERE scope_parent_0."file_id"=OLD."file_id" AND scope_parent_0."revision"=OLD."file_revision" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_delivery_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."delivery_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "plugin_documents" scope_parent_0 WHERE scope_parent_0."id"=OLD."document_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_delivery_requests_insert" AFTER INSERT ON "profile_delivery_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=NEW."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=NEW."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_delivery_requests_update" BEFORE UPDATE ON "profile_delivery_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=OLD."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=NEW."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=OLD."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=NEW."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_delivery_requests_delete" BEFORE DELETE ON "profile_delivery_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=OLD."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "profile_presets" scope_parent_0 WHERE scope_parent_0."id"=OLD."preset_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_file_revisions_insert" AFTER INSERT ON "profile_file_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_file_revisions_update" BEFORE UPDATE ON "profile_file_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_file_revisions_delete" BEFORE DELETE ON "profile_file_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_files_insert" AFTER INSERT ON "profile_files" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_files_update" BEFORE UPDATE ON "profile_files" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_files_delete" BEFORE DELETE ON "profile_files" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_preset_revisions_insert" AFTER INSERT ON "profile_preset_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_preset_revisions_update" BEFORE UPDATE ON "profile_preset_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_preset_revisions_delete" BEFORE DELETE ON "profile_preset_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_presets_insert" AFTER INSERT ON "profile_presets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_presets_update" BEFORE UPDATE ON "profile_presets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_presets_delete" BEFORE DELETE ON "profile_presets" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selection_revisions_insert" AFTER INSERT ON "profile_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selection_revisions_update" BEFORE UPDATE ON "profile_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selection_revisions_delete" BEFORE DELETE ON "profile_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selections_insert" AFTER INSERT ON "profile_selections" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selections_update" BEFORE UPDATE ON "profile_selections" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_profile_selections_delete" BEFORE DELETE ON "profile_selections" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_heads_insert" AFTER INSERT ON "promotion_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_heads_update" BEFORE UPDATE ON "promotion_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_heads_delete" BEFORE DELETE ON "promotion_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_revisions_insert" AFTER INSERT ON "promotion_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_revisions_update" BEFORE UPDATE ON "promotion_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_policy_revisions_delete" BEFORE DELETE ON "promotion_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_records_insert" AFTER INSERT ON "promotion_records" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."revision"=NEW."acceptance_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."revision"=NEW."acceptance_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_records_update" BEFORE UPDATE ON "promotion_records" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."revision"=OLD."acceptance_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."revision"=NEW."acceptance_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."revision"=OLD."acceptance_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=NEW."assertion_id" AND scope_parent_0."revision"=NEW."acceptance_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_promotion_records_delete" BEFORE DELETE ON "promotion_records" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."revision"=OLD."acceptance_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "acceptance_history" scope_parent_0 WHERE scope_parent_0."assertion_id"=OLD."assertion_id" AND scope_parent_0."revision"=OLD."acceptance_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_body_payloads_insert" AFTER INSERT ON "read_body_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_body_payloads_update" BEFORE UPDATE ON "read_body_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_body_payloads_delete" BEFORE DELETE ON "read_body_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_evidence_payloads_insert" AFTER INSERT ON "read_evidence_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_evidence_payloads_update" BEFORE UPDATE ON "read_evidence_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_read_evidence_payloads_delete" BEFORE DELETE ON "read_evidence_payloads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_heads_insert" AFTER INSERT ON "resident_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_heads_update" BEFORE UPDATE ON "resident_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_heads_delete" BEFORE DELETE ON "resident_policy_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_revisions_insert" AFTER INSERT ON "resident_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_revisions_update" BEFORE UPDATE ON "resident_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_policy_revisions_delete" BEFORE DELETE ON "resident_policy_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summaries_insert" AFTER INSERT ON "resident_summaries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summaries_update" BEFORE UPDATE ON "resident_summaries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summaries_delete" BEFORE DELETE ON "resident_summaries" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_evidence_insert" AFTER INSERT ON "resident_summary_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_evidence_update" BEFORE UPDATE ON "resident_summary_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_evidence_delete" BEFORE DELETE ON "resident_summary_evidence" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "resident_summary_requests" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_heads_insert" AFTER INSERT ON "resident_summary_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_heads_update" BEFORE UPDATE ON "resident_summary_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_heads_delete" BEFORE DELETE ON "resident_summary_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_requests_insert" AFTER INSERT ON "resident_summary_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_requests_update" BEFORE UPDATE ON "resident_summary_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=NEW."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_resident_summary_requests_delete" BEFORE DELETE ON "resident_summary_requests" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "jobs" scope_parent_0 WHERE scope_parent_0."id"=OLD."job_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_heads_insert" AFTER INSERT ON "review_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_heads_update" BEFORE UPDATE ON "review_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_heads_delete" BEFORE DELETE ON "review_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_revisions_insert" AFTER INSERT ON "review_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_revisions_update" BEFORE UPDATE ON "review_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_review_revisions_delete" BEFORE DELETE ON "review_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_grants_insert" AFTER INSERT ON "scope_grants" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_grants_update" BEFORE UPDATE ON "scope_grants" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_grants_delete" BEFORE DELETE ON "scope_grants" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_heads_insert" AFTER INSERT ON "scope_maintenance_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_heads_update" BEFORE UPDATE ON "scope_maintenance_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_heads_delete" BEFORE DELETE ON "scope_maintenance_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_revisions_insert" AFTER INSERT ON "scope_maintenance_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_revisions_update" BEFORE UPDATE ON "scope_maintenance_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scope_maintenance_revisions_delete" BEFORE DELETE ON "scope_maintenance_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scopes_insert" AFTER INSERT ON "scopes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scopes_update" BEFORE UPDATE ON "scopes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."id" AS scope_id UNION SELECT NEW."id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."id" AS scope_id UNION SELECT NEW."id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_scopes_delete" BEFORE DELETE ON "scopes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshot_parts_insert" AFTER INSERT ON "session_snapshot_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshot_parts_update" BEFORE UPDATE ON "session_snapshot_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshot_parts_delete" BEFORE DELETE ON "session_snapshot_parts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshots_insert" AFTER INSERT ON "session_snapshots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshots_update" BEFORE UPDATE ON "session_snapshots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_session_snapshots_delete" BEFORE DELETE ON "session_snapshots" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_link_observations_insert" AFTER INSERT ON "skill_git_link_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_link_observations_update" BEFORE UPDATE ON "skill_git_link_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=NEW."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_link_observations_delete" BEFORE DELETE ON "skill_git_link_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_repository_observations" scope_parent_0 WHERE scope_parent_0."job_id"=OLD."observation_job_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_links_insert" AFTER INSERT ON "skill_git_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_links_update" BEFORE UPDATE ON "skill_git_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_links_delete" BEFORE DELETE ON "skill_git_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_publication_links_insert" AFTER INSERT ON "skill_git_publication_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_publication_links_update" BEFORE UPDATE ON "skill_git_publication_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=NEW."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=NEW."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_git_publication_links_delete" BEFORE DELETE ON "skill_git_publication_links" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT scope_parent_0."scope_id" AS scope_id FROM "git_publication_confirmations" scope_parent_0 WHERE scope_parent_0."publication_id"=OLD."publication_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "skill_git_links" scope_parent_0 WHERE scope_parent_0."id"=OLD."link_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_heads_insert" AFTER INSERT ON "skill_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_heads_update" BEFORE UPDATE ON "skill_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_heads_delete" BEFORE DELETE ON "skill_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_revisions_insert" AFTER INSERT ON "skill_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_revisions_update" BEFORE UPDATE ON "skill_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_skill_revisions_delete" BEFORE DELETE ON "skill_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestation_heads_insert" AFTER INSERT ON "source_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestation_heads_update" BEFORE UPDATE ON "source_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestation_heads_delete" BEFORE DELETE ON "source_attestation_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestations_insert" AFTER INSERT ON "source_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestations_update" BEFORE UPDATE ON "source_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_attestations_delete" BEFORE DELETE ON "source_attestations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_revisions_insert" AFTER INSERT ON "source_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_revisions_update" BEFORE UPDATE ON "source_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_source_revisions_delete" BEFORE DELETE ON "source_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_sources_insert" AFTER INSERT ON "sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_sources_update" BEFORE UPDATE ON "sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=NEW."id" AND scope_parent_0."revision"=NEW."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_sources_delete" BEFORE DELETE ON "sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "source_revisions" scope_parent_0 WHERE scope_parent_0."source_id"=OLD."id" AND scope_parent_0."revision"=OLD."current_revision") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_attempts_insert" AFTER INSERT ON "trilium_adoption_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_attempts_update" BEFORE UPDATE ON "trilium_adoption_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_attempts_delete" BEFORE DELETE ON "trilium_adoption_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_cancellations_insert" AFTER INSERT ON "trilium_adoption_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_cancellations_update" BEFORE UPDATE ON "trilium_adoption_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_cancellations_delete" BEFORE DELETE ON "trilium_adoption_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_confirmations_insert" AFTER INSERT ON "trilium_adoption_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_confirmations_update" BEFORE UPDATE ON "trilium_adoption_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=NEW."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoption_confirmations_delete" BEFORE DELETE ON "trilium_adoption_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_adoptions" scope_parent_0 WHERE scope_parent_0."id"=OLD."adoption_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoptions_insert" AFTER INSERT ON "trilium_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=NEW."entity_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=NEW."entity_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoptions_update" BEFORE UPDATE ON "trilium_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=OLD."entity_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=NEW."entity_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=OLD."entity_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=NEW."entity_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_adoptions_delete" BEFORE DELETE ON "trilium_adoptions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=OLD."entity_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "entities" scope_parent_0 WHERE scope_parent_0."id"=OLD."entity_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_bindings_insert" AFTER INSERT ON "trilium_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_bindings_update" BEFORE UPDATE ON "trilium_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_bindings_delete" BEFORE DELETE ON "trilium_bindings" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_heads_insert" AFTER INSERT ON "trilium_connection_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_heads_update" BEFORE UPDATE ON "trilium_connection_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_heads_delete" BEFORE DELETE ON "trilium_connection_heads" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_revisions_insert" AFTER INSERT ON "trilium_connection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_revisions_update" BEFORE UPDATE ON "trilium_connection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_connection_revisions_delete" BEFORE DELETE ON "trilium_connection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_attempts_insert" AFTER INSERT ON "trilium_identity_review_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_attempts_update" BEFORE UPDATE ON "trilium_identity_review_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_attempts_delete" BEFORE DELETE ON "trilium_identity_review_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_cancellations_insert" AFTER INSERT ON "trilium_identity_review_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_cancellations_update" BEFORE UPDATE ON "trilium_identity_review_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_cancellations_delete" BEFORE DELETE ON "trilium_identity_review_cancellations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_confirmations_insert" AFTER INSERT ON "trilium_identity_review_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_confirmations_update" BEFORE UPDATE ON "trilium_identity_review_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_confirmations_delete" BEFORE DELETE ON "trilium_identity_review_confirmations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_observations_insert" AFTER INSERT ON "trilium_identity_review_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_observations_update" BEFORE UPDATE ON "trilium_identity_review_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_review_observations_delete" BEFORE DELETE ON "trilium_identity_review_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_reviews_insert" AFTER INSERT ON "trilium_identity_reviews" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."binding_event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."binding_event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_reviews_update" BEFORE UPDATE ON "trilium_identity_reviews" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."binding_event_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."binding_event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."binding_event_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=NEW."binding_event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_identity_reviews_delete" BEFORE DELETE ON "trilium_identity_reviews" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."binding_event_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "migration_decision_events" scope_parent_0 WHERE scope_parent_0."id"=OLD."binding_event_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_note_selection_revisions_insert" AFTER INSERT ON "trilium_note_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_note_selection_revisions_update" BEFORE UPDATE ON "trilium_note_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_note_selection_revisions_delete" BEFORE DELETE ON "trilium_note_selection_revisions" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_notes_insert" AFTER INSERT ON "trilium_notes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_notes_update" BEFORE UPDATE ON "trilium_notes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=NEW."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_notes_delete" BEFORE DELETE ON "trilium_notes" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "import_batches" scope_parent_0 WHERE scope_parent_0."id"=OLD."batch_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_attempts_insert" AFTER INSERT ON "trilium_push_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=NEW."intent_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=NEW."intent_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_attempts_update" BEFORE UPDATE ON "trilium_push_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=OLD."intent_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=NEW."intent_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=OLD."intent_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=NEW."intent_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_attempts_delete" BEFORE DELETE ON "trilium_push_attempts" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=OLD."intent_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_write_intents" scope_parent_0 WHERE scope_parent_0."id"=OLD."intent_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_observations_insert" AFTER INSERT ON "trilium_push_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_observations_update" BEFORE UPDATE ON "trilium_push_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=NEW."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_push_observations_delete" BEFORE DELETE ON "trilium_push_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_push_attempts" scope_parent_0 WHERE scope_parent_0."id"=OLD."attempt_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_baselines_insert" AFTER INSERT ON "trilium_sync_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_baselines_update" BEFORE UPDATE ON "trilium_sync_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_baselines_delete" BEFORE DELETE ON "trilium_sync_baselines" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_html_observations_insert" AFTER INSERT ON "trilium_sync_html_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_html_observations_update" BEFORE UPDATE ON "trilium_sync_html_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_html_observations_delete" BEFORE DELETE ON "trilium_sync_html_observations" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_maps_insert" AFTER INSERT ON "trilium_sync_maps" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_maps_update" BEFORE UPDATE ON "trilium_sync_maps" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_maps_delete" BEFORE DELETE ON "trilium_sync_maps" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_plans_insert" AFTER INSERT ON "trilium_sync_plans" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_plans_update" BEFORE UPDATE ON "trilium_sync_plans" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT NEW."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_plans_delete" BEFORE DELETE ON "trilium_sync_plans" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_sources_insert" AFTER INSERT ON "trilium_sync_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_sources_update" BEFORE UPDATE ON "trilium_sync_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_sync_sources_delete" BEFORE DELETE ON "trilium_sync_sources" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_write_intents_insert" AFTER INSERT ON "trilium_write_intents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_write_intents_update" BEFORE UPDATE ON "trilium_write_intents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id" UNION SELECT NEW."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=NEW."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=NEW."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;

CREATE TRIGGER "scope_mutation_track_trilium_write_intents_delete" BEFORE DELETE ON "trilium_write_intents" BEGIN
 UPDATE scope_mutation_epochs SET revision=revision+1 WHERE scope_id IN (SELECT scope_id FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IS NOT NULL);
 INSERT INTO scope_mutation_epochs(scope_id,revision) SELECT scope_id,1 FROM (SELECT OLD."scope_id" AS scope_id UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_maps" scope_parent_0 WHERE scope_parent_0."id"=OLD."mapping_id" UNION SELECT scope_parent_0."scope_id" AS scope_id FROM "trilium_sync_plans" scope_parent_0 WHERE scope_parent_0."id"=OLD."plan_id") WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM scope_mutation_epochs);
END;
