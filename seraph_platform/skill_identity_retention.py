"""Keep local Skill revisions and offline Git provenance independent of entities.

Remote fetch/publication approvals, attempts and observations are not admitted.
This schema-only gate reads no instructions or repository/credential metadata.
"""
from .core import fail,digest
from .entity_reference_inventory import quoted

SKILL_COLUMNS={
 'skill_revisions':'scope_id skill_id revision state release_version manifest_json content_digest source_revision principal_id operation_id reason created_at',
 'skill_heads':'scope_id skill_id revision published_revision',
 'skill_git_links':'id scope_id skill_id skill_revision repository_label algorithm commit_id path blob_id proof_digest direction principal_id reason created_at',
}
SKILL_TABLES=frozenset(SKILL_COLUMNS)
REMOTE_BRIDGES={'skill_git_link_observations':'link_id observation_job_id','skill_git_publication_links':'link_id publication_id'}
SKILL_FKS={
 'skill_revisions':{('scopes','scope_id','id'),('principals','principal_id','id'),('skill_revisions','scope_id','scope_id'),('skill_revisions','skill_id','skill_id'),('skill_revisions','source_revision','revision')},
 'skill_heads':{('skill_revisions','scope_id','scope_id'),('skill_revisions','skill_id','skill_id'),('skill_revisions','revision','revision'),('skill_revisions','published_revision','revision')},
 'skill_git_links':{('scopes','scope_id','id'),('principals','principal_id','id'),('skill_revisions','scope_id','scope_id'),('skill_revisions','skill_id','skill_id'),('skill_revisions','skill_revision','revision')},
}


def skill_reference_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect Skill schema in an authorized snapshot.')
 reasons=[]
 for table,columns in sorted(SKILL_COLUMNS.items()):
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  foreign=store.db.execute('PRAGMA foreign_key_list('+quoted(table)+')').fetchall()
  edges={(r['table'],r['from'],r['to']) for r in foreign}
  expected_count=len(SKILL_FKS[table])+(2 if table=='skill_heads' else 0)
  if [r[1] for r in info]!=columns.split() or edges!=SKILL_FKS[table] or len(foreign)!=expected_count:reasons.append('SKILL_REFERENCE_SCHEMA_UNREVIEWED')
 for table,columns in REMOTE_BRIDGES.items():
  info=store.db.execute('PRAGMA table_info('+quoted(table)+')').fetchall()
  if [r[1] for r in info]!=columns.split():reasons.append('SKILL_REFERENCE_SCHEMA_UNREVIEWED');continue
  if store.db.execute('SELECT 1 FROM '+quoted(table)+' b JOIN skill_git_links l ON l.id=b.link_id WHERE l.scope_id=? LIMIT 1',(scope,)).fetchone():
   reasons.append('REMOTE_GIT_BINDING_REVIEW_REQUIRED')
 return dict(schema='seraph.skill-reference-contract/1',supported=not reasons,complete=True,
  policy_fingerprint=digest(dict(columns=SKILL_COLUMNS,foreign_keys={k:sorted(v) for k,v in SKILL_FKS.items()},remote_bridges=REMOTE_BRIDGES)),
  reason_codes=sorted(set(reasons)),instructions_read=False,skill_versions_rewritten=False,
  pinned_releases_rebound=False,repository_trust_changed=False,remote_git_operation_performed=False)
