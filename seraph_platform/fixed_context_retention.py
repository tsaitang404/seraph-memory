"""Retain caller-private fixed references and derived drafts, not their authority.

Readers must still resolve exact accepted versions and current entity identity.
Eligibility inspects only native schema, never another caller's selections/text.
"""
from .core import fail,digest
from .entity_reference_inventory import quoted

CONTEXT_COLUMNS={
 'context_pin_revisions':'scope_id principal_id revision references_json reason operation_id created_at',
 'context_pin_heads':'scope_id principal_id revision',
 'resident_summary_requests':'job_id request_key scope_id principal_id generation pin_revision snapshot_json snapshot_digest target_chars mode model_revision skill_json created_at',
 'resident_summary_evidence':'job_id scope_id source_id source_revision',
 'resident_summaries':'job_id scope_id principal_id content report_json created_at',
 'resident_summary_heads':'scope_id principal_id job_id',
 'resident_policy_revisions':'scope_id principal_id revision policy_json reason operation_id created_at',
 'resident_policy_heads':'scope_id principal_id revision',
}
CONTEXT_TABLES=frozenset(CONTEXT_COLUMNS)
CONTEXT_FKS={
 'context_pin_revisions':{('scopes','scope_id','id'),('principals','principal_id','id')},
 'context_pin_heads':{('scopes','scope_id','id'),('principals','principal_id','id'),('context_pin_revisions','scope_id','scope_id'),('context_pin_revisions','principal_id','principal_id'),('context_pin_revisions','revision','revision')},
 'resident_summary_requests':{('jobs','job_id','id'),('scopes','scope_id','id'),('principals','principal_id','id'),('context_pin_revisions','scope_id','scope_id'),('context_pin_revisions','principal_id','principal_id'),('context_pin_revisions','pin_revision','revision'),('model_configurations','scope_id','scope_id'),('model_configurations','model_revision','revision')},
 'resident_summary_evidence':{('resident_summary_requests','job_id','job_id'),('resident_summary_requests','scope_id','scope_id'),('source_revisions','source_id','source_id'),('source_revisions','source_revision','revision'),('source_revisions','scope_id','scope_id')},
 'resident_summaries':{('resident_summary_requests','job_id','job_id'),('resident_summary_requests','scope_id','scope_id'),('resident_summary_requests','principal_id','principal_id')},
 'resident_summary_heads':{('scopes','scope_id','id'),('principals','principal_id','id'),('resident_summaries','scope_id','scope_id'),('resident_summaries','principal_id','principal_id'),('resident_summaries','job_id','job_id')},
 'resident_policy_revisions':{('scopes','scope_id','id'),('principals','principal_id','id')},
 'resident_policy_heads':{('scopes','scope_id','id'),('principals','principal_id','id'),('resident_policy_revisions','scope_id','scope_id'),('resident_policy_revisions','principal_id','principal_id'),('resident_policy_revisions','revision','revision')},
}


def fixed_context_contract(store):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect fixed-context schema in an authorized snapshot.')
 reasons=[]
 for table,columns in sorted(CONTEXT_COLUMNS.items()):
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  foreign=store.db.execute('PRAGMA foreign_key_list('+quoted(table)+')').fetchall()
  edges={(r['table'],r['from'],r['to']) for r in foreign}
  expected_count=len(CONTEXT_FKS[table])+(1 if table=='resident_summary_evidence' else 0)
  if [r[1] for r in info]!=columns.split() or edges!=CONTEXT_FKS[table] or len(foreign)!=expected_count:reasons.append('FIXED_CONTEXT_SCHEMA_UNREVIEWED')
 return dict(schema='seraph.fixed-context-reference-contract/1',supported=not reasons,complete=True,
  policy_fingerprint=digest(dict(columns=CONTEXT_COLUMNS,foreign_keys={k:sorted(v) for k,v in CONTEXT_FKS.items()})),
  reason_codes=sorted(set(reasons)),private_selection_read=False,summary_text_read=False,
  references_rewritten=False,summary_accepted_as_knowledge=False,current_identity_required_on_read=True)
