"""Private atomic candidate batch; parent identity decisions stay authoritative.

No public tool, identity approval, key transfer, acceptance or confidence change.
The caller supplies reviewed exact bodies and native operation names. All
candidate identities and old evidence are checked before the first write.
"""
from .core import fail,digest,encode,revision,text
from .interpretation_revision import prepare
from .assertion_identity import identity_owners
from .assertion_interpretation import AssertionInterpretation
from .evidence_inheritance import EvidenceInheritance
from .identity_evidence_revision import revise_candidate
from .privacy import credential_like

FIELDS={'assertion_id','expected_revision','body','revision_operation_id','attachment_operation_prefix','registration_operation_id'}


def revise_candidates(store,session,scope,changes,*,reason):
    if not store.db.in_transaction or store._transaction_token is None or store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('IDENTITY_BATCH_CONTEXT','Use the enclosing managed identity write transaction.')
    store._admin(session)
    for permission in ('read','write','accept'):store._authorize(session,scope,permission)
    reason=text(reason,'reason',2000)
    if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in identity reasons.')
    if type(changes) is not list or not 1<=len(changes)<=1000:
        fail('IDENTITY_BATCH_LIMIT','Use a complete batch of 1..1000 candidate revisions.')
    # Own savepoint is necessary even when the caller catches a failed batch
    # and subsequently commits unrelated work in its outer transaction.
    with store.transaction():
        ids=set();operations=set();planned_keys={};prepared=[];body_bytes=0;evidence_units=0;review_bytes=0
        from .trust import EvidenceTrust
        from .migration_quarantine import source_held
        trust=EvidenceTrust(store);inheritance=EvidenceInheritance(store);api=AssertionInterpretation(store)
        principal=store._principal(session)
        for change in changes:
            if type(change) is not dict or set(change)-{'interpretation_from_revision','endpoint_review'}!=FIELDS:fail('INPUT_INVALID','Use exact native batch change fields.')
            change=dict(change)
            if 'interpretation_from_revision' in change:revision(change['interpretation_from_revision'])
            aid=text(change['assertion_id'],'assertion_id');version=revision(change['expected_revision'])
            if aid in ids:fail('INPUT_INVALID','Each assertion may appear only once in a batch.')
            ids.add(aid);old=store.get_assertion(session,scope,aid)
            if old['current_revision']!=version:fail('REVISION_CONFLICT','A batch assertion changed before writing.')
            if old.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot supply batch candidates.')
            target=prepare(store,session,scope,aid,version,change['body'],_restore_revision=change.get('interpretation_from_revision'),_endpoint_review=change.get('endpoint_review'))
            if target.document['endpoint_review'] is not None:
                review_bytes+=target.document['endpoint_review']['review_bytes']
                if review_bytes>8*1024*1024:fail('IDENTITY_BATCH_LIMIT','Complete endpoint decisions exceed the shared batch byte budget.')
            supplied,_=store._body(scope,change['body'])
            if target.body!=supplied:fail('IDENTITY_REVIEW_REQUIRED','Review the normalized endpoint body before batching.')
            strip=lambda body:{k:v for k,v in body.items() if k not in ('subject_id','object_entity_id')}
            if strip(old['body'])!=strip(target.body):
                fail('EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY','Batch inheritance may change only entity endpoints.')
            body_bytes+=len(encode(old['body']).encode())+len(encode(target.body).encode())
            if body_bytes>800000:fail('IDENTITY_BATCH_LIMIT','Complete old/new bodies exceed the shared batch budget.')
            if credential_like(encode(target.body)):fail('CREDENTIAL_CONTENT','Protected knowledge requires separate review.')
            owners=identity_owners(store,scope,target.identity_body,target.key)-{aid}
            owners|=planned_keys.get(target.key,set())-{aid}
            if owners:fail('IDENTITY_AMBIGUOUS','Batch candidate identity collides with reserved or planned knowledge.')
            planned_keys.setdefault(target.key,set()).add(aid)
            plan=inheritance.plan(session,scope,assertion_id=aid,from_revision=version)
            evidence_units+=len(plan['edges'])+sum(len(e['roots']) for e in plan['edges'])
            if evidence_units>10000:fail('IDENTITY_BATCH_LIMIT','Complete evidence ancestry exceeds the shared batch budget.')
            evidence=[dict(source_id=e['source_id'],source_revision=e['source_revision']) for e in plan['edges']]
            if plan['blockers'] or not evidence or evidence!=old['evidence']:
                fail('EVIDENCE_INHERITANCE_INCOMPLETE','Batch candidates need complete active original evidence.')
            for ref in evidence:
                if source_held(store,scope,ref['source_id']):fail('MIGRATION_REVIEW_REQUIRED','Resolve held source evidence first.')
                if trust.lineage(scope,ref['source_id'],ref['source_revision'])['invalid_ancestor']:
                    fail('SOURCE_USE_BLOCKED','Invalid source lineage cannot support batch inheritance.')
            child=text(change['revision_operation_id'],'revision_operation_id')
            registration=text(change['registration_operation_id'],'registration_operation_id')
            prefix=text(change['attachment_operation_prefix'],'attachment_operation_prefix')
            if any(change[field]!=value for field,value in (('revision_operation_id',child),('registration_operation_id',registration),('attachment_operation_prefix',prefix))):
                fail('INPUT_INVALID','Native batch operation names must not contain surrounding whitespace.')
            leaves=[child,registration]+[prefix+digest([child,ref]) for ref in evidence[1:]]
            for leaf in leaves:
                text(leaf,'operation_id')
                if leaf in operations:fail('OPERATION_REUSED','Batch internal operation IDs must be distinct.')
                operations.add(leaf)
                if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                        (principal['workspace_id'],session.principal_id,leaf)).fetchone():
                    fail('EVIDENCE_INHERITANCE_REUSED','Existing native receipts cannot be adopted by a new batch.')
            review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone()
            acceptance=store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone()
            prepared.append(dict(change=change,old=old,body=target.body,identity_key=target.key,evidence=evidence,
                before_meaning=digest(api._interpret_in_snapshot(scope,aid,version)),review=tuple(review) if review else None,
                acceptance=tuple(acceptance) if acceptance else None))
        keys=store.db.execute('''SELECT identity_key,assertion_id FROM assertion_keys WHERE scope_id=?
            AND assertion_id IN (SELECT value FROM json_each(?)) ORDER BY identity_key LIMIT 2049''',(scope,encode(sorted(ids)))).fetchall()
        if len(keys)>2048 or sum(len(r['identity_key'].encode()) for r in keys)>800000:
            fail('IDENTITY_BATCH_LIMIT','Complete original key ownership exceeds the batch budget.')
        results=[]
        for entry in prepared:
            change=entry['change'];old=entry['old']
            result=revise_candidate(store,session,scope,assertion_id=old['assertion_id'],body=entry['body'],evidence=entry['evidence'],
                expected_revision=old['revision'],reason=reason,revision_operation_id=change['revision_operation_id'],
                attachment_operation_prefix=change['attachment_operation_prefix'],registration_operation_id=change['registration_operation_id'],
                _restore_revision=change.get('interpretation_from_revision'),_endpoint_review=change.get('endpoint_review'))
            if result!=dict(assertion_id=old['assertion_id'],revision=old['revision']+1):
                fail('MAPPING_INTEGRITY','Batch revision returned an unexpected identity or version.')
            results.append(result)
        for entry,result in zip(prepared,results):
            aid=result['assertion_id'];current=store.get_assertion(session,scope,aid)
            if current['revision']!=result['revision'] or current['body']!=entry['body'] or current['evidence']!=entry['evidence']:
                fail('REVISION_CONFLICT','Batch output differs from the complete reviewed candidate.')
            meaning=api._interpret_in_snapshot(scope,aid,result['revision']);effective=dict(current['body'])
            for field,value in meaning['endpoints'].items():effective[field]=value['interpreted_entity_id']
            if store._body(scope,effective)[1]!=entry['identity_key'] or digest(api._interpret_in_snapshot(scope,aid,entry['old']['revision']))!=entry['before_meaning']:
                fail('REVISION_CONFLICT','Batch endpoint meaning changed while candidates were written.')
            owner=store.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?',(scope,entry['identity_key'])).fetchone()
            if not owner or owner[0]!=aid:fail('MAPPING_INTEGRITY','The candidate key must belong to its exact assertion.')
            if identity_owners(store,scope,effective,entry['identity_key'])-{aid}:
                fail('IDENTITY_AMBIGUOUS','Batch output identity conflicts with another reserved owner.')
            review=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone()
            acceptance=store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone()
            if (tuple(review) if review else None)!=entry['review'] or (tuple(acceptance) if acceptance else None)!=entry['acceptance']:
                fail('MAPPING_INTEGRITY','Candidate batching must not transfer reviews or acceptance.')
        for key,owner in keys:
            row=store.db.execute('SELECT assertion_id FROM assertion_keys WHERE scope_id=? AND identity_key=?',(scope,key)).fetchone()
            if not row or row[0]!=owner:fail('MAPPING_INTEGRITY','Historical registered key ownership must remain unchanged.')
        return results
