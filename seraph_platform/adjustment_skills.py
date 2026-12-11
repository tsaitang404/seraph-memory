"""Exact published adjustment Skill snapshots; no head-following or authority grant."""
from .core import digest,fail,PlatformError
from .models import strict_json
from .skills import SkillRegistry,BUILTINS,CONTRACTS


def pinned_current(store,scope,pin):
 """Internal native metadata check; caller supplies its authorized transaction."""
 try:
  if not isinstance(pin,dict) or set(pin)!={'skill_id','revision','release_version','manifest','content_digest'}:return False
  key=pin['skill_id'];rev=pin['revision'];manifest=pin['manifest']
  if not isinstance(key,str) or type(rev) is not int or not 0<=rev<2**63:return False
  if not isinstance(manifest,dict) or set(manifest)!={'purpose','instructions','input_contract','output_contract'}:return False
  if manifest['purpose']!='adjust' or (manifest['input_contract'],manifest['output_contract'])!=CONTRACTS['adjust'] or not isinstance(manifest['instructions'],str) or not manifest['instructions'].strip():return False
  if digest(manifest)!=pin['content_digest']:return False
  if rev==0:return pin['release_version']=='builtin-v1' and key in BUILTINS and manifest==BUILTINS[key]
  row=store.db.execute("SELECT state,release_version,manifest_json,content_digest FROM skill_revisions WHERE scope_id=? AND skill_id=? AND revision=?",(scope,key,rev)).fetchone()
  return bool(row and row['state']=='published' and row['release_version']==pin['release_version'] and row['content_digest']==pin['content_digest'] and strict_json(row['manifest_json'])==manifest)
 except (ValueError,TypeError,KeyError,RecursionError,PlatformError):return False


def resolve(store,session,scope,key='memory.adjust'):
 registry=SkillRegistry(store)
 # A newly supplied builtin name must never mask a pre-existing other-purpose draft.
 latest=registry.get(session,scope,key,published=False)
 if latest['manifest']['purpose']!='adjust':fail('SKILL_INTEGRITY','Existing Skill identity has another purpose; reuse an adjustment Skill without replacing it.')
 pin=registry.pin(session,scope,key)
 if not pinned_current(store,scope,pin):fail('SKILL_INTEGRITY','Adjustment planning requires an exact published adjustment Skill.')
 return pin
