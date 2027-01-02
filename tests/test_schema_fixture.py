"""Remove newer extension tables when constructing historical synthetic schemas."""
import re
import hashlib
from pathlib import Path
import seraph_platform

_MUTATION_SQL=(Path(seraph_platform.__file__).parent/'migration_v63.sql').read_text()
READ_MUTATION_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_MUTATION_SQL)}
REVIEW_LOOKUP_OBJECTS={'review_assertion_revision'}
_REDIRECT_SQL=(Path(seraph_platform.__file__).parent/'migration_v65.sql').read_text()
REDIRECT_TABLES={'entity_redirect_revisions','entity_redirect_heads'}
REDIRECT_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_REDIRECT_SQL)}|{'sqlite_autoindex_entity_redirect_revisions_'+str(i) for i in (1,2,3)}|{'sqlite_autoindex_entity_redirect_heads_1'}


_IDENTITY_REVIEW_SQL=(Path(seraph_platform.__file__).parent/'migration_v66.sql').read_text()
IDENTITY_REVIEW_TABLES={'trilium_identity_reviews','trilium_identity_review_attempts','trilium_identity_review_observations','trilium_identity_review_confirmations','trilium_identity_review_cancellations'}
IDENTITY_REVIEW_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER|INDEX) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_IDENTITY_REVIEW_SQL)}|{'sqlite_autoindex_'+table+'_'+str(i) for table,count in [('trilium_identity_reviews',3),('trilium_identity_review_attempts',3),('trilium_identity_review_observations',1),('trilium_identity_review_confirmations',1),('trilium_identity_review_cancellations',1)] for i in range(1,count+1)}

EVIDENCE_RUNTIME_OBJECTS={'read_evidence_track_'+table+'_'+op for table in ('evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations') for op in ('insert','update','delete')}

EVIDENCE_IDENTITY_TABLES={'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals'}
_EVIDENCE_IDENTITY_SQL=(Path(seraph_platform.__file__).parent/'migration_v67.sql').read_text()
EVIDENCE_IDENTITY_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER|INDEX) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_EVIDENCE_IDENTITY_SQL)}|{'sqlite_autoindex_'+table+'_'+str(i) for table,count in [('evidence_identity_derivations',2),('evidence_identity_roots',1),('evidence_identity_seals',1)] for i in range(1,count+1)}


NOTE_SELECTION_TABLES={'trilium_note_selection_revisions'}
_NOTE_SELECTION_SQL=(Path(seraph_platform.__file__).parent/'migration_v70.sql').read_text()
NOTE_SELECTION_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER|INDEX) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_NOTE_SELECTION_SQL)}|{'sqlite_autoindex_trilium_note_selection_revisions_1','sqlite_autoindex_trilium_note_selection_revisions_2'}



INTERPRETATION_TABLES={'assertion_interpretations'}
_INTERPRETATION_SQL=(Path(seraph_platform.__file__).parent/'migration_v72.sql').read_text()
INTERPRETATION_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER|INDEX) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_INTERPRETATION_SQL)}|{'sqlite_autoindex_assertion_interpretations_1'}

MAPPING_MULTIPLICITY_OBJECTS={'trilium_sync_map_entities'}

_ALIAS_SQL=(Path(seraph_platform.__file__).parent/'migration_v79.sql').read_text()
ALIAS_OBJECTS={a or b for a,b in re.findall(r'CREATE (?:TABLE|TRIGGER|INDEX) (?:(?:"([^"]+)")|([A-Za-z_][A-Za-z0-9_]*))',_ALIAS_SQL)}|{'sqlite_autoindex_entity_aliases_1'}
REFRESH_INDEX_OBJECTS={'extraction_refresh_candidates','extraction_refresh_frontier'}
ENTITY_PARENT_OBJECTS={'adjustment_entity_parent'}
COMPOSITE_PARENT_OBJECTS={'adjustment_composite_parent'}
KNOWLEDGE_PARENT_OBJECTS={'adjustment_knowledge_parent'}
PARENT_LINK_OBJECTS={'adjustment_assessment_parent','adjustment_execution_parent'}|ENTITY_PARENT_OBJECTS|COMPOSITE_PARENT_OBJECTS|KNOWLEDGE_PARENT_OBJECTS
ALIAS_TABLES={'entity_aliases'}



from seraph_platform.evidence_coalescence import expected_objects as coalescence_objects,PROTECT as COALESCENCE_PROTECT
COALESCENCE_EVIDENCE_OBJECTS=set(coalescence_objects())
COALESCENCE_EVIDENCE_TABLES={'evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals'}


from seraph_platform.coalescence_adoption_schema import expected_objects as adoption_objects
COALESCENCE_ADOPTION_OBJECTS=set(adoption_objects())
COALESCENCE_ADOPTION_TABLES={'coalescence_adoptions','coalescence_adoption_members'}

from seraph_platform.coalescence_adoption_state_schema import expected_objects as adoption_state_objects
COALESCENCE_ADOPTION_STATE_OBJECTS=set(adoption_state_objects())
COALESCENCE_ADOPTION_STATE_TABLES={'coalescence_adoption_states','coalescence_adoption_state_heads'}

from seraph_platform.coalescence_extension_schema import expected_objects as extension_objects
COALESCENCE_EXTENSION_OBJECTS=set(extension_objects())
COALESCENCE_EXTENSION_TABLES={'coalescence_evidence_extensions'}

from seraph_platform.coalescence_extension_lookup import expected_objects as extension_lookup_objects
COALESCENCE_EXTENSION_LOOKUP_OBJECTS=set(extension_lookup_objects())

from seraph_platform.evidence_append_scan_schema import expected_objects as append_scan_objects
EVIDENCE_APPEND_SCAN_OBJECTS=set(append_scan_objects())
EVIDENCE_APPEND_SCAN_TABLES={'evidence_append_scan_states'}

from seraph_platform.evidence_approval_lookup import expected_objects as approval_lookup_objects
EVIDENCE_APPROVAL_LOOKUP_OBJECTS=set(approval_lookup_objects())
SOURCE_REVIEW_HISTORY_OBJECTS={'evidence_source_review_history_events'}
SCOPE_CURRENT_OBJECTS={'assertions_scope_current'}
# Explicit inventory of tables introduced after Core84. Historical migration
# tests still compare every original business row and every newly added table.
INSTANCE_TABLES=('hermes_instances','hermes_instance_runtime_state','hermes_instance_events','hermes_memory_projections','hermes_instance_revisions','hermes_instance_migrations')
INSTANCE_MUTATION_OBJECTS={'read_mutation_track_'+table+'_'+op for table in INSTANCE_TABLES for op in ('insert','update','delete')}
from seraph_platform.recall_observation_schema import TABLES as RECALL_TABLES, expected_objects as recall_objects
RECALL_OBJECTS=set(recall_objects())
EXTRACTION_EVENT_OBJECTS=RECALL_OBJECTS|{'extraction_job_events','extraction_job_events_job','extraction_job_event_insert',
                          'extraction_job_event_transition','immutable_extraction_job_events_update',
                          'immutable_extraction_job_events_delete'}|{
                              'read_mutation_track_extraction_job_events_'+op for op in ('insert','update','delete')}
from seraph_platform.agent_skills import TABLES as AGENT_SKILL_TABLES, expected_schema_objects as agent_skill_objects
AGENT_SKILL_OBJECTS=set(agent_skill_objects())
from seraph_platform.operational_observations import TABLES as OPERATIONS_TABLES, expected_schema_objects as operations_objects
OPERATIONS_OBJECTS=set(operations_objects())
CHANNEL_TABLES=('instance_credentials','instance_credential_events')
CHANNEL_OBJECTS=set(CHANNEL_TABLES)|{'instance_credentials_live_binding',
    'instance_credentials_scope_listing','instance_credential_events_no_update',
    'instance_credential_events_no_delete','sqlite_autoindex_instance_credentials_1',
    'sqlite_autoindex_instance_credentials_2','sqlite_autoindex_instance_credential_events_1'}|{
    'read_mutation_track_'+table+'_'+op for table in CHANNEL_TABLES
    for op in ('insert','update','delete')}
INSTANCE_OBJECTS=set(INSTANCE_TABLES)|INSTANCE_MUTATION_OBJECTS|EXTRACTION_EVENT_OBJECTS|CHANNEL_OBJECTS|AGENT_SKILL_OBJECTS|OPERATIONS_OBJECTS|{
    'hermes_instances_principal','hermes_instance_events_cursor','plugin_documents_instance',
    'plugin_attempts_instance','hermes_memory_projection_cache','hermes_instance_revision_scope',
    'hermes_instance_migrations_scope',
}|{'sqlite_autoindex_'+table+'_'+str(i) for table,count in (
    ('hermes_instances',4),('hermes_instance_runtime_state',1),('hermes_instance_events',1),
    ('hermes_memory_projections',2),('hermes_instance_revisions',1),('hermes_instance_migrations',3))
    for i in range(1,count+1)}
POST_84_TABLES={'assertion_identity_link_heads','assertion_identity_link_revisions'}|set(CHANNEL_TABLES)|set(AGENT_SKILL_TABLES)|set(OPERATIONS_TABLES)|COALESCENCE_EVIDENCE_TABLES|COALESCENCE_ADOPTION_TABLES|COALESCENCE_ADOPTION_STATE_TABLES|COALESCENCE_EXTENSION_TABLES|EVIDENCE_APPEND_SCAN_TABLES|set(INSTANCE_TABLES)|{'extraction_job_events'}|set(RECALL_TABLES)

def pre_v101_extraction_fixture():
    """Prevent future-only events while seeding a synthetic pre-v101 fixture.

    Restore the current schema before tests run; never delete recorded history.
    Use only around fixture construction, before its first extraction enqueue.
    """
    from contextlib import contextmanager
    from unittest.mock import patch
    from seraph_platform.extraction import Extraction

    @contextmanager
    def construction():
        original = Extraction.enqueue
        suspended = {}
        def enqueue(api, *args, **kwargs):
            db = api.store.db
            if db not in suspended:
                if db.execute('SELECT 1 FROM extraction_job_events LIMIT 1').fetchone():
                    raise RuntimeError('Historical fixture capture must stop before extraction starts')
                names = ('extraction_job_event_insert', 'extraction_job_event_transition')
                definitions = [db.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]
                               for name in names]
                for name in names:
                    db.execute('DROP TRIGGER '+name)
                suspended[db] = definitions
            return original(api, *args, **kwargs)
        try:
            with patch.object(Extraction, 'enqueue', enqueue):
                yield
        finally:
            for db, definitions in suspended.items():
                for sql in definitions:
                    db.execute(sql)
    return construction()


def without_operations_schema(connection):
    for table in reversed(OPERATIONS_TABLES):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            if connection.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
                raise RuntimeError('Never remove nonempty operational history from a historical fixture')
            connection.execute('DROP TABLE '+table)
    connection.execute('DELETE FROM platform_meta WHERE key=?', ('migration_'+str(105)+'_digest',))


def without_agent_skill_schema(connection):
    without_operations_schema(connection)
    for table in reversed(AGENT_SKILL_TABLES):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            if connection.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
                raise RuntimeError('Never remove nonempty Agent skill history from a historical fixture')
            connection.execute('DROP TABLE '+table)
    connection.execute('DELETE FROM platform_meta WHERE key=?', ('migration_'+str(104)+'_digest',))


def without_recall_observation_schema(connection):
    without_agent_skill_schema(connection)
    # Historical synthetic copies must exclude the newer inbound identity
    # tables before their version marker is lowered. Never discard real rows.
    for table in reversed(CHANNEL_TABLES):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            if connection.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
                raise RuntimeError('Never remove nonempty channel credential history from a historical fixture')
            connection.execute('DROP TABLE '+table)
    connection.execute('DELETE FROM platform_meta WHERE key=?',('migration_'+str(103)+'_digest',))
    for table in reversed(RECALL_TABLES):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            if connection.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
                raise RuntimeError('Never remove nonempty recall observation history from a historical fixture')
    for table in reversed(RECALL_TABLES):connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute('DELETE FROM platform_meta WHERE key=?', ('migration_'+str(102)+'_digest',))

def without_extraction_event_schema(connection):
    without_recall_observation_schema(connection)
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extraction_job_events'").fetchone():
        if connection.execute('SELECT 1 FROM extraction_job_events LIMIT 1').fetchone():
            raise RuntimeError('Never remove nonempty extraction history from a historical fixture')
        connection.execute('DROP TRIGGER extraction_job_event_insert')
        connection.execute('DROP TRIGGER extraction_job_event_transition')
        connection.execute('DROP TABLE extraction_job_events')
    connection.execute("DELETE FROM platform_meta WHERE key=?",('migration_'+str(101)+'_digest',))

def without_instance_mutation_schema(connection):
    without_extraction_event_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_100_digest'").fetchone():
        for name in sorted(INSTANCE_MUTATION_OBJECTS):connection.execute('DROP TRIGGER "'+name+'"')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_100_digest'")

def without_instance_schema(connection):
    """Reverse v100-v95 on an empty isolated test copy, never discard history."""
    present={table for table in INSTANCE_TABLES if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone()}
    columns_to_drop={table for table in ('plugin_documents','plugin_sync_attempts')
                     if 'instance_id' in {row[1] for row in connection.execute('PRAGMA table_info('+table+')')}}
    if (present or columns_to_drop) and connection.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise RuntimeError('Reverse only isolated FK-off historical test copies')
    for table in present:
        if connection.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():
            raise RuntimeError('Never remove nonempty Hermes instance history from a historical fixture')
    for table in ('plugin_documents','plugin_sync_attempts'):
        if 'instance_id' in {row[1] for row in connection.execute('PRAGMA table_info('+table+')')} and connection.execute('SELECT 1 FROM '+table+' WHERE instance_id IS NOT NULL LIMIT 1').fetchone():
            raise RuntimeError('Never remove bound instance history from a historical fixture')
    without_instance_mutation_schema(connection)
    for table in reversed(INSTANCE_TABLES):connection.execute('DROP TABLE IF EXISTS '+table)
    for table in ('plugin_documents','plugin_sync_attempts'):
        columns={row[1] for row in connection.execute('PRAGMA table_info('+table+')')}
        if 'instance_id' in columns:
            connection.execute('DROP INDEX IF EXISTS '+('plugin_documents_instance' if table=='plugin_documents' else 'plugin_attempts_instance'))
            connection.execute('ALTER TABLE '+table+' DROP COLUMN instance_id')
    connection.execute("DELETE FROM platform_meta WHERE key IN ('migration_95_digest','migration_96_digest','migration_97_digest','migration_98_digest','migration_99_digest')")

def without_scope_current_lookup(connection):
    without_instance_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_94_digest'").fetchone():
        connection.execute('DROP INDEX assertions_scope_current')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_94_digest'")

def without_source_review_history_lookup(connection):
    without_scope_current_lookup(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_93_digest'").fetchone():
        connection.execute('DROP INDEX evidence_source_review_history_events')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_93_digest'")

def without_evidence_approval_lookup(connection):
    without_source_review_history_lookup(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_92_digest'").fetchone():
        connection.execute('DROP INDEX coalescence_extension_approval_receipts')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_92_digest'")

def without_evidence_append_scan_schema(connection):
    without_evidence_approval_lookup(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_91_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX evidence_append_pending_events')
        connection.execute('DROP TABLE evidence_append_scan_states')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_91_digest'")

def without_coalescence_extension_lookup(connection):
    without_evidence_append_scan_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_90_digest'").fetchone():
        for name in COALESCENCE_EXTENSION_LOOKUP_OBJECTS:connection.execute('DROP INDEX '+name)
        connection.execute("DELETE FROM platform_meta WHERE key='migration_90_digest'")

def without_coalescence_extension_schema(connection):
    without_coalescence_extension_lookup(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_89_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP TABLE coalescence_evidence_extensions')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_89_digest'")


def without_coalescence_adoption_state_schema(connection):
    without_coalescence_extension_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_88_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP TABLE coalescence_adoption_state_heads')
        connection.execute('DROP TABLE coalescence_adoption_states')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_88_digest'")


def without_coalescence_adoption_schema(connection):
    without_coalescence_adoption_state_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_87_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP TABLE coalescence_adoption_members')
        connection.execute('DROP TABLE coalescence_adoptions')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_87_digest'")


def without_coalescence_evidence_schema(connection):
    without_coalescence_adoption_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_86_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP TRIGGER evidence_withdrawals_valid_context')
        connection.execute('DROP VIEW active_assertion_evidence')
        sql=(Path(seraph_platform.__file__).parent/'migration_v68.sql').read_text()
        connection.execute('CREATE VIEW '+sql.split('CREATE VIEW ',1)[1].split(';',1)[0])
        for name in COALESCENCE_PROTECT:connection.execute('DROP TRIGGER "'+name+'"')
        for table in ('evidence_coalescence_seals','evidence_coalescence_roots','evidence_coalescence_derivations'):connection.execute('DROP TABLE '+table)
        for operation in ('insert','update','delete'):
            name='read_evidence_track_operations_'+operation
            connection.execute('DROP TRIGGER '+name)
            connection.execute('CREATE TRIGGER '+name+sql.split('CREATE TRIGGER '+name,1)[1].split('END;',1)[0]+'END')
        from seraph_platform.evidence_withdrawal_schema import NATIVE_GUARD
        connection.execute(NATIVE_GUARD)
        connection.execute("DELETE FROM platform_meta WHERE key='migration_86_digest'")


from seraph_platform.assertion_identity_links import expected_objects as assertion_identity_objects
ASSERTION_IDENTITY_OBJECTS=set(assertion_identity_objects())
ASSERTION_IDENTITY_TABLES={'assertion_identity_link_heads','assertion_identity_link_revisions'}


def without_assertion_identity_schema(connection):
    without_coalescence_evidence_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_85_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('assertion_identity_link_heads','assertion_identity_link_revisions')").fetchall():connection.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
        connection.execute('DROP TABLE assertion_identity_link_heads')
        connection.execute('DROP TABLE assertion_identity_link_revisions')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_85_digest'")


def without_knowledge_parent_schema(connection):
    without_assertion_identity_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_84_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX adjustment_knowledge_parent')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_84_digest'")

def without_composite_parent_schema(connection):
    without_knowledge_parent_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_83_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX adjustment_composite_parent')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_83_digest'")


def without_entity_parent_schema(connection):
    without_composite_parent_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_82_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX adjustment_entity_parent')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_82_digest'")


def without_adjustment_links_schema(connection):
    without_entity_parent_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_81_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        for name in sorted(PARENT_LINK_OBJECTS-ENTITY_PARENT_OBJECTS-COMPOSITE_PARENT_OBJECTS-KNOWLEDGE_PARENT_OBJECTS):connection.execute('DROP INDEX '+name)
        connection.execute("DELETE FROM platform_meta WHERE key='migration_81_digest'")


def without_extraction_refresh_schema(connection):
    without_adjustment_links_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_80_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX extraction_refresh_candidates')
        connection.execute('DROP INDEX extraction_refresh_frontier')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_80_digest'")


def without_alias_schema(connection):
    without_extraction_refresh_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_79_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        if connection.execute("SELECT 1 FROM sources WHERE system='platform.entity-aliases/1'").fetchone():raise RuntimeError('Never remove native alias history from a historical fixture')
        connection.execute('DROP TRIGGER entity_alias_source_index')
        connection.execute('DROP TABLE entity_aliases')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_79_digest'")


def without_scope_mutation_schema(connection):
    without_alias_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_78_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX verification_resumption_events')
        connection.execute('DROP INDEX verification_resumption_receipts')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_78_digest'")
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_77_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name GLOB 'scope_mutation_track_*'").fetchall():
            connection.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
        connection.execute('DROP TABLE scope_mutation_epochs')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_77_digest'")


def without_endpoint_review_index_schema(connection):
    without_scope_mutation_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_76_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        connection.execute('DROP INDEX endpoint_review_bindings')
        connection.execute("DELETE FROM platform_meta WHERE key='migration_76_digest'")


def without_native_withdrawal_schema(connection):
    without_endpoint_review_index_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_75_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        if connection.execute('''SELECT 1 FROM evidence_contribution_withdrawals w WHERE NOT EXISTS
            (SELECT 1 FROM evidence_producer_bindings b WHERE b.contribution_id=w.contribution_id) LIMIT 1''').fetchone():
            raise RuntimeError('Native original withdrawals cannot be downgraded to producer-only history')
        from seraph_platform.evidence_withdrawal_schema import predecessor_schema,TABLE
        schema=predecessor_schema();rows=connection.execute('SELECT * FROM '+TABLE).fetchall()
        own={r[0] for r in connection.execute('SELECT name FROM sqlite_master WHERE type=\'trigger\' AND tbl_name=?',(TABLE,))}
        connection.execute('DROP TABLE '+TABLE);connection.execute(schema[TABLE])
        connection.executemany('INSERT INTO '+TABLE+' VALUES (?,?,?,?,?,?,?,?)',rows)
        for name in sorted(own):connection.execute(schema[name])
        connection.execute("DELETE FROM platform_meta WHERE key='migration_75_digest'")


def without_review_reset_schema(connection):
    without_native_withdrawal_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_74_digest'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:raise RuntimeError('Reverse only isolated FK-off historical test copies')
        if connection.execute("SELECT 1 FROM review_revisions WHERE status='unassessed'").fetchone():raise RuntimeError('Unknown assessment markers cannot be downgraded')
        from seraph_platform.review_reset_schema import predecessor_schema
        schema=predecessor_schema();rows=connection.execute('SELECT * FROM review_revisions').fetchall()
        connection.execute('DROP TABLE review_revisions');connection.execute(schema['review_revisions'])
        connection.executemany('INSERT INTO review_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',rows)
        for name,sql in schema.items():
            if sql and name not in ('review_revisions','review_heads'):connection.execute(sql)
        connection.execute("DELETE FROM platform_meta WHERE key='migration_74_digest'")


def without_reconciliation_index_schema(connection):
    without_review_reset_schema(connection)
    if connection.execute("SELECT 1 FROM platform_meta WHERE key='migration_73_digest'").fetchone():
        connection.execute('DROP INDEX IF EXISTS evidence_task_targets')
        original=(Path(seraph_platform.__file__).parent/'migration_v60.sql').read_text().split('CREATE INDEX evidence_task_targets',1)[1].split(';',1)[0]
        connection.execute('CREATE INDEX evidence_task_targets'+original)
        connection.execute("DELETE FROM platform_meta WHERE key='migration_73_digest'")


def without_mapping_multiplicity_schema(connection):
    without_reconciliation_index_schema(connection)
    connection.execute('DROP TABLE IF EXISTS assertion_interpretations')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_72_digest'")
    # Historical test copies use SQLite's default FK-off connection. Never
    # expose this reverse fixture builder as an application downgrade path.
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='trilium_sync_map_entities'").fetchone():
        if connection.execute('PRAGMA foreign_keys').fetchone()[0]:
            raise RuntimeError('Build historical schemas only on isolated FK-off test copies')
        triggers=connection.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND instr(lower(sql),'trilium_sync_maps')>0").fetchall()
        rows=connection.execute('SELECT id,scope_id,batch_id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps').fetchall()
        for name,_ in triggers:connection.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
        connection.execute('DROP TABLE trilium_sync_maps')
        original=(Path(seraph_platform.__file__).parent/'migration_v15.sql').read_text().split('CREATE TABLE trilium_sync_baselines',1)[0]
        connection.execute(original)
        connection.executemany('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,?)',rows)
        for _,sql in triggers:connection.execute(sql)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_71_digest'")


def without_note_selection_schema(connection):
    without_mapping_multiplicity_schema(connection)
    connection.execute('DROP TABLE IF EXISTS trilium_note_selection_revisions')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_70_digest'")


def without_linked_reopen_schema(connection):
    without_note_selection_schema(connection)
    connection.execute('DROP TRIGGER IF EXISTS extraction_review_event_transition')
    sql=(Path(seraph_platform.__file__).parent/'migration_v50.sql').read_text()
    connection.execute('CREATE TRIGGER '+sql.split('CREATE TRIGGER ',1)[1].split('CREATE TRIGGER extraction_review_event_no_update',1)[0])
    connection.execute("DELETE FROM platform_meta WHERE key='migration_69_digest'")


def without_evidence_runtime_schema(connection):
    without_linked_reopen_schema(connection)
    connection.execute('DROP VIEW IF EXISTS active_assertion_evidence')
    sql=(Path(seraph_platform.__file__).parent/'migration_v59.sql').read_text()
    connection.execute('CREATE VIEW '+sql.split('CREATE VIEW ',1)[1])
    for table in ('evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations'):
        for op in ('insert','update','delete'):
            connection.execute('DROP TRIGGER IF EXISTS read_evidence_track_'+table+'_'+op)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_68_digest'")


def without_evidence_identity_schema(connection):
    without_evidence_runtime_schema(connection)
    for table in ('evidence_identity_seals','evidence_identity_roots','evidence_identity_derivations'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_67_digest'")

def without_identity_review_schema(connection):
    without_evidence_identity_schema(connection)
    for table in ('trilium_identity_review_observations','trilium_identity_review_confirmations','trilium_identity_review_cancellations','trilium_identity_review_attempts','trilium_identity_reviews'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_66_digest'")

def without_entity_redirect_schema(connection):
    without_identity_review_schema(connection)
    for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('entity_redirect_revisions','entity_redirect_heads')").fetchall():
        connection.execute('DROP TRIGGER "'+name.replace('"','""')+'"')
    connection.execute('DROP TABLE IF EXISTS entity_redirect_heads')
    connection.execute('DROP TABLE IF EXISTS entity_redirect_revisions')
    connection.execute("DELETE FROM platform_meta WHERE key='migration_65_digest'")

def without_review_lookup_schema(connection):
    without_entity_redirect_schema(connection)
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
    'read_evidence_track_'+table+'_'+operation for table in ('assertion_revisions','assertion_evidence','evidence_contributions','evidence_contribution_withdrawals','evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations') for operation in ('insert','update','delete')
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
    for table in ('hermes_instance_migrations','hermes_instance_revisions','hermes_memory_projections','hermes_instance_events','hermes_instance_runtime_state','hermes_instances'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    for table in ('extraction_review_events','extraction_review_resolutions','predicate_policy_heads','predicate_policy_revisions','forgetting_recovery_heads','forgetting_recovery_revisions','forgetting_source_blocks','forgetting_local_stops','forgetting_request_targets','forgetting_request_heads','forgetting_request_revisions','forgetting_requests'):
        connection.execute('DROP TABLE IF EXISTS '+table)
    connection.execute("DELETE FROM platform_meta WHERE key='migration_50_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key IN ('migration_95_digest','migration_96_digest','migration_97_digest','migration_98_digest','migration_99_digest')")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_49_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key IN ('migration_48_digest','promotion_structural_guard')")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_47_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_46_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_45_digest'")
    connection.execute("DELETE FROM platform_meta WHERE key='migration_44_digest'")



def assert_current_schema(case,store):
    """Check the stored target and all declared migrations, not a class literal."""
    case.assertEqual(store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],seraph_platform.PlatformStore.SCHEMA_VERSION)
    root=Path(seraph_platform.__file__).parent
    expected={f'migration_{number}_digest':hashlib.sha256((root/f'migration_v{number}.sql').read_text().encode()).hexdigest() for number in range(2,int(seraph_platform.PlatformStore.SCHEMA_VERSION)+1)}
    actual={key:value for key,value in store.db.execute('SELECT key,value FROM platform_meta') if re.fullmatch(r'migration_[0-9]+_digest',key)}
    case.assertEqual(actual,expected)
    case.assertEqual(store.db.execute("SELECT value FROM platform_meta WHERE key='schema_digest'").fetchone()[0],hashlib.sha256((root/'schema.sql').read_text().encode()).hexdigest())



def assert_empty_alias_table(case,store):
    """Pre-alias upgrades add storage, never inferred or invented aliases."""
    case.assertEqual(store.db.execute('SELECT count(*) FROM entity_aliases').fetchone()[0],0)