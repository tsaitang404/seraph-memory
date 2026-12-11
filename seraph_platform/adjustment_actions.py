"""Single classification for native adjustment workflow selection, never authority.

A combined patch is one decision. High-impact fields must not be silently dropped
while low-impact additions are committed. Identity proof and permissions remain
in the selected native workflow, not in this pure registry.
"""
from .core import fail

LOW_ENTITY=frozenset({'description','add_tags','add_aliases'})
HIGH_ENTITY=frozenset({'name','type_key','merge_into_id','split_into_ids'})
ENTITY_FIELDS=LOW_ENTITY|HIGH_ENTITY
ASSERTION_FIELDS=frozenset({'kind','text','subject_id','predicate','object_entity_id','object_value','polarity','qualifiers','episode_id','valid_from','valid_until'})


def classify(target_kind,patch):
 if target_kind not in ('entity','assertion') or not isinstance(patch,dict):
  fail('ADJUSTMENT_PROPOSAL_INVALID','Use a native target and a supported field patch.')
 fields=set(patch)
 if fields-(ENTITY_FIELDS if target_kind=='entity' else ASSERTION_FIELDS):
  fail('ADJUSTMENT_PROPOSAL_INVALID','Unknown adjustment fields cannot select a native workflow.')
 if not fields:return dict(impact='none',workflows=())
 if target_kind=='assertion':return dict(impact='high',workflows=('knowledge.revise',))
 if fields&{'merge_into_id','split_into_ids'}:
  if len(fields)!=1:fail('ADJUSTMENT_PROPOSAL_INVALID','Merge and split proposals must remain exclusive whole decisions.')
  return dict(impact='high',workflows=('entity.merge' if 'merge_into_id' in fields else 'entity.split',))
 actions=[]
 if 'name' in fields:actions.append('entity.rename')
 if 'type_key' in fields:actions.append('entity.retype')
 if 'description' in fields:actions.append('entity.describe')
 if 'add_tags' in fields:actions.append('entity.tags_append')
 if 'add_aliases' in fields:actions.append('entity.aliases_append')
 return dict(impact='high' if fields&HIGH_ENTITY else 'low',workflows=tuple(actions))
