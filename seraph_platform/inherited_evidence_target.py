"""Private exact-revision target for native assertion.create evidence attachment.

Only a live inheritance capture with an already registered adjacent revision
may select a target. Ordinary ingestion continues resolving canonical IDs.
"""
from dataclasses import dataclass
from .core import fail,digest
from .assertion_interpretation import AssertionInterpretation
from .assertion_interpretation_identity import revision_identity
from .assertion_identity import identity_owners


@dataclass(frozen=True)
class InheritedEvidenceTarget:
    frame: object
    assertion_id: str
    version: int
    parent_plan_digest: str
    body_fingerprint: str
    meaning_fingerprint: str

    def binding(self):
        return dict(assertion_id=self.assertion_id,assertion_revision=self.version,
            parent_plan_digest=self.parent_plan_digest,body_fingerprint=self.body_fingerprint,
            meaning_fingerprint=self.meaning_fingerprint)

    def resolve(self,store,session,scope,body,source,source_revision):
        from .evidence_inheritance import _Capture
        frame=self.frame
        if not isinstance(frame,_Capture) or frame.store is not store or frame.session!=session or frame.scope!=scope:
            fail('EVIDENCE_INHERITANCE_CONTEXT','Use the original authorized capture and store.')
        frame.check()
        parent=(self.assertion_id,self.version-1)
        if frame.parents.get(parent)!=self.parent_plan_digest:
            fail('EVIDENCE_INHERITANCE_UNPROVEN','Register the newly revised candidate before attaching evidence.')
        fresh=frame.api._plan(scope,*parent)
        if fresh['plan_digest']!=self.parent_plan_digest or fresh['blockers']:
            fail('REVISION_CONFLICT','Original evidence changed before exact candidate attachment.')
        if not any(e['source_id']==source and e['source_revision']==source_revision for e in fresh['edges']):
            fail('EVIDENCE_INHERITANCE_EDGE_MISMATCH','Attach only an active original evidence edge.')
        old=store.db.execute('SELECT * FROM assertions WHERE id=? AND scope_id=?',(self.assertion_id,scope)).fetchone()
        if not old or old['current_revision']!=self.version:
            fail('REVISION_CONFLICT','The exact inherited candidate is no longer current.')
        api=AssertionInterpretation(store);stored=api._body(scope,self.assertion_id,self.version)
        normalized,_=store._body(scope,body)
        meaning=api._interpret_in_snapshot(scope,self.assertion_id,self.version)
        if digest(stored)!=self.body_fingerprint or digest(normalized)!=self.body_fingerprint or digest(meaning)!=self.meaning_fingerprint:
            fail('REVISION_CONFLICT','Inherited candidate body or endpoint meaning changed.')
        from .source_blocks import assertion_blocked
        if assertion_blocked(store,scope,self.assertion_id,self.version):
            fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot receive inherited evidence.')
        identity,key=revision_identity(store,scope,self.assertion_id,self.version,stored,canonical_unpinned=True)
        if identity_owners(store,scope,identity,key)-{self.assertion_id}:
            fail('IDENTITY_AMBIGUOUS','The inherited identity conflicts with another assertion.')
        return stored,key,old


def attach(frame,plan,result,ref,operation_id):
    frame.check()
    from .evidence_inheritance import _Capture
    if not isinstance(frame,_Capture):fail('EVIDENCE_INHERITANCE_CONTEXT','Use a native inheritance capture.')
    if result!=dict(assertion_id=plan['assertion_id'],revision=plan['from_revision']+1):
        fail('EVIDENCE_INHERITANCE_CONTEXT','Use the adjacent candidate from the original complete plan.')
    api=AssertionInterpretation(frame.store);body=api._body(frame.scope,result['assertion_id'],result['revision'])
    target=InheritedEvidenceTarget(frame,result['assertion_id'],result['revision'],plan['plan_digest'],digest(body),
        digest(api._interpret_in_snapshot(frame.scope,result['assertion_id'],result['revision'])))
    return frame.store._create_assertion(frame.session,frame.scope,body=body,source_id=ref['source_id'],
        source_revision=ref['source_revision'],operation_id=operation_id,_inheritance=target)
