"""Pure explicit object-shape replacement; no identity or write authority."""
from .core import fail
OBJECT_FIELDS={'object_entity_id':'object_value','object_value':'object_entity_id'}
def can_add_object(fields,field):
 return (field in OBJECT_FIELDS and field not in fields and OBJECT_FIELDS[field] in fields
         and bool(fields.get('subject_id')) and bool(fields.get('predicate')))
def apply(fields,patch):
 if all(field in patch for field in OBJECT_FIELDS):fail('ADJUSTMENT_PROPOSAL_INVALID','Choose exactly one replacement object shape.')
 result={**fields,**patch}
 for field,opposite in OBJECT_FIELDS.items():
  if field in patch:
   if field not in fields and not can_add_object(fields,field):fail('ADJUSTMENT_PROPOSAL_INVALID','Object replacement requires an existing structured target.')
   result.pop(opposite,None)
 return result
