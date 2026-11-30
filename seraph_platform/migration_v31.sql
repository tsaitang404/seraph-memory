-- User-maintained profile configuration, isolated from generic evidence sources.
CREATE TABLE profile_presets (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id), name_key TEXT NOT NULL,
 revision INTEGER NOT NULL, UNIQUE(scope_id,name_key), UNIQUE(id,scope_id)
);
CREATE TABLE profile_preset_revisions (
 preset_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 name TEXT NOT NULL, description TEXT NOT NULL, reason TEXT NOT NULL,
 principal_id TEXT NOT NULL REFERENCES principals(id), operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(preset_id,revision), FOREIGN KEY(preset_id,scope_id) REFERENCES profile_presets(id,scope_id)
);
CREATE TABLE profile_files (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL, preset_id TEXT NOT NULL,
 owner_id TEXT REFERENCES principals(id), path TEXT NOT NULL, path_key TEXT NOT NULL,
 category TEXT NOT NULL CHECK(category IN ('identity','user','other')), revision INTEGER NOT NULL,
 UNIQUE(id,scope_id), FOREIGN KEY(preset_id,scope_id) REFERENCES profile_presets(id,scope_id)
);
CREATE UNIQUE INDEX profile_file_identity ON profile_files(scope_id,preset_id,COALESCE(owner_id,''),path_key);
CREATE TABLE profile_file_revisions (
 file_id TEXT NOT NULL, scope_id TEXT NOT NULL, revision INTEGER NOT NULL,
 content TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), load_order INTEGER NOT NULL CHECK(load_order BETWEEN 0 AND 999),
 copied_from_json TEXT, reason TEXT NOT NULL, principal_id TEXT NOT NULL REFERENCES principals(id),
 operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(file_id,revision), FOREIGN KEY(file_id,scope_id) REFERENCES profile_files(id,scope_id)
);
CREATE TABLE profile_selections (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 preset_id TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(scope_id,principal_id), FOREIGN KEY(preset_id,scope_id) REFERENCES profile_presets(id,scope_id)
);
CREATE TABLE profile_selection_revisions (
 scope_id TEXT NOT NULL REFERENCES scopes(id), principal_id TEXT NOT NULL REFERENCES principals(id),
 revision INTEGER NOT NULL, preset_id TEXT NOT NULL, preset_revision INTEGER NOT NULL,
 reason TEXT NOT NULL, operation_id TEXT NOT NULL, created_at REAL NOT NULL,
 PRIMARY KEY(scope_id,principal_id,revision), FOREIGN KEY(preset_id,scope_id) REFERENCES profile_presets(id,scope_id)
);
CREATE TRIGGER immutable_profile_preset_update BEFORE UPDATE ON profile_preset_revisions BEGIN SELECT RAISE(ABORT,'immutable profile revision'); END;
CREATE TRIGGER immutable_profile_preset_delete BEFORE DELETE ON profile_preset_revisions BEGIN SELECT RAISE(ABORT,'immutable profile revision'); END;
CREATE TRIGGER immutable_profile_file_update BEFORE UPDATE ON profile_file_revisions BEGIN SELECT RAISE(ABORT,'immutable profile file revision'); END;
CREATE TRIGGER immutable_profile_file_delete BEFORE DELETE ON profile_file_revisions BEGIN SELECT RAISE(ABORT,'immutable profile file revision'); END;
CREATE TRIGGER immutable_profile_selection_update BEFORE UPDATE ON profile_selection_revisions BEGIN SELECT RAISE(ABORT,'immutable profile selection revision'); END;
CREATE TRIGGER immutable_profile_selection_delete BEFORE DELETE ON profile_selection_revisions BEGIN SELECT RAISE(ABORT,'immutable profile selection revision'); END;
