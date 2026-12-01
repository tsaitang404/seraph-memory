"""Exact structural comparisons shared by observations and promotion gates."""
from .core import digest


def context(body):return {key:body.get(key) for key in ('kind','subject_id','predicate','qualifiers','episode_id')}
def target(body):return {key:body.get(key) for key in ('object_entity_id','object_value')}

def conflict_reason(left,right,cardinality):
    if not left.get('subject_id') or not right.get('subject_id') or not left.get('predicate') or not right.get('predicate'):return None
    if digest(context(left))!=digest(context(right)):return None
    same=digest(target(left))==digest(target(right))
    if same and {left.get('polarity'),right.get('polarity')}=={'positive','negative'}:return 'opposite_polarity_same_structured_claim'
    if cardinality=='single' and not same and left.get('polarity')==right.get('polarity')=='positive':return 'different_values_explicit_single_predicate'
    return None
