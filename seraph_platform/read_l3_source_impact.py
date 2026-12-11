"""Source-only L3 revalidation candidates, never qualified knowledge or a hit.

A changed unaccepted L2 challenger may alter accepted peers' conflict reports.
Expand immutable current/accepted subject heads before selecting L3 candidates.
"""
from dataclasses import dataclass
import sqlite3,sys
from .core import PlatformError,encode
from .read_source_impact import SourceEvidenceDependencies

@dataclass(frozen=True,slots=True)
class L3SourceImpact:
    direct_assertion_ids: tuple
    subject_ids: tuple
    accepted_assertion_ids: tuple
    revision_steps: int
    accounted_bytes: int

    @classmethod
    def between(cls,current,prior,session,*,max_assertions=16384,max_subjects=4096,max_bytes=4*1024*1024):
        if (type(max_assertions) is not int or not 1<=max_assertions<=65536
            or type(max_subjects) is not int or not 1<=max_subjects<=16384
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):
            raise ValueError('Use bounded L3 impact budgets.')
        if type(current) is not SourceEvidenceDependencies or type(prior) is not SourceEvidenceDependencies:return None
        observation=current.observation;store=observation.mutations.version.store;scope=observation.mutations.scope_id
        store._authorize(session,scope,'read',_fresh=True)
        if not observation.mutations.version.active():return None
        impact=current.affected_since(prior,session,max_assertions=max_assertions,max_bytes=max_bytes)
        if impact is None:return None
        direct=impact.assertion_ids
        try:payload=encode(direct)
        except PlatformError:return None
        cost=512+sys.getsizeof(direct)+sum(sys.getsizeof(key)+8 for key in direct)+len(payload.encode())
        if cost>max_bytes:return None
        subjects=[]
        query='''WITH requested AS (SELECT value AS id FROM json_each(?)), heads AS (
          SELECT r.body_json FROM requested q CROSS JOIN assertions a CROSS JOIN assertion_revisions r
           WHERE a.id=q.id AND a.scope_id=? AND r.assertion_id=a.id AND r.scope_id=a.scope_id AND r.revision=a.current_revision
          UNION ALL
          SELECT r.body_json FROM requested q CROSS JOIN acceptances c CROSS JOIN assertion_revisions r
           WHERE c.assertion_id=q.id AND c.scope_id=? AND r.assertion_id=c.assertion_id AND r.scope_id=c.scope_id AND r.revision=c.accepted_revision
        ) SELECT DISTINCT json_extract(body_json,'$.subject_id') AS subject FROM heads
          WHERE subject IS NOT NULL ORDER BY subject LIMIT ?'''
        try:
            cursor=store.db.execute(query,(payload,scope,scope,max_subjects+1))
            try:
                for (subject,) in cursor:
                    if type(subject) is not str or not subject or len(subject.encode())>800 or len(subjects)>=max_subjects:return None
                    cost+=sys.getsizeof(subject)+8
                    if cost>max_bytes:return None
                    subjects.append(subject)
            finally:cursor.close()
            subject_payload=encode(subjects);cost+=len(subject_payload.encode())
            if cost>max_bytes:return None
            # Include directly affected accepted scalar claims with no subject,
            # plus every accepted head sharing either current or historical
            # subject of an affected L2/L3 assertion. No eligibility filter.
            cursor=store.db.execute('''WITH direct AS (SELECT value AS id FROM json_each(?)), subjects AS (SELECT value AS id FROM json_each(?)), candidates AS (
              SELECT c.assertion_id AS id FROM direct d CROSS JOIN acceptances c
               WHERE c.assertion_id=d.id AND c.scope_id=? AND c.status='accepted'
              UNION
              SELECT c.assertion_id AS id FROM subjects s CROSS JOIN assertion_revisions r CROSS JOIN acceptances c
               WHERE r.scope_id=? AND json_extract(r.body_json,'$.subject_id')=s.id
                AND c.assertion_id=r.assertion_id AND c.scope_id=r.scope_id AND c.accepted_revision=r.revision AND c.status='accepted'
            ) SELECT id FROM candidates ORDER BY id LIMIT ?''',(payload,subject_payload,scope,scope,max_assertions+1))
            accepted=[]
            try:
                for (key,) in cursor:
                    if type(key) is not str or not key or len(key.encode())>800 or len(accepted)>=max_assertions:return None
                    cost+=sys.getsizeof(key)+8
                    if cost>max_bytes:return None
                    accepted.append(key)
            finally:cursor.close()
        except (sqlite3.DatabaseError,PlatformError,ValueError,TypeError,UnicodeError):return None
        subjects=tuple(subjects);accepted=tuple(accepted)
        cost+=sys.getsizeof(subjects)+sys.getsizeof(accepted)
        if cost>max_bytes:return None
        return cls(direct,subjects,accepted,impact.revision_steps,cost)
