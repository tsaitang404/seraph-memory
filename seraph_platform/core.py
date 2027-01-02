"""Transactional persistence primitives; no HTTP, model calls or legacy store imports.

Sessions are trusted in-process identities, NOT an authentication transport.
Every access checks current request authority. Managed read-only snapshots may
reuse successful database grants; writes and command replays recheck the database.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import NoReturn
import unicodedata
import uuid


class PlatformError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class TokenScopeError(PlatformError):
    def __init__(self,required_scope):
        super().__init__('INSUFFICIENT_SCOPE','The delegated token does not allow this operation.')
        self.required_scope=required_scope


_authority=ContextVar('seraph_request_authority',default=None)
@contextmanager
def request_authority(scope_ids,permissions):
    if permissions is None:
        yield;return
    previous=_authority.get();scopes=frozenset(scope_ids);rights=frozenset(permissions)
    if previous is not None:scopes&=previous[0];rights&=previous[1]
    marker=_authority.set((scopes,rights))
    try:yield
    finally:_authority.reset(marker)


def fail(code, message) -> NoReturn:
    raise PlatformError(code, message)


def encode(value):
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (ValueError, TypeError):
        fail('INPUT_INVALID', 'Value must be finite JSON.')
    if len(text.encode('utf-8')) > 1_000_000:
        fail('INPUT_TOO_LARGE', 'Command exceeds 1 MB.')
    return text


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def text(value, field, maximum=200):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        fail('INPUT_INVALID', f'{field} must be a nonempty string of at most {maximum} characters.')
    return value.strip()


def revision(value, *, zero=False):
    if type(value) is not int or value < (0 if zero else 1):
        fail('INPUT_INVALID', 'Expected revision must be an integer.')
    return value


def identifier():
    return str(uuid.uuid4())


@dataclass(frozen=True)
class Session:
    principal_id: str


class _ReadAuthoritySnapshot:
    """Successful read grants in one managed, unchanged, thread-owned snapshot."""
    def __init__(self,store):
        self.token=store._transaction_token;self.changes=store.db.total_changes
        self.thread=threading.get_ident();self.entries={}

    def valid(self,store):
        return (self.token is not None and store.db.in_transaction
            and self.thread==threading.get_ident() and self.token is store._transaction_token
            and self.changes==store.db.total_changes)


class PlatformStore:
    SCHEMA_VERSION = '105'

    def __init__(self, path, *, clock=time.time, timeout=5):
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not .01<=timeout<=60:
            fail('DATABASE_TIMEOUT', 'Database lock wait must be between .01 and 60 seconds.')
        self._busy_timeout_ms=max(1,int(timeout*1000))
        # Explicit path only. Native versioned migrations never discover or
        # import an unrelated legacy Hermes database.
        self.path = Path(path).absolute()
        if self.path.is_symlink() or not self.path.parent.is_dir():
            fail('DATABASE_PATH', 'Use an explicit local database path in an existing directory.')
        # New local databases are private regardless of the caller's umask.
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        self.clock = clock
        self._lock = threading.RLock()
        self._depth = 0
        self._transaction_token = None
        self._read_authority = None
        self._reader = False
        self.db = sqlite3.connect(str(self.path), timeout=timeout, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.execute(f'PRAGMA busy_timeout={self._busy_timeout_ms}')
            from .evidence_runtime import install
            install(self)
            self._migrate()
            self._enable_wal(self.db, timeout=timeout)
            self.db.execute('PRAGMA synchronous=FULL')
            # Store-open maintenance only. Read paths never certify or repair
            # FTS, and a rejected derived index cannot disable canonical reads.
            from .lexical_canonical import CanonicalLexicalIndex
            self.lexical_startup_status=CanonicalLexicalIndex(self).verify_startup()
            from .read_payload_index import ReadPayloadIndex
            self.read_payload_startup_status=ReadPayloadIndex(self).verify_startup()
            from .read_evidence_index import ReadEvidenceIndex
            self.read_evidence_startup_status=ReadEvidenceIndex(self).verify_startup()
            stat=self.path.stat();self._file_identity=(stat.st_dev,stat.st_ino)
            self._schema_identity=self._schema_rows()
        except BaseException:
            self.db.close()
            raise

    def _schema_rows(self):
        return tuple(tuple(row) for row in self.db.execute('SELECT key,value FROM platform_meta ORDER BY key'))

    def verify_reader_identity(self):
        """Within the borrowed snapshot, reject replacement or schema drift."""
        try:
            stat=self.path.stat()
            intact=not self.path.is_symlink() and (stat.st_dev,stat.st_ino)==self._file_identity
        except OSError:intact=False
        if not intact or self._schema_rows()!=self._schema_identity:
            fail('READER_DATABASE_CHANGED','Reader database identity changed; restart the host.')

    def open_reader(self):
        """Borrow the already validated database in SQLite mode=ro, never migrate.

        This is an internal connection factory, not an authentication bypass or
        a fresh index certification. Callers must still authorize every read.
        """
        with self._lock:
            if self._reader:fail('READER_CONTEXT','Create readers only from the validated primary store.')
            reader=object.__new__(PlatformStore)
            reader.path=self.path;reader.clock=lambda:self.clock();reader._lock=threading.RLock();reader._depth=0;reader._reader=True
            reader._transaction_token=None;reader._read_authority=None
            reader._file_identity=self._file_identity;reader._schema_identity=self._schema_identity
            reader.lexical_startup_status={'state':'not_checked','code':None}
            reader.read_payload_startup_status={'state':'not_checked','code':None}
            reader.read_evidence_startup_status={'state':'not_checked','code':None}
            reader.db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5,isolation_level=None,check_same_thread=False)
            reader.db.row_factory=sqlite3.Row
            try:
                reader.db.execute('PRAGMA foreign_keys=ON');reader.db.execute('PRAGMA busy_timeout=5000');reader.db.execute('PRAGMA query_only=ON')
                from .evidence_runtime import install
                install(reader)
                with reader.transaction(read_only=True):reader.verify_reader_identity()
                return reader
            except BaseException:reader.db.close();raise

    @staticmethod
    def _enable_wal(connection, *, timeout=5):
        # Journal-mode conversion can race another first opener after schema commit.
        # Retry only SQLite BUSY within the same startup deadline; never replay writes.
        deadline = time.monotonic() + timeout
        try:
            while True:
                remaining = max(1, int((deadline-time.monotonic())*1000))
                connection.execute(f'PRAGMA busy_timeout={remaining}')
                try:
                    mode = connection.execute('PRAGMA journal_mode=WAL').fetchone()[0]
                    if mode.lower() != 'wal':
                        fail('DATABASE_JOURNAL', 'Required WAL journal mode is unavailable.')
                    return
                except sqlite3.OperationalError as exc:
                    if (getattr(exc, 'sqlite_errorcode', 0) & 255) != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                        raise
                    time.sleep(min(.01, max(0, deadline-time.monotonic())))
        finally:
            connection.execute(f'PRAGMA busy_timeout={max(1,int(timeout*1000))}')

    def _migrate(self):
        # SQLite requires FK relaxation outside the table-rebuild transaction.
        # The hint grants no schema authority: all inputs are checked again
        # under BEGIN IMMEDIATE, and every upgrade commits or rolls back once.
        from .trilium_mapping_schema import rebuild_hint
        from .review_reset_schema import rebuild_hint as review_rebuild_hint
        controlled = rebuild_hint(self.db) or review_rebuild_hint(self.db)
        if controlled:
            self.db.execute('PRAGMA foreign_keys=OFF')
            if self.db.execute('PRAGMA foreign_keys').fetchone()[0] != 0:
                fail('SCHEMA_VERSION', 'Controlled parent-table migration mode is unavailable.')
        self._controlled_mapping_rebuild = controlled
        try:
            self._migrate_locked()
        finally:
            self.db.execute('PRAGMA foreign_keys=ON')
            if self.db.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
                fail('SCHEMA_VERSION', 'Foreign-key enforcement could not be restored.')
            self._controlled_mapping_rebuild = False

    def _migrate_locked(self):
        # Lock before schema discovery, so concurrent first-open cannot initialize twice.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            schema_sql = Path(__file__).with_name('schema.sql').read_text()
            schema_digest = hashlib.sha256(schema_sql.encode()).hexdigest()
            tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if not tables:
                sql = schema_sql
                # complete_statement preserves trigger bodies and quoted semicolons.
                # executescript would implicitly commit the migration transaction.
                statement = ''
                for line in sql.splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        self.db.execute(statement)
                        statement = ''
                if statement.strip():
                    fail('SCHEMA_VERSION', 'Incomplete migration statement.')
                self.db.execute('INSERT INTO platform_meta VALUES (?,?)',('schema_digest',schema_digest))
            elif 'platform_meta' not in tables:
                fail('DATABASE_INCOMPATIBLE', 'Existing database is not a Seraph platform database; nothing was migrated.')
            version = self.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
            if not version or version[0] not in ('1','2','3','4','5','6','7','8','9','10','11','12','13','14','15','16','17','18','19','20','21','22','23','24','25','26','27','28','29','30','31','32','33','34','35','36','37','38','39','40','41','42','43','44','45','46','47','48','49','50','51','52','53','54','55','56','57','58','59','60','61','62','63','64','65','66','67','68','69','70','71','72','73','74','75','76','77','78','79','80','81','82','83','84','85','86','87','88','89','90','91','92','93','94','95','96','97','98','99','100','101','102','103','104','105'):
                fail('SCHEMA_VERSION', 'Unsupported platform schema version.')
            checksum = self.db.execute("SELECT value FROM platform_meta WHERE key='schema_digest'").fetchone()
            if not checksum or checksum[0] != schema_digest:
                fail('SCHEMA_VERSION', 'Schema definition changed without a versioned migration.')
            current = int(version[0])
            if self._controlled_mapping_rebuild:
                if self.db.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    fail('DATABASE_FOREIGN_KEYS', 'Existing foreign-key errors require explicit repair before migration.')
                if self.db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    fail('DATABASE_INTEGRITY', 'Existing database integrity must be restored before migration.')
            for number in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105):
                extra_sql = Path(__file__).with_name(f'migration_v{number}.sql').read_text()
                extra_digest = hashlib.sha256(extra_sql.encode()).hexdigest()
                if current < number:
                    mapping_inventory = None
                    review_inventory = None
                    withdrawal_inventory = None
                    if number == 79 and self.db.execute("SELECT 1 FROM sources WHERE system='platform.entity-aliases/1' LIMIT 1").fetchone():
                        fail('ALIAS_MIGRATION_REQUIRED', 'Existing alias sources require explicit offline inspection; nothing was adopted.')
                    if number == 75:
                        from .evidence_withdrawal_schema import preflight as withdrawal_preflight
                        withdrawal_inventory = withdrawal_preflight(self)
                    if number == 74:
                        from .review_reset_schema import preflight as review_preflight
                        review_inventory = review_preflight(self)
                    if number == 71:
                        from .trilium_mapping_schema import preflight
                        mapping_inventory = preflight(self)
                    if number==93 and self.db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_source_review_history_events'").fetchone():
                        fail('SCHEMA_VERSION','Untracked source-history lookup requires explicit offline inspection; nothing was replaced.')
                    if number==94 and self.db.execute("SELECT 1 FROM sqlite_master WHERE name='assertions_scope_current'").fetchone():
                        fail('SCHEMA_VERSION','Untracked assertion-head lookup requires explicit offline inspection; nothing was replaced.')
                    if number==54 and self.db.execute("SELECT 1 FROM sqlite_master WHERE name IN ('lexical_documents','lexical_fts','lexical_index_meta','lexical_canonical_generation') LIMIT 1").fetchone():
                        fail('LEXICAL_INDEX_PROTOTYPE_MIGRATION','Existing experimental index structures require an explicit offline adoption; nothing was replaced.')
                    statement = ''
                    for line in extra_sql.splitlines(keepends=True):
                        statement += line
                        if sqlite3.complete_statement(statement):
                            self.db.execute(statement)
                            statement = ''
                    if statement.strip():
                        fail('SCHEMA_VERSION', 'Incomplete migration statement.')
                    if number == 74:
                        from .review_reset_schema import verify as verify_review_inventory
                        verify_review_inventory(self, review_inventory)
                    if number == 75:
                        from .evidence_withdrawal_schema import verify as verify_withdrawal_inventory
                        verify_withdrawal_inventory(self, withdrawal_inventory)
                    if number == 71:
                        from .trilium_mapping_schema import verify_inventory
                        verify_inventory(self, mapping_inventory)
                    self.db.execute('INSERT INTO platform_meta VALUES (?,?)',
                                    (f'migration_{number}_digest', extra_digest))
                    self.db.execute("UPDATE platform_meta SET value=? WHERE key='schema_version'", (str(number),))
                extra = self.db.execute('SELECT value FROM platform_meta WHERE key=?',
                                        (f'migration_{number}_digest',)).fetchone()
                # One locally distributed v100 used the same eighteen triggers in
                # a different order and with different comments. Accept only that
                # exact historical checksum paired with the canonical v100 file;
                # the complete trigger inventory is checked below in this same
                # transaction before any migration can commit.
                legacy_v100 = (
                    number == 100 and current >= 100 and extra
                    and extra[0] == 'eca68584c837db1bb8964e84caed970942e89414263fa9aa80f972ea5dae24e0'
                    and extra_digest == '26ff60ed73b04b2a01824ab47d3d68bd77d15923875fcad83a8dda32fcfcfc69'
                )
                if not extra or (extra[0] != extra_digest and not legacy_v100):
                    fail('SCHEMA_VERSION', 'Unexpected migration definition.')
            from .read_mutation_tracking import _tracking
            instance_tables=('hermes_instances','hermes_instance_runtime_state','hermes_instance_events',
                             'hermes_memory_projections','hermes_instance_revisions','hermes_instance_migrations')
            expected_instance_triggers=dict(_tracking(instance_tables))
            actual_instance_triggers=dict(self.db.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_mutation_track_hermes_%'"))
            if actual_instance_triggers!=expected_instance_triggers:
                fail('SCHEMA_VERSION','Hermes instance mutation tracking is missing or incompatible.')
            from .assertion_identity_links import verify_schema as verify_assertion_identity_schema
            verify_assertion_identity_schema(self)
            from .review_reset_schema import verify as verify_review_schema
            verify_review_schema(self)
            from .evidence_withdrawal_schema import verify as verify_withdrawal_schema
            verify_withdrawal_schema(self)
            from .endpoint_review_dependencies import verify_schema as verify_endpoint_review_index
            verify_endpoint_review_index(self)
            from .verification_resume_proof import verify_schema as verify_resumption_indexes
            verify_resumption_indexes(self)
            from .extraction_refresh import verify_schema as verify_refresh_schema
            verify_refresh_schema(self)
            from .adjustment_links import verify_schema as verify_adjustment_parent_indexes
            verify_adjustment_parent_indexes(self)
            from .entity_aliases import verify_schema as verify_alias_schema
            verify_alias_schema(self)
            from .source_review_history_lookup import verify_schema as verify_source_history_lookup
            verify_source_history_lookup(self)
            from .scope_mutation_tracking import verify_schema as verify_scope_tracking
            verify_scope_tracking(self)
            from .extraction_event_schema import verify_schema as verify_extraction_events
            verify_extraction_events(self)
            from .recall_observation_schema import verify_schema as verify_recall_observations
            verify_recall_observations(self)
            from .agent_skills import verify_schema as verify_agent_skills
            verify_agent_skills(self)
            from .operational_observations import verify_schema as verify_operations
            verify_operations(self)
            required={'gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_call_reconciliations','gateway_approval_reconciliations','gateway_route_revisions','gateway_route_heads','gateway_call_approvals','gateway_calls','gateway_call_attempts','gateway_approval_uses','gateway_call_results','gateway_upstream_revisions','gateway_upstream_heads','gateway_requests','gateway_observations','gateway_verifications','plugin_state_heads','plugin_state_revisions','git_publications','git_publication_tasks','git_publication_preparations','git_publication_approvals','git_publication_attempts','git_publication_attempt_results','git_publication_check_results','git_publication_confirmations','skill_git_publication_links','skill_git_link_observations','git_repository_requests','git_repository_observations','skill_git_links','profile_delivery_requests','profile_binding_revisions','profile_binding_heads','profile_presets','profile_preset_revisions','profile_files','profile_file_revisions','profile_selections','profile_selection_revisions','plugin_runtime_state','plugin_heads','plugin_revisions','plugin_documents','plugin_document_baselines','plugin_sync_attempts','plugin_sync_results','workspaces','principals','scopes','scope_grants','sources','source_revisions','entities','entity_keys','entity_revisions','entity_type_revisions','migration_review_holds','migration_review_resolutions','legacy_http_revisions','legacy_http_heads','assertions','assertion_keys','assertion_revisions','assertion_evidence','acceptances','acceptance_history','operations','outbox','outbox_deliveries','jobs'}
            present={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required.update({'instance_credentials','instance_credential_events'})
            required.update({'entity_redirect_revisions','entity_redirect_heads'})
            required.update({'trilium_identity_reviews','trilium_identity_review_attempts','trilium_identity_review_observations','trilium_identity_review_confirmations','trilium_identity_review_cancellations'})
            required.update({'read_mutation_events','assertion_interpretations','scope_mutation_epochs'})
            required.update({'read_payload_meta','read_body_payloads','read_evidence_meta','read_evidence_generation','read_evidence_payloads'})
            required.update({'evidence_contributions','evidence_producer_bindings','evidence_contribution_withdrawals'})
            required.update({'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals'})
            required.update({'lexical_policy_revisions','lexical_policy_heads','lexical_schedule_state'})
            required.update({'lexical_documents','lexical_fts','lexical_fts_data','lexical_fts_idx','lexical_fts_docsize','lexical_fts_config','lexical_index_meta','lexical_canonical_generation'})
            required.update({'resident_policy_heads','resident_policy_revisions','extraction_review_resolutions','extraction_review_events','context_pin_heads','context_pin_revisions','resident_summary_requests','resident_summary_evidence','resident_summaries','resident_summary_heads'})
            required.update({'assertion_vectors','extraction_claims','pipeline_cursors','l1_archives','skill_revisions','skill_heads','memory_caches','cache_revisions','cache_compressions','source_attestations','source_attestation_heads','identity_attestations','identity_attestation_heads','promotion_policy_revisions','promotion_policy_heads','promotion_records'})
            required.update({'scope_maintenance_heads','scope_maintenance_revisions'})
            required.update({'forgetting_requests','forgetting_request_revisions','forgetting_request_heads','forgetting_request_targets'})
            required.update({'forgetting_local_stops','forgetting_source_blocks'})
            required.update({'forgetting_recovery_heads','forgetting_recovery_revisions'})
            required.update({'predicate_policy_heads','predicate_policy_revisions'})
            required.update({'model_configurations','model_configuration_heads'})
            required.update({'session_snapshots','session_snapshot_parts'})
            required.update({'trilium_sync_maps','trilium_sync_baselines','trilium_sync_plans'})
            required.update({'trilium_sync_sources'})
            required.update({'trilium_sync_html_observations'})
            required.update({'trilium_connection_heads','trilium_connection_revisions'})
            required.update({'trilium_write_intents','trilium_adoptions','trilium_adoption_attempts','trilium_adoption_confirmations','trilium_adoption_cancellations'})
            required.update({'trilium_push_attempts','trilium_push_observations'})
            required.update({'legacy_tool_facts','legacy_tool_fact_parts','legacy_fact_withdrawals','legacy_fact_withdrawal_sources','legacy_fact_edits','legacy_fact_edit_parts','legacy_fact_superseded_sources'})
            required.update({'automation_policy_heads','automation_policy_revisions'})
            required.update({'hermes_instances','hermes_instance_runtime_state','hermes_instance_events','hermes_memory_projections','hermes_instance_revisions','hermes_instance_migrations'})
            required.update({'knowledge_feedback','review_heads','review_revisions'})
            required.update({'migration_decision_events','migration_decision_heads'})
            required.update({'import_batches','import_items','legacy_refs','trilium_notes','trilium_bindings','legacy_fact_entity_links'})
            marker=self.db.execute("SELECT value FROM platform_meta WHERE key='promotion_structural_guard'").fetchone()
            if not marker or marker[0]!='promotion-structural-hold/v1':fail('SCHEMA_VERSION','Structural promotion guard format marker is missing or incompatible')
            if not required <= present:
                fail('SCHEMA_VERSION','Platform schema is incomplete.')
            subject_index=self.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='assertion_subject_revisions'").fetchone()
            expected_subject_index="CREATE INDEX assertion_subject_revisions ON assertion_revisions(scope_id,json_extract(body_json,'$.subject_id'),assertion_id,revision)"
            if not subject_index or subject_index[0]!=expected_subject_index:
                fail('SCHEMA_VERSION','Canonical subject lookup index is missing or incompatible.')
            review_index=self.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='review_assertion_revision'").fetchone()
            if not review_index or review_index[0]!='CREATE INDEX review_assertion_revision ON review_revisions(assertion_id,assertion_revision,revision)':
                fail('SCHEMA_VERSION','Revision-scoped review lookup index is missing or incompatible.')
            evidence_index=self.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='evidence_task_epoch'").fetchone()
            expected_evidence_index="CREATE INDEX evidence_task_epoch ON outbox(scope_id,aggregate_id,aggregate_revision,sequence) WHERE aggregate_type='assertion' AND event_type IN ('evidence.attached','evidence.contribution_withdrawn')"
            if not evidence_index or evidence_index[0]!=expected_evidence_index:
                fail('SCHEMA_VERSION','Evidence task epoch index is missing or incompatible.')
            task_index=self.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='evidence_task_targets'").fetchone()
            expected_task_index="CREATE INDEX evidence_task_targets ON jobs(scope_id,json_extract(payload_json,'$.assertion_id'),kind,state) WHERE state IN ('queued','running','retry_wait') AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')"
            if not task_index or task_index[0]!=expected_task_index:
                fail('SCHEMA_VERSION','Direct evidence task target index is missing or incompatible.')
            view=self.db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='active_assertion_evidence'").fetchone()
            expected_view=Path(__file__).with_name('migration_v86.sql').read_text().split('CREATE VIEW ',1)[1].split(';',1)[0].strip()
            if not view or view[0]!='CREATE VIEW '+expected_view:
                fail('SCHEMA_VERSION','Active evidence projection is missing or incompatible.')
            from .trilium_note_selection_storage import verify_schema as verify_note_selection_schema
            verify_note_selection_schema(self)
            from .evidence_coalescence import verify_schema as verify_coalescence_schema
            verify_coalescence_schema(self)
            from .coalescence_adoption_schema import verify_schema as verify_adoption_schema
            verify_adoption_schema(self)
            from .coalescence_adoption_state_schema import verify_schema as verify_adoption_state_schema
            verify_adoption_state_schema(self)
            from .coalescence_extension_schema import verify_schema as verify_extension_schema
            verify_extension_schema(self)
            from .coalescence_extension_lookup import verify_schema as verify_extension_lookup
            verify_extension_lookup(self)
            from .evidence_append_scan_schema import verify_schema as verify_append_scanner
            verify_append_scanner(self)
            from .evidence_approval_lookup import verify_schema as verify_approval_lookup
            verify_approval_lookup(self)
            transition=self.db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='extraction_review_event_transition'").fetchone()
            expected_transition='CREATE TRIGGER '+Path(__file__).with_name('migration_v69.sql').read_text().split('CREATE TRIGGER ',1)[1].strip().rstrip(';')
            if not transition or transition[0]!=expected_transition:fail('SCHEMA_VERSION','Extraction reopening guard is missing or incompatible.')
            from .trilium_mapping_schema import verify_target
            verify_target(self)
            if self._controlled_mapping_rebuild:
                if self.db.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    fail('MIGRATION_FOREIGN_KEYS', 'The controlled rebuild produced a foreign-key error; all changes were rolled back.')
                if self.db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    fail('MIGRATION_INTEGRITY', 'The rebuilt database failed integrity validation.')
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    @contextmanager
    def transaction(self, *, read_only=False):
        """Nested units inherit the outer transaction; explicit reads use WAL snapshots.

        Only outer read_only units change query_only. Their nested helpers may
        use savepoints but SQLite rejects all writes until the unit completes.
        A volatile state identity fences read caches; nested rollback renews it.
        """
        read_only=read_only or self._reader
        with self._lock:
            level = self._depth
            if level:
                self.db.execute(f'SAVEPOINT nested_{level}')
            else:
                if read_only:
                    previous_query_only = self.db.execute('PRAGMA query_only').fetchone()[0]
                    self.db.execute('PRAGMA query_only=ON')
                try:
                    self.db.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')
                except BaseException:
                    if read_only:self.db.execute(f'PRAGMA query_only={previous_query_only}')
                    raise
            if not level:
                self._transaction_token=object()
                self._read_authority=_ReadAuthoritySnapshot(self) if read_only else None
            self._depth += 1
            try:
                yield
                if level:
                    self.db.execute(f'RELEASE SAVEPOINT nested_{level}')
                else:
                    self.db.commit()
            except BaseException:
                if level:
                    # total_changes counts rolled-back writes as well. A cache
                    # captured after such writes must not survive their undo.
                    self._transaction_token=object()
                    self.db.execute(f'ROLLBACK TO SAVEPOINT nested_{level}')
                    self.db.execute(f'RELEASE SAVEPOINT nested_{level}')
                else:
                    self.db.rollback()
                raise
            finally:
                self._depth -= 1
                if not level:
                    self._transaction_token=None;self._read_authority=None
                if not level and read_only:
                    self.db.execute(f'PRAGMA query_only={previous_query_only}')

    def close(self):
        with self._lock:
            if self._depth:
                fail('TRANSACTION_ACTIVE', 'Cannot close an active transaction.')
            self.db.close()

    def bootstrap(self, workspace_name, admin_name):
        """One-time local provisioning, only for a database with no workspace."""
        workspace_name, admin_name = text(workspace_name, 'workspace name'), text(admin_name, 'admin name')
        with self.transaction():
            if self.db.execute('SELECT 1 FROM workspaces LIMIT 1').fetchone():
                fail('ALREADY_INITIALIZED', 'Use existing identities; bootstrap is one-time.')
            workspace_id, principal_id = identifier(), identifier()
            self.db.execute('INSERT INTO workspaces VALUES (?,?)', (workspace_id, workspace_name))
            self.db.execute('INSERT INTO principals(id,workspace_id,name,admin) VALUES (?,?,?,1)',
                            (principal_id, workspace_id, admin_name))
            return {'workspace_id': workspace_id, 'principal_id': principal_id}

    def _principal(self, session):
        if not isinstance(session, Session) or not isinstance(session.principal_id, str):
            fail('UNAUTHENTICATED', 'A trusted session is required.')
        row = self.db.execute('SELECT * FROM principals WHERE id=? AND disabled=0', (session.principal_id,)).fetchone()
        if not row:
            fail('UNAUTHENTICATED', 'Principal is unavailable.')
        return row

    def _admin(self, session):
        ceiling=_authority.get()
        if ceiling is not None and 'admin' not in ceiling[1]:raise TokenScopeError('mcp:admin')
        principal = self._principal(session)
        if not principal['admin']:
            fail('FORBIDDEN', 'Administrative identity is required.')
        return principal

    def _authorize(self, session, scope_id, permission, *, recovery_metadata=False, _fresh=False):
        ceiling=_authority.get()
        if ceiling is not None:
            if scope_id not in ceiling[0]:fail('NOT_FOUND','Scope is unavailable.')
            if permission not in ceiling[1]:raise TokenScopeError('mcp:read' if permission=='read' else 'mcp:admin' if permission=='maintenance' else 'mcp:write')
        # The live delegation ceiling above is never memoized. Only successful
        # database decisions may be reused inside this managed read snapshot.
        memo=self._read_authority;cache_key=None
        if (type(session) is Session and type(session.principal_id) is str and type(scope_id) is str
            and type(permission) is str and permission=='read' and not _fresh and type(recovery_metadata) is bool
            and memo is not None and memo.thread==threading.get_ident()
            and self.db.in_transaction and self._transaction_token is not None):
            if not memo.valid(self):
                self._read_authority=memo=_ReadAuthoritySnapshot(self)
            cache_key=(session.principal_id,scope_id,recovery_metadata)
            if cache_key in memo.entries:return memo.entries[cache_key]
        p = self._principal(session)
        scope = self.db.execute('SELECT * FROM scopes WHERE id=? AND workspace_id=?', (scope_id, p['workspace_id'])).fetchone()
        if not scope:
            fail('NOT_FOUND', 'Scope is unavailable.')
        if not p['admin'] and not self.db.execute(
            'SELECT 1 FROM scope_grants WHERE principal_id=? AND scope_id=? AND permission=?',
            (p['id'], scope_id, permission)).fetchone():
            fail('NOT_FOUND', 'Scope is unavailable.')
        withdrawn=self.db.execute("SELECT 1 FROM import_batches WHERE scope_id=? AND state='rolled_back'",(scope_id,)).fetchone()
        if withdrawn:
            fail('SCOPE_ROLLED_BACK','This isolated import was withdrawn; use migration audit tools.')
        if permission=='read' and not recovery_metadata:
            gate=self.db.execute("SELECT 1 FROM forgetting_recovery_heads h JOIN forgetting_recovery_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=? AND r.state='armed'",(scope_id,)).fetchone()
            if gate:fail('SCOPE_RECOVERY_REQUIRED','Ordinary content reads are paused until the pinned recovery catalog is satisfied')
        if permission not in ('read','maintenance'):
            frozen=self.db.execute('SELECT r.frozen FROM scope_maintenance_heads h JOIN scope_maintenance_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?',(scope_id,)).fetchone()
            if frozen and frozen[0]:fail('SCOPE_FROZEN','This scope is read-only for maintenance; do not retry writes until it is resumed.')
        if permission=='maintenance' and not p['admin']:fail('FORBIDDEN','Administrative identity is required.')
        if cache_key is not None and memo is self._read_authority and memo.valid(self) and len(memo.entries)<128:
            memo.entries[cache_key]=p
        return p

    def _command(self, session, scope_id, permission, operation_id, kind, payload, action):
        if not isinstance(operation_id, str) or operation_id != operation_id.strip():
            fail('INPUT_INVALID', 'Operation ID must not contain surrounding whitespace.')
        operation_id = text(operation_id, 'operation_id')
        fingerprint = digest({'kind': kind, 'scope_id': scope_id, 'payload': payload})
        with self.transaction():
            p = self._authorize(session, scope_id, permission, _fresh=True)
            previous = self.db.execute('SELECT * FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                                       (p['workspace_id'], p['id'], operation_id)).fetchone()
            if previous:
                if previous['input_digest'] != fingerprint:
                    fail('OPERATION_REUSED', 'Operation ID was already used for different input.')
                return json.loads(previous['result_json'])
            result = action()
            self.db.execute('INSERT INTO operations VALUES (?,?,?,?,?,?)',
                            (p['workspace_id'], p['id'], operation_id, fingerprint, encode(result), self.clock()))
            return result

    def provision_principal(self, session, name, *, admin=False):
        with self.transaction():
            p = self._admin(session)
            if type(admin) is not bool:
                fail('INPUT_INVALID', 'admin must be boolean.')
            key = identifier()
            self.db.execute('INSERT INTO principals(id,workspace_id,name,admin) VALUES (?,?,?,?)',
                            (key, p['workspace_id'], text(name, 'name'), int(admin)))
            return key

    def create_scope(self, session, name):
        with self.transaction():
            p = self._admin(session)
            name = text(name, 'scope name')
            old = self.db.execute('SELECT id FROM scopes WHERE workspace_id=? AND name=?', (p['workspace_id'], name)).fetchone()
            if old:
                return old[0]
            key = identifier()
            self.db.execute('INSERT INTO scopes VALUES (?,?,?)', (key, p['workspace_id'], name))
            return key

    def set_grants(self, session, principal_id, scope_id, permissions):
        with self.transaction():
            p = self._admin(session)
            self._authorize(session, scope_id, 'read')
            target = self.db.execute('SELECT 1 FROM principals WHERE id=? AND workspace_id=?', (principal_id, p['workspace_id'])).fetchone()
            if not target or not isinstance(permissions, (list, tuple, set)) or any(not isinstance(x,str) for x in permissions) or not set(permissions) <= {'read', 'write', 'accept', 'work'}:
                fail('INPUT_INVALID', 'Invalid principal or grants.')
            self.db.execute('DELETE FROM scope_grants WHERE principal_id=? AND scope_id=?', (principal_id, scope_id))
            self.db.executemany('INSERT INTO scope_grants VALUES (?,?,?,?)',
                                [(principal_id, p['workspace_id'], scope_id, permission) for permission in set(permissions)])

    def _event(self, scope_id, aggregate_type, aggregate_id, aggregate_revision, event_type, operation_id):
        if aggregate_type=='assertion' and event_type in ('evidence.attached','evidence.contribution_withdrawn') and not self.db.in_transaction:
            raise RuntimeError('Evidence events require the enclosing command transaction')
        self.db.execute('INSERT INTO outbox(event_id,scope_id,aggregate_type,aggregate_id,aggregate_revision,event_type,operation_id,created_at) VALUES (?,?,?,?,?,?,?,?)',
                        (identifier(), scope_id, aggregate_type, aggregate_id, aggregate_revision, event_type, operation_id, self.clock()))
        if aggregate_type=='assertion' and event_type in ('evidence.attached','evidence.contribution_withdrawn'):
            from .evidence_tasks import changed
            changed(self,scope_id,aggregate_id,aggregate_revision,event_type)

    def record_source(self, session, scope_id, *, system, external_id, content, operation_id,
                      expected_revision=0, external_revision=None, observed_at=None):
        system, external_id = text(system, 'system'), text(external_id, 'external_id', 500)
        if not isinstance(content, str) or len(content.encode()) > 500_000:
            fail('INPUT_INVALID', 'Source content must be text of at most 500 KB.')
        revision(expected_revision, zero=True)
        if external_revision is not None:
            external_revision = text(external_revision, 'external_revision')
        self._time(observed_at)
        payload = dict(system=system, external_id=external_id, content=content, expected_revision=expected_revision,
                       external_revision=external_revision, observed_at=observed_at)
        def action():
            row = self.db.execute('SELECT * FROM sources WHERE scope_id=? AND system=? AND external_id=?', (scope_id, system, external_id)).fetchone()
            content_hash = hashlib.sha256(content.encode()).hexdigest()
            if row:
                # Repeat of the same source version is safe even after a later edit.
                if external_revision is not None:
                    same = self.db.execute('SELECT * FROM source_revisions WHERE source_id=? AND external_revision=?', (row['id'], external_revision)).fetchone()
                    if same:
                        if same['content_hash'] != content_hash:
                            fail('SOURCE_VERSION_CONFLICT', 'External source version has different content.')
                        return {'source_id': row['id'], 'revision': same['revision']}
                latest = self.db.execute('SELECT * FROM source_revisions WHERE source_id=? AND revision=?', (row['id'], row['current_revision'])).fetchone()
                if latest['content_hash'] == content_hash and latest['external_revision'] == external_revision and latest['observed_at'] == observed_at:
                    return {'source_id': row['id'], 'revision': row['current_revision']}
                if expected_revision != row['current_revision']:
                    fail('REVISION_CONFLICT', 'Source changed; read the current revision first.')
                key, rev = row['id'], row['current_revision'] + 1
                self.db.execute('UPDATE sources SET current_revision=? WHERE id=?', (rev, key))
            else:
                if expected_revision:
                    fail('REVISION_CONFLICT', 'Source does not exist at the expected revision.')
                key, rev = identifier(), 1
                self.db.execute('INSERT INTO sources VALUES (?,?,?,?,?)', (key, scope_id, system, external_id, rev))
            self.db.execute('INSERT INTO source_revisions VALUES (?,?,?,?,?,?,?,?,?)',
                            (key, scope_id, rev, external_revision, content, content_hash, observed_at, self.clock(), operation_id))
            self._event(scope_id, 'source', key, rev, 'source.recorded', operation_id)
            return {'source_id': key, 'revision': rev}
        return self._command(session, scope_id, 'write', operation_id, 'source.record', payload, action)

    @staticmethod
    def _time(value):
        if value is not None:
            try:
                parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    raise ValueError()
            except (AttributeError, ValueError, TypeError):
                fail('INPUT_INVALID', 'Timestamp must be ISO 8601 with timezone.')

    def get_source(self, session, scope_id, source_id, source_revision):
        with self._lock:
            self._authorize(session, scope_id, 'read')
            return dict(self._source(scope_id, source_id, source_revision))

    def _source(self, scope_id, source_id, source_revision):
        source_id = text(source_id, 'source_id')
        revision(source_revision)
        row = self.db.execute('SELECT * FROM source_revisions WHERE source_id=? AND revision=? AND scope_id=?', (source_id, source_revision, scope_id)).fetchone()
        if not row:
            fail('NOT_FOUND', 'Source revision is unavailable.')
        from .source_blocks import blocked
        if blocked(self,scope_id,source_id,source_revision):fail('SOURCE_USE_BLOCKED','This source revision has been stopped for local use; retained data is not erased')
        return row

    def create_entity(self, session, scope_id, *, namespace, external_key, type_key, name, operation_id):
        # Keep the original command fingerprint: exact retries of old receipts
        # remain valid even when namespace rules are strengthened later.
        namespace=text(namespace,'namespace')
        payload = {k: text(v,k,254 if k=='external_key' and namespace=='domain' else 200)
                   for k,v in dict(namespace=namespace,external_key=external_key,type_key=type_key,name=name).items()}
        def action():
            from .entity_identity import registration_key
            canonical_key,old=registration_key(self,scope_id,payload['namespace'],payload['external_key'])
            if old:
                if old['type_key'] != payload['type_key']:
                    fail('IDENTITY_AMBIGUOUS', 'External key already belongs to an incompatible entity type.')
                return {'entity_id': old['id'], 'revision': old['current_revision']}
            key = identifier()
            self.db.execute('INSERT INTO entities VALUES (?,?,?,1)', (key, scope_id, payload['type_key']))
            self.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)', (scope_id, payload['namespace'], canonical_key, key))
            self.db.execute('INSERT INTO entity_revisions VALUES (?,?,1,?,?,?,?,?)', (key, scope_id, payload['name'], '', 'external identity registration', operation_id, self.clock()))
            self.db.execute('INSERT INTO entity_type_revisions VALUES (?,?,1,?)', (key, scope_id, payload['type_key']))
            self._event(scope_id, 'entity', key, 1, 'entity.created', operation_id)
            return {'entity_id': key, 'revision': 1}
        return self._command(session, scope_id, 'write', operation_id, 'entity.create', payload, action)

    def get_entity(self, session, scope_id, entity_id, entity_revision=None):
        with self._lock:
            self._authorize(session, scope_id, 'read')
            row = self.db.execute('SELECT * FROM entities WHERE id=? AND scope_id=?', (entity_id, scope_id)).fetchone()
            if not row:
                fail('NOT_FOUND', 'Entity is unavailable.')
            rev = row['current_revision'] if entity_revision is None else revision(entity_revision)
            record = self.db.execute('SELECT * FROM entity_revisions WHERE entity_id=? AND revision=?', (entity_id, rev)).fetchone()
            if not record:
                fail('NOT_FOUND', 'Entity revision is unavailable.')
            typed = self.db.execute('SELECT type_key FROM entity_type_revisions WHERE entity_id=? AND scope_id=? AND revision<=? ORDER BY revision DESC LIMIT 1', (entity_id, scope_id, rev)).fetchone()
            if not typed:
                fail('MAPPING_INTEGRITY', 'Entity type history is unavailable.')
            if rev == row['current_revision'] and typed['type_key'] != row['type_key']:
                fail('MAPPING_INTEGRITY', 'Entity type head differs from its immutable history.')
            return {**dict(record), 'type_key': typed['type_key'], 'current_revision': row['current_revision']}

    def retype_entity(self, session, scope_id, entity_id, *, type_key, expected_revision, reason, operation_id):
        payload = dict(entity_id=text(entity_id, 'entity_id'), type_key=text(type_key, 'type_key', 100),
                       expected_revision=revision(expected_revision), reason=text(reason, 'reason', 2000))
        def action():
            current = self.get_entity(session, scope_id, entity_id)
            if current['current_revision'] != expected_revision:
                fail('REVISION_CONFLICT', 'Entity changed.')
            if current['type_key'] == payload['type_key']:
                return {'entity_id':entity_id, 'revision':expected_revision, 'changed':False}
            # Reuse the same accepted-knowledge permission boundary as ordinary
            # entity edits. Both commands and the type transition commit together.
            updated = self.revise_entity(session, scope_id, entity_id, name=current['name'],
                description=current['description'], expected_revision=expected_revision,
                reason=payload['reason'], operation_id='entity-retype-content:'+digest(operation_id))
            rev = updated['revision']
            self.db.execute('INSERT INTO entity_type_revisions VALUES (?,?,?,?)',
                (entity_id, scope_id, rev, payload['type_key']))
            self.db.execute('UPDATE entities SET type_key=? WHERE id=? AND scope_id=?',
                (payload['type_key'], entity_id, scope_id))
            self._event(scope_id, 'entity', entity_id, rev, 'entity.type_changed', operation_id)
            return {'entity_id':entity_id, 'revision':rev, 'changed':True}
        return self._command(session, scope_id, 'write', operation_id, 'entity.retype', payload, action)

    def revise_entity(self, session, scope_id, entity_id, *, name, description, expected_revision, reason, operation_id):
        payload = dict(entity_id=entity_id, name=text(name, 'name'), description=description,
                       expected_revision=revision(expected_revision), reason=text(reason, 'reason', 2000))
        if not isinstance(description, str) or len(description) > 20000:
            fail('INPUT_INVALID', 'Description must be text of at most 20000 characters.')
        def action():
            current = self.get_entity(session, scope_id, entity_id)
            if current['current_revision'] != expected_revision:
                fail('REVISION_CONFLICT', 'Entity changed.')
            accepted_rows=self.db.execute("SELECT c.assertion_id,c.accepted_revision,r.body_json FROM acceptances c JOIN assertion_revisions r ON r.assertion_id=c.assertion_id AND r.revision=c.accepted_revision WHERE c.scope_id=? AND c.status='accepted'",(scope_id,))
            from .assertion_interpretation import AssertionInterpretation
            from .endpoint_review_dependencies import check as endpoint_dependencies,has_bindings
            interpretation=AssertionInterpretation(self);resolution_cache={};approval_bindings=None
            for accepted_row in accepted_rows:
                body=json.loads(accepted_row['body_json'])
                referenced=entity_id in (body.get('subject_id'),body.get('object_entity_id'))
                if not referenced:
                    meaning=interpretation._interpret_in_snapshot(scope_id,accepted_row['assertion_id'],accepted_row['accepted_revision'],resolution_cache=resolution_cache)
                    referenced=any(endpoint['interpreted_entity_id']==entity_id for endpoint in meaning['endpoints'].values())
                if not referenced:
                    if approval_bindings is None:approval_bindings=has_bindings(self,scope_id)
                    if approval_bindings:
                        referenced=entity_id in endpoint_dependencies(self,session,scope_id,accepted_row['assertion_id'],accepted_row['accepted_revision'])['review_entities']
                if referenced:
                    self._authorize(session,scope_id,'accept')
                    break
            rev = expected_revision + 1
            self.db.execute('INSERT INTO entity_revisions VALUES (?,?,?,?,?,?,?,?)', (entity_id, scope_id, rev, payload['name'], description, payload['reason'], operation_id, self.clock()))
            self.db.execute('UPDATE entities SET current_revision=? WHERE id=?', (rev, entity_id))
            self._event(scope_id, 'entity', entity_id, rev, 'entity.updated', operation_id)
            return {'entity_id': entity_id, 'revision': rev}
        return self._command(session, scope_id, 'write', operation_id, 'entity.revise', payload, action)

    def _body(self, scope_id, body):
        if not isinstance(body, dict) or set(body) - {'kind', 'text', 'subject_id', 'predicate', 'object_entity_id', 'object_value', 'polarity', 'qualifiers', 'episode_id', 'valid_from', 'valid_until'}:
            fail('INPUT_INVALID', 'Invalid assertion fields.')
        b = json.loads(encode(body))
        b['kind'] = b.get('kind', 'fact')
        if b['kind'] not in ('fact', 'preference', 'constraint', 'procedure', 'decision', 'hypothesis'):
            fail('INPUT_INVALID', 'Unknown knowledge kind.')
        b['text'] = text(b.get('text'), 'text', 20000)
        structured = any(k in b for k in ('subject_id', 'predicate', 'object_entity_id', 'object_value'))
        if structured:
            b['predicate'] = text(b.get('predicate'), 'predicate', 100)
            if ('object_entity_id' in b) == ('object_value' in b):
                fail('INPUT_INVALID', 'Exactly one entity target or typed property is required.')
            for key in ('subject_id', 'object_entity_id'):
                if key == 'subject_id' or key in b:
                    b[key] = text(b.get(key), key)
                    if not self.db.execute('SELECT 1 FROM entities WHERE id=? AND scope_id=?', (b.get(key), scope_id)).fetchone():
                        fail('NOT_FOUND', 'Referenced entity is unavailable in this scope.')
            if 'object_value' in b:
                value = b['object_value']
                if not isinstance(value, dict) or set(value) != {'type', 'value'}:
                    fail('INPUT_INVALID', 'Property requires type and value.')
                types = {'string': str, 'number': (int, float), 'boolean': bool, 'json': (dict, list, str, int, float, bool, type(None))}
                v, kind = value['value'], value['type']
                if not isinstance(kind, str) or kind not in types or not isinstance(v, types[kind]) or (kind == 'number' and type(v) is bool):
                    fail('INPUT_INVALID', 'Property value does not match its type.')
        b.setdefault('polarity', 'positive')
        b.setdefault('qualifiers', {})
        b.setdefault('episode_id', None)
        b.setdefault('valid_from', None)
        b.setdefault('valid_until', None)
        if b['polarity'] not in ('positive', 'negative') or not isinstance(b['qualifiers'], dict) or len(b['qualifiers'])>20 or any(type(v) not in (str,int,float,bool,type(None)) for v in b['qualifiers'].values()):
            fail('INPUT_INVALID', 'Invalid polarity or qualifiers.')
        if b['episode_id'] is not None:
            text(b['episode_id'], 'episode_id')
        for key in ('valid_from', 'valid_until'):
            self._time(b[key])
        if b['valid_from'] and b['valid_until'] and datetime.fromisoformat(b['valid_from'].replace('Z', '+00:00')) >= datetime.fromisoformat(b['valid_until'].replace('Z', '+00:00')):
            fail('INPUT_INVALID', 'Validity interval must be nonempty.')
        if structured:
            identity = {k: b.get(k) for k in ('subject_id', 'predicate', 'object_entity_id', 'object_value', 'polarity', 'qualifiers', 'episode_id')}
        else:
            identity = {'kind': b['kind'], 'text': ' '.join(unicodedata.normalize('NFKC', b['text']).split()), **{k:b[k] for k in ('polarity','qualifiers','episode_id')}}
        return b, encode(identity)

    def create_assertion(self, session, scope_id, *, body, source_id, source_revision, operation_id):
        return self._create_assertion(session,scope_id,body=body,source_id=source_id,source_revision=source_revision,operation_id=operation_id)

    def _create_assertion(self, session, scope_id, *, body, source_id, source_revision, operation_id, _inheritance=None, _candidate=None, _extension=None):
        payload = dict(body=body, source_id=source_id, source_revision=source_revision)
        if _extension is not None:
            from .coalescence_extension_target import ExtensionEvidenceTarget
            if _inheritance is not None or _candidate is not None or not isinstance(_extension,ExtensionEvidenceTarget):fail('EXTENSION_APPROVAL_CONTEXT','Choose one native evidence target.')
            payload['coalescence_extension']=_extension.binding()
        if _inheritance is not None:payload['identity_inheritance']=_inheritance.binding()
        if _candidate is not None:
            from .candidate_evidence_target import CandidateEvidenceTarget
            if _inheritance is not None or not isinstance(_candidate,CandidateEvidenceTarget):fail('CANDIDATE_EVIDENCE_CONTEXT','Choose one native exact-revision evidence context.')
            payload['candidate_evidence']=_candidate.binding()
        def action():
            self._source(scope_id, source_id, source_revision)
            from .assertion_identity import canonical_body,identity_owners
            if _extension is not None:
                b,identity_key,old=_extension.resolve(self,session,scope_id,body,source_id,source_revision)
            elif _candidate is not None:
                b,identity_key,old=_candidate.resolve(self,session,scope_id,body,source_id,source_revision)
            elif _inheritance is not None:
                from .inherited_evidence_target import InheritedEvidenceTarget
                if not isinstance(_inheritance,InheritedEvidenceTarget):fail('EVIDENCE_INHERITANCE_CONTEXT','Use a native inheritance target.')
                b,identity_key,old=_inheritance.resolve(self,session,scope_id,body,source_id,source_revision)
            else:
                b, identity_key = canonical_body(self,scope_id,body)
                owners=identity_owners(self,scope_id,b,identity_key)
                if len(owners)>1:
                    from .coalescence_intake import route
                    return route(self,session,scope_id,body,source_id,source_revision,operation_id)
                old=self.db.execute('SELECT * FROM assertions WHERE id=? AND scope_id=?',(next(iter(owners)),scope_id)).fetchone() if owners else None
            if old and _inheritance is None and _candidate is None and _extension is None:
                current_body=json.loads(self.db.execute('SELECT body_json FROM assertion_revisions WHERE assertion_id=? AND revision=?',(old['id'],old['current_revision'])).fetchone()[0])
                current_key=self._body(scope_id,current_body)[1]
                if self.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',(scope_id,old['id'],old['current_revision'])).fetchone():
                    from .assertion_interpretation_identity import revision_identity
                    _,current_key=revision_identity(self,scope_id,old['id'],old['current_revision'],current_body)
                if current_key != identity_key or current_body['kind']!=b['kind'] or any(current_body.get(k)!=b.get(k) for k in ('valid_from','valid_until')):
                    fail('IDENTITY_AMBIGUOUS','Historical assertion identity requires review; not evidence for the current revision.')
            if old:
                key, rev = old['id'], old['current_revision']
            else:
                key, rev = identifier(), 1
                self.db.execute('INSERT INTO assertions VALUES (?,?,1)', (key, scope_id))
                self.db.execute('INSERT INTO assertion_keys VALUES (?,?,?)', (scope_id, identity_key, key))
                self.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)', (key, scope_id, rev, encode(b), source_id, source_revision, 'source ingestion', operation_id, self.clock()))
                self._event(scope_id, 'assertion', key, rev, 'assertion.created', operation_id)
            active=self.db.execute('SELECT 1 FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope_id,key,rev,source_id,source_revision)).fetchone()
            added = self.db.execute('INSERT OR IGNORE INTO assertion_evidence VALUES (?,?,?,?,?)', (key, rev, scope_id, source_id, source_revision)).rowcount
            from .evidence_contributions import EvidenceContributions
            EvidenceContributions(self)._record(session,scope_id,key,rev,source_id,source_revision,operation_id=operation_id,kind='assertion.create',edge_added=bool(added))
            if added or not active:
                self._event(scope_id, 'assertion', key, rev, 'evidence.attached', operation_id)
            return {'assertion_id': key, 'revision': rev}
        return self._command(session, scope_id, 'write', operation_id, 'assertion.create', payload, action)

    def get_assertion(self, session, scope_id, assertion_id, assertion_revision=None):
        with self._lock:
            self._authorize(session, scope_id, 'read')
            row = self.db.execute('SELECT * FROM assertions WHERE id=? AND scope_id=?', (assertion_id, scope_id)).fetchone()
            if not row:
                fail('NOT_FOUND', 'Assertion is unavailable.')
            rev = row['current_revision'] if assertion_revision is None else revision(assertion_revision)
            record = self.db.execute('SELECT * FROM assertion_revisions WHERE assertion_id=? AND revision=?', (assertion_id, rev)).fetchone()
            if not record:
                fail('NOT_FOUND', 'Assertion revision is unavailable.')
            result = dict(record)
            result['body'] = json.loads(result.pop('body_json'))
            result['current_revision'] = row['current_revision']
            result['evidence'] = [dict(r) for r in self.db.execute('SELECT source_id,source_revision FROM active_assertion_evidence WHERE assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision', (assertion_id, rev))]
            from .source_blocks import assertion_blocked
            if assertion_blocked(self,scope_id,assertion_id,rev):
                result['body']={'kind':result['body']['kind'],'text':'[来源已停止使用]'}
                result['reason']='[来源已停止使用]';result['content_suppressed']=True
            return result

    def revise_assertion(self, session, scope_id, assertion_id, *, body, source_id, source_revision, expected_revision, reason, operation_id):
        return self._revise_assertion(session,scope_id,assertion_id,body=body,source_id=source_id,source_revision=source_revision,
            expected_revision=expected_revision,reason=reason,operation_id=operation_id)

    def _revise_assertion(self, session, scope_id, assertion_id, *, body, source_id, source_revision, expected_revision, reason, operation_id, _restore_revision=None,_endpoint_review=None):
        if _restore_revision is not None or _endpoint_review is not None:
            self._admin(session)
            for permission in ('read','write','accept'):self._authorize(session,scope_id,permission)
        payload = dict(assertion_id=assertion_id, body=body, source_id=source_id, source_revision=source_revision,
                       expected_revision=revision(expected_revision), reason=text(reason, 'reason', 2000))
        if _restore_revision is not None:payload['interpretation_from_revision']=revision(_restore_revision)
        if _endpoint_review is not None:payload['endpoint_review']=_endpoint_review
        def action():
            current = self.get_assertion(session, scope_id, assertion_id)
            if current['current_revision'] != expected_revision:
                fail('REVISION_CONFLICT', 'Assertion changed.')
            self._source(scope_id, source_id, source_revision)
            from .assertion_identity import identity_owners
            from .interpretation_revision import prepare,carry
            interpretation=prepare(self,session,scope_id,assertion_id,expected_revision,body,_restore_revision=_restore_revision,_endpoint_review=_endpoint_review)
            b,key=interpretation.body,interpretation.key
            if identity_owners(self,scope_id,interpretation.identity_body,key)-{assertion_id}:
                fail('IDENTITY_AMBIGUOUS','Canonical identity belongs to another assertion; review before revising.')
            existing = self.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?', (scope_id, key)).fetchone()
            if existing and existing[0] != assertion_id:
                fail('IDENTITY_AMBIGUOUS', 'Identity already belongs to another assertion; resolve before merging.')
            if not existing:
                self.db.execute('INSERT INTO assertion_keys VALUES (?,?,?)', (scope_id, key, assertion_id))
            rev = expected_revision + 1
            self.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)', (assertion_id, scope_id, rev, encode(b), source_id, source_revision, payload['reason'], operation_id, self.clock()))
            self.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)', (assertion_id, rev, scope_id, source_id, source_revision))
            from .evidence_contributions import EvidenceContributions
            EvidenceContributions(self)._record(session,scope_id,assertion_id,rev,source_id,source_revision,operation_id=operation_id,kind='assertion.revise',edge_added=True)
            self.db.execute('UPDATE assertions SET current_revision=? WHERE id=?', (rev, assertion_id))
            if interpretation.document['copies']:carry(self,session,scope_id,interpretation,rev,operation_id)
            if interpretation.document['endpoint_review'] is not None:
                from .interpretation_decision import bind
                bind(self,session,scope_id,assertion_id,expected_revision,operation_id,
                    digest(dict(kind='assertion.revise',scope_id=scope_id,payload=payload)),interpretation.document['endpoint_review'])
            self._event(scope_id, 'assertion', assertion_id, rev, 'assertion.updated', operation_id)
            return {'assertion_id': assertion_id, 'revision': rev}
        return self._command(session, scope_id, 'write', operation_id, 'assertion.revise', payload, action)

    def accept(self, session, scope_id, assertion_id, *, assertion_revision, expected_assertion_revision,
               expected_acceptance_revision, reason, operation_id, status='accepted'):
        """Privileged acceptance primitive; caller is the policy engine or authorized editor.

        No model confidence is accepted here. Automated policy/evidence assessment is a later phase.
        """
        payload = dict(assertion_id=assertion_id, assertion_revision=revision(assertion_revision),
                       expected_assertion_revision=revision(expected_assertion_revision),
                       expected_acceptance_revision=revision(expected_acceptance_revision, zero=True),
                       reason=text(reason, 'reason', 2000), status=status)
        if status not in ('accepted', 'disputed', 'retracted'):
            fail('INPUT_INVALID', 'Invalid acceptance status.')
        def action():
            m = self.get_assertion(session, scope_id, assertion_id, assertion_revision)
            if m['current_revision'] != expected_assertion_revision:
                fail('REVISION_CONFLICT', 'Assertion changed during acceptance.')
            if status=='accepted' and m.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped evidence cannot be accepted')
            held = self.db.execute('SELECT status FROM review_revisions WHERE assertion_id=? AND scope_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1', (assertion_id,scope_id,assertion_revision)).fetchone()
            if status == 'accepted' and held and held['status'] in ('needs_review','rejected'):
                fail('REVIEW_REQUIRED','Resolve revision-bound review before accepting knowledge.')
            if status == 'accepted' and self.db.execute('SELECT 1 FROM migration_review_holds WHERE scope_id=? LIMIT 1',(scope_id,)).fetchone():
                from .trust import EvidenceTrust
                from .migration_quarantine import source_held
                blocked=[]
                for ref in m['evidence']:
                    lineage=EvidenceTrust(self).lineage(scope_id,ref['source_id'],ref['source_revision'])
                    blocked.append(any(source_held(self,scope_id,sid) for sid in lineage['visited']))
                if blocked and all(blocked):
                    fail('MIGRATION_REVIEW_REQUIRED','Quarantined evidence cannot be accepted before explicit review release.')
            old = self.db.execute('SELECT * FROM acceptances WHERE assertion_id=?', (assertion_id,)).fetchone()
            if (old['revision'] if old else 0) != expected_acceptance_revision:
                fail('REVISION_CONFLICT', 'Acceptance changed.')
            rev = expected_acceptance_revision + 1
            self.db.execute('INSERT INTO acceptance_history VALUES (?,?,?,?,?,?,?,?,?)', (assertion_id, scope_id, rev, assertion_revision, status, payload['reason'], session.principal_id, operation_id, self.clock()))
            self.db.execute('INSERT INTO acceptances VALUES (?,?,?,?,?) ON CONFLICT(assertion_id) DO UPDATE SET accepted_revision=excluded.accepted_revision,revision=excluded.revision,status=excluded.status', (assertion_id, scope_id, assertion_revision, rev, status))
            if status=='retracted':
                from .knowledge_lifecycle import supersede_jobs
                supersede_jobs(self,scope_id,assertion_id)
            # L3 acceptance is an independent aggregate. A newer L2 candidate
            # must not supersede a still-current L3 synchronization job.
            self._event(scope_id, 'acceptance', assertion_id, rev, 'acceptance.changed', operation_id)
            return {'assertion_id': assertion_id, 'accepted_revision': assertion_revision, 'acceptance_revision': rev, 'status': status}
        return self._command(session, scope_id, 'accept', operation_id, 'assertion.accept', payload, action)

    def get_accepted(self, session, scope_id, assertion_id):
        with self.transaction():
            self._authorize(session, scope_id, 'read')
            row = self.db.execute("SELECT * FROM acceptances WHERE assertion_id=? AND scope_id=? AND status='accepted'", (assertion_id, scope_id)).fetchone()
            if not row:
                fail('NOT_FOUND', 'Accepted knowledge is unavailable.')
            automatic=self.db.execute('SELECT 1 FROM promotion_records WHERE scope_id=? AND assertion_id=? AND acceptance_revision=?',(scope_id,assertion_id,row['revision'])).fetchone()
            if automatic:
                from .promotion import Promotion
                if not Promotion(self).check(session,scope_id,assertion_id,assertion_revision=row['accepted_revision'])['ready']:
                    fail('NOT_FOUND','Automatic acceptance is awaiting renewed evidence.')
            return {**self.get_assertion(session, scope_id, assertion_id, row['accepted_revision']), 'acceptance_revision': row['revision']}

    def events(self, session, scope_id, *, after=0, limit=100):
        revision(after, zero=True)
        if type(limit) is not int or not 1 <= limit <= 1000:
            fail('INPUT_INVALID', 'Event page limit must be 1–1000.')
        with self._lock:
            self._authorize(session, scope_id, 'read')
            rows = [dict(r) for r in self.db.execute('SELECT * FROM outbox WHERE scope_id=? AND sequence>? ORDER BY sequence LIMIT ?', (scope_id, after, limit+1))]
            return {'items': rows[:limit], 'has_more': len(rows)>limit, 'cursor': rows[limit-1]['sequence'] if len(rows)>=limit else (rows[-1]['sequence'] if rows else after)}
