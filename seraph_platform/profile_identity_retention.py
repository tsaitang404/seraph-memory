"""Profile configuration is retained verbatim, never entity-decision evidence.

Only the six native preset/file/selection tables are covered. Delivery, plugin
documents and arbitrary extension columns remain separately reviewed contracts.
Private profile content is not read to decide identity-migration eligibility.
"""
from .core import fail,digest
from .entity_reference_inventory import quoted

PROFILE_COLUMNS={
 'profile_presets':'id scope_id name_key revision',
 'profile_preset_revisions':'preset_id scope_id revision name description reason principal_id operation_id created_at',
 'profile_files':'id scope_id preset_id owner_id path path_key category revision',
 'profile_file_revisions':'file_id scope_id revision content enabled load_order copied_from_json reason principal_id operation_id created_at',
 'profile_selections':'scope_id principal_id preset_id revision',
 'profile_selection_revisions':'scope_id principal_id revision preset_id preset_revision reason operation_id created_at',
}
PROFILE_TABLES=frozenset(PROFILE_COLUMNS)
PROFILE_FKS={
 'profile_presets':{('scopes','scope_id','id')},
 'profile_preset_revisions':{('profile_presets','preset_id','id'),('profile_presets','scope_id','scope_id'),('principals','principal_id','id')},
 'profile_files':{('profile_presets','preset_id','id'),('profile_presets','scope_id','scope_id'),('principals','owner_id','id')},
 'profile_file_revisions':{('profile_files','file_id','id'),('profile_files','scope_id','scope_id'),('principals','principal_id','id')},
 'profile_selections':{('scopes','scope_id','id'),('principals','principal_id','id'),('profile_presets','preset_id','id'),('profile_presets','scope_id','scope_id')},
 'profile_selection_revisions':{('scopes','scope_id','id'),('principals','principal_id','id'),('profile_presets','preset_id','id'),('profile_presets','scope_id','scope_id')},
}


def profile_reference_contract(store):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect profile schema in an authorized snapshot.')
 reasons=[]
 for table,columns in sorted(PROFILE_COLUMNS.items()):
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  foreign=store.db.execute('PRAGMA foreign_key_list('+quoted(table)+')').fetchall()
  edges={(r['table'],r['from'],r['to']) for r in foreign}
  if [row[1] for row in info]!=columns.split() or edges!=PROFILE_FKS[table] or len(foreign)!=len(edges):
   reasons.append('PROFILE_REFERENCE_SCHEMA_UNREVIEWED')
 return dict(schema='seraph.profile-reference-contract/1',supported=not reasons,complete=True,
  policy_fingerprint=digest(dict(columns=PROFILE_COLUMNS,foreign_keys={k:sorted(v) for k,v in PROFILE_FKS.items()})),
  reason_codes=sorted(set(reasons)),private_content_read=False,configuration_rewritten=False,
  knowledge_evidence_created=False,host_files_changed=False)
