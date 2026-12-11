"""Shared closed scope gate for preview and private identity mutations."""
from .core import fail,digest
from .entity_reference_inventory import quoted


def scope_reference_contract(store,scope,*,plugin=None,reviews=None,extraction=None,choices=None,_executor=None):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect scope references in an authorized snapshot.')
 from .entity_merge_core import SAFE_SCOPE_TABLES
 from .promotion_policy_retention import TABLES as POLICY_TABLES,inspect as policy_retention
 policies=policy_retention(store,scope)
 from .plugin_identity_retention import plugin_reference_contract
 from .trilium_review_retention import review_reference_contract
 from .profile_identity_retention import profile_reference_contract
 from .working_memory_retention import working_reference_contract
 from .fixed_context_retention import fixed_context_contract
 from .skill_identity_retention import skill_reference_contract
 from .evidence_identity_retention import evidence_identity_contract
 from .extraction_identity_retention import extraction_reference_contract
 from .note_selection_retention import note_selection_contract
 from .interpretation_retention import interpretation_reference_contract
 tables=store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 513").fetchall()
 if len(tables)>512:fail('MERGE_PREVIEW_LIMIT','Scope schema exceeds its complete table budget.')
 unknown=[]
 for row in tables:
  table=row[0]
  if table in POLICY_TABLES:
   if not policies['supported']:unknown.append(table)
   continue
  if table in SAFE_SCOPE_TABLES:continue
  if any(column[1]=='scope_id' for column in store.db.execute('PRAGMA table_info('+quoted(table)+')')):
   if store.db.execute('SELECT 1 FROM '+quoted(table)+' WHERE scope_id=? LIMIT 1',(scope,)).fetchone():unknown.append(table)
 states=[row[0] for row in store.db.execute("SELECT DISTINCT state FROM jobs WHERE scope_id=? AND state IN ('queued','running','retry_wait','failed') ORDER BY state",(scope,))]
 plugin=plugin_reference_contract(store,scope) if plugin is None else plugin
 reviews=review_reference_contract(store,scope) if reviews is None else reviews
 profiles=profile_reference_contract(store)
 working=working_reference_contract(store)
 fixed=fixed_context_contract(store)
 skills=skill_reference_contract(store,scope)
 evidence=evidence_identity_contract(store,scope)
 extraction=extraction_reference_contract(store,scope) if extraction is None else extraction
 choices=note_selection_contract(store,scope) if choices is None else choices
 interpretations=interpretation_reference_contract(store,scope)
 reasons=[]
 if _executor is not None:
  from .identity_task_census import verify_executor_guard
  verify_executor_guard(_executor,store,scope)
 elif states:reasons.append('RECOVERABLE_TASKS_REQUIRE_REVIEW')
 if unknown:reasons.append('SCOPED_DATA_CONTRACT_UNREVIEWED')
 if not plugin['supported']:reasons.append('PLUGIN_REFERENCE_REVIEW_REQUIRED')
 if not reviews['supported']:reasons.append('IDENTITY_REVIEW_RETENTION_REQUIRED')
 if not profiles['supported']:reasons.append('PROFILE_REFERENCE_REVIEW_REQUIRED')
 if not working['supported']:reasons.append('WORKING_REFERENCE_REVIEW_REQUIRED')
 if not fixed['supported']:reasons.append('FIXED_CONTEXT_REFERENCE_REVIEW_REQUIRED')
 if not skills['supported']:reasons.append('SKILL_REFERENCE_REVIEW_REQUIRED')
 if not evidence['supported']:reasons.append('EVIDENCE_IDENTITY_RETENTION_REQUIRED')
 if not extraction['supported']:reasons.append('EXTRACTION_HISTORY_RETENTION_REQUIRED')
 if not choices['supported']:reasons.append('NOTE_SELECTION_RETENTION_REQUIRED')
 # Scope-wide immutable preservation is distinct from migrating affected pins.
 # The affected-reference catalogue and writer whitelist still reject those.
 if not interpretations['retention_supported']:reasons.append('INTERPRETATION_REFERENCE_REVIEW_REQUIRED')
 return dict(schema='seraph.scope-reference-contract/1',complete=True,supported=not reasons,
  policy_fingerprint=digest(sorted(SAFE_SCOPE_TABLES)) if policies['supported'] and not policies['present'] else digest(dict(safe_tables=sorted(SAFE_SCOPE_TABLES),promotion_policy_retention=policies['fingerprint'])),inspected_tables=len(tables),
  unreviewed_tables=unknown,recoverable_task_states=states,reason_codes=sorted(reasons),
  plugin_reference_contract=plugin,review_reference_contract=reviews,profile_reference_contract=profiles,working_reference_contract=working,fixed_context_reference_contract=fixed,skill_reference_contract=skills,evidence_identity_contract=evidence,extraction_reference_contract=extraction,note_selection_contract=choices,interpretation_reference_contract=interpretations,scope_data_changed=False)
