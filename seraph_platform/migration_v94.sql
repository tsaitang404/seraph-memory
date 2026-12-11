-- Scope-first covering lookup for current assertion heads. No business rows,
-- authority rules, identity keys or historical revisions are changed.
CREATE INDEX assertions_scope_current ON assertions(scope_id,id,current_revision);
