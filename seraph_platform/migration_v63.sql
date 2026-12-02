-- Ordinary-table mutation coverage only. FTS and SQLite bookkeeping remain outside.
-- Incremental reads are not enabled by this migration.
CREATE TABLE read_mutation_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT CHECK(typeof(sequence)='integer' AND sequence>0),
 table_name TEXT NOT NULL CHECK(typeof(table_name)='text' AND length(table_name)>0),
 operation TEXT NOT NULL CHECK(operation IN ('INSERT','UPDATE','DELETE'))
);

CREATE TRIGGER read_mutation_events_no_update BEFORE UPDATE ON read_mutation_events BEGIN SELECT RAISE(ABORT,'Mutation history is immutable.'); END;

CREATE TRIGGER read_mutation_events_no_delete BEFORE DELETE ON read_mutation_events WHEN OLD.sequence>COALESCE((SELECT MAX(sequence) FROM read_mutation_events),0)-65536 BEGIN SELECT RAISE(ABORT,'Retained mutation history is immutable.'); END;

CREATE TRIGGER read_mutation_events_no_replace BEFORE INSERT ON read_mutation_events WHEN NEW.sequence!=-1 AND NEW.sequence<=COALESCE((SELECT MAX(sequence) FROM read_mutation_events),0) BEGIN SELECT RAISE(ABORT,'Mutation history only appends.'); END;

CREATE TRIGGER read_mutation_events_trim AFTER INSERT ON read_mutation_events BEGIN DELETE FROM read_mutation_events WHERE sequence<=NEW.sequence-65536; END;

CREATE TRIGGER "read_mutation_track_acceptance_history_insert" AFTER INSERT ON "acceptance_history" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptance_history','INSERT'); END;

CREATE TRIGGER "read_mutation_track_acceptance_history_update" AFTER UPDATE ON "acceptance_history" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptance_history','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_acceptance_history_delete" AFTER DELETE ON "acceptance_history" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptance_history','DELETE'); END;

CREATE TRIGGER "read_mutation_track_acceptances_insert" AFTER INSERT ON "acceptances" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptances','INSERT'); END;

CREATE TRIGGER "read_mutation_track_acceptances_update" AFTER UPDATE ON "acceptances" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptances','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_acceptances_delete" AFTER DELETE ON "acceptances" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('acceptances','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertion_evidence_insert" AFTER INSERT ON "assertion_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_evidence','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_evidence_update" AFTER UPDATE ON "assertion_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_evidence','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_evidence_delete" AFTER DELETE ON "assertion_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_evidence','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertion_keys_insert" AFTER INSERT ON "assertion_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_keys','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_keys_update" AFTER UPDATE ON "assertion_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_keys','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_keys_delete" AFTER DELETE ON "assertion_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_keys','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertion_revisions_insert" AFTER INSERT ON "assertion_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_revisions_update" AFTER UPDATE ON "assertion_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_revisions_delete" AFTER DELETE ON "assertion_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertion_vectors_insert" AFTER INSERT ON "assertion_vectors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_vectors','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertion_vectors_update" AFTER UPDATE ON "assertion_vectors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_vectors','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertion_vectors_delete" AFTER DELETE ON "assertion_vectors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertion_vectors','DELETE'); END;

CREATE TRIGGER "read_mutation_track_assertions_insert" AFTER INSERT ON "assertions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_assertions_update" AFTER UPDATE ON "assertions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_assertions_delete" AFTER DELETE ON "assertions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('assertions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_heads_insert" AFTER INSERT ON "automation_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_heads_update" AFTER UPDATE ON "automation_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_heads_delete" AFTER DELETE ON "automation_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_revisions_insert" AFTER INSERT ON "automation_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_revisions_update" AFTER UPDATE ON "automation_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_automation_policy_revisions_delete" AFTER DELETE ON "automation_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('automation_policy_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_cache_compressions_insert" AFTER INSERT ON "cache_compressions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_compressions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_cache_compressions_update" AFTER UPDATE ON "cache_compressions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_compressions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_cache_compressions_delete" AFTER DELETE ON "cache_compressions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_compressions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_cache_revisions_insert" AFTER INSERT ON "cache_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_cache_revisions_update" AFTER UPDATE ON "cache_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_cache_revisions_delete" AFTER DELETE ON "cache_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('cache_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_context_pin_heads_insert" AFTER INSERT ON "context_pin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_context_pin_heads_update" AFTER UPDATE ON "context_pin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_context_pin_heads_delete" AFTER DELETE ON "context_pin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_context_pin_revisions_insert" AFTER INSERT ON "context_pin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_context_pin_revisions_update" AFTER UPDATE ON "context_pin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_context_pin_revisions_delete" AFTER DELETE ON "context_pin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('context_pin_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_entities_insert" AFTER INSERT ON "entities" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entities','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entities_update" AFTER UPDATE ON "entities" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entities','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entities_delete" AFTER DELETE ON "entities" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entities','DELETE'); END;

CREATE TRIGGER "read_mutation_track_entity_keys_insert" AFTER INSERT ON "entity_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_keys','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_keys_update" AFTER UPDATE ON "entity_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_keys','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_keys_delete" AFTER DELETE ON "entity_keys" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_keys','DELETE'); END;

CREATE TRIGGER "read_mutation_track_entity_revisions_insert" AFTER INSERT ON "entity_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_revisions_update" AFTER UPDATE ON "entity_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_revisions_delete" AFTER DELETE ON "entity_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_entity_type_revisions_insert" AFTER INSERT ON "entity_type_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_type_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_entity_type_revisions_update" AFTER UPDATE ON "entity_type_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_type_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_entity_type_revisions_delete" AFTER DELETE ON "entity_type_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('entity_type_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_insert" AFTER INSERT ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','INSERT'); END;

CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_update" AFTER UPDATE ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_evidence_contribution_withdrawals_delete" AFTER DELETE ON "evidence_contribution_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contribution_withdrawals','DELETE'); END;

CREATE TRIGGER "read_mutation_track_evidence_contributions_insert" AFTER INSERT ON "evidence_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contributions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_evidence_contributions_update" AFTER UPDATE ON "evidence_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contributions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_evidence_contributions_delete" AFTER DELETE ON "evidence_contributions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_contributions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_evidence_producer_bindings_insert" AFTER INSERT ON "evidence_producer_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_producer_bindings','INSERT'); END;

CREATE TRIGGER "read_mutation_track_evidence_producer_bindings_update" AFTER UPDATE ON "evidence_producer_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_producer_bindings','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_evidence_producer_bindings_delete" AFTER DELETE ON "evidence_producer_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('evidence_producer_bindings','DELETE'); END;

CREATE TRIGGER "read_mutation_track_extraction_claims_insert" AFTER INSERT ON "extraction_claims" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_claims','INSERT'); END;

CREATE TRIGGER "read_mutation_track_extraction_claims_update" AFTER UPDATE ON "extraction_claims" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_claims','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_extraction_claims_delete" AFTER DELETE ON "extraction_claims" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_claims','DELETE'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_events_insert" AFTER INSERT ON "extraction_review_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_events','INSERT'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_events_update" AFTER UPDATE ON "extraction_review_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_events','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_events_delete" AFTER DELETE ON "extraction_review_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_events','DELETE'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_resolutions_insert" AFTER INSERT ON "extraction_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_resolutions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_resolutions_update" AFTER UPDATE ON "extraction_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_resolutions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_extraction_review_resolutions_delete" AFTER DELETE ON "extraction_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_review_resolutions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_local_stops_insert" AFTER INSERT ON "forgetting_local_stops" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_local_stops','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_local_stops_update" AFTER UPDATE ON "forgetting_local_stops" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_local_stops','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_local_stops_delete" AFTER DELETE ON "forgetting_local_stops" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_local_stops','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_heads_insert" AFTER INSERT ON "forgetting_recovery_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_heads_update" AFTER UPDATE ON "forgetting_recovery_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_heads_delete" AFTER DELETE ON "forgetting_recovery_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_revisions_insert" AFTER INSERT ON "forgetting_recovery_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_revisions_update" AFTER UPDATE ON "forgetting_recovery_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_recovery_revisions_delete" AFTER DELETE ON "forgetting_recovery_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_recovery_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_heads_insert" AFTER INSERT ON "forgetting_request_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_heads_update" AFTER UPDATE ON "forgetting_request_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_heads_delete" AFTER DELETE ON "forgetting_request_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_revisions_insert" AFTER INSERT ON "forgetting_request_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_revisions_update" AFTER UPDATE ON "forgetting_request_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_revisions_delete" AFTER DELETE ON "forgetting_request_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_targets_insert" AFTER INSERT ON "forgetting_request_targets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_targets','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_targets_update" AFTER UPDATE ON "forgetting_request_targets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_targets','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_request_targets_delete" AFTER DELETE ON "forgetting_request_targets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_request_targets','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_requests_insert" AFTER INSERT ON "forgetting_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_requests','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_requests_update" AFTER UPDATE ON "forgetting_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_requests','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_requests_delete" AFTER DELETE ON "forgetting_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_requests','DELETE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_source_blocks_insert" AFTER INSERT ON "forgetting_source_blocks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_source_blocks','INSERT'); END;

CREATE TRIGGER "read_mutation_track_forgetting_source_blocks_update" AFTER UPDATE ON "forgetting_source_blocks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_source_blocks','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_forgetting_source_blocks_delete" AFTER DELETE ON "forgetting_source_blocks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('forgetting_source_blocks','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_reconciliations_insert" AFTER INSERT ON "gateway_approval_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_reconciliations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_reconciliations_update" AFTER UPDATE ON "gateway_approval_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_reconciliations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_reconciliations_delete" AFTER DELETE ON "gateway_approval_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_reconciliations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_uses_insert" AFTER INSERT ON "gateway_approval_uses" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_uses','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_uses_update" AFTER UPDATE ON "gateway_approval_uses" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_uses','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_approval_uses_delete" AFTER DELETE ON "gateway_approval_uses" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_approval_uses','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_authorization_bindings_insert" AFTER INSERT ON "gateway_authorization_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_authorization_bindings','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_authorization_bindings_update" AFTER UPDATE ON "gateway_authorization_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_authorization_bindings','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_authorization_bindings_delete" AFTER DELETE ON "gateway_authorization_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_authorization_bindings','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_approvals_insert" AFTER INSERT ON "gateway_call_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_approvals','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_approvals_update" AFTER UPDATE ON "gateway_call_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_approvals','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_approvals_delete" AFTER DELETE ON "gateway_call_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_approvals','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_attempts_insert" AFTER INSERT ON "gateway_call_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_attempts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_attempts_update" AFTER UPDATE ON "gateway_call_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_attempts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_attempts_delete" AFTER DELETE ON "gateway_call_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_attempts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_executors_insert" AFTER INSERT ON "gateway_call_executors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_executors','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_executors_update" AFTER UPDATE ON "gateway_call_executors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_executors','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_executors_delete" AFTER DELETE ON "gateway_call_executors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_executors','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_reconciliations_insert" AFTER INSERT ON "gateway_call_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_reconciliations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_reconciliations_update" AFTER UPDATE ON "gateway_call_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_reconciliations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_reconciliations_delete" AFTER DELETE ON "gateway_call_reconciliations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_reconciliations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_results_insert" AFTER INSERT ON "gateway_call_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_results','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_results_update" AFTER UPDATE ON "gateway_call_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_results','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_call_results_delete" AFTER DELETE ON "gateway_call_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_call_results','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_calls_insert" AFTER INSERT ON "gateway_calls" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_calls','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_calls_update" AFTER UPDATE ON "gateway_calls" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_calls','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_calls_delete" AFTER DELETE ON "gateway_calls" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_calls','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_observations_insert" AFTER INSERT ON "gateway_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_observations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_observations_update" AFTER UPDATE ON "gateway_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_observations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_observations_delete" AFTER DELETE ON "gateway_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_observations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_requests_insert" AFTER INSERT ON "gateway_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_requests','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_requests_update" AFTER UPDATE ON "gateway_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_requests','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_requests_delete" AFTER DELETE ON "gateway_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_requests','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_heads_insert" AFTER INSERT ON "gateway_route_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_heads_update" AFTER UPDATE ON "gateway_route_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_heads_delete" AFTER DELETE ON "gateway_route_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_revisions_insert" AFTER INSERT ON "gateway_route_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_revisions_update" AFTER UPDATE ON "gateway_route_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_route_revisions_delete" AFTER DELETE ON "gateway_route_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_route_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_session_cleanups_insert" AFTER INSERT ON "gateway_session_cleanups" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_session_cleanups','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_session_cleanups_update" AFTER UPDATE ON "gateway_session_cleanups" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_session_cleanups','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_session_cleanups_delete" AFTER DELETE ON "gateway_session_cleanups" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_session_cleanups','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_heads_insert" AFTER INSERT ON "gateway_upstream_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_heads_update" AFTER UPDATE ON "gateway_upstream_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_heads_delete" AFTER DELETE ON "gateway_upstream_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_revisions_insert" AFTER INSERT ON "gateway_upstream_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_revisions_update" AFTER UPDATE ON "gateway_upstream_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_upstream_revisions_delete" AFTER DELETE ON "gateway_upstream_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_upstream_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_gateway_verifications_insert" AFTER INSERT ON "gateway_verifications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_verifications','INSERT'); END;

CREATE TRIGGER "read_mutation_track_gateway_verifications_update" AFTER UPDATE ON "gateway_verifications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_verifications','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_gateway_verifications_delete" AFTER DELETE ON "gateway_verifications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('gateway_verifications','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_approvals_insert" AFTER INSERT ON "git_publication_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_approvals','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_approvals_update" AFTER UPDATE ON "git_publication_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_approvals','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_approvals_delete" AFTER DELETE ON "git_publication_approvals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_approvals','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempt_results_insert" AFTER INSERT ON "git_publication_attempt_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempt_results','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempt_results_update" AFTER UPDATE ON "git_publication_attempt_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempt_results','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempt_results_delete" AFTER DELETE ON "git_publication_attempt_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempt_results','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempts_insert" AFTER INSERT ON "git_publication_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempts_update" AFTER UPDATE ON "git_publication_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_attempts_delete" AFTER DELETE ON "git_publication_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_attempts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_check_results_insert" AFTER INSERT ON "git_publication_check_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_check_results','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_check_results_update" AFTER UPDATE ON "git_publication_check_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_check_results','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_check_results_delete" AFTER DELETE ON "git_publication_check_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_check_results','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_confirmations_insert" AFTER INSERT ON "git_publication_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_confirmations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_confirmations_update" AFTER UPDATE ON "git_publication_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_confirmations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_confirmations_delete" AFTER DELETE ON "git_publication_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_confirmations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_preparations_insert" AFTER INSERT ON "git_publication_preparations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_preparations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_preparations_update" AFTER UPDATE ON "git_publication_preparations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_preparations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_preparations_delete" AFTER DELETE ON "git_publication_preparations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_preparations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_tasks_insert" AFTER INSERT ON "git_publication_tasks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_tasks','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publication_tasks_update" AFTER UPDATE ON "git_publication_tasks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_tasks','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publication_tasks_delete" AFTER DELETE ON "git_publication_tasks" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publication_tasks','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_publications_insert" AFTER INSERT ON "git_publications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publications','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_publications_update" AFTER UPDATE ON "git_publications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publications','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_publications_delete" AFTER DELETE ON "git_publications" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_publications','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_repository_observations_insert" AFTER INSERT ON "git_repository_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_observations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_repository_observations_update" AFTER UPDATE ON "git_repository_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_observations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_repository_observations_delete" AFTER DELETE ON "git_repository_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_observations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_git_repository_requests_insert" AFTER INSERT ON "git_repository_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_requests','INSERT'); END;

CREATE TRIGGER "read_mutation_track_git_repository_requests_update" AFTER UPDATE ON "git_repository_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_requests','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_git_repository_requests_delete" AFTER DELETE ON "git_repository_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('git_repository_requests','DELETE'); END;

CREATE TRIGGER "read_mutation_track_identity_attestation_heads_insert" AFTER INSERT ON "identity_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestation_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_identity_attestation_heads_update" AFTER UPDATE ON "identity_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestation_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_identity_attestation_heads_delete" AFTER DELETE ON "identity_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestation_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_identity_attestations_insert" AFTER INSERT ON "identity_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_identity_attestations_update" AFTER UPDATE ON "identity_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_identity_attestations_delete" AFTER DELETE ON "identity_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('identity_attestations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_import_batches_insert" AFTER INSERT ON "import_batches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_batches','INSERT'); END;

CREATE TRIGGER "read_mutation_track_import_batches_update" AFTER UPDATE ON "import_batches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_batches','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_import_batches_delete" AFTER DELETE ON "import_batches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_batches','DELETE'); END;

CREATE TRIGGER "read_mutation_track_import_items_insert" AFTER INSERT ON "import_items" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_items','INSERT'); END;

CREATE TRIGGER "read_mutation_track_import_items_update" AFTER UPDATE ON "import_items" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_items','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_import_items_delete" AFTER DELETE ON "import_items" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('import_items','DELETE'); END;

CREATE TRIGGER "read_mutation_track_jobs_insert" AFTER INSERT ON "jobs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('jobs','INSERT'); END;

CREATE TRIGGER "read_mutation_track_jobs_update" AFTER UPDATE ON "jobs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('jobs','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_jobs_delete" AFTER DELETE ON "jobs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('jobs','DELETE'); END;

CREATE TRIGGER "read_mutation_track_knowledge_feedback_insert" AFTER INSERT ON "knowledge_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('knowledge_feedback','INSERT'); END;

CREATE TRIGGER "read_mutation_track_knowledge_feedback_update" AFTER UPDATE ON "knowledge_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('knowledge_feedback','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_knowledge_feedback_delete" AFTER DELETE ON "knowledge_feedback" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('knowledge_feedback','DELETE'); END;

CREATE TRIGGER "read_mutation_track_l1_archives_insert" AFTER INSERT ON "l1_archives" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('l1_archives','INSERT'); END;

CREATE TRIGGER "read_mutation_track_l1_archives_update" AFTER UPDATE ON "l1_archives" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('l1_archives','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_l1_archives_delete" AFTER DELETE ON "l1_archives" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('l1_archives','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edit_parts_insert" AFTER INSERT ON "legacy_fact_edit_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edit_parts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edit_parts_update" AFTER UPDATE ON "legacy_fact_edit_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edit_parts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edit_parts_delete" AFTER DELETE ON "legacy_fact_edit_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edit_parts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edits_insert" AFTER INSERT ON "legacy_fact_edits" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edits','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edits_update" AFTER UPDATE ON "legacy_fact_edits" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edits','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_edits_delete" AFTER DELETE ON "legacy_fact_edits" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_edits','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_entity_links_insert" AFTER INSERT ON "legacy_fact_entity_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_entity_links','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_entity_links_update" AFTER UPDATE ON "legacy_fact_entity_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_entity_links','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_entity_links_delete" AFTER DELETE ON "legacy_fact_entity_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_entity_links','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_superseded_sources_insert" AFTER INSERT ON "legacy_fact_superseded_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_superseded_sources','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_superseded_sources_update" AFTER UPDATE ON "legacy_fact_superseded_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_superseded_sources','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_superseded_sources_delete" AFTER DELETE ON "legacy_fact_superseded_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_superseded_sources','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawal_sources_insert" AFTER INSERT ON "legacy_fact_withdrawal_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawal_sources','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawal_sources_update" AFTER UPDATE ON "legacy_fact_withdrawal_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawal_sources','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawal_sources_delete" AFTER DELETE ON "legacy_fact_withdrawal_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawal_sources','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawals_insert" AFTER INSERT ON "legacy_fact_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawals','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawals_update" AFTER UPDATE ON "legacy_fact_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawals','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_fact_withdrawals_delete" AFTER DELETE ON "legacy_fact_withdrawals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_fact_withdrawals','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_heads_insert" AFTER INSERT ON "legacy_http_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_heads_update" AFTER UPDATE ON "legacy_http_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_heads_delete" AFTER DELETE ON "legacy_http_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_revisions_insert" AFTER INSERT ON "legacy_http_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_revisions_update" AFTER UPDATE ON "legacy_http_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_http_revisions_delete" AFTER DELETE ON "legacy_http_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_http_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_refs_insert" AFTER INSERT ON "legacy_refs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_refs','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_refs_update" AFTER UPDATE ON "legacy_refs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_refs','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_refs_delete" AFTER DELETE ON "legacy_refs" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_refs','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_fact_parts_insert" AFTER INSERT ON "legacy_tool_fact_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_fact_parts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_fact_parts_update" AFTER UPDATE ON "legacy_tool_fact_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_fact_parts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_fact_parts_delete" AFTER DELETE ON "legacy_tool_fact_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_fact_parts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_facts_insert" AFTER INSERT ON "legacy_tool_facts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_facts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_facts_update" AFTER UPDATE ON "legacy_tool_facts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_facts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_legacy_tool_facts_delete" AFTER DELETE ON "legacy_tool_facts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('legacy_tool_facts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_canonical_generation_insert" AFTER INSERT ON "lexical_canonical_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_canonical_generation','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_canonical_generation_update" AFTER UPDATE ON "lexical_canonical_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_canonical_generation','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_canonical_generation_delete" AFTER DELETE ON "lexical_canonical_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_canonical_generation','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_documents_insert" AFTER INSERT ON "lexical_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_documents','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_documents_update" AFTER UPDATE ON "lexical_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_documents','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_documents_delete" AFTER DELETE ON "lexical_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_documents','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_index_meta_insert" AFTER INSERT ON "lexical_index_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_index_meta','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_index_meta_update" AFTER UPDATE ON "lexical_index_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_index_meta','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_index_meta_delete" AFTER DELETE ON "lexical_index_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_index_meta','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_heads_insert" AFTER INSERT ON "lexical_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_heads_update" AFTER UPDATE ON "lexical_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_heads_delete" AFTER DELETE ON "lexical_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_revisions_insert" AFTER INSERT ON "lexical_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_revisions_update" AFTER UPDATE ON "lexical_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_policy_revisions_delete" AFTER DELETE ON "lexical_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_policy_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_lexical_schedule_state_insert" AFTER INSERT ON "lexical_schedule_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_schedule_state','INSERT'); END;

CREATE TRIGGER "read_mutation_track_lexical_schedule_state_update" AFTER UPDATE ON "lexical_schedule_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_schedule_state','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_lexical_schedule_state_delete" AFTER DELETE ON "lexical_schedule_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('lexical_schedule_state','DELETE'); END;

CREATE TRIGGER "read_mutation_track_memory_caches_insert" AFTER INSERT ON "memory_caches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('memory_caches','INSERT'); END;

CREATE TRIGGER "read_mutation_track_memory_caches_update" AFTER UPDATE ON "memory_caches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('memory_caches','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_memory_caches_delete" AFTER DELETE ON "memory_caches" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('memory_caches','DELETE'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_events_insert" AFTER INSERT ON "migration_decision_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_events','INSERT'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_events_update" AFTER UPDATE ON "migration_decision_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_events','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_events_delete" AFTER DELETE ON "migration_decision_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_events','DELETE'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_heads_insert" AFTER INSERT ON "migration_decision_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_heads_update" AFTER UPDATE ON "migration_decision_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_migration_decision_heads_delete" AFTER DELETE ON "migration_decision_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_decision_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_migration_review_holds_insert" AFTER INSERT ON "migration_review_holds" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_holds','INSERT'); END;

CREATE TRIGGER "read_mutation_track_migration_review_holds_update" AFTER UPDATE ON "migration_review_holds" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_holds','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_migration_review_holds_delete" AFTER DELETE ON "migration_review_holds" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_holds','DELETE'); END;

CREATE TRIGGER "read_mutation_track_migration_review_resolutions_insert" AFTER INSERT ON "migration_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_resolutions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_migration_review_resolutions_update" AFTER UPDATE ON "migration_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_resolutions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_migration_review_resolutions_delete" AFTER DELETE ON "migration_review_resolutions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('migration_review_resolutions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_model_configuration_heads_insert" AFTER INSERT ON "model_configuration_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configuration_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_model_configuration_heads_update" AFTER UPDATE ON "model_configuration_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configuration_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_model_configuration_heads_delete" AFTER DELETE ON "model_configuration_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configuration_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_model_configurations_insert" AFTER INSERT ON "model_configurations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configurations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_model_configurations_update" AFTER UPDATE ON "model_configurations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configurations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_model_configurations_delete" AFTER DELETE ON "model_configurations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('model_configurations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_operations_insert" AFTER INSERT ON "operations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_operations_update" AFTER UPDATE ON "operations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_operations_delete" AFTER DELETE ON "operations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('operations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_outbox_insert" AFTER INSERT ON "outbox" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox','INSERT'); END;

CREATE TRIGGER "read_mutation_track_outbox_update" AFTER UPDATE ON "outbox" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_outbox_delete" AFTER DELETE ON "outbox" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox','DELETE'); END;

CREATE TRIGGER "read_mutation_track_outbox_deliveries_insert" AFTER INSERT ON "outbox_deliveries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox_deliveries','INSERT'); END;

CREATE TRIGGER "read_mutation_track_outbox_deliveries_update" AFTER UPDATE ON "outbox_deliveries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox_deliveries','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_outbox_deliveries_delete" AFTER DELETE ON "outbox_deliveries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('outbox_deliveries','DELETE'); END;

CREATE TRIGGER "read_mutation_track_pipeline_cursors_insert" AFTER INSERT ON "pipeline_cursors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('pipeline_cursors','INSERT'); END;

CREATE TRIGGER "read_mutation_track_pipeline_cursors_update" AFTER UPDATE ON "pipeline_cursors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('pipeline_cursors','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_pipeline_cursors_delete" AFTER DELETE ON "pipeline_cursors" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('pipeline_cursors','DELETE'); END;

CREATE TRIGGER "read_mutation_track_platform_meta_insert" AFTER INSERT ON "platform_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('platform_meta','INSERT'); END;

CREATE TRIGGER "read_mutation_track_platform_meta_update" AFTER UPDATE ON "platform_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('platform_meta','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_platform_meta_delete" AFTER DELETE ON "platform_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('platform_meta','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_document_baselines_insert" AFTER INSERT ON "plugin_document_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_document_baselines','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_document_baselines_update" AFTER UPDATE ON "plugin_document_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_document_baselines','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_document_baselines_delete" AFTER DELETE ON "plugin_document_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_document_baselines','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_documents_insert" AFTER INSERT ON "plugin_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_documents','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_documents_update" AFTER UPDATE ON "plugin_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_documents','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_documents_delete" AFTER DELETE ON "plugin_documents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_documents','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_heads_insert" AFTER INSERT ON "plugin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_heads_update" AFTER UPDATE ON "plugin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_heads_delete" AFTER DELETE ON "plugin_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_revisions_insert" AFTER INSERT ON "plugin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_revisions_update" AFTER UPDATE ON "plugin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_revisions_delete" AFTER DELETE ON "plugin_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_runtime_state_insert" AFTER INSERT ON "plugin_runtime_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_runtime_state','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_runtime_state_update" AFTER UPDATE ON "plugin_runtime_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_runtime_state','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_runtime_state_delete" AFTER DELETE ON "plugin_runtime_state" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_runtime_state','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_heads_insert" AFTER INSERT ON "plugin_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_heads_update" AFTER UPDATE ON "plugin_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_heads_delete" AFTER DELETE ON "plugin_state_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_revisions_insert" AFTER INSERT ON "plugin_state_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_revisions_update" AFTER UPDATE ON "plugin_state_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_state_revisions_delete" AFTER DELETE ON "plugin_state_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_state_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_attempts_insert" AFTER INSERT ON "plugin_sync_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_attempts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_attempts_update" AFTER UPDATE ON "plugin_sync_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_attempts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_attempts_delete" AFTER DELETE ON "plugin_sync_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_attempts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_results_insert" AFTER INSERT ON "plugin_sync_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_results','INSERT'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_results_update" AFTER UPDATE ON "plugin_sync_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_results','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_plugin_sync_results_delete" AFTER DELETE ON "plugin_sync_results" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('plugin_sync_results','DELETE'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_heads_insert" AFTER INSERT ON "predicate_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_heads_update" AFTER UPDATE ON "predicate_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_heads_delete" AFTER DELETE ON "predicate_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_revisions_insert" AFTER INSERT ON "predicate_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_revisions_update" AFTER UPDATE ON "predicate_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_predicate_policy_revisions_delete" AFTER DELETE ON "predicate_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('predicate_policy_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_principals_insert" AFTER INSERT ON "principals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('principals','INSERT'); END;

CREATE TRIGGER "read_mutation_track_principals_update" AFTER UPDATE ON "principals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('principals','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_principals_delete" AFTER DELETE ON "principals" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('principals','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_heads_insert" AFTER INSERT ON "profile_binding_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_heads_update" AFTER UPDATE ON "profile_binding_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_heads_delete" AFTER DELETE ON "profile_binding_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_revisions_insert" AFTER INSERT ON "profile_binding_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_revisions_update" AFTER UPDATE ON "profile_binding_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_binding_revisions_delete" AFTER DELETE ON "profile_binding_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_binding_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_delivery_requests_insert" AFTER INSERT ON "profile_delivery_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_delivery_requests','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_delivery_requests_update" AFTER UPDATE ON "profile_delivery_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_delivery_requests','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_delivery_requests_delete" AFTER DELETE ON "profile_delivery_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_delivery_requests','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_file_revisions_insert" AFTER INSERT ON "profile_file_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_file_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_file_revisions_update" AFTER UPDATE ON "profile_file_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_file_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_file_revisions_delete" AFTER DELETE ON "profile_file_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_file_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_files_insert" AFTER INSERT ON "profile_files" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_files','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_files_update" AFTER UPDATE ON "profile_files" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_files','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_files_delete" AFTER DELETE ON "profile_files" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_files','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_preset_revisions_insert" AFTER INSERT ON "profile_preset_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_preset_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_preset_revisions_update" AFTER UPDATE ON "profile_preset_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_preset_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_preset_revisions_delete" AFTER DELETE ON "profile_preset_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_preset_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_presets_insert" AFTER INSERT ON "profile_presets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_presets','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_presets_update" AFTER UPDATE ON "profile_presets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_presets','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_presets_delete" AFTER DELETE ON "profile_presets" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_presets','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_selection_revisions_insert" AFTER INSERT ON "profile_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selection_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_selection_revisions_update" AFTER UPDATE ON "profile_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selection_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_selection_revisions_delete" AFTER DELETE ON "profile_selection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selection_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_profile_selections_insert" AFTER INSERT ON "profile_selections" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selections','INSERT'); END;

CREATE TRIGGER "read_mutation_track_profile_selections_update" AFTER UPDATE ON "profile_selections" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selections','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_profile_selections_delete" AFTER DELETE ON "profile_selections" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('profile_selections','DELETE'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_heads_insert" AFTER INSERT ON "promotion_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_heads_update" AFTER UPDATE ON "promotion_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_heads_delete" AFTER DELETE ON "promotion_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_revisions_insert" AFTER INSERT ON "promotion_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_revisions_update" AFTER UPDATE ON "promotion_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_promotion_policy_revisions_delete" AFTER DELETE ON "promotion_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_policy_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_promotion_records_insert" AFTER INSERT ON "promotion_records" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_records','INSERT'); END;

CREATE TRIGGER "read_mutation_track_promotion_records_update" AFTER UPDATE ON "promotion_records" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_records','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_promotion_records_delete" AFTER DELETE ON "promotion_records" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('promotion_records','DELETE'); END;

CREATE TRIGGER "read_mutation_track_read_body_payloads_insert" AFTER INSERT ON "read_body_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_body_payloads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_read_body_payloads_update" AFTER UPDATE ON "read_body_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_body_payloads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_read_body_payloads_delete" AFTER DELETE ON "read_body_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_body_payloads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_generation_insert" AFTER INSERT ON "read_evidence_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_generation','INSERT'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_generation_update" AFTER UPDATE ON "read_evidence_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_generation','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_generation_delete" AFTER DELETE ON "read_evidence_generation" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_generation','DELETE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_meta_insert" AFTER INSERT ON "read_evidence_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_meta','INSERT'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_meta_update" AFTER UPDATE ON "read_evidence_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_meta','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_meta_delete" AFTER DELETE ON "read_evidence_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_meta','DELETE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_payloads_insert" AFTER INSERT ON "read_evidence_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_payloads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_payloads_update" AFTER UPDATE ON "read_evidence_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_payloads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_read_evidence_payloads_delete" AFTER DELETE ON "read_evidence_payloads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_evidence_payloads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_read_payload_meta_insert" AFTER INSERT ON "read_payload_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_payload_meta','INSERT'); END;

CREATE TRIGGER "read_mutation_track_read_payload_meta_update" AFTER UPDATE ON "read_payload_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_payload_meta','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_read_payload_meta_delete" AFTER DELETE ON "read_payload_meta" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('read_payload_meta','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_heads_insert" AFTER INSERT ON "resident_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_heads_update" AFTER UPDATE ON "resident_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_heads_delete" AFTER DELETE ON "resident_policy_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_revisions_insert" AFTER INSERT ON "resident_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_revisions_update" AFTER UPDATE ON "resident_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_policy_revisions_delete" AFTER DELETE ON "resident_policy_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_policy_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_summaries_insert" AFTER INSERT ON "resident_summaries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summaries','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_summaries_update" AFTER UPDATE ON "resident_summaries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summaries','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_summaries_delete" AFTER DELETE ON "resident_summaries" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summaries','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_evidence_insert" AFTER INSERT ON "resident_summary_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_evidence','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_evidence_update" AFTER UPDATE ON "resident_summary_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_evidence','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_evidence_delete" AFTER DELETE ON "resident_summary_evidence" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_evidence','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_heads_insert" AFTER INSERT ON "resident_summary_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_heads_update" AFTER UPDATE ON "resident_summary_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_heads_delete" AFTER DELETE ON "resident_summary_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_requests_insert" AFTER INSERT ON "resident_summary_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_requests','INSERT'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_requests_update" AFTER UPDATE ON "resident_summary_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_requests','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_resident_summary_requests_delete" AFTER DELETE ON "resident_summary_requests" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('resident_summary_requests','DELETE'); END;

CREATE TRIGGER "read_mutation_track_review_heads_insert" AFTER INSERT ON "review_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_review_heads_update" AFTER UPDATE ON "review_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_review_heads_delete" AFTER DELETE ON "review_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_review_revisions_insert" AFTER INSERT ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_review_revisions_update" AFTER UPDATE ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_review_revisions_delete" AFTER DELETE ON "review_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('review_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_scope_grants_insert" AFTER INSERT ON "scope_grants" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_grants','INSERT'); END;

CREATE TRIGGER "read_mutation_track_scope_grants_update" AFTER UPDATE ON "scope_grants" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_grants','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_scope_grants_delete" AFTER DELETE ON "scope_grants" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_grants','DELETE'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_heads_insert" AFTER INSERT ON "scope_maintenance_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_heads_update" AFTER UPDATE ON "scope_maintenance_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_heads_delete" AFTER DELETE ON "scope_maintenance_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_revisions_insert" AFTER INSERT ON "scope_maintenance_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_revisions_update" AFTER UPDATE ON "scope_maintenance_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_scope_maintenance_revisions_delete" AFTER DELETE ON "scope_maintenance_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scope_maintenance_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_scopes_insert" AFTER INSERT ON "scopes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scopes','INSERT'); END;

CREATE TRIGGER "read_mutation_track_scopes_update" AFTER UPDATE ON "scopes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scopes','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_scopes_delete" AFTER DELETE ON "scopes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('scopes','DELETE'); END;

CREATE TRIGGER "read_mutation_track_session_snapshot_parts_insert" AFTER INSERT ON "session_snapshot_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshot_parts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_session_snapshot_parts_update" AFTER UPDATE ON "session_snapshot_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshot_parts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_session_snapshot_parts_delete" AFTER DELETE ON "session_snapshot_parts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshot_parts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_session_snapshots_insert" AFTER INSERT ON "session_snapshots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshots','INSERT'); END;

CREATE TRIGGER "read_mutation_track_session_snapshots_update" AFTER UPDATE ON "session_snapshots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshots','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_session_snapshots_delete" AFTER DELETE ON "session_snapshots" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('session_snapshots','DELETE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_link_observations_insert" AFTER INSERT ON "skill_git_link_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_link_observations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_skill_git_link_observations_update" AFTER UPDATE ON "skill_git_link_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_link_observations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_link_observations_delete" AFTER DELETE ON "skill_git_link_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_link_observations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_links_insert" AFTER INSERT ON "skill_git_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_links','INSERT'); END;

CREATE TRIGGER "read_mutation_track_skill_git_links_update" AFTER UPDATE ON "skill_git_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_links','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_links_delete" AFTER DELETE ON "skill_git_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_links','DELETE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_publication_links_insert" AFTER INSERT ON "skill_git_publication_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_publication_links','INSERT'); END;

CREATE TRIGGER "read_mutation_track_skill_git_publication_links_update" AFTER UPDATE ON "skill_git_publication_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_publication_links','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_skill_git_publication_links_delete" AFTER DELETE ON "skill_git_publication_links" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_git_publication_links','DELETE'); END;

CREATE TRIGGER "read_mutation_track_skill_heads_insert" AFTER INSERT ON "skill_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_skill_heads_update" AFTER UPDATE ON "skill_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_skill_heads_delete" AFTER DELETE ON "skill_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_skill_revisions_insert" AFTER INSERT ON "skill_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_skill_revisions_update" AFTER UPDATE ON "skill_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_skill_revisions_delete" AFTER DELETE ON "skill_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('skill_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_source_attestation_heads_insert" AFTER INSERT ON "source_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestation_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_source_attestation_heads_update" AFTER UPDATE ON "source_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestation_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_source_attestation_heads_delete" AFTER DELETE ON "source_attestation_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestation_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_source_attestations_insert" AFTER INSERT ON "source_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_source_attestations_update" AFTER UPDATE ON "source_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_source_attestations_delete" AFTER DELETE ON "source_attestations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_attestations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_source_revisions_insert" AFTER INSERT ON "source_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_source_revisions_update" AFTER UPDATE ON "source_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_source_revisions_delete" AFTER DELETE ON "source_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('source_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_sources_insert" AFTER INSERT ON "sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','INSERT'); END;

CREATE TRIGGER "read_mutation_track_sources_update" AFTER UPDATE ON "sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_sources_delete" AFTER DELETE ON "sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_attempts_insert" AFTER INSERT ON "trilium_adoption_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_attempts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_attempts_update" AFTER UPDATE ON "trilium_adoption_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_attempts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_attempts_delete" AFTER DELETE ON "trilium_adoption_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_attempts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_cancellations_insert" AFTER INSERT ON "trilium_adoption_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_cancellations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_cancellations_update" AFTER UPDATE ON "trilium_adoption_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_cancellations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_cancellations_delete" AFTER DELETE ON "trilium_adoption_cancellations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_cancellations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_confirmations_insert" AFTER INSERT ON "trilium_adoption_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_confirmations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_confirmations_update" AFTER UPDATE ON "trilium_adoption_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_confirmations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoption_confirmations_delete" AFTER DELETE ON "trilium_adoption_confirmations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoption_confirmations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoptions_insert" AFTER INSERT ON "trilium_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoptions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoptions_update" AFTER UPDATE ON "trilium_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoptions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_adoptions_delete" AFTER DELETE ON "trilium_adoptions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_adoptions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_bindings_insert" AFTER INSERT ON "trilium_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_bindings','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_bindings_update" AFTER UPDATE ON "trilium_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_bindings','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_bindings_delete" AFTER DELETE ON "trilium_bindings" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_bindings','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_heads_insert" AFTER INSERT ON "trilium_connection_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_heads','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_heads_update" AFTER UPDATE ON "trilium_connection_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_heads','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_heads_delete" AFTER DELETE ON "trilium_connection_heads" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_heads','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_revisions_insert" AFTER INSERT ON "trilium_connection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_revisions','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_revisions_update" AFTER UPDATE ON "trilium_connection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_revisions','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_connection_revisions_delete" AFTER DELETE ON "trilium_connection_revisions" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_connection_revisions','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_notes_insert" AFTER INSERT ON "trilium_notes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_notes','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_notes_update" AFTER UPDATE ON "trilium_notes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_notes','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_notes_delete" AFTER DELETE ON "trilium_notes" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_notes','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_attempts_insert" AFTER INSERT ON "trilium_push_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_attempts','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_attempts_update" AFTER UPDATE ON "trilium_push_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_attempts','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_attempts_delete" AFTER DELETE ON "trilium_push_attempts" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_attempts','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_observations_insert" AFTER INSERT ON "trilium_push_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_observations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_observations_update" AFTER UPDATE ON "trilium_push_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_observations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_push_observations_delete" AFTER DELETE ON "trilium_push_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_push_observations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_baselines_insert" AFTER INSERT ON "trilium_sync_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_baselines','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_baselines_update" AFTER UPDATE ON "trilium_sync_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_baselines','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_baselines_delete" AFTER DELETE ON "trilium_sync_baselines" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_baselines','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_html_observations_insert" AFTER INSERT ON "trilium_sync_html_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_html_observations','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_html_observations_update" AFTER UPDATE ON "trilium_sync_html_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_html_observations','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_html_observations_delete" AFTER DELETE ON "trilium_sync_html_observations" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_html_observations','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_maps_insert" AFTER INSERT ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_maps_update" AFTER UPDATE ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_maps_delete" AFTER DELETE ON "trilium_sync_maps" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_maps','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_plans_insert" AFTER INSERT ON "trilium_sync_plans" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_plans','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_plans_update" AFTER UPDATE ON "trilium_sync_plans" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_plans','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_plans_delete" AFTER DELETE ON "trilium_sync_plans" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_plans','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_sources_insert" AFTER INSERT ON "trilium_sync_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_sources','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_sources_update" AFTER UPDATE ON "trilium_sync_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_sources','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_sync_sources_delete" AFTER DELETE ON "trilium_sync_sources" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_sync_sources','DELETE'); END;

CREATE TRIGGER "read_mutation_track_trilium_write_intents_insert" AFTER INSERT ON "trilium_write_intents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_write_intents','INSERT'); END;

CREATE TRIGGER "read_mutation_track_trilium_write_intents_update" AFTER UPDATE ON "trilium_write_intents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_write_intents','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_trilium_write_intents_delete" AFTER DELETE ON "trilium_write_intents" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('trilium_write_intents','DELETE'); END;

CREATE TRIGGER "read_mutation_track_workspaces_insert" AFTER INSERT ON "workspaces" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('workspaces','INSERT'); END;

CREATE TRIGGER "read_mutation_track_workspaces_update" AFTER UPDATE ON "workspaces" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('workspaces','UPDATE'); END;

CREATE TRIGGER "read_mutation_track_workspaces_delete" AFTER DELETE ON "workspaces" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('workspaces','DELETE'); END;
