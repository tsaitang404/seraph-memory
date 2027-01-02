"""Reviewed native catalog authority declarations; incomplete coverage is explicit.

Discovery never executes a tool to infer permissions. These declarations do not
replace command authorization; incomplete catalog coverage fails closed.
"""
from dataclasses import dataclass
import inspect
from .core import PlatformError,Session,fail,request_authority
from .agent_skills import ROLES as AGENT_SKILL_ROLES


@dataclass(frozen=True)
class Requirement:
    method: str
    permissions: tuple
    admin: bool = False
    recovery_metadata: bool = False
    guard: str | None = None


REVIEWED={
    **{name: Requirement('seraph_platform.agent_skills.AgentSkills.' + method, rights, admin)
       for name, (method, rights, admin, _) in AGENT_SKILL_ROLES.items()},
    'agent_memory_context': Requirement('seraph_platform.agent_memory.AgentMemory.context', ('read',)),
    'agent_memory_search': Requirement('seraph_platform.agent_memory.AgentMemory.search', ('read',)),
    'agent_memory_save': Requirement('seraph_platform.agent_memory.AgentMemory.save', ('read', 'write')),
    'agent_memory_update': Requirement('seraph_platform.agent_memory.AgentMemory.update', ('read', 'write')),
    'agent_memory_forget_preview': Requirement('seraph_platform.agent_memory.AgentMemory.forget_preview', ('read', 'accept')),
    'agent_memory_forget': Requirement('seraph_platform.agent_memory.AgentMemory.forget', ('read', 'accept')),
    'evidence_source_adjudication_task_request':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.enqueue',('read', 'write', 'accept', 'work'),admin=True),
    'evidence_source_adjudication_task_get':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.get',('read',)),
    'evidence_source_adjudication_task_claim':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.claim',('read', 'write', 'accept', 'work'),admin=True),
    'evidence_source_adjudication_task_context':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.context',('read',)),
    'evidence_source_adjudication_task_heartbeat':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.heartbeat',('read', 'write', 'accept', 'work'),admin=True),
    'evidence_source_adjudication_task_retry':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.retry',('read', 'write', 'accept', 'work'),admin=True),
    'evidence_source_adjudication_task_report':Requirement('seraph_platform.source_adjudication_tasks.SourceAdjudicationTasks.report',('read', 'write', 'accept', 'work'),admin=True),

    'evidence_source_adjudication_withdrawal_preview':Requirement('seraph_platform.source_adjudication_withdrawal.SourceAdjudicationWithdrawal.preview',('read',)),
    'evidence_source_adjudication_withdraw':Requirement('seraph_platform.source_adjudication_withdrawal.SourceAdjudicationWithdrawal.apply',('read','write','accept','work'),admin=True),
    'evidence_source_review_reevaluation_preview':Requirement('seraph_platform.source_review_reevaluation.SourceReviewReevaluation.preview',('read',)),
    'evidence_source_review_reevaluate':Requirement('seraph_platform.source_review_reevaluation.SourceReviewReevaluation.request',('read','write','accept','work'),admin=True),
    'evidence_source_review_history':Requirement('seraph_platform.source_review_history.SourceReviewHistory.list',('read',)),
    'evidence_source_adjudication_compensation_preview':Requirement('seraph_platform.source_adjudication_compensation.SourceAdjudicationCompensation.preview',('read',)),
    'evidence_source_compensation_preview':Requirement('seraph_platform.source_compensation_execution.SourceCompensationExecution.preview',('read','write','accept','work'),admin=True),
    'evidence_source_compensate':Requirement('seraph_platform.source_compensation_execution.SourceCompensationExecution.apply',('read','write','accept','work'),admin=True),
    'evidence_source_compensation_get':Requirement('seraph_platform.source_compensation_execution.SourceCompensationExecution.get',('read',)),
    'evidence_source_adjudication_preview':Requirement('seraph_platform.source_review_adjudication.SourceAdjudication.preview',('read',)),
    'evidence_source_adjudication_get':Requirement('seraph_platform.source_review_adjudication.SourceAdjudication.get',('read',)),
    'evidence_source_adjudicate':Requirement('seraph_platform.source_review_adjudication.SourceAdjudication.decide',('read','write','accept','work'),admin=True),
    'evidence_source_review_heartbeat':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.heartbeat',('read','work')),
    'evidence_source_review_retry':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.retry',('read','work')),
    'evidence_source_review_request':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.enqueue',('read', 'write')),
    'evidence_source_review_current':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.current',('read',)),
    'evidence_source_review_get':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.get',('read',)),
    'evidence_source_review_claim':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.claim',('read', 'work')),
    'evidence_source_review_context':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.context',('read',)),
    'evidence_source_review_report':Requirement('seraph_platform.evidence_source_reviews.EvidenceSourceReviews.report',('read', 'work')),

    'evidence_review_approval_list':Requirement('seraph_platform.evidence_approval_views.EvidenceApprovalViews.list',('read',)),
    'evidence_review_approval_get':Requirement('seraph_platform.evidence_approval_views.EvidenceApprovalViews.get',('read',)),
    'evidence_append_policy_get':Requirement('seraph_platform.evidence_append_policy.EvidenceAppendPolicy.get',('read',)),
    'evidence_append_policy_configure':Requirement('seraph_platform.evidence_append_policy.EvidenceAppendPolicy.configure',('read','write','accept'),admin=True),
    'evidence_append_preview':Requirement('seraph_platform.automatic_evidence_append.AutomaticEvidenceAppend.preview',('read',)),
    'evidence_append_execute':Requirement('seraph_platform.automatic_evidence_append.AutomaticEvidenceAppend.apply',('read','write','accept','work'),admin=True),
    'evidence_review_prepare':Requirement('seraph_platform.evidence_review_commands.EvidenceReviewCommands.prepare',('read',)),
    'evidence_review_approve':Requirement('seraph_platform.evidence_review_commands.EvidenceReviewCommands.approve',('read','write','accept')),
    'evidence_review_apply':Requirement('seraph_platform.coalescence_extension_apply.ExtensionApply.apply',('read','write','accept','work'),admin=True),
    'evidence_review_list':Requirement('seraph_platform.evidence_review_inbox.EvidenceReviewInbox.list',('read',)),
    'evidence_review_get':Requirement('seraph_platform.evidence_review_inbox.EvidenceReviewInbox.get',('read',)),
    'evidence_review_assessment_get':Requirement('seraph_platform.evidence_review_inbox.EvidenceReviewInbox.assessment_get',('read',)),
    'memory_cache_list':Requirement('seraph_platform.cache.MemoryCache.list',('read',)),
    'memory_cache_get':Requirement('seraph_platform.cache.MemoryCache.get',('read',)),
    'cache_evidence_span_get':Requirement('seraph_platform.cache_append_spans.CacheAppendSpans.classify',('read',)),
    'adjustment_task_list':Requirement('seraph_platform.adjustment_views.AdjustmentViews.list',('read',)),
    'adjustment_task_get':Requirement('seraph_platform.adjustment_views.AdjustmentViews.get',('read',)),
    'adjustment_assessment_get':Requirement('seraph_platform.adjustment_stage_views.AdjustmentStageViews.assessment_get',('read',)),
    'adjustment_execution_get':Requirement('seraph_platform.adjustment_stage_views.AdjustmentStageViews.execution_get',('read',)),
    'adjustment_scan_list':Requirement('seraph_platform.adjustment_scan_views.AdjustmentScanViews.list',('read',)),
    'adjustment_scan_report_get':Requirement('seraph_platform.adjustment_scan_views.AdjustmentScanViews.report_get',('read',)),
    'adjustment_scan_get':Requirement('seraph_platform.adjustment_scan_views.AdjustmentScanViews.get',('read',)),
    'adjustment_children_list':Requirement('seraph_platform.adjustment_links.AdjustmentLinks.list',('read',)),
    'adjustment_entity_children_list':Requirement('seraph_platform.adjustment_entity_views.EntityChangeViews.children',('read',)),
    'adjustment_entity_get':Requirement('seraph_platform.adjustment_entity_views.EntityChangeViews.get',('read',)),
    'adjustment_composite_children_list':Requirement('seraph_platform.adjustment_composite_views.AdjustmentCompositeViews.children',('read',)),
    'adjustment_knowledge_children_list':Requirement('seraph_platform.adjustment_knowledge_views.AdjustmentKnowledgeViews.children',('read',)),
    'adjustment_knowledge_get':Requirement('seraph_platform.adjustment_knowledge_views.AdjustmentKnowledgeViews.get',('read',)),
    'adjustment_composite_get':Requirement('seraph_platform.adjustment_composite_views.AdjustmentCompositeViews.get',('read',)),
    'adjustment_knowledge_preview':Requirement('seraph_platform.adjustment_knowledge_api.AdjustmentKnowledgeAPI.preview',('read','work')),
    'adjustment_knowledge_apply':Requirement('seraph_platform.adjustment_knowledge_api.AdjustmentKnowledgeAPI.apply',('read','write','work')),
    'adjustment_composite_preview':Requirement('seraph_platform.adjustment_composite_preparation.AdjustmentCompositePreparation.preview',('read','work')),
    'adjustment_composite_apply':Requirement('seraph_platform.adjustment_composite_execution.AdjustmentCompositeExecution.apply',('read','write','work')),
    'adjustment_entity_preview':Requirement('seraph_platform.adjustment_entity_execution.EntityChangeExecution.preview',('read','work')),
    'adjustment_entity_apply':Requirement('seraph_platform.adjustment_entity_execution.EntityChangeExecution.apply',('read','write','work')),
    'adjustment_execution_preview':Requirement('seraph_platform.adjustment_execution.AdjustmentExecution.preview',('read','work')),
    'adjustment_execution_apply':Requirement('seraph_platform.adjustment_execution.AdjustmentExecution.apply',('read','write','work')),
    'knowledge_lock_get':Requirement('seraph_platform.knowledge_locks.KnowledgeLocks.get',('read',)),
    'knowledge_lock_set':Requirement('seraph_platform.knowledge_locks.KnowledgeLocks.set',('read','write'),admin=True),
    'adjustment_policy_get':Requirement('seraph_platform.adjustment_policy.AdjustmentPolicy.get',('read',)),
    'adjustment_policy_configure':Requirement('seraph_platform.adjustment_policy.AdjustmentPolicy.configure',('read','write'),admin=True),
    'cache_compression_policy_get':Requirement('seraph_platform.compression_policy.CompressionPolicy.get',('read',)),
    'cache_compression_policy_configure':Requirement('seraph_platform.compression_policy.CompressionPolicy.configure',('read','write')),
    'entity_get':Requirement('seraph_platform.core.PlatformStore.get_entity',('read',)),
    'entity_resolve':Requirement('seraph_platform.entity_redirects.EntityRedirects.resolve',('read',)),
    'memory_search':Requirement('seraph_platform.retrieval.Retrieval.search',('read',)),
    'memory_semantic_search':Requirement('seraph_platform.vectors.VectorIndex.search',('read',)),
    'vector_index_status':Requirement('seraph_platform.vector_status.VectorIndexStatus.get',('read',)),
    'memory_hybrid_search':Requirement('seraph_platform.vectors.VectorIndex.hybrid_search',('read',)),
    'model_configuration_get':Requirement('seraph_platform.models.ModelConfiguration.get',('read',)),
    'model_configuration_configure':Requirement('seraph_platform.models.ModelConfiguration.configure',('write',),True),
}


# Explicitly reviewed bindings, not name-prefix permission inference.
REVIEWED.update({
    'memory_cache_create':Requirement('seraph_platform.cache.MemoryCache.create',('read','write')),
    'memory_cache_write':Requirement('seraph_platform.cache.MemoryCache.write',('read','write')),
    'memory_cache_append':Requirement('seraph_platform.cache.MemoryCache.append',('read','write')),
    'memory_cache_configure':Requirement('seraph_platform.cache.MemoryCache.configure',('read','write')),
    'memory_cache_restore':Requirement('seraph_platform.cache.MemoryCache.restore',('read','write')),
    'memory_cache_compress_enqueue':Requirement('seraph_platform.cache.MemoryCache.enqueue_compression',('read','write')),
    'memory_cache_compress_run_one':Requirement('seraph_platform.cache.MemoryCache.run_one',('read','write','work')),
    'profile_preset_list':Requirement('seraph_platform.profiles.Profiles.list',('read',)),
    'profile_preset_get':Requirement('seraph_platform.profiles.Profiles.get',('read',)),
    # A new empty preset needs write; copy_from additionally reads the source.
    'profile_preset_create':Requirement('seraph_platform.profiles.Profiles.create',('write',)),
    'profile_preset_edit':Requirement('seraph_platform.profiles.Profiles.edit',('read','write')),
    'profile_file_create':Requirement('seraph_platform.profiles.Profiles.file_create',('read','write')),
    'profile_import_documents':Requirement('seraph_platform.profiles.Profiles.import_documents',('read','write')),
    'profile_file_get':Requirement('seraph_platform.profiles.Profiles.file_get',('read',)),
    'profile_file_edit':Requirement('seraph_platform.profiles.Profiles.file_edit',('read','write')),
    'profile_file_history':Requirement('seraph_platform.profiles.Profiles.file_history',('read',)),
    'profile_selection_get':Requirement('seraph_platform.profiles.Profiles.selection',('read',)),
    'profile_selection_set':Requirement('seraph_platform.profiles.Profiles.select',('read','write')),
    'profile_context':Requirement('seraph_platform.profiles.Profiles.context',('read',)),
    'cache_workbench_get':Requirement('seraph_platform.processing.CacheProcessing.get',('read',)),
    'cache_workbench_history':Requirement('seraph_platform.processing.CacheProcessing.history',('read',)),
    'cache_workbench_edit':Requirement('seraph_platform.processing.CacheProcessing.edit',('read','write')),
    'cache_workbench_process':Requirement('seraph_platform.processing.CacheProcessing.enqueue',('read','write')),
    'cache_manual_summary':Requirement('seraph_platform.processing.CacheProcessing.manual_summary',('read','write','work')),
    'cache_processing_get':Requirement('seraph_platform.processing.CacheProcessing.bindings_get',('read',)),
    'cache_processing_set':Requirement('seraph_platform.processing.CacheProcessing.bindings_set',('read','write')),
    'skill_history':Requirement('seraph_platform.processing.CacheProcessing.skill_history',('read',)),
    'context_pins_inspect':Requirement('seraph_platform.context_pins.ContextPins.inspect',('read',)),
    'context_pins_get':Requirement('seraph_platform.context_pins.ContextPins.get',('read',)),
    'context_pins_set':Requirement('seraph_platform.context_pins.ContextPins.set',('read','write')),
    'resident_summary_enqueue':Requirement('seraph_platform.resident_summary.ResidentSummary.enqueue',('read','write')),
    'resident_summary_get':Requirement('seraph_platform.resident_summary.ResidentSummary.get',('read',)),
    'resident_policy_get':Requirement('seraph_platform.resident_policy.ResidentPolicy.get',('read',)),
    'resident_policy_configure':Requirement('seraph_platform.resident_policy.ResidentPolicy.configure',('read','write')),
    'memory_context_build':Requirement('seraph_platform.context.MemoryContext.build',('read',)),
})


# L2 review, verification leases and automatic promotion: distinct authorities.
REVIEWED.update({
    'knowledge_review_get':Requirement('seraph_platform.review.KnowledgeReview.get',('read',)),
    'knowledge_feedback':Requirement('seraph_platform.review.KnowledgeReview.feedback',('read','write')),
    'knowledge_assess':Requirement('seraph_platform.review.KnowledgeReview.assess',('read','accept')),
    'verification_summary':Requirement('seraph_platform.verification.Verification.summary',('read',)),
    'verification_list':Requirement('seraph_platform.verification.Verification.list',('read',)),
    'verification_context':Requirement('seraph_platform.verification.Verification.context',('read',)),
    'verification_evidence_status':Requirement('seraph_platform.verification.Verification.evidence_status',('read',)),
    'promotion_cause_get':Requirement('seraph_platform.promotion_cause_views.PromotionCauseViews.get',('read',)),
    'acceptance_eligibility_get':Requirement('seraph_platform.acceptance_eligibility.AcceptanceEligibility.get',('read',)),
    'acceptance_proof_get':Requirement('seraph_platform.acceptance_proof_views.AcceptanceProofViews.get',('read',)),
    'verification_assessment_get':Requirement('seraph_platform.verification_assessment_views.VerificationAssessmentViews.get',('read',)),
    'verification_followup_get':Requirement('seraph_platform.verification_followup_views.VerificationFollowupViews.get',('read',)),
    'verification_report_get':Requirement('seraph_platform.verification_report_views.VerificationReportViews.get',('read',)),
    'verification_get':Requirement('seraph_platform.verification.Verification.get',('read',)),
    # adjudicate jobs / applying an assessment additionally require accept.
    'verification_claim':Requirement('seraph_platform.verification.Verification.claim',('read','work')),
    'verification_heartbeat':Requirement('seraph_platform.verification.Verification.heartbeat',('read','work')),
    'verification_resume':Requirement('seraph_platform.verification_resume.VerificationResume.apply',('read','write','work','accept')),
    'verification_retry':Requirement('seraph_platform.verification.Verification.retry',('read','work')),
    'verification_report':Requirement('seraph_platform.verification.Verification.report',('read','work')),
    'automation_policy_get':Requirement('seraph_platform.automation.AutomationPolicy.get',('read',)),
    'automation_policy_configure':Requirement('seraph_platform.automation.AutomationPolicy.configure',('write',),True),
    'automation_evaluate':Requirement('seraph_platform.automation.AutomationPolicy.evaluate',('read','write')),
    'promotion_policy_get':Requirement('seraph_platform.promotion.Promotion.policy_get',('read',)),
    'promotion_policy_configure':Requirement('seraph_platform.promotion.Promotion.policy_configure',('write',),True),
    'promotion_check':Requirement('seraph_platform.promotion.Promotion.check',('read',)),
    'promotion_dispatch':Requirement('seraph_platform.promotion.Promotion.dispatch',('read','accept','work')),
    'promotion_run_one':Requirement('seraph_platform.promotion.Promotion.run_one',('read','accept','work')),
    'pipeline_dispatch':Requirement('seraph_platform.worker.PipelineWorker.dispatch',('read','write','work')),
    'pipeline_run_once':Requirement('seraph_platform.worker.PipelineWorker.step',('read','write','work')),
    'vector_build':Requirement('seraph_platform.vectors.VectorIndex.build',('read','write')),
    'resident_summary_refresh':Requirement('seraph_platform.resident_summary.ResidentSummary.refresh',('read','write','work')),
})


# Skill authoring/publication, packaged-plugin approval and existing Git paths.
REVIEWED.update({
    'skill_list':Requirement('seraph_platform.skills.SkillRegistry.list',('read',)),
    'skill_get':Requirement('seraph_platform.skills.SkillRegistry.get',('read',)),
    'skill_save_draft':Requirement('seraph_platform.skills.SkillRegistry.save_draft',('read','write')),
    'skill_restore_draft':Requirement('seraph_platform.skills.SkillRegistry.restore_draft',('read','write')),
    'skill_publish':Requirement('seraph_platform.skills.SkillRegistry.publish',('read','write'),True),
    'plugin_list':Requirement('seraph_platform.plugins.PluginRegistry.list',('read',)),
    'plugin_get':Requirement('seraph_platform.plugins.PluginRegistry.get',('read',)),
    'plugin_configuration_history':Requirement('seraph_platform.plugins.PluginRegistry.history',('read',)),
    'plugin_review_preview':Requirement('seraph_platform.plugins.PluginRegistry.review_preview',('read',)),
    'plugin_review_apply':Requirement('seraph_platform.plugins.PluginRegistry.review_apply',('read','admin'),True),
    'plugin_configure':Requirement('seraph_platform.plugins.PluginRegistry.configure',('read','admin'),True),
    'skill_git_export':Requirement('seraph_platform.skill_git.SkillGit.export',('read',)),
    'skill_git_preview':Requirement('seraph_platform.skill_git.SkillGit.preview',('read',)),
    'skill_git_import':Requirement('seraph_platform.skill_git.SkillGit.import_draft',('read','write')),
    'skill_git_bind_release':Requirement('seraph_platform.skill_git.SkillGit.bind_release',('read','write'),True),
    'skill_git_links':Requirement('seraph_platform.skill_git.SkillGit.links',('read',)),
    'git_repository_get':Requirement('seraph_platform.git_repository.GitRepository.get',('read',)),
    'git_repository_configure':Requirement('seraph_platform.git_repository.GitRepository.configure',('read','admin'),True),
    'git_repository_request':Requirement('seraph_platform.git_repository.GitRepository.request',('read','write'),True),
    'git_repository_retry':Requirement('seraph_platform.git_repository.GitRepository.retry',('read','write','work'),True),
    'git_repository_list':Requirement('seraph_platform.git_repository.GitRepository.list',('read',)),
    'git_repository_status':Requirement('seraph_platform.git_repository.GitRepository.status',('read',)),
})


REVIEWED.update({
    'git_publication_request':Requirement('seraph_platform.git_publication.GitPublication.request',('read','write'),True),
    'git_publication_list':Requirement('seraph_platform.git_publication.GitPublication.list',('read',)),
    'git_publication_status':Requirement('seraph_platform.git_publication.GitPublication.status',('read',)),
    'git_publication_preview':Requirement('seraph_platform.git_publication.GitPublication.preview',('read',)),
    'git_publication_approve':Requirement('seraph_platform.git_publication.GitPublication.approve',('read','write'),True),
    'git_publication_observe':Requirement('seraph_platform.git_publication.GitPublication.observe',('read','write'),True),
    'git_publication_prepare_retry':Requirement('seraph_platform.git_publication.GitPublication.prepare_retry',('read','write'),True),
})

# Fundamental knowledge/source/graph commands; L3 endpoint edits add native accept guards.
REVIEWED.update({
    'source_record':Requirement('seraph_platform.service.ToolService._record_source',('write',)),
    'source_get':Requirement('seraph_platform.core.PlatformStore.get_source',('read',)),
    'entity_create':Requirement('seraph_platform.core.PlatformStore.create_entity',('write',)),
    'entity_revise':Requirement('seraph_platform.core.PlatformStore.revise_entity',('read', 'write')),
    'entity_retype':Requirement('seraph_platform.core.PlatformStore.retype_entity',('read', 'write')),
    'assertion_create':Requirement('seraph_platform.core.PlatformStore.create_assertion',('write',)),
    'assertion_get':Requirement('seraph_platform.core.PlatformStore.get_assertion',('read',)),
    'assertion_revise':Requirement('seraph_platform.core.PlatformStore.revise_assertion',('read', 'write')),
    'assertion_accept':Requirement('seraph_platform.core.PlatformStore.accept',('read', 'accept')),
    'graph_entity_edit':Requirement('seraph_platform.knowledge_views.KnowledgeViews.entity_edit',('read', 'write')),
    'entity_source_alias_candidates':Requirement('seraph_platform.source_alias_candidates.SourceAliasCandidates.get',('read',)),
    'entity_aliases_get':Requirement('seraph_platform.entity_aliases.EntityAliases.get',('read',)),
    'entity_aliases_set':Requirement('seraph_platform.entity_aliases.EntityAliases.set',('read','write')),
    'entity_aliases_append':Requirement('seraph_platform.entity_aliases.EntityAliases.append',('read','write')),
    'entity_alias_candidates':Requirement('seraph_platform.entity_aliases.EntityAliases.candidates',('read',)),
    'graph_tags_get':Requirement('seraph_platform.knowledge_views.KnowledgeViews.tags_get',('read',)),
    'graph_tags_append':Requirement('seraph_platform.knowledge_views.KnowledgeViews.tags_append',('read','write')),
    'graph_tags_set':Requirement('seraph_platform.knowledge_views.KnowledgeViews.tags_set',('read', 'write')),
    'graph_view_get':Requirement('seraph_platform.knowledge_views.KnowledgeViews.view_get',('read',)),
    'graph_view_set':Requirement('seraph_platform.knowledge_views.KnowledgeViews.view_set',('read', 'write')),
    'knowledge_list':Requirement('seraph_platform.knowledge_views.KnowledgeViews.list',('read',)),
    'knowledge_detail':Requirement('seraph_platform.knowledge_views.KnowledgeViews.detail',('read',)),
    'knowledge_graph':Requirement('seraph_platform.knowledge_views.KnowledgeViews.graph',('read',)),
    'knowledge_edit':Requirement('seraph_platform.knowledge_views.KnowledgeViews.edit',('read', 'write')),
    'knowledge_promote':Requirement('seraph_platform.knowledge_views.KnowledgeViews.promote',('read', 'accept')),
    'knowledge_conflicts':Requirement('seraph_platform.conflicts.KnowledgeConflicts.find',('read',)),
    'observability_snapshot':Requirement('seraph_platform.service.ToolService._observability_snapshot',('read',)),
    'memory_capabilities':Requirement('seraph_platform.service.ToolService._memory_capabilities',('read',)),
    'entity_identity_lookup':Requirement('seraph_platform.entity_identity.EntityIdentity.lookup',('read',)),
    'entity_identity_get':Requirement('seraph_platform.trust.EvidenceTrust.identity_get',('read',)),
    'entity_identity_attest':Requirement('seraph_platform.trust.EvidenceTrust.identity_attest',('read', 'accept')),
    'source_attestation_get':Requirement('seraph_platform.trust.EvidenceTrust.source_get',('read',)),
    'source_attest':Requirement('seraph_platform.trust.EvidenceTrust.source_attest',('read', 'accept')),
    'source_descendants':Requirement('seraph_platform.source_lineage.SourceLineage.descendants',('maintenance',)),
    'knowledge_withdraw_preview':Requirement('seraph_platform.knowledge_lifecycle.KnowledgeLifecycle.preview',('read', 'accept')),
    'knowledge_withdraw_apply':Requirement('seraph_platform.knowledge_lifecycle.KnowledgeLifecycle.apply',('read', 'accept')),
    'evidence_contributions_get':Requirement('seraph_platform.evidence_contributions.EvidenceContributions.get',('read',)),
})

# Preserved extraction proposals, bounded withdrawal and historical adjudication.
REVIEWED.update({
    'evidence_propagation_apply':Requirement('seraph_platform.evidence_propagation.EvidencePropagation.apply',('read', 'write', 'accept'),True),
    'evidence_propagation_preview':Requirement('seraph_platform.evidence_propagation.EvidencePropagation.preview',('read', 'write', 'accept'),True),
    'evidence_withdrawal_apply':Requirement('seraph_platform.evidence_withdrawals.EvidenceWithdrawals.apply',('read', 'write', 'accept')),
    'evidence_withdrawal_preview':Requirement('seraph_platform.evidence_withdrawals.EvidenceWithdrawals.preview',('read', 'write', 'accept')),
    'extraction_enqueue':Requirement('seraph_platform.extraction.Extraction.enqueue',('read', 'write')),
    'extraction_refresh_dispatch':Requirement('seraph_platform.extraction_refresh.ExtractionRefresh.dispatch_status',('read','write','work')),
    'extraction_refresh_run_one':Requirement('seraph_platform.extraction_refresh.ExtractionRefresh.run_one',('read','write','work')),
    'extraction_refresh_get':Requirement('seraph_platform.extraction_refresh.ExtractionRefresh.status',('read',)),
    'extraction_get':Requirement('seraph_platform.extraction.Extraction.get',('read',)),
    'extraction_link_correction':Requirement('seraph_platform.extraction.Extraction.review_link_correction',('read', 'write', 'accept')),
    'extraction_link_correction_preview':Requirement('seraph_platform.extraction.Extraction.review_link_correction_preview',('read',)),
    'extraction_list':Requirement('seraph_platform.extraction.Extraction.list',('read',)),
    'extraction_review_preview':Requirement('seraph_platform.extraction.Extraction.review_preview',('read',)),
    'extraction_review_reopen':Requirement('seraph_platform.extraction.Extraction.review_reopen',('read', 'write', 'accept')),
    'extraction_review_reopen_preview':Requirement('seraph_platform.extraction.Extraction.review_reopen_preview',('read',)),
    'extraction_review_resolutions':Requirement('seraph_platform.extraction.Extraction.review_resolutions',('read',)),
    'extraction_review_resolve':Requirement('seraph_platform.extraction.Extraction.review_resolve',('read', 'write', 'accept')),
    'extraction_run_one':Requirement('seraph_platform.extraction.Extraction.run_one',('read', 'write', 'work')),
    'historical_acceptance_preview':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.acceptance_preview',('read',)),
    'historical_acceptance_restore':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.restore_acceptance',('read', 'write', 'accept')),
    'historical_review_claim':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.claim',('read', 'work')),
    'historical_review_context':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.context',('read',)),
    'historical_review_get':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.get',('read',)),
    'historical_review_heartbeat':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.heartbeat',('read', 'work')),
    'historical_review_list':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.list',('read',)),
    'historical_review_report':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.report',('read', 'work')),
    'historical_review_request':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.request',('read', 'write', 'accept')),
    'historical_review_resolution_preview':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.resolution_preview',('read',)),
    'historical_review_resolve':Requirement('seraph_platform.historical_reconciliation.HistoricalReconciliation.resolve',('read', 'write', 'accept')),
})

# Reviewed public identity workflows and read-only imported-reference access.
REVIEWED.update({
    'entity_merge_apply':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.apply',('read', 'write', 'accept'),True),
    'entity_merge_compensate':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.compensate',('read', 'write', 'accept'),True),
    'entity_merge_compensation_preview':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.compensation_preview',('read',),True),
    'entity_merge_get':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.get',('read',),True),
    'entity_merge_list':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.list',('read',),True),
    'entity_merge_preview':Requirement('seraph_platform.entity_merge_commands.EntityMergeCommands.preview',('read',),True),
    'entity_source_domain_candidates':Requirement('seraph_platform.entity_identity.EntityIdentity.source_domain_candidates',('read',)),
    'entity_split_alias_apply':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.apply',('read', 'write', 'accept'),True),
    'entity_split_alias_compensate':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.compensate',('read', 'write', 'accept'),True),
    'entity_split_alias_compensation_preview':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.compensation_preview',('read',),True),
    'entity_split_alias_get':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.get',('read',),True),
    'entity_split_alias_list':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.list',('read',),True),
    'entity_split_alias_preview':Requirement('seraph_platform.entity_split_alias_commands.EntitySplitAliasCommands.preview',('read',),True),
    'entity_split_apply':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.apply',('read', 'write', 'accept'),True),
    'entity_split_compensate':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.compensate',('read', 'write', 'accept'),True),
    'entity_split_compensation_preview':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.compensation_preview',('read',),True),
    'entity_split_get':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.get',('read',),True),
    'entity_split_identity_preview':Requirement('seraph_platform.entity_split_identity.SplitIdentityPreview.preview',('read',),True),
    'entity_split_list':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.list',('read',),True),
    'entity_split_preview':Requirement('seraph_platform.entity_split_commands.EntitySplitCommands.preview',('read',),True),
    'legacy_entity_get':Requirement('seraph_platform.legacy_entity_tools.LegacyEntityTools.get',('read',)),
    'legacy_fact_read':Requirement('seraph_platform.legacy_fact_tools.LegacyFactTools.read',('read',)),
    'legacy_resolve':Requirement('seraph_platform.legacy_access.LegacyAccess.resolve',('read',)),
    'migration_quarantine_get':Requirement('seraph_platform.migration_quarantine.MigrationQuarantine.get',('read',)),
    'migration_quarantine_inventory':Requirement('seraph_platform.quarantine_views.QuarantineViews.inventory',('read',),True),
    'migration_quarantine_list':Requirement('seraph_platform.migration_quarantine.MigrationQuarantine.list',('read',)),
    'migration_quarantine_targets':Requirement('seraph_platform.quarantine_views.QuarantineViews.targets',('read',),True),
})

# Configuration/profile delivery and audited Trilium observation/metadata paths.
REVIEWED.update({
    'plugin_document_get':Requirement('seraph_platform.config_sync.ConfigDocuments.get',('read',)),
    'plugin_document_list':Requirement('seraph_platform.config_sync.ConfigDocuments.list',('read',)),
    'plugin_document_resolve':Requirement('seraph_platform.config_sync.ConfigDocuments.resolve',('read', 'write'),True),
    'plugin_document_write':Requirement('seraph_platform.config_sync.ConfigDocuments.write',('read', 'write')),
    'hermes_memory_projection_get':Requirement('seraph_platform.memory_projection.HermesMemoryProjection.get',('read',)),
    'hermes_memory_projection_bind':Requirement('seraph_platform.memory_projection.HermesMemoryProjection.bind',('read', 'write'),True),
    'hermes_instance_config_get':Requirement('seraph_platform.hermes_instances.HermesInstances.config_get',('read',)),
    'hermes_instance_runtime_config':Requirement('seraph_platform.hermes_instances.HermesInstances.runtime_config',('read',)),
    'hermes_instance_config_update':Requirement('seraph_platform.hermes_instances.HermesInstances.config_update',('read', 'write'),True),
    'hermes_instance_migration_preview':Requirement('seraph_platform.service.ToolService._hermes_migration_preview',('read',),True),
    'hermes_instance_migration_apply':Requirement('seraph_platform.service.ToolService._hermes_migration_apply',('read', 'write'),True),
    'hermes_instance_migration_rollback':Requirement('seraph_platform.hermes_migration.HermesInstanceMigration.rollback',('read', 'write'),True),
    'profile_conflict_preview':Requirement('seraph_platform.profile_bindings.ProfileBindings.conflict_preview',('read',)),
    'profile_conflict_resolve':Requirement('seraph_platform.profile_bindings.ProfileBindings.conflict_resolve',('read', 'write'),True),
    'profile_delivery_list':Requirement('seraph_platform.profile_delivery.ProfileDelivery.list',('read',)),
    'profile_delivery_preview':Requirement('seraph_platform.profile_delivery.ProfileDelivery.preview',('read',)),
    'profile_delivery_retry':Requirement('seraph_platform.profile_delivery.ProfileDelivery.retry',('read', 'write', 'work'),True),
    'profile_delivery_stage':Requirement('seraph_platform.profile_delivery.ProfileDelivery.stage',('read', 'write', 'work'),True),
    'profile_delivery_status':Requirement('seraph_platform.profile_delivery.ProfileDelivery.status',('read',)),
    'trilium_adoption_get':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.get',('read',)),
    'trilium_adoption_status':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.status',('read',),True),
    'trilium_connection_configure':Requirement('seraph_platform.trilium_connections.TriliumConnections.configure',('read', 'write'),True),
    'trilium_connection_get':Requirement('seraph_platform.trilium_connections.TriliumConnections.get',('read',)),
    'trilium_entity_snapshot':Requirement('seraph_platform.trilium_mapping.TriliumMapping.snapshot',('read',)),
    'trilium_identity_review_get':Requirement('seraph_platform.trilium_identity_intents.TriliumIdentityIntents.get',('read',),True),
    'trilium_identity_review_list':Requirement('seraph_platform.trilium_identity_intents.TriliumIdentityIntents.list',('read',),True),
    'trilium_identity_review_preview':Requirement('seraph_platform.trilium_identity_review.TriliumIdentityReview.preview',('read',),True),
    'trilium_identity_review_sources':Requirement('seraph_platform.trilium_identity_review.TriliumIdentityReview.sources',('read',),True),
    'trilium_mapping_get':Requirement('seraph_platform.trilium_mapping.TriliumMapping.get',('read',)),
    'trilium_mapping_list':Requirement('seraph_platform.trilium_sync_identity.TriliumSyncIdentity.list',('read',)),
    'trilium_note_inventory':Requirement('seraph_platform.trilium_note_inventory.TriliumNoteInventory.list',('read',),True),
    'trilium_note_selection_get':Requirement('seraph_platform.trilium_note_selection_storage.NoteSelections.get',('read',),True),
    'trilium_push_get':Requirement('seraph_platform.trilium_intents.TriliumWriteIntents.get',('read',)),
    'trilium_push_stage':Requirement('seraph_platform.trilium_intents.TriliumWriteIntents.stage',('read', 'write'),True),
    'trilium_sync_identity_status':Requirement('seraph_platform.trilium_sync_identity.TriliumSyncIdentity.get',('read',)),
    'trilium_sync_pause_get':Requirement('seraph_platform.trilium_sync_pause.TriliumSyncPause.get',('read',),True),
    'trilium_sync_pause_set':Requirement('seraph_platform.trilium_sync_pause.TriliumSyncPause.set',('read', 'write', 'accept'),True),
})

# Explicit Trilium staging/transport actions retain host, intent and CAS gates.
REVIEWED.update({
    'trilium_adoption_cancel':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.cancel',('read', 'write'),True),
    'trilium_adoption_confirm':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.confirm',('read', 'write'),True),
    'trilium_adoption_send':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.send',('read', 'write'),True),
    'trilium_adoption_stage':Requirement('seraph_platform.trilium_adoption.TriliumAdoption.stage',('read', 'write'),True),
    'trilium_identity_review_cancel':Requirement('seraph_platform.trilium_identity_intents.TriliumIdentityIntents.cancel',('read', 'write', 'accept'),True),
    'trilium_identity_review_confirm':Requirement('seraph_platform.trilium_identity_delivery.TriliumIdentityDelivery.confirm',('read', 'write', 'accept'),True),
    'trilium_identity_review_send':Requirement('seraph_platform.trilium_identity_delivery.TriliumIdentityDelivery.send',('read', 'write', 'accept'),True),
    'trilium_identity_review_stage':Requirement('seraph_platform.trilium_identity_intents.TriliumIdentityIntents.stage',('read', 'write', 'accept'),True),
    'trilium_note_bind_observed':Requirement('seraph_platform.trilium_tools.TriliumTools.bind_observed',('read', 'write'),True),
    'trilium_note_observe':Requirement('seraph_platform.trilium_tools.TriliumTools.observe',('read', 'write'),True),
    'trilium_note_selection_cancel':Requirement('seraph_platform.trilium_note_selection_storage.NoteSelections.cancel',('read', 'write', 'accept'),True),
    'trilium_note_selection_select':Requirement('seraph_platform.trilium_note_selection_storage.NoteSelections.select',('read', 'write', 'accept'),True),
    'trilium_pull_apply':Requirement('seraph_platform.trilium_tools.TriliumTools.apply_pull',('read', 'write', 'accept'),True),
    'trilium_push_confirm':Requirement('seraph_platform.trilium_tools.TriliumTools.push_confirm',('read', 'write'),True),
    'trilium_push_enqueue':Requirement('seraph_platform.trilium_push_queue.TriliumPushQueue.enqueue',('read', 'write'),True),
    'trilium_push_reconcile':Requirement('seraph_platform.trilium_tools.TriliumTools.push_reconcile',('read', 'write'),True),
    'trilium_push_run_one':Requirement('seraph_platform.trilium_tools.TriliumTools.push_run_one',('read', 'write', 'work'),True),
})

# Native maintenance/recovery metadata must remain usable behind read barriers.
REVIEWED.update({
    'accepted_get':Requirement('seraph_platform.core.PlatformStore.get_accepted',('read',),admin=False),
    'forgetting_local_stop_apply':Requirement('seraph_platform.forgetting_stop.ForgettingStop.apply',('maintenance',),admin=False),
    'forgetting_recovery_arm':Requirement('seraph_platform.forgetting_catalog.ForgettingCatalog.arm',('maintenance',),admin=False),
    'forgetting_recovery_extend':Requirement('seraph_platform.forgetting_catalog.ForgettingCatalog.extend',('maintenance',),admin=False),
    'forgetting_recovery_status':Requirement('seraph_platform.forgetting_catalog.ForgettingCatalog.status',('maintenance',),admin=False),
    'forgetting_request_cancel':Requirement('seraph_platform.forgetting_requests.ForgettingRequests.cancel',('maintenance',),admin=False),
    'forgetting_request_get':Requirement('seraph_platform.forgetting_requests.ForgettingRequests.get',('maintenance',),admin=False),
    'forgetting_request_list':Requirement('seraph_platform.forgetting_requests.ForgettingRequests.list',('maintenance',),admin=False),
    'forgetting_request_record':Requirement('seraph_platform.forgetting_requests.ForgettingRequests.record',('maintenance',),admin=False),
    'forgetting_stop_catalog_check':Requirement('seraph_platform.forgetting_catalog.ForgettingCatalog.check',('maintenance',),admin=False),
    'forgetting_stop_catalog_export':Requirement('seraph_platform.forgetting_catalog.ForgettingCatalog.export',('maintenance',),admin=False),
    'forgetting_stop_journal_export':Requirement('seraph_platform.forgetting_replay.ForgettingReplay.export',('maintenance',),admin=False),
    'forgetting_stop_replay_apply':Requirement('seraph_platform.forgetting_replay.ForgettingReplay.apply',('maintenance',),admin=False),
    'forgetting_stop_replay_preview':Requirement('seraph_platform.forgetting_replay.ForgettingReplay.preview',('maintenance',),admin=False),
    'note_targets':Requirement('seraph_platform.legacy_access.LegacyAccess.note_targets',('read',),admin=False),
    'predicate_policy_configure':Requirement('seraph_platform.predicate_policy.PredicatePolicy.configure',('write',),admin=True),
    'predicate_policy_get':Requirement('seraph_platform.predicate_policy.PredicatePolicy.get',('read',),admin=False),
    'predicate_policy_history':Requirement('seraph_platform.predicate_policy.PredicatePolicy.history',('read',),admin=False),
    'resident_summary_run_one':Requirement('seraph_platform.resident_summary.ResidentSummary.run_one',('read', 'write', 'work'),admin=False),
    'resident_summary_source_impact':Requirement('seraph_platform.resident_summary.ResidentSummary.source_impact',('maintenance',),admin=False),
    'scope_maintenance_configure':Requirement('seraph_platform.maintenance.ScopeMaintenance.configure',('maintenance',),admin=True),
    'scope_maintenance_get':Requirement('seraph_platform.maintenance.ScopeMaintenance.get',('read',),admin=False,recovery_metadata=True),
    'session_finalize':Requirement('seraph_platform.sessions.SessionSnapshots.finalize',('read', 'write'),admin=False),
    'session_get':Requirement('seraph_platform.sessions.SessionSnapshots.get',('read',),admin=False),
    'session_part':Requirement('seraph_platform.sessions.SessionSnapshots.part',('read',),admin=False),
    'session_stage':Requirement('seraph_platform.sessions.SessionSnapshots.stage',('write',),admin=False),
    'source_forgetting_impact':Requirement('seraph_platform.forgetting.Forgetting.source_impact',('maintenance',),admin=False),
    'source_forgetting_plan_check':Requirement('seraph_platform.forgetting_plan.ForgettingPlans.check',('maintenance',),admin=False),
    'source_forgetting_plan_preview':Requirement('seraph_platform.forgetting_plan.ForgettingPlans.preview',('maintenance',),admin=False),
})

# Global lexical maintenance reuses the native all-scope/anchor authority guard.
REVIEWED.update({
    'legacy_entity_retype':Requirement('seraph_platform.legacy_entity_tools.LegacyEntityTools.retype',('read', 'write'),admin=False),
    'legacy_fact_add':Requirement('seraph_platform.legacy_fact_tools.LegacyFactTools.add',('read', 'write'),admin=False),
    'legacy_fact_feedback':Requirement('seraph_platform.legacy_fact_tools.LegacyFactTools.feedback',('read', 'write'),admin=False),
    'legacy_fact_remove':Requirement('seraph_platform.legacy_fact_tools.LegacyFactTools.remove',('read', 'write'),admin=False),
    'legacy_fact_update':Requirement('seraph_platform.legacy_fact_tools.LegacyFactTools.update',('read', 'write'),admin=False),
    'lexical_maintenance_enqueue':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.enqueue',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_maintenance_inspect':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.inspect',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_maintenance_recover_completed':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.recover_completed',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_maintenance_restart_failed':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.restart_failed',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_maintenance_run_one':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.run_one',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_policy_configure':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.policy_configure',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'lexical_policy_get':Requirement('seraph_platform.lexical_tools.LexicalMaintenanceTools.policy_get',('read', 'write', 'work', 'maintenance'),admin=True,guard='lexical_global'),
    'migration_quarantine_resolve':Requirement('seraph_platform.migration_quarantine.MigrationQuarantine.resolve',('read', 'write'),admin=True),
})

# Gateway caller metadata, privileged administration and original OAuth owner.
REVIEWED.update({
    'gateway_access_get':Requirement('seraph_platform.gateway_routing.GatewayRouting.access',('read',),admin=False),
    'gateway_call_approval_apply':Requirement('seraph_platform.gateway_routing.GatewayRouting.approval_apply',('read', 'write'),admin=True),
    'gateway_call_approval_get':Requirement('seraph_platform.gateway_routing.GatewayRouting.approval_get',('read',),admin=False),
    'gateway_call_approval_preview':Requirement('seraph_platform.gateway_routing.GatewayRouting.approval_preview',('read', 'write'),admin=True),
    'gateway_call_cancel_unissued':Requirement('seraph_platform.gateway_routing.GatewayRouting.cancel_unissued',('read',),admin=False),
    'gateway_call_list':Requirement('seraph_platform.gateway_routing.GatewayRouting.calls',('read',),admin=False),
    'gateway_call_lookup':Requirement('seraph_platform.gateway_routing.GatewayRouting.lookup',('read',),admin=False),
    'gateway_call_reconciliation_apply':Requirement('seraph_platform.gateway_routing.GatewayRouting.reconciliation_apply',('read', 'write'),admin=True),
    'gateway_call_reconciliation_history':Requirement('seraph_platform.gateway_routing.GatewayRouting.reconciliation_history',('read',),admin=False),
    'gateway_call_reconciliation_preview':Requirement('seraph_platform.gateway_routing.GatewayRouting.reconciliation_preview',('read', 'write'),admin=True),
    'gateway_call_recovery_apply':Requirement('seraph_platform.gateway_executors.GatewayRecovery.apply',('read', 'write'),admin=True),
    'gateway_call_recovery_preview':Requirement('seraph_platform.gateway_executors.GatewayRecovery.preview',('read', 'write'),admin=True),
    'gateway_call_status':Requirement('seraph_platform.gateway_routing.GatewayRouting.call_status',('read',),admin=False),
    'gateway_caller_list':Requirement('seraph_platform.gateway_routing.GatewayRouting.callers',('read',),admin=True),
    'gateway_discovery_request':Requirement('seraph_platform.gateway.Gateway.discover',('read', 'write', 'work'),admin=True),
    'gateway_oauth_activation_apply':Requirement('seraph_platform.service.ToolService._oauth_activation_apply',('read', 'write'),admin=True,guard='upstream_owner'),
    'gateway_oauth_activation_preview':Requirement('seraph_platform.service.ToolService._oauth_activation_preview',('read', 'write'),admin=True,guard='upstream_owner'),
    'gateway_oauth_recovery_check':Requirement('seraph_platform.service.ToolService._oauth_recovery_check',('read', 'maintenance'),admin=True,guard='upstream_owner'),
    'gateway_oauth_suspension_apply':Requirement('seraph_platform.service.ToolService._oauth_suspension_apply',('read', 'write'),admin=True,guard='upstream_owner'),
    'gateway_oauth_suspension_preview':Requirement('seraph_platform.service.ToolService._oauth_suspension_preview',('read', 'write'),admin=True,guard='upstream_owner'),
    'gateway_request_list':Requirement('seraph_platform.gateway.Gateway.requests',('read',),admin=False),
    'gateway_request_status':Requirement('seraph_platform.gateway.Gateway.status',('read',),admin=False),
    'gateway_route_apply':Requirement('seraph_platform.gateway_routing.GatewayRouting.apply',('read', 'write'),admin=True),
    'gateway_route_get':Requirement('seraph_platform.gateway_routing.GatewayRouting.policy',('read',),admin=True),
    'gateway_route_list':Requirement('seraph_platform.gateway_routing.GatewayRouting.routes',('read',),admin=True),
    'gateway_route_preview':Requirement('seraph_platform.gateway_routing.GatewayRouting.preview',('write',),admin=True),
    'gateway_tool_list':Requirement('seraph_platform.gateway.Gateway.tools',('read',),admin=False),
    'gateway_upstream_configure':Requirement('seraph_platform.gateway.Gateway.configure',('read', 'write'),admin=True),
    'gateway_upstream_get':Requirement('seraph_platform.gateway.Gateway.get',('read',),admin=False),
    'gateway_upstream_history':Requirement('seraph_platform.gateway.Gateway.history',('read',),admin=False),
    'gateway_upstream_list':Requirement('seraph_platform.gateway.Gateway.list',('read',),admin=False),
    'gateway_upstream_preview':Requirement('seraph_platform.gateway.Gateway.configuration_preview',('read', 'write'),admin=True),
    'gateway_verification_request':Requirement('seraph_platform.gateway.Gateway.verify',('read', 'write', 'work'),admin=True),
})


def method_identity(method):
    target=getattr(method,'__func__',method)
    return target.__module__+'.'+target.__qualname__


def inventory(service,*,include_sources=True):
    """No credential/body inspection, descriptor generation or command execution."""
    reviewed=[];unreviewed=[];mismatched=[]
    for name,(method,_) in sorted(service.tools.items()):
        identity=method_identity(method);rule=REVIEWED.get(name)
        if rule is None:unreviewed.append(dict(name=name,method=identity))
        elif rule.method!=identity:mismatched.append(dict(name=name,expected_method=rule.method,actual_method=identity))
        else:
            target=getattr(method,'__func__',method)
            reviewed.append(dict(name=name,method=identity,permissions=list(rule.permissions),admin=rule.admin,recovery_metadata=rule.recovery_metadata,guard=rule.guard,
                source_file=inspect.getsourcefile(target) if include_sources else None,source_line=inspect.getsourcelines(target)[1] if include_sources else None))
    absent=sorted(set(REVIEWED)-set(service.tools))
    return dict(schema='seraph.native-tool-authority-inventory/1',total=len(service.tools),reviewed=reviewed,
        unreviewed=unreviewed,mismatched=mismatched,absent_declarations=absent,
        complete=not(unreviewed or mismatched or absent),runtime_filter_enabled=True)


def preview(service,credential,*,include_sources=True,scope_id=None):
    """Private local audit, not a replacement tools/list or an admission receipt.

    Tests live permissions on the same scope for every conjunct. Resource/CAS,
    provider and input-dependent gates remain in the actual command path.
    """
    if scope_id is not None and (not isinstance(scope_id,str) or scope_id not in credential.scope_ids):
        fail('NOT_FOUND','Scope is unavailable.')
    scopes=credential.scope_ids if scope_id is None else frozenset({scope_id})
    report=inventory(service,include_sources=include_sources);visible=[];hidden=[]
    with service.store.transaction(read_only=True):
        service._recheck_credential(credential)
        if service.legacy_http is not None and credential.digest in service.legacy_http.bindings:
            fail('FORBIDDEN','Legacy credentials cannot route native tools.')
        with request_authority(credential.scope_ids,credential.permissions):
            for entry in report['reviewed']:
                if not credential.admits_native_tool(entry['name']):
                    hidden.append(entry['name'])
                    continue
                rule=REVIEWED[entry['name']];allowed=False
                for scope in sorted(scopes):
                    try:
                        if rule.admin:service.store._admin(Session(credential.principal_id))
                        for permission in rule.permissions:service.store._authorize(Session(credential.principal_id),scope,permission,recovery_metadata=permission=='read' and rule.recovery_metadata)
                        if rule.guard is not None:
                            if rule.guard=='lexical_global':
                                from .lexical_jobs import LexicalMaintenanceJobs
                                rights=credential.permissions if credential.permissions is not None else frozenset({'read','write','work','accept','maintenance','admin'})
                                with request_authority(credential.scope_ids,rights):
                                    LexicalMaintenanceJobs(service.store)._authorize(Session(credential.principal_id),scope)
                            elif rule.guard=='upstream_owner':
                                host=service.upstream_authorization
                                if host is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Original native OAuth host is not configured.')
                                host.vault._owner(Session(credential.principal_id))
                            else:raise ValueError('Unknown reviewed authority guard')
                    except PlatformError as error:
                        if error.code not in ('NOT_FOUND','FORBIDDEN','INSUFFICIENT_SCOPE','SCOPE_ROLLED_BACK','SCOPE_RECOVERY_REQUIRED','SCOPE_FROZEN','LEXICAL_INDEX_WORKSPACE','LEXICAL_INDEX_SCOPE','LEXICAL_INDEX_ANCHOR','GATEWAY_OAUTH_HOST_REQUIRED'):raise
                    else:allowed=True;break
                (visible if allowed else hidden).append(entry['name'])
    return dict(report,visible_reviewed=visible,hidden_reviewed=hidden,tool_visibility_grants_permission=False)


def require_complete(service):
    report=inventory(service)
    if not report['complete']:fail('TOOL_AUTHORITY_INCOMPLETE','Native catalog authority review is incomplete.')
    return report
