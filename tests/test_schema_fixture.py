"""Remove newer extension tables when constructing historical synthetic schemas."""
import re
from pathlib import Path
import seraph_platform

_MUTATION_SQL=(Path(seraph_platform.__file__).parent/'migration_v63.sql').read_text()
READ_MUTATION_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_MUTATION_SQL)}
REVIEW_LOOKUP_OBJECTS={'review_assertion_revision'}

def without_review_lookup_schema(connection):
    connection.execute('DROP INDEX IF EXISTS review_assertion_revision')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_64_digest'")

def without_read_mutation_schema(connection):
    without_review_lookup_schema(connection)
    for name in READ_MUTATION_OBJECTS-{'read_mutation_events'}:
        connection.execute('DROP TRIGGER IF EXISTS "'+name.replace('"','""')+'"')
    connection.execute('DROP TABLE IF EXISTS read_mutation_events')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_63_digest'")

LEXICAL_TABLES={'lexical_documents','lexical_fts','lexical_fts_data','lexical_fts_idx','lexical_fts_docsize','lexical_fts_config','lexical_index_meta','lexical_canonical_generation'}
LEXICAL_POLICY_TABLES={'lexical_policy_revisions','lexical_policy_heads','lexical_schedule_state'}

EVIDENCE_CONTRIBUTION_OBJECTS={'evidence_contributions','sqlite_autoindex_evidence_contributions_1','sqlite_autoindex_evidence_contributions_2','evidence_contributions_edge','evidence_contributions_source','evidence_contributions_unknown','evidence_contributions_no_update','evidence_contributions_no_delete'}

EVIDENCE_PRODUCER_OBJECTS={'evidence_producer_bindings','sqlite_autoindex_evidence_producer_bindings_1','sqlite_autoindex_evidence_producer_bindings_2','evidence_producers_valid_context','evidence_producers_no_update','evidence_producers_no_delete'}

EVIDENCE_WITHDRAWAL_OBJECTS={'evidence_contribution_withdrawals','sqlite_autoindex_evidence_contribution_withdrawals_1','sqlite_autoindex_evidence_contribution_withdrawals_2','evidence_withdrawals_valid_context','evidence_withdrawals_no_update','evidence_withdrawals_no_delete','active_assertion_evidence'}

EVIDENCE_TASK_OBJECTS={'evidence_task_epoch','evidence_task_targets'}

READ_PAYLOAD_OBJECTS={'read_payload_meta','read_body_payloads','sqlite_autoindex_read_body_payloads_1','read_payload_canonical_dirty','read_payload_insert_dirty','read_payload_update_dirty','read_payload_delete_dirty'}

READ_EVIDENCE_TABLES={'read_evidence_meta','read_evidence_generation','read_evidence_payloads'}
READ_EVIDENCE_OBJECTS=READ_EVIDENCE_TABLES|{'sqlite_autoindex_read_evidence_payloads_1'}|{
    'read_evidence_track_'+table+'_'+operation for table in ('assertion_revisions','assertion_evidence','evidence_contributions','evidence_contribution_withdrawals') for operation in ('insert','update','delete')
}|{'read_evidence_'+kind+'_'+operation+'_dirty' for kind in ('payload','generation') for operation in ('insert','update','delete')}

def without_read_evidence_schema(connection):
    without_read_mutation_schema(connection)
    for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_evidence_%'").fetchall():
        connection.execute('DROP TRIGGER '+name)
    for name in READ_EVIDENCE_TABLES:connection.execute('DROP TABLE IF EXISTS '+name)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_62_digest'")

def without_read_payload_schema(connection):
    without_read_evidence_schema(connection)
    for name in ('read_payload_canonical_dirty','read_payload_insert_dirty','read_payload_update_dirty','read_payload_delete_dirty'):
        connection.execute('DROP TRIGGER IF EXISTS '+name)
    connection.execute('DROP TABLE IF EXISTS read_body_payloads')
    connection.execute('DROP TABLE IF EXISTS read_payload_meta')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_61_digest'")

def without_evidence_tasks_schema(connection):
    without_read_payload_schema(connection)
    connection.execute('DROP INDEX IF EXISTS evidence_task_epoch')
    connection.execute('DROP INDEX IF EXISTS evidence_task_targets')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_60_digest'")

def without_evidence_withdrawals_schema(connection):
    without_evidence_tasks_schema(connection)
    connection.execute('DROP VIEW IF EXISTS active_assertion_evidence')
    connection.execute('DROP TABLE IF EXISTS evidence_contribution_withdrawals')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_59_digest'")

def without_evidence_producers_schema(connection):
    without_evidence_withdrawals_schema(connection)
    connection.execute('DROP TABLE IF EXISTS evidence_producer_bindings')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_58_digest'")

def without_evidence_contributions_schema(connection):
    without_evidence_producers_schema(connection)
    connection.execute('DROP TABLE IF EXISTS evidence_contributions')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_57_digest'")

def without_subject_lookup_schema(connection):
    without_evidence_contributions_schema(connection)
    connection.execute('DROP INDEX IF EXISTS assertion_subject_revisions')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_56_digest'")

def without_lexical_policy_schema(connection):
    without_subject_lookup_schema(connection)
    for name in ('lexical_policy_sequence','lexical_policy_no_update','lexical_policy_no_delete'):
        connection.execute('DROP TRIGGER IF EXISTS '+name)
    for name in ('lexical_policy_heads','lexical_policy_revisions','lexical_schedule_state'):
        connection.execute('DROP TABLE IF EXISTS '+name)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_55_digest'")

def without_lexical_schema(connection):
    without_lexical_policy_schema(connection)
    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'lexical_%'").fetchall():
        connection.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
    connection.execute('DROP TABLE IF EXISTS lexical_fts')
    for table in ('lexical_documents','lexical_index_meta','lexical_canonical_generation'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_54_digest'")

def without_resident_policy_schema(connection):
    without_lexical_schema(connection)
    for table in ('resident_policy_heads','resident_policy_revisions'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_53_digest'")

def without_resident_summary_schema(connection):
    without_resident_policy_schema(connection)
    for table in ('resident_summary_heads','resident_summary_evidence','resident_summaries','resident_summary_requests'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_52_digest'")

def without_context_pins_schema(connection):
    without_resident_summary_schema(connection)
    for table in ('context_pin_heads','context_pin_revisions'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_51_digest'")

def without_forgetting_schema(connection):
    without_context_pins_schema(connection)
    for table in ('extraction_review_events','extraction_review_resolutions','predicate_policy_heads','predicate_policy_revisions','forgetting_recovery_heads','forgetting_recovery_revisions','forgetting_source_blocks','forgetting_local_stops','forgetting_request_targets','forgetting_request_heads','forgetting_request_revisions','forgetting_requests'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_50_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_49_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key IN ('migration_48_digest','promotion_structural_guard')")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_47_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_46_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_45_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_44_digest'")
