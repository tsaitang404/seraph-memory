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


class _FixedLeftConflict:
    """Pure signatures for one immutable left claim in one comparison loop.

    No authority, eligibility, source, policy or right-hand result is cached.
    Hashes remain lazy so missing fields and nonmatching contexts retain the
    original JSON validation order. Never retain this beyond the local loop.
    """
    __slots__=('left','cardinality','context_hash','target_hash','_shared')

    def __init__(self,left,cardinality,*,_hashes=None):
        self.left=left;self.cardinality=cardinality
        self._shared=_hashes
        self.context_hash=None;self.target_hash=None

    def compare(self,right,*,_hashes=None):
        left=self.left
        if not left.get('subject_id') or not right.get('subject_id') or not left.get('predicate') or not right.get('predicate'):return None
        if self.context_hash is None:
            self.context_hash=digest(context(left)) if self._shared is None else self._hash(left,0,self._shared)
        if self.context_hash!=(digest(context(right)) if _hashes is None else self._hash(right,0,_hashes)):return None
        if self.target_hash is None:self.target_hash=digest(target(left)) if self._shared is None else self._hash(left,1,self._shared)
        same=self.target_hash==(digest(target(right)) if _hashes is None else self._hash(right,1,_hashes))
        if same and {left.get('polarity'),right.get('polarity')}=={'positive','negative'}:return 'opposite_polarity_same_structured_claim'
        if self.cardinality=='single' and not same and left.get('polarity')==right.get('polarity')=='positive':return 'different_values_explicit_single_predicate'
        return None

    @staticmethod
    def _hash(body,part,shared):
        if shared is not None and shared[part] is not None:return shared[part]
        value=digest(context(body) if part==0 else target(body))
        if shared is not None:shared[part]=value
        return value
