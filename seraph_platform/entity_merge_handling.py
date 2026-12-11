"""Explicit review contracts for merge impacts, never SQL migration authority.

Table names are exact: a newly added table must be reviewed rather than inherit
handling from a name prefix. Historical identity/evidence is never rewritten.
"""
from .core import fail

POLICIES={}
def _register(tables,handling,requirements):
 for table in tables.split():
  if table in POLICIES:raise RuntimeError('Duplicate merge handling contract')
  POLICIES[table]=(handling,tuple(requirements))

_register('entities entity_revisions entity_type_revisions',
 'retain_identity_history',('retain_old_id','append_merge_event','resolve_canonical_id','compensating_undo'))
_register('entity_redirect_revisions entity_redirect_heads',
 'retain_redirect_history',('retain_old_id','revalidate_entire_redirect_chain','prevent_cycles','append_release_for_compensation'))
_register('entity_keys',
 'retain_registration_provenance',('resolve_canonical_id','revalidate_key_uniqueness','compensating_undo'))
_register('assertion_interpretations',
 'retain_fixed_counterpart_meaning',('preserve_immutable_rows','copy_unchanged_counterpart_only','block_fixed_endpoint_reinterpretation',
  'revalidate_reserved_key_owners','checkpoint_native_copies','restore_exact_prior_meaning_during_compensation'))
_register('identity_attestations identity_attestation_heads',
 'retain_identity_proof',('do_not_transfer_verified_status','reassess_canonical_identity'))
_register('assertions assertion_revisions assertion_keys assertion_evidence',
 'append_assertion_revision',('retain_assertion_id_and_history','revalidate_current_revision','revalidate_identity_keys','preserve_evidence','invalidate_derived_state','compensating_undo'))
_register('evidence_contributions evidence_producer_bindings evidence_contribution_withdrawals',
 'retain_original_contribution_history',('preserve_original_actor_and_operation','retain_exact_producer_and_source_version','never_invent_independent_support','respect_original_withdrawal'))
_register('evidence_identity_derivations evidence_identity_roots evidence_identity_seals',
 'retain_verified_evidence_inheritance',('validate_complete_native_registration','flatten_to_original_roots','preserve_unknown_attribution','block_unproven_or_partial_history','bind_compensation_contribution_inventory'))
_register('extraction_claims extraction_review_resolutions extraction_review_events',
 'retain_native_extraction_history',('preserve_original_report_and_source_span','require_exact_native_producer_receipts','retain_every_review_generation','preserve_original_withdrawal','never_transfer_identity_approval','never_replay_completed_extraction','bind_compensation_history_fingerprint'))
_register('trilium_note_selection_revisions',
 'retain_native_note_choice_history',('preserve_every_choice_and_cancellation','require_complete_native_receipt_chain','retain_original_component_and_basis','never_transfer_routing_approval','bind_compensation_history_fingerprint'))
_register('acceptances acceptance_history promotion_records',
 'retain_acceptance_history',('no_implicit_acceptance_transfer','review_accepted_endpoints','append_acceptance_decision'))
_register('import_batches import_items legacy_refs legacy_fact_entity_links trilium_notes trilium_bindings',
 'retain_import_provenance',('retain_original_target','resolve_canonical_id','review_legacy_lookup_consumers'))
_register('migration_decision_events migration_decision_heads migration_review_holds migration_review_resolutions',
 'retain_import_review',('retain_original_target','preserve_quarantine','do_not_transfer_verified_status','revalidate_review_heads','compensating_undo'))
_register('legacy_tool_facts legacy_tool_fact_parts legacy_fact_withdrawals legacy_fact_withdrawal_sources legacy_fact_edits legacy_fact_edit_parts legacy_fact_superseded_sources',
 'retain_legacy_fact_history',('retain_original_integer_id','preserve_withdrawal_and_supersession','do_not_reactivate_old_sources','revalidate_exact_fact_revisions'))
_register('legacy_http_revisions legacy_http_heads',
 'retain_note_transport_history',('retain_original_note_id','preserve_source_revision_and_parent','no_implicit_entity_binding','revalidate_transport_heads'))
_register('knowledge_feedback',
 'retain_revision_feedback',('retain_original_assertion_revision','no_implicit_confidence_transfer','revalidate_feedback_history'))
_register('assertion_vectors',
 'invalidate_derived_projection',('preserve_revision_lineage','schedule_rebuild','never_relabel_old_vector'))
_register('plugin_revisions plugin_heads plugin_runtime_state',
 'retain_audited_plugin_configuration',('preserve_existing_grants_and_configuration','reject_unknown_runtime_keys','preserve_current_worker_progress','revalidate_reference_contract'))
_register('trilium_connection_revisions trilium_connection_heads',
 'retain_sync_configuration',('preserve_existing_endpoint_and_identity','do_not_change_credentials_or_permissions','revalidate_configuration_heads'))
_register('trilium_sync_sources',
 'retain_sync_source_lineage',('preserve_remote_origin','do_not_transfer_verified_status','retain_original_mapping'))
_register('trilium_sync_maps trilium_sync_baselines trilium_sync_plans trilium_sync_html_observations trilium_write_intents trilium_push_attempts trilium_push_observations trilium_adoptions trilium_adoption_attempts trilium_adoption_confirmations trilium_adoption_cancellations',
 'review_external_binding',('retain_note_identity_and_history','review_mapping_collision','fence_existing_remote_write','revalidate_remote_baseline','explicit_rebind_decision'))

_register('trilium_identity_reviews trilium_identity_review_attempts trilium_identity_review_observations trilium_identity_review_confirmations trilium_identity_review_cancellations',
 'retain_settled_identity_review',('preserve_original_ids_and_rich_text','require_native_settlement_receipts','block_unresolved_remote_effects','rederive_current_admission','do_not_transfer_identity_approval','retain_compensation_fingerprint'))

_register('profile_presets profile_preset_revisions profile_files profile_file_revisions profile_selections profile_selection_revisions',
 'retain_profile_configuration',('retain_current_versions_and_selection','never_read_private_content_for_merge','do_not_promote_preferences_to_evidence','preserve_current_state_during_compensation','delivery_requires_separate_reference_review'))

_register('l1_archives memory_caches cache_revisions cache_compressions model_configurations model_configuration_heads',
 'retain_working_memory',('preserve_original_and_archived_sources','preserve_compression_lineage','preserve_current_cache_and_model_configuration','never_relabel_summary_as_evidence','block_recoverable_tasks','derived_context_requires_separate_review'))

_register('context_pin_revisions context_pin_heads resident_summary_requests resident_summary_evidence resident_summaries resident_summary_heads resident_policy_revisions resident_policy_heads',
 'retain_private_derived_context',('preserve_original_accepted_version_references','preserve_private_selection_and_summary_history','revalidate_current_identity_on_read','never_transfer_summary_authority','preserve_later_selection_changes','block_recoverable_summary_jobs'))

_register('skill_revisions skill_heads skill_git_links',
 'retain_local_skill_versions',('preserve_draft_and_published_heads','preserve_pinned_processing_release','preserve_offline_git_provenance','do_not_attest_repository_trust','remote_git_effects_require_separate_review'))


def merge_handling(census):
 """Classify a complete census without implying that any handler exists."""
 if census.get('schema')!='seraph.entity-reference-census/1':
  fail('INPUT_INVALID','Use a declared reference census.')
 rows=[];unknown=[];seen=set()
 for impact in census.get('tables',[]):
  table=impact.get('table');count=impact.get('rows')
  if not isinstance(table,str) or table in seen or type(count) is not int or count<1:
   fail('INPUT_INVALID','Use unique nonempty table impacts.')
  seen.add(table)
  handling,requirements=POLICIES.get(table,('unclassified',('review_reference_contract',)))
  if handling=='unclassified':unknown.append(table)
  rows.append({'table':table,'rows':count,'handling':handling,'requirements':list(requirements),
               'executor_available':False})
 return {'schema':'seraph.entity-merge-handling/1','tables':sorted(rows,key=lambda r:r['table']),
         'unclassified_tables':sorted(unknown),'classification_complete':not unknown,
         'execution_available':False}
