-- Preserve historical edges without inferring their contributors or creation times.
CREATE TABLE evidence_contributions (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT CHECK(sequence>0),
 id TEXT NOT NULL UNIQUE,
 workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 scope_id TEXT NOT NULL REFERENCES scopes(id),
 assertion_id TEXT NOT NULL, assertion_revision INTEGER NOT NULL,
 source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
 origin_kind TEXT NOT NULL CHECK(origin_kind IN ('legacy_unknown','assertion.create','assertion.revise')),
 principal_id TEXT, operation_id TEXT, edge_added INTEGER, created_at REAL,
 UNIQUE(workspace_id,principal_id,operation_id),
 FOREIGN KEY(assertion_id,assertion_revision,scope_id) REFERENCES assertion_revisions(assertion_id,revision,scope_id),
 FOREIGN KEY(source_id,source_revision,scope_id) REFERENCES source_revisions(source_id,revision,scope_id),
 FOREIGN KEY(assertion_id,assertion_revision,source_id,source_revision) REFERENCES assertion_evidence(assertion_id,assertion_revision,source_id,source_revision),
 FOREIGN KEY(workspace_id,principal_id,operation_id) REFERENCES operations(workspace_id,principal_id,operation_id) DEFERRABLE INITIALLY DEFERRED,
 CHECK((origin_kind='legacy_unknown' AND principal_id IS NULL AND operation_id IS NULL AND edge_added IS NULL AND created_at IS NULL)
    OR (origin_kind!='legacy_unknown' AND principal_id IS NOT NULL AND operation_id IS NOT NULL AND edge_added IS NOT NULL AND edge_added IN (0,1) AND created_at IS NOT NULL))
);
CREATE INDEX evidence_contributions_edge ON evidence_contributions(scope_id,assertion_id,assertion_revision,sequence);
CREATE INDEX evidence_contributions_source ON evidence_contributions(scope_id,assertion_id,assertion_revision,source_id,source_revision);
CREATE INDEX evidence_contributions_unknown ON evidence_contributions(scope_id,assertion_id,assertion_revision) WHERE origin_kind='legacy_unknown';
INSERT INTO evidence_contributions(id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,origin_kind)
 SELECT 'legacy:'||json_array(e.scope_id,e.assertion_id,e.assertion_revision,e.source_id,e.source_revision),
 s.workspace_id,e.scope_id,e.assertion_id,e.assertion_revision,e.source_id,e.source_revision,'legacy_unknown'
 FROM assertion_evidence e JOIN scopes s ON s.id=e.scope_id
 ORDER BY e.scope_id,e.assertion_id,e.assertion_revision,e.source_id,e.source_revision;
CREATE TRIGGER evidence_contributions_no_update BEFORE UPDATE ON evidence_contributions
BEGIN SELECT RAISE(ABORT,'immutable evidence contribution'); END;
CREATE TRIGGER evidence_contributions_no_delete BEFORE DELETE ON evidence_contributions
BEGIN SELECT RAISE(ABORT,'immutable evidence contribution'); END;
