"""Authenticated local tool service. Production TLS remains separate; MCP shares this authority.

Credentials contain only SHA-256 digests of high-entropy bearer tokens. The
calling identity and credential scope ceiling are server-controlled.
"""
from dataclasses import dataclass
import hashlib
import hmac
from http.server import HTTPServer, ThreadingHTTPServer, BaseHTTPRequestHandler
import inspect
import json
import math
import re
from .core import Session, PlatformError, fail, encode
from .retrieval import Retrieval
from .legacy_access import LegacyAccess
from .legacy_fact_tools import LegacyFactTools
from .review import KnowledgeReview
from .verification import Verification
from .automation import AutomationPolicy
from .models import ModelConfiguration, ModelTransport, configuration_schema
from .vectors import VectorIndex
from .extraction import Extraction
from .worker import PipelineWorker, load_secret_map
from .skills import SkillRegistry
from .cache import MemoryCache
from .trust import EvidenceTrust
from .promotion import Promotion


@dataclass(frozen=True)
class Credential:
    digest: str
    principal_id: str
    scope_ids: frozenset
    expires_at: float
    permissions: frozenset | None = None

    def __post_init__(self):
        if self.permissions is not None and (not isinstance(self.permissions,frozenset) or not self.permissions or not self.permissions <= {'read','write','accept','work','maintenance','admin'}):raise ValueError('Explicit delegated permission ceiling required')
        if not re.fullmatch('[0-9a-f]{64}', self.digest) or not isinstance(self.principal_id, str):
            raise ValueError('Invalid credential metadata')
        if not isinstance(self.scope_ids, frozenset) or not self.scope_ids or not all(isinstance(s,str) and s for s in self.scope_ids):
            raise ValueError('Explicit credential scope ceiling is required')
        if type(self.expires_at) not in (float, int) or not math.isfinite(self.expires_at):
            raise ValueError('Finite credential expiry is required')


class ToolService:
    def __init__(self, store, credentials, *, model_transport=None,legacy_http_bindings=None,
                 trilium_resolver=None,trilium_read_enabled=False,trilium_write_enabled=False,gateway_routing_enabled=False,gateway_resolver=None,gateway_client_factory=None,gateway_timeout=60,gateway_cleanup_timeout=2,credential_lookup=None,lexical_index_enabled=False,read_connections=0,read_execution_slots=0,l2_result_projection=False,prepared_bodies=False,l2_source_refresh=False,coalesce_pending_reads=False):
        if type(lexical_index_enabled) is not bool:raise ValueError('Explicit boolean lexical index switch required')
        if type(read_connections) is not int or not 0<=read_connections<=10:raise ValueError('Use 0..10 read connections')
        if type(read_execution_slots) is not int or not 0<=read_execution_slots<=read_connections:raise ValueError('Use 0..read_connections execution slots')
        if type(l2_result_projection) is not bool or (l2_result_projection and not read_connections and not getattr(store,'_reader',False)):
            raise ValueError('L2 result projection requires an explicit native reader host opt-in.')
        if type(prepared_bodies) is not bool or (prepared_bodies and not read_connections and not getattr(store,'_reader',False)):
            raise ValueError('Prepared body reads require an explicit native reader host opt-in.')
        if (type(l2_source_refresh) is not bool or l2_source_refresh and (lexical_index_enabled or l2_result_projection or not read_connections and not getattr(store,'_reader',False))):
            raise ValueError('L2 source refresh requires an exclusive native reader host opt-in.')
        self.l2_source_refresh=l2_source_refresh
        self.prepared_bodies=prepared_bodies
        self.l2_result_projection=l2_result_projection
        if (type(coalesce_pending_reads) is not bool or coalesce_pending_reads and
            (not read_connections or not read_execution_slots or not l2_source_refresh)):
            raise ValueError('Pending read coalescing requires explicit native source refresh, connections and execution slots.')
        self.coalesce_pending_reads=coalesce_pending_reads
        self.read_execution_slots=read_execution_slots
        self.store = store
        self.read_connections=read_connections
        from .read_pool import ReadServicePool
        self.read_pool=ReadServicePool(self,read_connections,execution_slots=read_execution_slots,coalesce_pending_reads=coalesce_pending_reads) if read_connections else None
        self.lexical_index_enabled=lexical_index_enabled
        from .lexical_canonical import CanonicalLexicalIndex
        self.lexical_index=CanonicalLexicalIndex(store) if lexical_index_enabled else None
        self.credentials = tuple(credentials)
        if credential_lookup is not None and not callable(credential_lookup):raise ValueError("A trusted credential lookup is required")
        self.credential_lookup=credential_lookup
        if len({c.digest for c in self.credentials}) != len(self.credentials):
            raise ValueError('Duplicate credential digest')
        from .legacy_http import LegacyHTTP
        self.legacy_http=LegacyHTTP(store,self.credentials,legacy_http_bindings) if legacy_http_bindings is not None else None
        from .maintenance import ScopeMaintenance
        self.maintenance = ScopeMaintenance(store)
        self.retrieval = Retrieval(store,candidate_index=self.lexical_index,result_projection=l2_result_projection and getattr(store,'_reader',False),prepared_bodies=prepared_bodies and getattr(store,'_reader',False),source_refresh=l2_source_refresh and getattr(store,'_reader',False))
        from .evidence_withdrawals import EvidenceWithdrawals
        self.evidence_withdrawals=EvidenceWithdrawals(store)
        from .conflicts import KnowledgeConflicts
        self.conflicts = KnowledgeConflicts(store)
        from .predicate_policy import PredicatePolicy
        self.predicate_policy=PredicatePolicy(store)
        from .migration_quarantine import MigrationQuarantine
        self.quarantine=MigrationQuarantine(store)
        from .sessions import SessionSnapshots
        self.sessions = SessionSnapshots(store)
        self.legacy = LegacyAccess(store)
        self.legacy_facts = LegacyFactTools(store)
        from .legacy_entity_tools import LegacyEntityTools
        self.legacy_entities = LegacyEntityTools(store)
        self.review = KnowledgeReview(store)
        self.verification = Verification(store)
        self.automation = AutomationPolicy(store)
        self.models = ModelConfiguration(store)
        self.vectors = VectorIndex(store,transport=model_transport,candidate_index=self.lexical_index)
        self.extraction = Extraction(store,transport=model_transport)
        self.pipeline = PipelineWorker(store,transport=model_transport)
        self.skills = SkillRegistry(store)
        self.caches = MemoryCache(store,transport=model_transport)
        from .context import MemoryContext
        self.memory_context=MemoryContext(store,candidate_index=self.lexical_index)
        from .context_pins import ContextPins
        self.context_pins=ContextPins(store)
        from .resident_summary import ResidentSummary
        from .resident_policy import ResidentPolicy
        self.resident_policy=ResidentPolicy(store)
        from .lexical_tools import LexicalMaintenanceTools
        self.lexical_maintenance=LexicalMaintenanceTools(store,retrieval_enabled=lexical_index_enabled)
        self.resident_summary=ResidentSummary(store,transport=model_transport)
        self.trust = EvidenceTrust(store)
        from .entity_identity import EntityIdentity
        self.entity_identity=EntityIdentity(store)
        self.promotion = Promotion(store)
        from .trilium_connections import TriliumConnections
        from .trilium_mapping import TriliumMapping
        self.trilium_connections = TriliumConnections(store)
        self.trilium_mapping = TriliumMapping(store)
        from .trilium_tools import TriliumTools
        self.trilium_tools = TriliumTools(store,resolver=trilium_resolver,read_enabled=trilium_read_enabled,write_enabled=trilium_write_enabled)
        from .plugins import PluginRegistry
        from .config_sync import ConfigDocuments
        self.plugins=PluginRegistry(store);self.config_documents=ConfigDocuments(store)
        from .knowledge_views import KnowledgeViews
        self.knowledge_views=KnowledgeViews(store)
        from .evidence_contributions import EvidenceContributions
        self.evidence_contributions=EvidenceContributions(store)
        from .knowledge_lifecycle import KnowledgeLifecycle
        self.knowledge_lifecycle=KnowledgeLifecycle(store)
        from .forgetting import Forgetting
        self.forgetting=Forgetting(store)
        from .source_lineage import SourceLineage
        self.source_lineage=SourceLineage(store)
        from .forgetting_plan import ForgettingPlans
        self.forgetting_plans=ForgettingPlans(store)
        from .forgetting_requests import ForgettingRequests
        self.forgetting_requests=ForgettingRequests(store,self.forgetting_plans)
        from .forgetting_stop import ForgettingStop
        self.forgetting_stop=ForgettingStop(self.forgetting_requests)
        from .forgetting_replay import ForgettingReplay
        self.forgetting_replay=ForgettingReplay(self.forgetting_requests)
        from .forgetting_catalog import ForgettingCatalog
        self.forgetting_catalog=ForgettingCatalog(store)
        from .processing import CacheProcessing
        self.processing=CacheProcessing(store)
        from .profiles import Profiles
        self.profiles=Profiles(store)
        from .profile_delivery import ProfileDelivery
        self.profile_delivery=ProfileDelivery(store)
        from .profile_bindings import ProfileBindings
        self.profile_bindings=ProfileBindings(store)
        from .skill_git import SkillGit
        self.skill_git=SkillGit(store)
        from .git_repository import GitRepository
        self.git_repository=GitRepository(store)
        from .git_publication import GitPublication
        self.git_publication=GitPublication(store)
        from .gateway import Gateway
        self.gateway=Gateway(store)
        from .gateway_routing import GatewayRouting
        from .gateway_router import GatewayRouter
        self.gateway_routing=GatewayRouting(store)
        self.gateway_router=GatewayRouter(store,authorize=self._gateway_authorize,enabled=gateway_routing_enabled,resolve_secret=gateway_resolver,client_factory=gateway_client_factory,transport_timeout=gateway_timeout,cleanup_timeout=gateway_cleanup_timeout)
        from .gateway_executors import GatewayRecovery
        self.gateway_recovery=GatewayRecovery(store,self.gateway_router.executors)
        self.upstream_authorization=None
        self.tools = {
            'memory_capabilities':(self._memory_capabilities,'Read-only scoped Agent onboarding: curated L1/L2/L3/context/verification tool contracts and presently authorized read/write/work/accept flags under live grants and credential ceiling. Not a complete catalog, object-level approval, model availability, running worker or host delivery proof. No writes or network.'),
            'gateway_oauth_recovery_check':(self._oauth_recovery_check,'Original owner checks exact existing private guard, metadata-only grant identity and complete shared Core bindings. Nonblocking local observation; no tokens read, network, refresh, activation or service-resume authorization. Missing or busy original guards are refused, never recreated.'),
            'gateway_oauth_suspension_preview':(self._oauth_suspension_preview,'Original owner reviews complete shared references before local suspension. No upstream revocation or network. Existing issued calls are not declared cancelled.'),
            'gateway_oauth_suspension_apply':(self._oauth_suspension_apply,'Original owner atomically suspends reviewed existing references and invalidates old routing revisions. No token deletion, remote revocation, new permissions or static fallback. In-flight calls retain native outcome/unknown receipts; resumption requires ready grant review and fresh tool policies.'),
            'gateway_oauth_activation_preview':(self._oauth_activation_preview,'Original vault owner reviews the complete existing shared-reference set, ready grant identity, exact private guard and all affected Core revisions, including explicit resumption after suspension. No network, registration or route enablement. Requires explicitly configured native host.'),
            'gateway_oauth_activation_apply':(self._oauth_activation_apply,'Original owner applies the exact reviewed activation once under the original private guard. Atomically bumps existing upstream revisions and binds grant identity, invalidating old discovery, policies and approvals. No permission grants, business calls or static fallback; fresh discovery and explicit policy review remain required.'),
            'gateway_call_recovery_preview':(self.gateway_recovery.preview,'Administrator attempts a nonblocking exact recorded local executor lock to preview an abandoned call. Never trusts PID, timeout, missing lock files or legacy unguarded rows. No remote call or receipt mutation.'),
            'gateway_call_recovery_apply':(self.gateway_recovery.apply,'Administrator re-acquires the original host/database/file-bound lock and appends a local recovery receipt. Issued calls remain unknown; no replay, no approval revival, no remote absence/success claim.'),
            'gateway_call_reconciliation_preview':(self.gateway_routing.reconciliation_preview,'Administrator previews a human business adjudication for a terminal native unknown call, bound to an existing immutable source revision. Does not call upstream or claim native success.'),
            'gateway_call_reconciliation_apply':(self.gateway_routing.reconciliation_apply,'Administrator appends exact reviewed human evidence and conclusion. Never rewrites native receipts, retries calls, revives approvals or changes Hermes grants.'),
            'gateway_call_reconciliation_history':(self.gateway_routing.reconciliation_history,'Read own or administrative manual adjudication history separately from native execution receipts. Corrections append revisions; no remote confirmation is inferred.'),
            'gateway_access_get':(self.gateway_routing.access,'Read own scoped identity and administrative status; no credentials, users or permissions are created.'),
            'gateway_caller_list':(self.gateway_routing.callers,'Administrator pages existing workspace identities with current scoped permissions for explicit ACL selection. Does not provision users or change their grants.'),
            'gateway_upstream_preview':(self.gateway.configuration_preview,'Administrator previews canonical existing upstream settings and full-registry duplicate checks. Read-only; returns exact digest and configuration revision for explicit save.'),
            'gateway_route_get':(self.gateway_routing.policy,'Administrator reads one existing exact tool policy or an explicit absent state, without creating or enabling a route.'),
            'gateway_route_preview':(self.gateway_routing.preview,'Administrator previews exact discovered tool, mode and existing caller identities. Upstream annotations do not grant access; no network or mutation.'),
            'gateway_route_apply':(self.gateway_routing.apply,'Administrator applies an exact CAS/digest-reviewed per-tool ACL. Default deny; write routes additionally require tools.write. Saves no network credentials and changes no core or Hermes grants.'),
            'gateway_route_list':(self.gateway_routing.routes,'Administrator pages scoped immutable-head route metadata. Disabled/stale routes never authorize upstream access.'),
            'gateway_call_approval_preview':(self.gateway_routing.approval_preview,'Administrator previews exact write call arguments, caller, operation ID and reviewed route. Preview arguments are transient and never stored; no network.'),
            'gateway_call_approval_apply':(self.gateway_routing.approval_apply,'Administrator explicitly approves one exact write call for at most 15 minutes. Existing purpose is reused; no upstream credential creation. Does not call the tool or store raw arguments.'),
            'gateway_call_approval_get':(self.gateway_routing.approval_get,'Read own or administrator one-call approval metadata and consumption/expiry. Does not return credentials or argument bodies.'),
            'gateway_call_status':(self.gateway_routing.call_status,'Read own or administrator durable call receipt. Issued unknown calls must not be replayed; bodies are not stored. Core task success is not remote confirmation.'),
            'gateway_call_lookup':(self.gateway_routing.lookup,'Find this identity call receipt by its exact operation ID after timeout or lost response. Never resends or exposes argument/result bodies.'),
            'gateway_call_list':(self.gateway_routing.calls,'Page own routed calls, or an administrator-selected existing caller, with issued/completed/unknown receipts. No raw arguments/results and no retries.'),
            'gateway_call_cancel_unissued':(self.gateway_routing.cancel_unissued,'Cancel only an owned or administrator call with no issued attempt. Atomically prevents a paused caller sending later; cannot cancel or retry an already issued remote call.'),
            'gateway_request_list':(self.gateway.requests,'Page this identity durable gateway requests, including failures after restart. Metadata only, no raw upstream responses, sessions or credentials.'),
            'gateway_upstream_history':(self.gateway.history,'Page immutable scoped upstream metadata revisions for audit and repair. Viewing never restores a configuration or creates a replacement.'),
            'gateway_upstream_get':(self.gateway.get,'Read scoped existing upstream metadata and historical discovery/verification state. Does not connect; configured/tools_loaded are not call_verified.'),
            'gateway_upstream_list':(self.gateway.list,'Page all existing scoped upstreams before adding or repairing a connection. Never creates replacement objects, credentials or network traffic.'),
            'gateway_upstream_configure':(self.gateway.configure,'Administrator configures a stable upstream ID with CAS and existing outbound secret reference. Deduplicates canonical endpoint plus auth identity across the entire scoped registry. Does not connect or create remote resources.'),
            'gateway_discovery_request':(self.gateway.discover,'Administrator queues one owner-bound complete Streamable HTTP MCP initialization and paginated tool discovery. Metadata-only receipt, no automatic retry; does not call business tools or imply readiness.'),
            'gateway_verification_request':(self.gateway.verify,'Administrator explicitly queues the configured reviewed read-only verification tool with bounded non-secret synthetic arguments, after native current discovery. Calls no other tool, stores only result digest; upstream annotations alone do not authorize verification.'),
            'gateway_request_status':(self.gateway.status,'Read this identity gateway task metadata and native receipts. Generic queue success is not native verification; upstream error bodies, sessions and credential values are withheld.'),
            'gateway_tool_list':(self.gateway.tools,'Page namespaced native-discovered tool descriptors as untrusted metadata. Descriptors alone do not authorize calls; separate reviewed routes and the explicit host routing flag are required.'),
            'git_publication_request':(self.git_publication.request,'Administrator queues a read-only deterministic candidate for an exact published Skill and own native branch observation. No remote writes or repository creation. Stable publication identity survives credential/grant revisions for the same repository.'),
            'git_publication_list':(self.git_publication.list,'Page this identity own durable publication requests and safe task/check metadata. No credentials or implicit retries.'),
            'git_publication_status':(self.git_publication.status,'Read this identity publication receipts. Confirmed means native observed historical branch membership, not latest content or signature trust. Uncertain writes require read-only reconciliation.'),
            'git_publication_preview':(self.git_publication.preview,'Read the exact candidate old/new content, target/base commits, current non-secret configuration and blockers. Returns a digest for explicit approval; no network or writes.'),
            'git_publication_approve':(self.git_publication.approve,'Administrator explicitly approves the exact prepared plan with configuration and approval CAS. Requires separately granted repository.write. Queues one native push, records attempt before wire, never retries automatically.'),
            'git_publication_observe':(self.git_publication.observe,'Administrator explicitly queues a read-only reconciliation of the specific unresolved write attempt using current read configuration for the same repository. May confirm historical membership, not-applied or branch conflict; never pushes.'),
            'git_publication_prepare_retry':(self.git_publication.prepare_retry,'Administrator explicitly retries a failed preparation using exact task/fencing and current configuration. No write retry, new repository, credential or background automatic publication.'),
            'git_repository_get':(self.git_repository.get,'Read the existing scoped Git plugin settings. Configured is not authenticated or read successfully; never returns credential values.'),
            'git_repository_configure':(self.git_repository.configure,'Administrator configures the packaged Git reader with exact HTTPS endpoint, branch and existing secret reference. Saving never connects, creates credentials or enables publishing/pushing.'),
            'git_repository_request':(self.git_repository.request,'Administrator explicitly queues a single host-owned read of an exact expected branch commit and optional Skill JSON path with config CAS. Empty path observes only the branch commit for first publication. No inline network, import or publication; no automatic retry.'),
            'git_repository_retry':(self.git_repository.retry,'Administrator explicitly retries the same own terminal Git read with fencing, unchanged enabled configuration and no observation. Preserves attempts and job identity, no automatic retry or inline network.'),
            'git_repository_list':(self.git_repository.list,'Page the authenticated identity own durable Git read requests, metadata only; no credential values or automatic retry.'),
            'git_repository_status':(self.git_repository.status,'Read your own actual repository-read result and exact proof. Success means native HTTPS branch observation, not signature trust, Skill import or release approval.'),
            'skill_git_export':(self.skill_git.export,'Export an exact published processing Skill as canonical JSON. Read-only; no Git commit, repository write, memory or private profile export.'),
            'skill_git_preview':(self.skill_git.preview,'Verify supplied bounded Git commit/tree/blob inclusion proof and preview a draft import. Object integrity is not repository membership, signature trust or approval. No Git or network execution.'),
            'skill_git_import':(self.skill_git.import_draft,'Import a reviewed exact Git object plan as a CAS-protected draft with immutable provenance. Deduplicates the same labelled commit/path, never publishes, executes repository code or changes pinned tasks.'),
            'skill_git_bind_release':(self.skill_git.bind_release,'Administrator binds a verified Git object inclusion to an exact already-published Skill content and release label with head CAS. Does not create a commit, publish, push or attest repository ownership/signature trust.'),
            'skill_git_links':(self.skill_git.links,'Page immutable processing-Skill Git inclusion provenance. Repository labels and commit inclusion do not attest repository ownership or signature trust.'),
            'profile_conflict_preview':(self.profile_bindings.conflict_preview,'Read preserved shared-profile, platform document and historical endpoint conflict sides for the current host identity. No fresh endpoint calls or writes. Exact digest is required to resolve.'),
            'profile_conflict_resolve':(self.profile_bindings.conflict_resolve,'Administrator explicitly selects profile, document, local or remote preserved side. Atomically revises the same profile and document with immutable histories and exact conflict digest. Blocks unresolved deliveries; original native sync must revalidate endpoints. Does not claim Agent loading.'),
            'profile_delivery_list':(self.profile_delivery.list,'Page the authenticated principal own delivery requests without creating jobs or exposing private context.'),
            'profile_delivery_stage':(self.profile_delivery.stage,'Administrator-only queueing of an exact reviewed shared-profile plan for the current host identity. Pins profile/document/source/cache versions; never creates destinations or changes host files in the request. Worker re-observes endpoints before staging and existing sync confirms files separately.'),
            'profile_delivery_retry':(self.profile_delivery.retry,'Explicit administrator retry of the same terminal host-owned request, with fencing and unchanged reviewed inputs. Preserves total attempts, rejects recorded effects and changed plans; no replacement task, endpoint or credential creation.'),
            'profile_delivery_status':(self.profile_delivery.status,'Read your own real queued, staged and per-file endpoint confirmation state. Platform staging is not successful host delivery; Agent load confirmation remains false.'),
            'profile_delivery_preview':(self.profile_delivery.preview,'Read-only planning against existing native Hermes/Trilium configuration bindings. Caller-private context is never proposed for shared destinations. Reports missing grants, conflicts and active deliveries. Metadata readiness does not prove fresh endpoints, create an intent, send files or apply an Agent context.'),
            'profile_preset_list':(self.profiles.list,'Page existing scoped profile presets. Read-only; never creates templates or host files.'),
            'profile_preset_get':(self.profiles.get,'Read a preset and complete visible files. Shared files plus only the calling principal private files; no generic evidence sources.'),
            'profile_preset_create':(self.profiles.create,'Create one uniquely named internal profile preset, optionally copying an exact source preset revision. Copies only caller-visible files with independent IDs and provenance. No external notes, connections, host files or model calls.'),
            'profile_preset_edit':(self.profiles.edit,'CAS-edit existing preset name and description; preserves IDs and all file histories.'),
            'profile_file_create':(self.profiles.file_create,'Create a uniquely scoped Markdown configuration file with shared or caller-private visibility, category, load order and enabled state. No host file or Trilium note creation.'),
            'profile_import_documents':(self.profiles.import_documents,'Explicit atomic snapshot of existing reconciled SOUL/USER bindings into a profile preset, with exact preset/document/source revisions. Preserves original document IDs as provenance; excludes MEMORY and executable Skills. Never writes host files or creates notes.'),
            'profile_file_get':(self.profiles.file_get,'Read complete current or exact immutable profile file revision. Other principals private files are unavailable even to a scope administrator.'),
            'profile_file_edit':(self.profiles.file_edit,'CAS-append a user-maintained profile file revision, reason, enabled state and load order. Never changes knowledge, confidence or a host file.'),
            'profile_file_history':(self.profiles.file_history,'Page immutable profile file revision metadata, after checking caller-private visibility.'),
            'profile_selection_get':(self.profiles.selection,'Read only the calling authenticated principal profile selection. No arbitrary Agent identity parameter.'),
            'profile_selection_set':(self.profiles.select,'CAS-select a profile for the calling principal with exact preset and selection versions. Preserves other Agent choices; does not claim host delivery or overwrite disk files.'),
            'profile_context':(self.profiles.context,'Return ordered enabled profile context for the authenticated principal. Private files override shared names; disabled private overrides suppress shared files. Configuration is untrusted user content, not authority or confirmed knowledge; host delivery must be checked separately when an applied binding exists.'),
            'resident_summary_enqueue':(self.resident_summary.enqueue,'Queue one caller-private, exact-version fixed-L3 resident-summary request with model/Skill pins and stable operation ID. No provider call on enqueue. Opaque shared job metadata; no profile or working-cache upload. Never creates knowledge or grants confidence.'),
            'resident_summary_get':(self.resident_summary.get,'Read the caller latest completed resident model draft only while exact fixed knowledge and supporting evidence remain eligible. Stale body and quotes are hidden; independent_evidence=false. Pending work, generation, model and Skill provenance are explicit. No model call or host delivery.'),
            'resident_policy_get':(self.resident_policy.get,'Read current or exact historical caller-private resident refresh preferences. Defaults disabled without creating rows. No worker/model readiness or host delivery claim.'),
            'lexical_policy_get':(self.lexical_maintenance.policy_get,'Owner-only current or historical global index scheduling policy at the existing private queue anchor. Default disabled without writing. Full live maintenance authority and credential scope ceiling apply; no worker observation or index enablement.'),
            'lexical_policy_configure':(self.lexical_maintenance.policy_configure,'Owner-only CAS scheduling switch and minimum enqueue interval 0..86400 seconds at the existing bound private anchor. Stable operation ID and reason required. Persists history; starts no worker, enables no retrieval index, grants no permissions. Disabling stops new policy scheduling, not approved queued tasks.'),
            'lexical_maintenance_inspect':(self.lexical_maintenance.inspect,'Owner-only read-only checkpoint metadata and at most 25 latest existing maintenance jobs. No global knowledge bodies/counts, FTS certification, worker probe or schema creation. A current checkpoint is not a fresh corruption audit. Verify provenance before acting; list may be incomplete.'),
            'lexical_maintenance_enqueue':(self.lexical_maintenance.enqueue,'Owner explicitly queues refresh or full rebuild at an existing owner-private scope; first request binds the fixed queue anchor without creating a scope. Same generation/mode deduplicates, including completed history. No model/network calls or execution on enqueue. Full rebuild may explicitly recover damaged derived postings; canonical knowledge remains authoritative.'),
            'lexical_maintenance_run_one':(self.lexical_maintenance.run_one,'Owner explicitly executes one already approved maintenance job under live global scope, provenance, generation and fenced lease checks. May scan the full database and take time. No model or network. Not idempotent: inspect after an ambiguous result before another call. Does not schedule new work, recover completed history or enable indexed retrieval.'),
            'lexical_maintenance_restart_failed':(self.lexical_maintenance.restart_failed,'Owner explicitly retries the same failed maintenance job using its exact fencing token and unchanged canonical generation. Stable operation ID/reason; preserves previous failure receipt, rechecks current permissions and fences old workers. Queued for worker execution, not immediate completion.'),
            'lexical_maintenance_recover_completed':(self.lexical_maintenance.recover_completed,'Owner explicitly requeues the original succeeded rebuild only after index readiness was lost, with exact fence and unchanged canonical generation. Preserves success receipt and task ID. Does not repurpose refresh tasks, recover live/cancelled tasks or auto-run the job. No permissions or canonical edits.'),
            'resident_policy_configure':(self.resident_policy.configure,'CAS-configure caller-private automatic summary scheduling switch and minimum interval 0..86400 seconds. Stable operation receipt; read/write required, not work or accept. Disabling prevents new automatic scheduling, not already queued work. No model calls, knowledge edits or permission grants.'),
            'resident_summary_refresh':(self.resident_summary.refresh,'Explicit read/write/work same-caller scheduling: reuse the last requested target, mode and exact published Skill revision; enqueue only if current fixed input snapshot or model configuration changed. No initial recipe, principal delegation, automatic terminal-failure replay, provider call, knowledge writes or host delivery. Existing same-input requests remain unchanged regardless of state.'),
            'resident_summary_run_one':(self.resident_summary.run_one,'Explicit read/write/work worker step for one caller-owned resident request only. Provider network disabled by default. Quotes must bind exact selected knowledge versions; commit rechecks inputs, permissions and fenced lease. No knowledge writes or host files.'),
            'resident_summary_source_impact':(self.resident_summary.source_impact,'Maintenance-only counts of resident requests and retained generated drafts linked to an exact recorded source identity/revision. No private owners, bodies or deletion claims; not transitive/free-text/external copy coverage.'),
            'context_pins_inspect':(self.context_pins.inspect,'Read one atomic caller-private fixed-context selection snapshot with only currently eligible exact-version text. Stale entries retain references without old text. No writes, model calls or authority change; later saves recheck exact selection/acceptance versions.'),
            'context_pins_get':(self.context_pins.get,'Read only the authenticated caller fixed L3 references, current or exact historical selection revision. References alone are not current eligibility proof; memory_context_build rechecks them. No arbitrary principal parameter or host delivery.'),
            'context_pins_set':(self.context_pins.set,'CAS-select at most 20 existing eligible L3 knowledge IDs with exact assertion and acceptance revisions for caller-private fixed context. Requires read/write, not new accept authority. Empty list clears the selection as a new immutable revision; never changes knowledge, creates entities or writes host files. Stable operation receipts are historical, not current state.'),
            'memory_context_build':(self.memory_context.build,'Read-only scoped Agent context: caller-selected L1 caches, current profile, opt-in include_resident_summary=true returns memory-context/2 with eligible cached model drafts and attributed fixed-reference replacement; default memory-context/1 retains originals, uncited/fallback fixed L3 originals before working memory, lexical L3 recall and explicitly optional L2 candidates. Whole items fit a content-character budget; skipped items and search incompleteness are explicit. Returns exact versions, confidence and candidate warnings. Cached drafts remain model candidates, citations do not prove semantic coverage. No model generation on read, token budget, authority override, host delivery or proof of future validity. Refresh before reuse.'),
            'cache_workbench_get':(self.processing.get,'Read a complete L1 cache, fixed processing releases, bound file/note sync state and recent jobs. No model calls or host writes.'),
            'cache_workbench_history':(self.processing.history,'Page immutable L1 cache revision metadata. Read exact contents with memory_cache_get.'),
            'cache_workbench_edit':(self.processing.edit,'Atomic content and policy edit with expected revision and archives. Bound plugins deliver later with conflict checks; no direct host writes.'),
            'cache_workbench_process':(self.processing.enqueue,'Queue compression or original-source extraction with cache, processing and model revision checks. Runs asynchronously; never promotes a summary as independent evidence.'),
            'cache_manual_summary':(self.processing.manual_summary,'Archive the original and queue extraction before atomically replacing L1 with a shorter human summary. Requires work permission; preserves derived provenance and immutable history.'),
            'cache_processing_get':(self.processing.bindings_get,'Read exact per-file compression and extraction Skill releases. Missing bindings are effective defaults, not persisted changes.'),
            'cache_processing_set':(self.processing.bindings_set,'CAS-bind both compress and extract purposes to exact published Skill revisions. Drafts cannot run. Existing queued jobs retain their pinned releases.'),
            'skill_history':(self.processing.skill_history,'Page immutable processing Skill draft and publication history; built-in templates remain revision zero.'),
            'forgetting_stop_catalog_export':(self.forgetting_catalog.export,'Maintenance-only bounded complete stop-journal catalog for one scope in a single Core snapshot. Entries pin immutable request IDs and journal digests. Truncated catalogs cannot arm recovery. Private metadata; digest is integrity, not origin or latest-state authentication.'),
            'forgetting_stop_catalog_check':(self.forgetting_catalog.check,'Maintenance-only read-only comparison of a complete operator-pinned catalog against the frozen restoration: missing/conflicting/extra stops and incomplete supported provenance prevent readiness. No deletion or activation.'),
            'forgetting_recovery_arm':(self.forgetting_catalog.arm,'Explicit durable recovery read barrier for a complete pinned stop catalog on a frozen scope. Ordinary content reads pause; metadata recovery tools remain usable. Never replaces a different armed requirement. Unfreeze later atomically rechecks all journals before release; no service activation or erasure.'),
            'forgetting_recovery_extend':(self.forgetting_catalog.extend,'Explicit revision-checked monotonic extension of an armed frozen recovery catalog. Must retain every existing request ID and exact journal digest; only adds requirements. Cannot weaken, replace, release or unfreeze a barrier.'),
            'forgetting_recovery_status':(self.forgetting_catalog.status,'Maintenance-only persistent recovery barrier state and current catalog check, or immutable release proof. Readiness is relative to the pinned source cutoff, never proof of latest/all history or deletion.'),
            'forgetting_stop_journal_export':(self.forgetting_replay.export,'Maintenance-only metadata export for one existing committed local source stop. Preserves original request/scope/principal/source-revision IDs and immutable history. Contains operator reasons and private metadata, no source bodies. Pin the returned digest separately. No file writes or network.'),
            'forgetting_stop_replay_preview':(self.forgetting_replay.preview,'Maintenance-only signed five-minute review of a pinned metadata journal against a frozen restored Core. Requires exact identities, all targets, no conflicting state and no unaccounted supported descendants. Missing targets remain blockers; no partial replay or activation.'),
            'forgetting_stop_replay_apply':(self.forgetting_replay.apply,'Explicit idempotent replay of the exact reviewed metadata journal into the unchanged frozen restoration. Reuses original IDs, fences affected jobs and preserves content. Never unfreezes scope, changes permissions, activates services or claims deletion. Digest is an operator integrity pin, not export-origin authentication.'),
            'forgetting_local_stop_apply':(self.forgetting_stop.apply,'Maintenance-only explicit local source-use stop for a recorded intent and unchanged signed original scope. Requires confirm_local_stop=true. Atomically blocks exact source revisions, suppresses unsupported recall/body projections and fences direct jobs. Other currently eligible evidence may preserve shared facts. Retained database records, external copies, Agent contexts and backups are NOT erased; admitted requests cannot be cancelled. No external deletion or content purge.'),
            'forgetting_request_record':(self.forgetting_requests.record,'Maintenance-only record of current complete signed metadata review and exact target revisions. Explicit confirm_record_only=true records intent, not approval, withdrawal, deletion or cleanup. Refuses changed/incomplete/overlapping active targets. Idempotent original receipt plus current durable state.'),
            'forgetting_request_get':(self.forgetting_requests.get,'Maintenance-only durable request state, exact targets and immutable non-secret history. Optional metadata snapshot and live comparison. Survives restart; recorded/cancelled are intent states, never erased or approved.'),
            'forgetting_request_list':(self.forgetting_requests.list,'Maintenance-only bounded scope-local list of durable recorded/cancelled forgetting intents. No deletion or cleanup execution.'),
            'forgetting_request_cancel':(self.forgetting_requests.cancel,'Revision-checked cancellation of existing recorded intent; preserves targets/history, does not restore or modify knowledge. Idempotent receipt separately from current durable state.'),
            'source_forgetting_plan_preview':(self.forgetting_plans.preview,'Maintenance-only read-only signed five-minute metadata review of exact bounded source revisions, affected assertion revisions, shared evidence, L1 caches and potential sync maps. Server-process and principal bound. Unknown external/backup copies remain unresolved; not deletion permission, durable approval or execution.'),
            'source_forgetting_plan_check':(self.forgetting_plans.check,'Read-only recheck of original unmodified forgetting metadata review in the same service process and identity. Rejects expired/tampered/wrong-space review and reports changed scope metadata or incomplete bounds. Does not authorize, queue or execute deletion.'),
            'source_descendants':(self.source_lineage.descendants,'Maintenance-only bounded read-only downstream provenance inventory across historical attestations, L1 archives/compression, bounded cache restore metadata and legacy ingress. Sources are revision-pinned, scope-isolated and cycles reported separately from shared descendants. Explicit traversal/restore-scan truncation and unknown historical unrecorded restores/free-text/external copies; not a deletion plan or current truth assessment. No network or writes.'),
            'source_forgetting_impact':(self.forgetting.source_impact,'Maintenance-only read-only metadata inventory of existing source references, historical knowledge revisions, shared source links, vectors, related L1 caches and known Trilium mappings. Bounded assertion pagination. Does not inspect copies, providers or backups; does not authorize deletion, withdraw knowledge or call any network service. Each page is a current observation, not a frozen deletion plan.'),
            'knowledge_withdraw_preview':(self.knowledge_lifecycle.preview,'Privileged read-only withdrawal impact for one existing assertion ID and all its versions. Requires accept permission. Reports current Core references only; preserves sources/history and does not imply forgetting, Agent cache removal or external deletion.'),
            'knowledge_withdraw_apply':(self.knowledge_lifecycle.apply,'Apply the exact reviewed per-assertion withdrawal once with both revision CAS tokens and a non-secret reason. Stops reliable L2/L3 recall, fences direct embedding/verification jobs and preserves history, sources and entities. Already issued model requests are not declared cancelled; does not erase files, notes or backups. Returns receipt separately from current state.'),
            'knowledge_list':(self.knowledge_views.list,'Inspect paginated current L2 assertions, revision-scoped review/confidence, evidence and L3 acceptance. Includes held and disputed records for authorized audit; listing is not recall approval. Unknown confidence stays null.'),
            'knowledge_detail':(self.knowledge_views.detail,'Inspect exact knowledge revision, original evidence previews, immutable history, review and separate L3 acceptance. No writes or provider calls.'),
            'knowledge_edit':(self.knowledge_views.edit,'Atomic human correction with explicit new evidence text, stable operation ID and revision checks. L2 creates only a new candidate revision; L3 requires existing current accepted knowledge and accept permission, then updates that same identity. Held migration evidence is blocked. No name-based entity creation or silent promotion.'),
            'knowledge_promote':(self.knowledge_views.promote,'Explicit revision-checked L2 to L3 promotion under the existing full evidence/identity/confidence policy. Requires accept permission. Reports unmet conditions without bypassing holds or thresholds.'),
            'knowledge_graph':(self.knowledge_views.graph,'Bounded native entity/relationship projection. Candidate edges are explicitly L2; confirmed L3 edges must pass live retrieval guards. Metadata-only, no automatic acceptance; truncated coverage is explicit.'),
            'graph_tags_get':(self.knowledge_views.tags_get,'Read labels on an existing scoped entity. Labels do not prove identity or confidence.'),
            'graph_entity_edit':(self.knowledge_views.entity_edit,'Atomically edit one existing entity metadata, type and labels using both entity and tag revisions. Preserves IDs and links, enforces accept grants for accepted entity type changes; no identity merge or entity creation.'),
            'graph_tags_set':(self.knowledge_views.tags_set,'Versioned canonical multi-label assignment to an existing entity; preserves entity IDs and knowledge. No external notes, new entities, confidence or L3 acceptance side effects.'),
            'graph_view_get':(self.knowledge_views.view_get,'Read your persistent scoped graph layout, visibility, region geometry and node positions. Separate from knowledge labels.'),
            'graph_view_set':(self.knowledge_views.view_set,'CAS-save your scoped graph layout with stable operation ID. Positions must reference existing authorized entities. Metadata is never extracted, embedded or promoted.'),
            'plugin_configuration_history':(self.plugins.history,'Page immutable native plugin configuration and actual grant history, including a known removed plugin ID. No rollback, activation, credential values or network. Historical approval never authorizes a changed packaged manifest.'),
            'plugin_review_preview':(self.plugins.review_preview,'Read-only exact preview of packaged plugin configuration or manifest upgrade. Shows prior actual grants/config and newly requested or removed grants. No network, installation or permission changes.'),
            'plugin_review_apply':(self.plugins.review_apply,'Administrator confirms the exact reviewed manifest/settings digest and current revision. Appends an immutable configuration, never silently approves newly declared capabilities; no code download, network or external resources.'),
            'plugin_list': (self.plugins.list, 'List packaged native plugins, versioned settings, activation and explicit capability grants. Does not install code or create external resources.'),
            'plugin_get': (self.plugins.get, 'Read one native plugin configuration. Secret references only; never returns bearer values.'),
            'plugin_configure': (self.plugins.configure, 'Manifest changes require plugin_review_preview/apply; ordinary configuration cannot bypass upgrade review. Administrator-only versioned enable/disable and settings for an existing packaged plugin. Explicit file/note capabilities; no implicit connections, tokens or notes.'),
            'plugin_document_list': (self.config_documents.list, 'Page existing file-to-note configuration bindings by stable ID. Profiles and skills remain documents, not automatically extracted knowledge.'),
            'plugin_document_get': (self.config_documents.get, 'Read complete platform content, common baseline and retained conflicting endpoint snapshots for one bound document.'),
            'plugin_document_write': (self.config_documents.write, 'Version-bound edit of a configuration document. Reuses existing L1 caches for memory files. Sync plugins deliver only to explicitly bound paths and notes; conflicts stop delivery.'),
            'plugin_document_resolve': (self.config_documents.resolve, 'Administrator-only explicit choice among preserved local, remote or platform content after a conflict. Requires current document/source revisions and reason; subsequent delivery rechecks both endpoints.'),

            'trilium_note_bind_observed': (self.trilium_tools.bind_observed, 'Administrator-only initial binding of an existing managed note. Host actually reads complete HTML, verifies imported identity and exact native document agreement, and archives the observation with the local mapping atomically. Sends no remote write, requires host read gate, refuses pending adoption or review identities. Stable operation_id replays its original receipt; not fresh observation on replay.'),
            'trilium_adoption_cancel': (self.trilium_tools.adoption.cancel, 'Administrator-only cancellation of an unattempted first-adoption intent using its reviewed content digest. Retains all evidence and permits a fresh plan; any remote attempt or confirmation blocks cancellation. No remote request.'),
            'trilium_adoption_stage': (self.trilium_tools.adoption.stage, 'Administrator-only first adoption plan for one existing unambiguous imported note/entity. Actually observes the note, retains complete rich text and stages a managed template around it without a remote write. Pending identities and existing mappings/templates are rejected; reuse the staged intent.'),
            'trilium_adoption_get': (self.trilium_tools.adoption.get, 'Read exact original and proposed rich text, pinned knowledge/configuration versions and any confirmed mapping for a staged first adoption. Does not authorize sending.'),
            'trilium_adoption_send': (self.trilium_tools.adoption.send, 'Explicit administrator CAS delivery of a staged first adoption; host write and read gates required. Persists attempt before network, freshly observes before binding, preserves manual rich text. Unresolved attempts are observed rather than blindly resent. Existing confirmation is historical proof, not a fresh read.'),
            'trilium_adoption_confirm': (self.trilium_tools.adoption.confirm, 'Administrator-only fresh read to recover a first adoption after interruption. Creates the initial local mapping only if exact proposed content is present and knowledge/identity/configuration still match. Never sends a remote write; expected/conflict results leave mapping absent.'),
            'trilium_push_stage': (self.trilium_tools.intents.stage, 'Administrator-only stage of an existing conflict-free platform-to-note plan. Preserves complete manual HTML and pins mapping/configuration/knowledge versions. No remote write; reuse the existing intent ID.'),
            'trilium_push_get': (self.trilium_tools.intents.get, 'Read a scoped immutable write intent including exact expected and target HTML for review. Does not prove delivery.'),
            'trilium_push_enqueue': (self.trilium_tools.push_queue.enqueue, 'Administrator-only enqueue of one reviewed existing write intent under current writable connection. Deduplicates intent, preserves trusted producer receipt. No immediate remote request.'),
            'trilium_push_run_one': (self.trilium_tools.push_run_one, 'Explicitly process one trusted push job for the submitting administrator. Host write gate defaults off; connection must also be enabled read_write. Performs remote compare-and-set and fresh confirmation, with durable attempts and fenced task lease. No automatic retry of unresolved writes.'),
            'trilium_push_confirm': (self.trilium_tools.push_confirm, 'Administrator-only fresh remote observation to confirm a previously staged target and advance its local baseline. Host read gate required. Sends no remote write; caller cannot supply alleged observation.'),
            'trilium_push_reconcile': (self.trilium_tools.push_reconcile, 'Administrator-only read-only remote diagnosis of an existing unresolved attempt. Host read gate required. Persists observed expected/target/conflict state without resending or inventing success.'),
            'trilium_pull_apply': (self.trilium_tools.apply_pull, 'Administrator-only application of a reviewed conflict-free note correction to native L3. Re-reads exact remote content and blob before committing, checks configuration/mapping/knowledge revisions, and preserves source history. Requires host read enablement; never sends remote writes. Stable operation_id replays committed receipt without another remote read. Not automatic approval of pending migration identities.'),
            'trilium_note_observe': (self.trilium_tools.observe, 'Administrator-only observation through the host credential resolver and current configured connector. Requires an explicit host read gate as well as an enabled connection; caller cannot submit alleged remote HTML or credentials. Persists a version-bound sync plan only, no remote write or L3 edit. Existing managed-template mapping required.'),
            'trilium_connection_get': (self.trilium_connections.get, 'Read existing versioned Trilium configuration and credential reference only; does not resolve credentials or contact a server.'),
            'trilium_connection_configure': (self.trilium_connections.configure, 'Administrator-only CAS configuration for an existing imported Trilium instance. Supply secret:// credential reference, never a token. Defaults disabled and read_only. Configuration alone does not enable host network access, observe notes or authorize remote writes.'),
            'trilium_mapping_get': (self.trilium_mapping.get, 'Read an existing local note mapping and baseline. Pending-review identities remain blocked; this is not a fresh remote observation.'),
            'trilium_entity_snapshot': (self.trilium_mapping.snapshot, 'Read a scoped native L3 entity document and revision watermark for synchronization. Does not bind a note, accept knowledge or contact Trilium.'),
            'scope_maintenance_get': (self.maintenance.get, 'Read the current persistent maintenance revision and scoped write barrier. Ordinary freeze retains reads; an explicitly armed recovery barrier blocks content while this non-content status remains readable. A prior configure receipt is not proof of current state.'),
            'scope_maintenance_configure': (self.maintenance.configure, 'Administrator-only persistent freeze/resume with expected_revision and stable operation_id. Rejects unresolved remote attempts; fences running local job generations without resetting retry budgets. Does not stop Agent files, old Hermes or remote users. An armed recovery barrier atomically requires its complete pinned stop catalog before resume. Fresh status read required after a receipt.'),
            'session_stage': (self.sessions.stage, 'Stage one bounded session part with declared whole-document hash and size. Parts do not become L1 evidence before finalization.'),
            'session_finalize': (self.sessions.finalize, 'Verify all parts and atomically publish L1 sources. Incomplete, changed or credential-like documents cannot finalize.'),
            'session_get': (self.sessions.get, 'Read your own staged or completed snapshot manifest within the authorized scope.'),
            'session_part': (self.sessions.part, 'Read one original part of your own snapshot, including ordinal and hash, for lossless reconstruction.'),
            'source_attestation_get': (self.trust.source_get, 'Read source verification and declared origin metadata. Distinct source UUIDs do not prove independence.'),
            'source_attest': (self.trust.source_attest, 'Privileged revision-bound verification of source origin and derivation parents. Requires accept permission and traceable non-secret origin references.'),
            'entity_source_domain_candidates':(self.entity_identity.source_domain_candidates,'Read-only bounded exact existing domain mentions in one archived source revision. Uses core IDNA normalization, masks credential lines and skips ambiguous identities; never creates, merges or verifies entities. No match is not proof of distinct identity. Returns only same-scope existing IDs/revisions for review or extraction.'),
            'entity_identity_lookup':(self.entity_identity.lookup,'Read-only strong-key lookup before registration, sharing entity_create normalization and bounded collision rules. Requires read permission. Domain names use IDNA2008/nontransitional UTS46; other namespaces use exact adapter keys. Returns current matching IDs/types/revisions or explicit ambiguity, without mutation, identity attestation, merge or registration authority. Absence is not proof of distinct identity; creation must recheck. Use existing entity_identity_get for stored keys and attestations; the normalized key may differ from unchanged legacy key bytes.'),
            'entity_identity_get': (self.trust.identity_get, 'Read available stable entity identity keys and current identity verification status.'),
            'entity_identity_attest': (self.trust.identity_attest, 'Privileged identity attestation against an existing external key; never resolves identity from name alone.'),
            'promotion_policy_get': (self.promotion.policy_get, 'Read versioned automatic L3 promotion thresholds.'),
            'promotion_policy_configure': (self.promotion.policy_configure, 'Administrator-only promotion policy update. Manual holds are preserved; lower source-count requirements are explicit policy changes.'),
            'promotion_dispatch':(self.promotion.dispatch,'Coalesce one bounded page of native knowledge/review/source/predicate-policy events into a scoped promotion recheck. Requires existing read, accept and work grants; independent of models. Atomic durable cursor and job, no adjudication or permission changes.'),
            'promotion_check': (self.promotion.check, 'Explain automatic L3 readiness using reviewed provenance, identities, confidence and bounded current/accepted structural conflict holds under the predicate policy. Pending conflicts pause rather than prove contradiction. Read-only, not an approval.'),
            'promotion_run_one': (self.promotion.run_one, 'Process one bounded source/identity/policy promotion task. Requires read, accept and work; source retractions can dispute prior automatic acceptance.'),
            'memory_cache_list': (self.caches.list, 'List authorized logical L1 cache identities with pagination; no host files are scanned.'),
            'memory_cache_get': (self.caches.get, 'Read full cache content or historical revision, character capacity and provenance. Model summaries remain unverified working context.'),
            'memory_cache_create': (self.caches.create, 'Create one logical L1 cache; archive its source and queue configured capacity compression. Existing names cannot be overwritten.'),
            'memory_cache_write': (self.caches.write, 'Version-checked cache edit retaining original archives. Does not modify an Agent host file.'),
            'memory_cache_configure': (self.caches.configure, 'Set character capacity, threshold and extractive/abstractive compression mode with expected revision.'),
            'memory_cache_restore': (self.caches.restore, 'Restore historical cache content as a new revision; never delete history or overwrite a concurrent edit.'),
            'memory_cache_compress_enqueue': (self.caches.enqueue_compression, 'Queue a source/model/Skill-pinned compression job. Force requests manual compression below the automatic threshold.'),
            'memory_cache_compress_run_one': (self.caches.run_one, 'Process one compression under a fenced lease; source and cache revision changes supersede the result.'),
            'skill_list': (self.skills.list, 'List authorized processing Skills and draft/published revision metadata with pagination; does not publish or execute them.'),
            'skill_get': (self.skills.get, 'Read a published processing Skill, exact immutable revision or draft. Built-in templates are explicit revision zero.'),
            'skill_restore_draft': (self.skills.restore_draft, 'Restore an exact immutable historical or built-in Skill revision as a new CAS-protected draft. Preserves active publication, pinned cache versions and queued tasks; does not publish, execute, install or access Git.'),
            'skill_save_draft': (self.skills.save_draft, 'Save a versioned draft with expected revision. A draft never changes the published prompt or grants model permissions.'),
            'skill_publish': (self.skills.publish, 'Administrator-only immutable Skill release with a unique major.minor.patch version. Existing tasks remain pinned to their old release.'),
            'pipeline_dispatch': (self.pipeline.dispatch, 'Durably archive explicit memory.l1/1 source versions and queue extraction/embedding from outbox events. New direct tasks bind exact evidence epochs; material evidence attachment can recover a failed embedding through a new input generation, without resetting old attempts. Requires read, write and work; no provider calls.'),
            'pipeline_run_once': (self.pipeline.step, 'Run one bounded dispatch/extraction/embedding cycle. Default model transport is disabled; never treats pending proposals as accepted knowledge.'),
            'extraction_enqueue': (self.extraction.enqueue, 'Queue source-version and model-version bound L1 to L2 extraction. Entity IDs must already exist in this scope; no name-based creation or promotion.'),
            'evidence_withdrawal_preview':(self.evidence_withdrawals.preview,'Requires read/write/accept. Read exact producer contribution, shared active support, current knowledge/review/acceptance and source versions. Bounded cohort; incomplete or historical unbound producers block withdrawal. No mutation or model call.'),
            'evidence_withdrawal_apply':(self.evidence_withdrawals.apply,'Requires read/write/accept, fresh preview_digest, stable operation_id, reason and confirm_withdraw=true. Atomically withdraw one known producer contribution, pause review and dispute current acceptance. Preserve all physical evidence, other contributions and original reports. No model call or automatic reacceptance.'),
            'evidence_contributions_get':(self.evidence_contributions.get,'Read exact-revision append-only evidence command attribution in ascending sequence pages. Historical edges remain legacy_unknown; new explicit producer context identifies exact extraction job/ordinal/decision revision, while unbound producers remain null. Shared contributors and insertion outcomes are distinct. No raw operation IDs, exclusive ownership proof, evidence withdrawal, model call or knowledge change.'),
            'extraction_link_correction_preview':(self.extraction.review_link_correction_preview,'Read exact current linked-proposal target, evidence, review and acceptance before pausing it for correction. Binds all versions, source lineage, an optional recorded exact contribution producer and a bounded same-edge contribution cohort. A scan_complete=false cohort has unknown counts and cannot prove withdrawal safety. Recorded producer binding does not prove exclusive ownership. No evidence ownership proof, deletion, reopening, model call or knowledge mutation.'),
            'extraction_link_correction':(self.extraction.review_link_correction,'Requires read/write/accept, fresh link-correction preview, stable operation ID, reason and explicit confirm_pause. Atomically record wrong-link feedback, needs_review and verification work; dispute still-current acceptance. Preserve original proposal decision, all evidence and identities. Not unlinking, deletion, model verification or automatic reacceptance.'),
            'extraction_review_reopen_preview':(self.extraction.review_reopen_preview,'Read-only version-bound plan to reopen an explicitly dismissed extraction proposal. Linked-evidence decisions are blocked; no evidence removal, confidence or promotion.'),
            'extraction_review_reopen':(self.extraction.review_reopen,'Requires read/write/accept, exact fresh preview, reason, operation ID and explicit confirm_reopen. Append reopening of a dismissed proposal, preserving original decision and report. Never removes linked evidence or changes trust; then a new explicit decision may be made.'),
            'extraction_review_resolutions':(self.extraction.review_resolutions,'Read immutable explicit decisions for preserved proposals of one scoped extraction job; original report remains unchanged. No execution or confidence updates.'),
            'extraction_review_resolve':(self.extraction.review_resolve,'Requires read/write/accept and exact fresh preview digest. Record one final dismiss or exact-identity link_existing decision with reason and operation id. Link adds archived evidence only to the existing target revision; never creates identities, modifies confidence or promotes. Original report is preserved; dismissed decisions can only be reopened via the separate explicit reopen tools; linked evidence is not silently reversed.'),
            'extraction_review_preview':(self.extraction.review_preview,'Read-only exact saved-proposal review plan for dismiss or link_existing. Binds original task, ordinal, source revision, lineage digest and existing target revision; reports identity/time/source blockers. No resolution, evidence attachment, entity creation, confidence or promotion. Preview digest is not write authorization; explicit privileged extraction_review_resolve rechecks inputs and blockers.'),
            'extraction_list':(self.extraction.list,'Read scoped paginated stored extraction outcomes, optionally filtered by saved proposal-review presence or task state. A succeeded task may contain held proposals. needs_review=false means no saved review items, not approval. pending_review filters remaining saved proposals after explicit immutable decisions; returns resolved and pending counts. No lease, model call or current-input validation. Zero pending is not approval; use extraction_get for the preserved report and extraction_review_resolutions for separate decisions.'),
            'extraction_get': (self.extraction.get, 'Read extraction state, ingested claim IDs, evidence review items and failures. Success does not mean all proposals were approved.'),
            'extraction_run_one': (self.extraction.run_one, 'Process at most one extraction job using the host-enabled model adapter. Requires read, write and work; no accept or L3 side effects.'),
            'vector_build': (self.vectors.build, 'Build a revision and model-generation bound embedding. Network execution is disabled unless the host explicitly supplies a model transport; saving configuration alone does not enable it.'),
            'memory_hybrid_search':(self.vectors.hybrid_search,'Explicit lexical/vector rank fusion. Defaults use_semantic=false: lexical only and no provider call. Opt-in semantic query requires host-enabled embedding; no silent failure fallback. Both rankings share post-provider scope/source/time/review guards and exact model generation. RRF scores and component relevance are not confidence. Candidate-union totals are bounded, unindexed/truncated coverage is explicit, not complete recall. No writes or automatic acceptance.'),
            'memory_semantic_search': (self.vectors.search, 'Cosine retrieval with the same scope, evidence, validity and review guards as lexical search. Reports unindexed coverage; does not claim complete recall.'),
            'model_configuration_get': (self.models.get, 'Read per-scope language and embedding metadata, credential references and embedding generation. No credential values are returned.'),
            'model_configuration_configure': (self.models.configure, 'Administrator-only versioned model metadata update. Supply credential references, never API keys. Saving metadata does not execute a network call.'),
            'automation_policy_get': (self.automation.get, 'Read persisted per-scope verification thresholds and policy revision. Defaults are explicit revision zero.'),
            'automation_policy_configure': (self.automation.configure, 'Administrator-only complete policy update with expected revision, reason and retry-safe operation ID.'),
            'automation_evaluate': (self.automation.evaluate, 'Page through current knowledge and apply the configured low-confidence verification gate. Never raises confidence or promotes to L3.'),
            'verification_summary': (self.verification.summary, 'Read scoped stored task counts by verification/adjudication stage and state, due waiting counts and expired leases, with oldest due/expired timestamps and elapsed seconds (null when absent). Ages start at run_after or lease_until, not task creation. Read-only; not proof of valid inputs, running executor, provider quality or local report delivery. Use verification_context for current validity and the explicit host status command for local pending reports.'),
            'verification_list': (self.verification.list, 'Read bounded paginated verification/adjudication task summaries in the current scope, optionally filtered by knowledge, stage and stored state. Listing never leases, checks current inputs or applies reports; use verification_context for current validity and verification_get for archived report.'),
            'verification_claim': (self.verification.claim, 'Claim a verification lease. Adjudication stage additionally requires accept permission. None means no eligible task.'),
            'verification_context': (self.verification.context, 'Read current scoped task knowledge, review and bounded structural conflict candidates in one snapshot. Reports stale task versions; candidates are not verified contradictions. Does not claim, report, approve or change knowledge.'),
            'verification_evidence_status':(self.verification.evidence_status,'Read a single-snapshot stored task and separate current evidence epoch metadata. Read-only; no lease, provider call, report submission or knowledge mutation. Legacy unbound tasks remain unbound. Only proven terminal supersession can retire a pending local report automatically.'),
            'verification_get': (self.verification.get, 'Read stored verification task state, payload and evidence report. New task payloads expose evidence_epoch; use verification_evidence_status for current binding status. Legacy tasks are not silently backfilled. A succeeded proposal is not an approved assessment.'),
            'verification_heartbeat': (self.verification.heartbeat, 'Extend an owned live lease using its fencing token; expired generations cannot report.'),
            'verification_retry': (self.verification.retry, 'Retry an owned task with a safe uppercase error code; never submit provider bodies or credentials.'),
            'verification_report': (self.verification.report, 'Submit a version-bound evidence report. Ordinary workers create adjudication proposals; apply_assessment requires accept permission and does not promote L3.'),
            'knowledge_feedback': (self.review.feedback, 'Submit revision-bound wrong, uncertain or helpful feedback. Negative feedback pauses recall and queues evidence-epoch-bound verification; later evidence changes fence stale direct leases and requeue pending checks. Helpful feedback does not raise confidence.'),
            'knowledge_assess': (self.review.assess, 'Privileged evidence-backed confidence assessment with expected review revision. Requires accept grant; does not promote L3 or authorize model self-rating.'),
            'knowledge_review_get': (self.review.get, 'Read confidence and status for the current or explicitly selected knowledge revision; unknown confidence is null. With assertion_revision, returns current_assertion_revision and selected_review_revision; review_revision remains the global review-stream CAS token, not the selected historical assessment version.'),
            'predicate_policy_get':(self.predicate_policy.get,'Read explicit scoped predicate cardinality. Unspecified predicates are not assumed single-valued; declarations are not verified semantics.'),
            'predicate_policy_history':(self.predicate_policy.history,'Read immutable scoped cardinality policy history with bounded pagination. No confidence, evidence or acceptance changes.'),
            'predicate_policy_configure':(self.predicate_policy.configure,'Administrator replaces the complete bounded predicate single/multiple declarations using expected_revision and operation_id. Does not merge knowledge, enqueue adjudication, change trust or promote L3. Frozen and delegated write restrictions apply.'),
            'knowledge_conflicts': (self.conflicts.find, 'Read current eligible L2 or accepted L3 conflict candidates under the returned predicate policy revision. Exact opposite-polarity claims remain supported; different positive typed values are candidates only for explicitly single-valued predicates with matching subject, kind, qualifiers and episode. Multiple or unspecified predicates are not assumed single-valued. Candidates are not verified contradictions; zero results do not prove consistency. No confidence changes, feedback, promotion or model calls. Use left/right rows for all pair types and inspect truncated.'),
            'migration_quarantine_list': (self.quarantine.list, 'Inspect retained migration items held for later review. No automatic identity binding, entity creation, promotion, extraction or Trilium writeback. Raw sources remain available for inspection; listing never releases a hold.'),
            'migration_quarantine_get': (self.quarantine.get, 'Read one held item with its current source revision, decision head, exact ledger digest and compact single-item report/pending decision template. This avoids resending an entire migration inventory. Inspect source evidence and explicitly review the decision before resolving; the template is never approval.'),
            'migration_quarantine_resolve': (self.quarantine.resolve, 'Administrator-only explicit review of one held migration item. Supply the complete selected-item evidence report and decision document, expected hold operation/digest, reviewed source revision and current decision head. All other decisions must remain pending. Invalid references can only be retained as historical/retracted evidence. Independent entity creation requires allow_create=true. Resolution is atomic and audited; does not verify dependent knowledge, promote L3, start processing or reuse old sync intents.'),
            'legacy_resolve': (self.legacy.resolve, 'Resolve an exact old ID within its original instance and authorized scope. May return multiple fact chunks. Identity lookup is not retrieval approval; do not infer trust or merge by name.'),
            'legacy_entity_get': (self.legacy_entities.get, 'Read one imported integer entity ID and its current entity_revision. Fixed instance and scope identity mapping only, never resolve by name. Identity metadata is not retrieval approval.'),
            'legacy_entity_retype': (self.legacy_entities.retype, 'Correct a previously read integer entity type. Supply its entity_revision as expected_revision, reason and stable operation_id. Preserves identity, history and relation endpoints. Accepted knowledge requires accept permission; no implicit merge or promotion. Read again after writing.'),
            'legacy_fact_read': (self.legacy_facts.read, 'Read imported integer fact IDs with search/list/probe/related/reason and contradict availability diagnostics. Contradict returns empty results with analysis_performed=false only when archived HRR values are absent; present values explicitly fail until a validated implementation exists. It never proves consistency. Related follows eligible explicit native relations one hop; not old HRR similarity. All current fact chunks must pass native eligibility. Exact unambiguous entity names only. category/tags/trust_score are historical metadata; min_trust filters that historical score and never sets native confidence. Lexical projection, not old hybrid ranking. No legacy writes or maintenance actions.'),
            'legacy_fact_feedback': (self.legacy_facts.feedback, 'Record helpful/unhelpful feedback on an imported integer fact ID. Supply the complete native_revisions map returned by legacy_fact_read as expected_revisions and a stable operation_id. Atomically reject any changed part. Helpful never raises confidence; unhelpful requests verification. Does not change historical trust metadata.'),
            'legacy_fact_update': (self.legacy_facts.update, 'Correct content or change tags/category of one previously read integer fact. Requires complete expected_revisions, expected_fact_revision and stable operation_id. Keeps integer identity and immutable history, supersedes old source and dependent relations, never edits shared assertion bodies. Content corrections reset historical trust metadata to null and remain L2 candidates. No trust_delta or implicit merge; fresh read required.'),
            'legacy_fact_remove': (self.legacy_facts.remove, 'Withdraw one previously read integer fact and its original source. Requires all expected_revisions, stable operation_id and reason. Preserves history and IDs; shared independent evidence remains valid. Re-added unsupported content requires review; this is not physical deletion.'),
            'legacy_fact_add': (self.legacy_facts.add, 'Add a candidate legacy fact with a persistent integer ID in one existing imported instance. Stable operation_id is required. Deduplicates exact current legacy content, keeps full source and chunks atomically, and does not promote or invent trust. New facts have trust_score=null; min_trust filters historical import scores only. Does not create entities by name.'),
            'note_targets': (self.legacy.note_targets, 'Resolve Trilium note identity within an imported instance, applying explicit migration dispositions. No note write or automatic binding.'),
            'memory_search': (self.retrieval.search, 'Search authorized current L2 or accepted L3 knowledge with source revisions. Lexical baseline; disputed, retracted, expired and stale-source records are excluded. Automatic L3 with unresolved structural conflicts is paused; explicit manual L3 decisions are retained with requires_conflict_review and structural_conflicts warnings.'),
            'source_record': (self._record_source, 'Archive source evidence. operation_id is required for retry safety; expected_revision protects edits.'),
            'source_get': (store.get_source, 'Read an explicitly identified source revision in an authorized scope.'),
            'entity_create': (store.create_entity, 'Register an entity with a verified namespace and external key. Namespace domain uses core IDNA2008/nontransitional UTS46 normalization, trailing-root-dot removal and a complete bounded legacy-key collision check; ambiguous existing identities are refused, never merged. Other namespaces require adapter-normalized exact keys. A name alone is not identity evidence; this does not verify DNS ownership or registration.'),
            'entity_get': (store.get_entity, 'Read an entity and its revision without changing identity.'),
            'entity_revise': (store.revise_entity, 'Revise entity content with expected_revision and a reason; identity is preserved.'),
            'entity_retype': (store.retype_entity, 'Change an existing entity type using expected_revision and a reason. Preserves identity, keys, links and historical types; accepted knowledge requires accept permission. No automatic merge or promotion.'),
            'assertion_create': (store.create_assertion, 'Create candidate L2 knowledge from archived evidence. Does not accept or promote to L3.'),
            'assertion_get': (store.get_assertion, 'Read a current or explicit assertion revision with source evidence. Historical reads are for audit.'),
            'assertion_revise': (store.revise_assertion, 'Correct a candidate assertion with evidence, expected_revision and a reason. L3 acceptance is separate.'),
            'assertion_accept': (store.accept, 'Privileged acceptance or dispute/retraction. Requires accept grant and expected assertion/acceptance revisions. Model confidence is not authorization.'),
            'accepted_get': (store.get_accepted, 'Read the independent L3 accepted revision for audit; invalid automatic provenance pauses this read. Use memory_search layer L3 for current valid recall.'),
        }

    def _record_source(self, session, scope_id, *, system, external_id, content, operation_id,
                       expected_revision=0, external_revision=None, observed_at=None):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'write')
            if not isinstance(system,str) or not isinstance(external_id,str): fail('INPUT_INVALID','Source identity must be text.')
            managed=self.store.db.execute('SELECT 1 FROM sources s JOIN memory_caches c ON c.source_id=s.id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            snapshot=self.store.db.execute('SELECT 1 FROM sources s JOIN session_snapshot_parts p ON p.source_id=s.id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            trilium=self.store.db.execute('SELECT 1 FROM sources s JOIN trilium_sync_sources p ON p.source_id=s.id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            legacy=self.store.db.execute('SELECT 1 FROM sources s JOIN legacy_tool_facts f ON f.source_id=s.id AND f.scope_id=s.scope_id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            edited=self.store.db.execute('SELECT 1 FROM sources s JOIN legacy_fact_edits e ON e.source_id=s.id AND e.scope_id=s.scope_id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            ingress=self.store.db.execute('SELECT 1 FROM sources s JOIN legacy_http_revisions r ON r.source_id=s.id AND r.scope_id=s.scope_id WHERE s.scope_id=? AND s.system=? AND s.external_id=?',(scope_id,system.strip(),external_id.strip())).fetchone()
            if managed or snapshot or trilium or legacy or edited or ingress or system.strip() in ('memory.archive/1','platform.entity-tags/1','platform.graph-view/1','platform.cache-processing/1','platform.cache-lineage/1'): fail('CACHE_MANAGED','Use managed operations; archived evidence cannot be overwritten through generic source tools.')
            return self.store.record_source(session,scope_id,system=system,external_id=external_id,content=content,operation_id=operation_id,
                expected_revision=expected_revision,external_revision=external_revision,observed_at=observed_at)

    def authenticate(self, authorization):
        if not isinstance(authorization, str) or not authorization.startswith('Bearer '):
            fail('UNAUTHENTICATED', 'Authentication required.')
        token = authorization[7:]
        if not 32 <= len(token) <= 512 or not token.isascii() or any(c.isspace() for c in token):
            fail('UNAUTHENTICATED', 'Authentication required.')
        hashed = hashlib.sha256(token.encode()).hexdigest()
        matched = None
        for credential in self.credentials:
            if hmac.compare_digest(credential.digest, hashed): matched = credential
        if matched is None and self.credential_lookup is not None:matched=self.credential_lookup(hashed)
        if matched is None or matched.expires_at <= self.store.clock():
            fail('UNAUTHENTICATED', 'Authentication required.')
        with self.store._lock: self.store._principal(Session(matched.principal_id))
        return matched

    def configure_upstream_host(self,vault,providers):
        if vault.platform is not self.store or self.upstream_authorization is not None:raise ValueError('Configure the original native host once')
        from .upstream_activation import ActivatedResolver
        self.upstream_authorization=ActivatedResolver(vault,providers,static_fallback=self.gateway_router._resolver)
        self.gateway_router._resolver=self.upstream_authorization
    def _oauth_activation_preview(self,session,scope_id,*,upstream_id):
        if self.upstream_authorization is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the existing provider in the native host first')
        return self.upstream_authorization.activation_preview(session,scope_id,upstream_id=upstream_id)
    def _oauth_activation_apply(self,session,scope_id,*,upstream_id,plan_digest,reason,operation_id):
        if self.upstream_authorization is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the existing provider in the native host first')
        return self.upstream_authorization.activation_apply(session,scope_id,upstream_id=upstream_id,plan_digest=plan_digest,reason=reason,operation_id=operation_id)
    def _oauth_recovery_check(self,session,scope_id,*,upstream_id):
        if self.upstream_authorization is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the original native host first')
        return self.upstream_authorization.recovery_check(session,scope_id,upstream_id=upstream_id)
    def _oauth_suspension_preview(self,session,scope_id,*,upstream_id):
        if self.upstream_authorization is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the original native host first')
        return self.upstream_authorization.suspension_preview(session,scope_id,upstream_id=upstream_id)
    def _oauth_suspension_apply(self,session,scope_id,*,upstream_id,plan_digest,reason,operation_id):
        if self.upstream_authorization is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the original native host first')
        return self.upstream_authorization.suspension_apply(session,scope_id,upstream_id=upstream_id,plan_digest=plan_digest,reason=reason,operation_id=operation_id)
    def _recheck_credential(self,credential):
        current=credential if credential in self.credentials else self.credential_lookup(credential.digest) if self.credential_lookup is not None else None
        if current!=credential or credential.expires_at<=self.store.clock():fail('UNAUTHENTICATED','Authentication is no longer valid.')
    def _gateway_authorize(self,credential,scope,permission):
        self._recheck_credential(credential)
        if self.legacy_http is not None and credential.digest in self.legacy_http.bindings:fail('FORBIDDEN','Legacy credentials cannot route native tools.')
        if not isinstance(scope,str) or scope not in credential.scope_ids:fail('NOT_FOUND','Scope is unavailable.')
        self.store._authorize(Session(credential.principal_id),scope,permission)
    def mcp_descriptors(self,credential,*,cursor=None):
        from .core import request_authority
        with request_authority(credential.scope_ids,credential.permissions):return self._mcp_descriptors(credential,cursor=cursor)
    def _mcp_descriptors(self,credential,*,cursor=None):
        tools=self.descriptors()
        if not self.gateway_router.enabled:
            if cursor is not None:fail('INPUT_INVALID','No cursor for the finite core catalog.')
            return {'tools':tools}
        try:tools+=self.gateway_router.descriptors(credential)
        except PlatformError as error:
            if cursor is not None:fail('GATEWAY_CATALOG_CHANGED','Gateway availability changed; restart listing.')
            return {'tools':tools,'_meta':{'seraph.gateway_error':error.code}}
        fingerprint=hashlib.sha256((credential.digest+json.dumps(tools,sort_keys=True,ensure_ascii=False,separators=(',',':'))).encode()).hexdigest();offset=0
        if cursor is not None:
            if not isinstance(cursor,str) or not re.fullmatch(r'[0-9]{1,6}:[0-9a-f]{64}',cursor):fail('INPUT_INVALID','Use the current returned catalog cursor.')
            n,previous=cursor.split(':')
            if previous!=fingerprint:fail('GATEWAY_CATALOG_CHANGED','Authorized tools changed; restart listing.')
            offset=int(n)
            if offset>=len(tools):fail('INPUT_INVALID','Catalog cursor is outside the result.')
        selected=[];size=0
        for tool in tools[offset:offset+50]:
            item_size=len(encode(tool).encode())
            if selected and size+item_size>786432:break
            if item_size>786432:fail('GATEWAY_CATALOG_SIZE','Tool descriptor exceeds the response budget.')
            selected.append(tool);size+=item_size
        page={'tools':selected}
        if offset+len(selected)<len(tools):page['nextCursor']=str(offset+len(selected))+':'+fingerprint
        return page

    def _memory_capabilities(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            permissions={}
            for permission in ('read','write','work','accept'):
                try:self.store._authorize(session,scope_id,permission)
                except PlatformError:permissions[permission]=False
                else:permissions[permission]=True
            groups={
                'context':['resident_policy_get','resident_policy_configure','resident_summary_refresh','resident_summary_enqueue','resident_summary_get','memory_context_build','context_pins_inspect','context_pins_get','context_pins_set','profile_context','profile_selection_get'],
                'L1':['memory_cache_list','memory_cache_get','memory_cache_write','cache_workbench_process','cache_manual_summary','cache_processing_get'],
                'L2':['evidence_withdrawal_preview','evidence_withdrawal_apply','evidence_contributions_get','memory_hybrid_search','memory_semantic_search','extraction_link_correction_preview','extraction_link_correction','memory_search','knowledge_detail','knowledge_feedback','knowledge_assess','extraction_list','extraction_review_preview','extraction_review_resolve'],
                'L3':['evidence_withdrawal_preview','evidence_withdrawal_apply','evidence_contributions_get','memory_hybrid_search','memory_semantic_search','knowledge_graph','knowledge_edit','knowledge_promote','graph_entity_edit'],
                'maintenance':['lexical_policy_get','lexical_policy_configure','lexical_maintenance_inspect','lexical_maintenance_enqueue','lexical_maintenance_run_one','lexical_maintenance_restart_failed','lexical_maintenance_recover_completed'],
                'verification':['verification_evidence_status','verification_list','verification_claim','verification_context','verification_report']}
            contracts={item['name']:item for item in self.descriptors()}
            return {'schema':'seraph.memory-capabilities/1','scope_id':scope_id,
                'core_schema_version':self.store.SCHEMA_VERSION,'context_output_contracts':['seraph.memory-context/1','seraph.memory-context/2'],'read_only':True,
                'retrieval_runtime':{'lexical_candidates_enabled':self.lexical_index_enabled,'fallback':'canonical_scan','does_not_grant_authority':True},
                'read_runtime':{'connection_limit':self.read_connections,'execution_limit':self.read_execution_slots or self.read_connections,'explicit_opt_in':self.read_connections>0,'network_tools_pooled':False,'prepared_bodies':self.prepared_bodies,'l2_source_refresh':self.l2_source_refresh},
                'permissions_authorized_now':permissions,'permissions_rechecked_per_call':True,
                'observed_at':self.store.clock(),'policies':{'verification':self.automation.get(session,scope_id),'promotion':self.promotion.policy_get(session,scope_id)},
                'catalog_complete':False,'groups':{group:[contracts[name] for name in names if name in contracts] for group,names in groups.items()},
                'semantics':{'L1':'Working cache, not independent verified evidence.',
                    'L2':'Candidate knowledge; unknown confidence remains unknown. Feedback is not verification.',
                    'L3':'Accepted assertion revisions sharing L2 identities; current drafts do not replace accepted versions.',
                    'context':'Read-only character-budget composition, not a generated summary or token budget. Refresh before reuse.'},
                'limits':{'context_cache_ids':20,'context_budget_chars_min':64,'context_budget_chars_max':100000,'context_knowledge_limit_max':50},
                'worker_observed':False,'model_availability_checked':False,'agent_load_confirmed':False,
                'tool_visibility_grants_permission':False}

    def descriptors(self):
        result = []
        for name, (method, description) in self.tools.items():
            properties, required = {}, []
            for key, param in inspect.signature(method).parameters.items():
                if key == 'session': continue
                if key=='model_provenance' and name=='verification_report':
                    properties[key]={'type':['object','null'],'additionalProperties':False,'properties':{'schema':{'type':'string','enum':['seraph.verification-model/1']},'model_revision':{'type':'integer','minimum':1},'recipe':{'type':'string','enum':['archived-quotes/v1','archived-counterevidence/v2','bound-counterevidence/v3']},'instructions_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'context_digest':{'type':'string','pattern':'^[0-9a-f]{64}$','description':'Required with skill for bound-counterevidence/v3. Exact digest from verification_context; visible snapshot integrity, not execution or external-truth attestation.'},'skill':{'type':'object','additionalProperties':False,'properties':{'skill_id':{'type':'string'},'revision':{'type':'integer','minimum':0},'content_digest':{'type':'string','pattern':'^[0-9a-f]{64}$'}},'required':['skill_id','revision','content_digest']}},'required':['schema','model_revision','recipe','instructions_sha256'],'description':'Optional reporter-declared model provenance, not execution attestation or approval. Current configuration revision is checked atomically on first report commit.'}
                elif key == 'entities' and name == 'legacy_fact_read':
                    properties[key] = {'type':['array','null'],'items':{'type':'string','minLength':1,'maxLength':500},'minItems':1,'maxItems':20}
                elif key=='review' and name in ('source_forgetting_plan_check','forgetting_request_record','forgetting_local_stop_apply','forgetting_stop_replay_apply'):
                    properties[key]={'type':'object','description':'Original complete signed review from forgetting_stop_replay_preview, unchanged. Frozen metadata replay only.' if name=='forgetting_stop_replay_apply' else 'Original complete signed metadata review from source_forgetting_plan_preview, unchanged. Not deletion authorization.'}
                elif key=='catalog' and name in ('forgetting_stop_catalog_check','forgetting_recovery_arm','forgetting_recovery_extend'):
                    properties[key]={'type':'object','description':'Complete unchanged operator-pinned catalog from forgetting_stop_catalog_export; truncated catalogs are refused.'}
                elif key=='max_requests':
                    properties[key]={'type':'integer','minimum':1,'maximum':500}
                elif key in ('expected_journal_digest','expected_catalog_digest'):
                    properties[key]={'type':'string','pattern':'^[0-9a-f]{64}$','description':('Separately pinned digest from forgetting_stop_catalog_export. Integrity only, not latest-state or origin authentication.' if key=='expected_catalog_digest' else 'Separately pinned digest from forgetting_stop_journal_export. Integrity only, not export-origin authentication; do not silently repin edited data.')}
                elif key=='journal' and name in ('forgetting_stop_replay_preview','forgetting_stop_replay_apply'):
                    properties[key]={'type':'object','description':'Complete unchanged private metadata journal from forgetting_stop_journal_export; pin its digest independently.'}
                elif name=='source_descendants' and key in ('max_nodes','max_edges','max_depth','max_restore_candidates'):
                    properties[key]={'type':'integer','minimum':1,'maximum':{'max_nodes':500,'max_edges':2000,'max_depth':40,'max_restore_candidates':10000}[key]}
                elif key=='grants' and name in ('plugin_configure','plugin_review_preview','plugin_review_apply'):
                    properties[key]={'type':'array','items':{'type':'string'},'uniqueItems':True,'maxItems':32,'description':'Explicit capabilities from this packaged plugin only. Newly declared capabilities are never granted automatically.'}
                elif key=='config' and name in ('plugin_configure','plugin_review_preview','plugin_review_apply'):
                    properties[key]={'type':'object','description':'Exact non-secret native plugin settings. Reuse existing endpoints/paths and secret references, never credential values.'}
                elif name=='resident_summary_enqueue' and key=='expected_pin_revision':
                    properties[key]={'type':'integer','minimum':1}
                elif name=='resident_summary_enqueue' and key=='target_chars':
                    properties[key]={'type':'integer','minimum':64,'maximum':100000}
                elif name=='lexical_maintenance_enqueue' and key=='mode':
                    properties[key]={'type':'string','enum':['refresh','rebuild']}
                elif name=='resident_summary_enqueue' and key=='mode':
                    properties[key]={'type':'string','enum':['extractive','abstractive']}
                elif name=='context_pins_set' and key=='references':
                    properties[key]={'type':'array','maxItems':20,'items':{'type':'object','properties':{'assertion_id':{'type':'string'},'assertion_revision':{'type':'integer','minimum':1},'acceptance_revision':{'type':'integer','minimum':1}},'required':['assertion_id','assertion_revision','acceptance_revision'],'additionalProperties':False}}
                elif name in ('resident_policy_get','lexical_policy_get') and key=='policy_revision':
                    properties[key]={'type':['integer','null'],'minimum':1}
                elif name in ('resident_policy_configure','lexical_policy_configure') and key=='values':
                    properties[key]={'type':'object','additionalProperties':False,'properties':{'enabled':{'type':'boolean'},'min_interval_seconds':{'type':'integer','minimum':0,'maximum':86400}},'required':['enabled','min_interval_seconds']}
                elif name=='evidence_contributions_get' and key=='after_sequence':
                    properties[key]={'type':'integer','minimum':0,'maximum':2**63-1}
                elif name=='context_pins_get' and key=='selection_revision':
                    properties[key]={'type':['integer','null'],'minimum':1}
                elif name=='memory_hybrid_search' and key=='use_semantic':
                    properties[key]={'type':'boolean'}
                elif name=='memory_hybrid_search' and key=='candidate_limit':
                    properties[key]={'type':'integer','minimum':1,'maximum':100}
                elif name=='memory_context_build' and key=='cache_ids':
                    properties[key]={'type':['array','null'],'items':{'type':'string'},'maxItems':20,'uniqueItems':True}
                elif name=='memory_context_build' and key in ('include_profile','include_l2','include_pins','include_resident_summary'):
                    properties[key]={'type':'boolean'}
                elif name=='memory_context_build' and key in ('budget_chars','knowledge_limit'):
                    properties[key]={'type':'integer','minimum':64 if key=='budget_chars' else 1,'maximum':100000 if key=='budget_chars' else 50}
                elif name=='memory_context_build' and key=='task':
                    properties[key]={'type':'string','minLength':1,'maxLength':500}
                elif key == 'entity_ids':
                    properties[key] = {'type':['array','null'],'items':{'type':'string'},'maxItems':80,'uniqueItems':True}
                elif key in {'apply_assessment','retryable','published','auto_compress','force','frozen','allow_create','enabled','include_candidates','confirm_record_only','include_snapshot','check_current','confirm_local_stop','confirm_local_replay','confirm_read_barrier','confirm_extension'}:
                    properties[key] = {'type':'boolean'}
                elif key in {'lease_seconds','fencing_token'}:
                    properties[key] = {'type':'integer','minimum':1}
                    if key == 'lease_seconds': properties[key]['maximum'] = 3600
                elif key == 'timeout' and name == 'trilium_connection_configure':
                    properties[key] = {'type':'number','minimum':1,'maximum':300}
                elif key == 'mode' and name == 'trilium_connection_configure':
                    properties[key] = {'type':'string','enum':['read_only','read_write']}
                elif key == 'capacity_chars':
                    properties[key] = {'type':'integer','minimum':64,'maximum':100000}
                elif key == 'compress_at':
                    properties[key] = {'type':'number','minimum':.1,'maximum':1}
                elif key in {'confidence','min_confidence','min_trust'}:
                    properties[key] = {'type':['number','null'] if param.default is None else 'number','minimum':0,'maximum':1}
                elif key in {'evidence','parents'}:
                    properties[key] = {'type':'array','items':{'type':'object','properties':{'source_id':{'type':'string'},'source_revision':{'type':'integer','minimum':1}},'required':['source_id','source_revision'],'additionalProperties':False},'minItems':0 if key=='parents' else 1,'maxItems':16 if key=='parents' else 100}
                    if key=='parents': properties[key]['type']=['array','null']
                elif key=='values' and name=='predicate_policy_configure':
                    properties[key]={'type':'object','properties':{'predicates':{'type':'object','maxProperties':100,'propertyNames':{'minLength':1,'maxLength':100},'additionalProperties':{'type':'string','enum':['single','multiple']}}},'required':['predicates'],'additionalProperties':False}
                elif key == 'values' and name == 'promotion_policy_configure':
                    properties[key] = {'type':'object','properties':{'enabled':{'type':'boolean'},'min_confidence':{'type':'number','minimum':0,'maximum':1},'min_independent_sources':{'type':'integer','minimum':1,'maximum':10},'require_structured':{'type':'boolean'}},'required':['enabled','min_confidence','min_independent_sources','require_structured'],'additionalProperties':False}
                elif key == 'values' and name == 'model_configuration_configure':
                    properties[key] = configuration_schema()
                elif key=='values' and name in ('git_repository_configure','gateway_upstream_configure','gateway_upstream_preview'):
                    properties[key]={'type':'object','description':'Exact non-secret upstream name, endpoint, transport, auth, credential_ref and verification_tool.' if name in ('gateway_upstream_configure','gateway_upstream_preview') else 'Exact non-secret repository_label, endpoint, branch, auth, username and credential_ref settings.'}
                elif (name=='extraction_link_correction' and key=='confirm_pause') or (name=='evidence_withdrawal_apply' and key=='confirm_withdraw'):
                    properties[key]={'type':'boolean'}
                elif key == 'values':
                    properties[key] = {'type':'object','properties':{'auto_verify':{'type':'boolean'},'verify_below':{'type':'number','minimum':0,'maximum':1}},'required':['auto_verify','verify_below'],'additionalProperties':False}
                elif key == 'expected_revisions' and name in ('legacy_fact_feedback','legacy_fact_remove','legacy_fact_update'):
                    properties[key] = {'type':'object','minProperties':1,'maxProperties':1000,
                        'propertyNames':{'pattern':'^[0-9a-f-]{36}$'},'additionalProperties':{'type':'integer','minimum':1}}
                elif (key == 'fact_id' and name in ('legacy_fact_feedback','legacy_fact_remove','legacy_fact_update')
                      or key == 'entity_id' and name in ('legacy_entity_get','legacy_entity_retype')):
                    properties[key] = {'type':'integer','minimum':0,'maximum':9223372036854775807}
                elif key=='documents' and name=='profile_import_documents':
                    properties[key]={'type':'array','minItems':1,'maxItems':2,'items':{'type':'object','properties':{'document_id':{'type':'string'},'source_revision':{'type':'integer','minimum':1},'document_revision':{'type':'integer','minimum':1}},'required':['document_id','source_revision','document_revision'],'additionalProperties':False}}
                elif key=='proof' and name in ('skill_git_preview','skill_git_import','skill_git_bind_release'):
                    properties[key]={'type':'object','description':'Bounded exact algorithm, commit_id, path and base64 commit/trees/blob inclusion proof. No repository identity attestation.'}
                elif key=='principal_ids' and name in ('gateway_route_preview','gateway_route_apply'):
                    properties[key]={'type':'array','items':{'type':'string'},'maxItems':100}
                elif key=='decision' and name in ('gateway_call_reconciliation_preview','gateway_call_reconciliation_apply'):
                    properties[key]={'type':'string','enum':['effect_confirmed','effect_absent','unresolved']}
                elif key=='mode' and name in ('gateway_route_preview','gateway_route_apply'):
                    properties[key]={'type':'string','enum':['read','write']}
                elif key=='valid_for' and name=='gateway_call_approval_apply':
                    properties[key]={'type':'integer','minimum':1,'maximum':900}
                elif key=='arguments' and name in ('gateway_verification_request','gateway_call_approval_preview','gateway_call_approval_apply'):
                    properties[key]={'type':'object','description':'Bounded non-secret synthetic verification arguments; never credentials or real memory.' if name=='gateway_verification_request' else 'Exact transient business arguments, up to 128 KiB. Raw values are never stored in approval/audit records.'}
                elif key in {'body'}:
                    properties[key] = {'type':'object', 'description':'Core assertion body; evidence and identities must be verified independently.'}
                elif key=='tags':
                    properties[key]={'type':'array','items':{'type':'string','minLength':1,'maxLength':64},'maxItems':32}
                elif key=='document' and name=='cache_processing_set':
                    properties[key]={'type':'object','description':'Both compress and extract selections, each with exact skill_id and integer revision (zero for builtin).'}
                elif key=='document' and name=='graph_view_set':
                    properties[key]={'type':'object','description':'Version 1 layout with layout, positions, regions and viewport; strictly validated by the server.'}
                elif key in {'report','document'} and name=='migration_quarantine_resolve':
                    properties[key] = {'type':'object','description':'Complete evidence-bound migration review document; core validates exact fields and hashes.'}
                elif key in {'expected_approval_revision','configuration_revision','reviewed_source_revision','expected_fact_revision','source_revision','expected_revision','expected_tags_revision','entity_revision','assertion_revision','expected_assertion_revision','expected_acceptance_revision','expected_review_revision','expected_processing_revision','expected_fencing_token','expected_preset_revision','expected_copy_revision','file_revision','before_revision','expected_model_revision','model_revision','skill_revision','cache_revision','target_revision','entity_revision','expected_attestation_revision'}:
                    properties[key] = {'type':['integer','null'] if param.default is None else 'integer', 'minimum':0 if key in ('expected_acceptance_revision','expected_review_revision','expected_attestation_revision','expected_tags_revision') or param.default == 0 else 1}
                elif key == 'limit':
                    properties[key] = {'type':'integer','minimum':1,'maximum':100}
                elif key in {'total_bytes','part_count','ordinal'}:
                    properties[key] = {'type':'integer','minimum':0 if key=='ordinal' else 1,
                                       'maximum':8388608 if key=='total_bytes' else 256 if key=='part_count' else 255}
                else:
                    properties[key] = {'type':['string','null'] if param.default is None else 'string'}
                if key == 'target_revision' and name == 'skill_restore_draft': properties[key]['minimum'] = 0
                if key == 'expected_revision' and name in ('lexical_policy_configure','resident_policy_configure','context_pins_set','predicate_policy_configure','automation_policy_configure','model_configuration_configure','skill_save_draft','skill_restore_draft','skill_git_import','git_repository_configure','gateway_upstream_configure','gateway_route_apply','gateway_call_reconciliation_apply','plugin_configure','plugin_review_apply','promotion_policy_configure','trilium_connection_configure','graph_tags_set','graph_view_set','scope_maintenance_configure'): properties[key]['minimum'] = 0
                if key=='expected_approval_revision': properties[key]['minimum']=0
                if key in ('skill_revision','expected_processing_revision','expected_model_revision') or key=='expected_revision' and name=='cache_processing_set': properties[key]['minimum'] = 0
                if key == 'expected_revision' and name=='profile_selection_set': properties[key]['minimum']=0
                if key == 'load_order': properties[key]={'type':'integer','minimum':0,'maximum':999}
                if key == 'visibility': properties[key]={'type':'string','enum':['shared','private']}
                if key == 'category' and name=='profile_file_create': properties[key]={'type':'string','enum':['identity','user','other']}
                if key == 'operation_id':
                    properties[key]['description'] = 'Stable request identity. Reuse exactly for retries; never reuse for different input.'
                if key == 'scope_id':
                    properties[key]['description'] = 'Existing authorized scope; server credential ceiling and live grants both apply.'
                if key == 'evidence' and name == 'verification_report': properties[key]['maxItems'] = 98
                if key == 'compression_mode': properties[key]['enum'] = ['extractive','abstractive']
                if key == 'purpose': properties[key]['enum'] = ['extract','compress','verify'] if name=='skill_save_draft' else ['extract','compress']
                if key == 'stage': properties[key]['enum'] = ['verify','adjudicate']
                if key == 'layer': properties[key]['enum'] = ['L2','L3']
                if key == 'action' and name == 'legacy_fact_read': properties[key]['enum']=['search','list','probe','related','reason','contradict']
                if key == 'action' and name == 'legacy_fact_feedback': properties[key]['enum']=['helpful','unhelpful']
                if param.default is inspect.Parameter.empty: required.append(key)
            result.append({'name': name, 'description': description,
                'inputSchema': {'type':'object', 'properties':properties, 'required':required, 'additionalProperties':False}})
        return result

    def call(self, credential, name, arguments):
        if self.legacy_http is not None and credential.digest in self.legacy_http.bindings:
            fail('FORBIDDEN','A legacy HTTP credential is limited to its transport envelope.')
        if not isinstance(name, str) or name not in self.tools or not isinstance(arguments, dict):
            fail('INPUT_INVALID', 'Unknown tool or invalid arguments.')
        method = self.tools[name][0]
        signature = inspect.signature(method)
        if 'session' in arguments or 'principal_id' in arguments:
            fail('INPUT_INVALID', 'Identity is server-controlled.')
        scope = arguments.get('scope_id')
        if not isinstance(scope, str) or scope not in credential.scope_ids:
            fail('NOT_FOUND', 'Scope is unavailable.')
        try: signature.bind(Session(credential.principal_id), **arguments)
        except TypeError: fail('INPUT_INVALID', 'Tool arguments do not match its schema.')
        from .core import request_authority
        permissions=credential.permissions
        if permissions is None and (name.startswith('lexical_') or name in ('gateway_oauth_recovery_check','gateway_oauth_activation_preview','gateway_oauth_activation_apply','gateway_oauth_suspension_preview','gateway_oauth_suspension_apply')):permissions=frozenset({'read','write','accept','work','maintenance','admin'})
        with request_authority(credential.scope_ids,permissions):
            from .read_pool import eligible
            if self.read_pool is not None and eligible(name,arguments):return self.read_pool.call(credential,name,arguments)
            return method(Session(credential.principal_id), **arguments)


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value: raise ValueError('Duplicate JSON field')
        value[key] = item
    return value


def local_server(service, *, port=0):
    """Explicit loopback only; no startup side effects, global config or daemon."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'
        def log_message(self, *_): pass
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def reply(self, status, value):
            data = b'' if value is None else encode(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'close')
            if status == 405: self.send_header('Allow', 'POST')
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        def check_origin(self):
            allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            if len(self.headers.get_all('Host', [])) != 1 or self.headers.get('Host') not in allowed or self.headers.get_all('Origin'):
                fail('FORBIDDEN', 'Request origin is not allowed.')

        def authenticated(self):
            self.check_origin()
            if len(self.headers.get_all('Authorization', [])) != 1:
                fail('UNAUTHENTICATED', 'Authentication required.')
            return service.authenticate(self.headers.get('Authorization'))

        def do_POST(self):
            try:
                credential = self.authenticated()
                if (service.legacy_http is not None and credential.digest in service.legacy_http.bindings
                        and self.path!='/v1/memories'):
                    fail('FORBIDDEN','Legacy transport credentials do not authorize native tools.')
                if self.path not in ('/v1/tools/list', '/v1/tools/call', '/mcp','/v1/memories'):
                    self.reply(404, {'error':'NOT_FOUND'}); return
                lengths = self.headers.get_all('Content-Length', [])
                if len(lengths) != 1 or self.headers.get('Transfer-Encoding') is not None:
                    fail('INPUT_INVALID', 'A bounded request body is required.')
                try: length = int(lengths[0])
                except ValueError: fail('INPUT_INVALID', 'Invalid body size.')
                if not 0 <= length <= 262144:
                    self.reply(413, {'error':'REQUEST_TOO_LARGE'}); return
                if self.headers.get_content_type() != 'application/json':
                    fail('INPUT_INVALID', 'JSON content is required.')
                try:
                    raw = self.rfile.read(length)
                    if len(raw) != length: raise ValueError()
                    data = json.loads(raw, object_pairs_hook=unique_object,
                                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                except (ValueError, UnicodeError):
                    if self.path == '/mcp':
                        from .mcp import error
                        self.reply(400, error(None, -32700, 'Parse error')); return
                    fail('INPUT_INVALID', 'Invalid JSON body.')
                if self.path == '/mcp':
                    from .mcp import VERSIONS, dispatch
                    accepts = {v.split(';')[0].strip() for v in self.headers.get('Accept','').split(',')}
                    if not {'application/json','text/event-stream'} <= accepts:
                        self.reply(406, {'error':'MCP_ACCEPT_REQUIRED'}); return
                    versions = self.headers.get_all('MCP-Protocol-Version', [])
                    if len(versions) > 1 or (versions and versions[0] not in VERSIONS):
                        self.reply(400, {'error':'MCP_VERSION_UNSUPPORTED'}); return
                    result = dispatch(service, credential, data)
                    self.reply(202 if result is None else 200, result)
                    return
                if not isinstance(data, dict): fail('INPUT_INVALID', 'JSON object required.')
                if self.path=='/v1/memories':
                    if service.legacy_http is None:fail('NOT_FOUND','Legacy HTTP is not enabled.')
                    keys=self.headers.get_all('Idempotency-Key',[])
                    if len(keys)>1:fail('INPUT_INVALID','Use exactly one idempotency key.')
                    self.reply(202,service.legacy_http.ingest(credential,data,idempotency_key=keys[0] if keys else None))
                    return
                if self.path == '/v1/tools/list':
                    if data: fail('INPUT_INVALID', 'No listing arguments accepted.')
                    result = {'tools':service.descriptors()}
                else:
                    if set(data) != {'name', 'arguments'}: fail('INPUT_INVALID', 'Invalid call fields.')
                    result = service.call(credential, data['name'], data['arguments'])
                self.reply(200, {'result':result})
            except PlatformError as exc:
                status = 503 if exc.code=='SERVER_BUSY' else 401 if exc.code == 'UNAUTHENTICATED' else 403 if exc.code == 'FORBIDDEN' else 404 if exc.code == 'NOT_FOUND' else 400
                self.reply(status, {'error':exc.code})
            except (TimeoutError, ConnectionError):
                self.close_connection = True
            except Exception:
                self.reply(500, {'error':'INTERNAL_ERROR'})

        def do_GET(self):
            try:
                if self.path=='/health' and service.legacy_http is not None and service.legacy_http.bindings:
                    self.check_origin();self.reply(200,{'status':'ok','scope':'legacy_http_transport_only'});return
                credential=self.authenticated()
                if self.path=='/v1/queue/status':
                    if service.legacy_http is None:fail('NOT_FOUND','Legacy HTTP is not enabled.')
                    self.reply(200,service.legacy_http.status(credential));return
                self.reply(405, {'error':'METHOD_NOT_ALLOWED'})
            except PlatformError as exc:
                self.reply(401 if exc.code == 'UNAUTHENTICATED' else 404 if exc.code=='NOT_FOUND' else 403, {'error':exc.code})
            except (TimeoutError,ConnectionError):self.close_connection=True
            except Exception:self.reply(500,{'error':'INTERNAL_ERROR'})

        do_DELETE = do_GET

    # Bound concurrency for explicit routing/read-pool modes. Default core-only
    # hosts retain their serial admission contract.
    server_class=GatewayHTTPServer if service.gateway_router.enabled or service.read_pool is not None else HTTPServer
    server=server_class(('127.0.0.1', port), Handler);server.read_pool=service.read_pool
    return server



import threading
class GatewayHTTPServer(ThreadingHTTPServer):
    # Drain admitted handlers before callers close their SQLite connections.
    daemon_threads=False
    block_on_close=True
    request_queue_size=16
    def server_close(self):
        try:super().server_close()
        finally:
            pool=getattr(self,'read_pool',None)
            if pool is not None:pool.close()
    def __init__(self,*args,**kwargs):
        self._slots=threading.BoundedSemaphore(16);super().__init__(*args,**kwargs)
    def process_request(self,request,address):
        if not self._slots.acquire(blocking=False):
            body=b'{"error":"SERVER_BUSY"}'
            try:
                request.settimeout(1);request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
            except OSError:pass
            self.shutdown_request(request);return
        try:super().process_request(request,address)
        except BaseException:self._slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self._slots.release()


def _load_private_metadata(path):
    """Read an explicitly supplied private metadata file; never print contents."""
    import os
    from pathlib import Path
    import stat
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(Path(path), flags)
    with os.fdopen(fd, 'r', encoding='utf-8') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid not in (os.getuid(), 0):
            raise ValueError('Credential metadata must be a private owned regular file')
        if info.st_size > 1048576:
            raise ValueError('Credential metadata is too large')
        data = json.load(source, object_pairs_hook=unique_object)
    return data


def load_credentials(path):
    data=_load_private_metadata(path)
    if not isinstance(data, dict) or set(data) != {'credentials'} or not isinstance(data['credentials'], list):
        raise ValueError('Invalid credential document')
    records = []
    for record in data['credentials']:
        if not isinstance(record, dict) or set(record) != {'sha256','principal_id','scope_ids','expires_at'}:
            raise ValueError('Invalid credential record')
        if not isinstance(record['scope_ids'], list): raise ValueError('Invalid credential scope list')
        records.append(Credential(record['sha256'], record['principal_id'], frozenset(record['scope_ids']), record['expires_at']))
    if not records: raise ValueError('At least one explicit credential is required')
    return records


def load_legacy_http_bindings(path):
    data=_load_private_metadata(path)
    if not isinstance(data,dict) or set(data)!={'bindings'} or not isinstance(data['bindings'],list):
        raise ValueError('Invalid legacy HTTP bindings document')
    return data['bindings']


def _serve_until_signal(server):
    """Stop admission on SIGINT/TERM; drain admitted work before closing SQLite.

    BaseServer.shutdown must run outside its serving thread. Signal handlers
    only set a flag: they never acquire locks, interrupt a transaction or close it.
    """
    import signal
    import threading
    stopping=False;finished=threading.Event()
    previous={};verify=server.verify_request
    def request_stop(*_):
        nonlocal stopping
        stopping=True
    def admitted(request,address):
        return not stopping and verify(request,address)
    def shutdown():
        while not stopping:
            if finished.wait(.05):return
        if not finished.is_set():server.shutdown()
    watcher=None
    try:
        for value in (signal.SIGINT,signal.SIGTERM):
            previous[value]=signal.signal(value,request_stop)
        server.verify_request=admitted
        watcher=threading.Thread(target=shutdown,name='seraph-service-stop',daemon=True)
        watcher.start()
        server.serve_forever(poll_interval=.1)
    finally:
        finished.set()
        if watcher is not None and watcher.ident is not None:watcher.join()
        server.verify_request=verify
        for value,handler in previous.items():signal.signal(value,handler)


def main(argv=None):
    import argparse
    from pathlib import Path
    import sys
    from .core import PlatformStore
    parser = argparse.ArgumentParser(description='Explicit loopback-only Seraph tool service; no deployment or background installation.')
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--credentials', required=True, type=Path, help='Private JSON containing token digests, principal IDs, scope ceilings and finite expiry')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--enable-model-network',action='store_true')
    parser.add_argument('--enable-lexical-index',action='store_true',help='Opt in to certified lexical candidates for search/context; unready or unsuitable queries fall back to canonical scans. Does not start maintenance.')
    parser.add_argument('--read-execution-slots',type=int,default=0,help='Optional 1..read-connections concurrent read computations; wait at most 5 seconds before the read snapshot; 0 preserves existing behavior.')
    parser.add_argument('--read-connections',type=int,default=0,help='Explicit 1..10 read-only connections for pure keyword/context reads; 0 keeps the existing serial mode.')
    parser.add_argument('--model-secrets',type=Path)
    parser.add_argument('--enable-trilium-read',action='store_true',help='Allow administrator observation through configured existing Trilium instances; never enables remote writes')
    parser.add_argument('--enable-trilium-write',action='store_true',help='Explicitly permit trusted queued CAS delivery; also requires --enable-trilium-read and a writable connection')
    parser.add_argument('--trilium-secrets',type=Path,help='Private secret-reference map for Trilium observations; not shared implicitly with model credentials')
    parser.add_argument('--legacy-http-bindings',type=Path,help='Optional private explicit credential/scope/import-instance bindings; legacy routes are disabled by default')
    parser.add_argument('--enable-gateway-routing',action='store_true');parser.add_argument('--gateway-secrets',type=Path,help='Existing outbound MCP reference map; no implicit credential fallback')
    parser.add_argument('--gateway-timeout',type=float,default=60);parser.add_argument('--gateway-cleanup-timeout',type=float,default=2)
    from .upstream_runtime import add_host_arguments,open_host_vault
    from .read_host_options import add_arguments,options
    add_host_arguments(parser)
    add_arguments(parser)
    args = parser.parse_args(argv)
    if not 0<=args.read_execution_slots<=args.read_connections<=10:parser.error('Use 0..10 read connections and 0..read-connections execution slots.')
    derived_reads=options(parser,args)
    store = server = vault = None
    try:
        if not args.database.is_file() or args.database.is_symlink() or not 1 <= args.port <= 65535:
            raise ValueError('An existing database and valid local port are required')
        if args.enable_trilium_write and not args.enable_trilium_read:
            raise ValueError('Trilium writes require the explicit read gate')
        if args.enable_trilium_read and args.trilium_secrets is None:
            raise ValueError('Explicit Trilium credential map is required for host observations')
        credentials = load_credentials(args.credentials)
        store = PlatformStore(args.database)
        secrets = {} if args.model_secrets is None else load_secret_map(args.model_secrets)
        transport = ModelTransport(enabled=args.enable_model_network,resolve_secret=lambda ref:secrets.get(ref))
        bindings=None if args.legacy_http_bindings is None else load_legacy_http_bindings(args.legacy_http_bindings)
        trilium_secrets = None if args.trilium_secrets is None else load_secret_map(args.trilium_secrets)
        service = ToolService(store, credentials, model_transport=transport,legacy_http_bindings=bindings,lexical_index_enabled=args.enable_lexical_index,read_connections=args.read_connections,read_execution_slots=args.read_execution_slots,**derived_reads,
            trilium_resolver=None if trilium_secrets is None else lambda ref:trilium_secrets.get(ref),
            trilium_read_enabled=args.enable_trilium_read,trilium_write_enabled=args.enable_trilium_write,gateway_routing_enabled=args.enable_gateway_routing,gateway_resolver=(lambda ref:load_secret_map(args.gateway_secrets).get(ref)) if args.gateway_secrets else None,gateway_timeout=args.gateway_timeout,gateway_cleanup_timeout=args.gateway_cleanup_timeout)
        vault,providers=open_host_vault(service,args,resolve_secret=service.gateway_router._resolver)
        if vault is not None:service.configure_upstream_host(vault,providers)
        # Refuse credentials for nonexistent or disabled principals at startup.
        for credential in credentials: store._principal(Session(credential.principal_id))
        server = local_server(service, port=args.port)
        _serve_until_signal(server)
    except KeyboardInterrupt:
        return 0
    except Exception:
        print('Seraph local service could not start or continue; check private configuration and port availability.', file=sys.stderr)
        return 1
    finally:
        if server is not None: server.server_close()
        if vault is not None:vault.close()
        if store is not None: store.close()


if __name__ == '__main__':
    raise SystemExit(main())
