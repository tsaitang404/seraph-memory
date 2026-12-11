"""Explicit per-assertion reviews; preserve old literal keys, never take ownership."""
from .core import fail,text,revision,encode
from .entity_merge_endpoint_reviews import requirements
from .interpretation_decision import verify_for_preview,_fields
from .privacy import credential_like


def normalize(reviews):
    if reviews is None:return None
    if type(reviews) is not list or len(reviews)>1000:fail('INPUT_INVALID','Use at most 1000 exact endpoint review references.')
    result=[];seen=set()
    for row in reviews:
        if type(row) is not dict or set(row)!={'assertion_id','assertion_revision','source_id','source_revision','fields'}:
            fail('INPUT_INVALID','Use an assertion version, review source version and exact endpoint fields.')
        value=dict(assertion_id=text(row['assertion_id'],'assertion_id'),assertion_revision=revision(row['assertion_revision']),
            source_id=text(row['source_id'],'source_id'),source_revision=revision(row['source_revision']),fields=_fields(row['fields']))
        if value['assertion_id']!=row['assertion_id'] or value['source_id']!=row['source_id']:
            fail('INPUT_INVALID','Use exact existing assertion and source identifiers.')
        key=(value['assertion_id'],value['assertion_revision'])
        if key in seen:fail('INPUT_INVALID','An assertion version may have only one endpoint review.')
        seen.add(key);result.append(value)
    result.sort(key=lambda row:(row['assertion_id'],row['assertion_revision']))
    if len(encode(result).encode())>524288:fail('MERGE_PREVIEW_LIMIT','Endpoint review references exceed the complete input budget.')
    return result


def prepare(store,session,scope,plan,reviews,limit):
    reviews=normalize(reviews)
    if reviews is None:return
    required=requirements(store,session,scope,plan)
    choices={(row['assertion_id'],row['assertion_revision']):row for row in required['items']}
    impacts={(row['assertion_id'],row['revision']):row for row in plan['assertion_revisions'] if row['current']}
    verified=[];used=0
    for row in reviews:
        key=(row['assertion_id'],row['assertion_revision']);choice=choices.get(key)
        if choice is None or row['fields']!=choice['fields']:fail('INTERPRETATION_REVIEW_REQUIRED','Review the exact required current fixed endpoint fields.')
        record=store.get_assertion(session,scope,*key);body={**record['body'],**choice['proposed_endpoints']}
        reference={name:row[name] for name in ('source_id','source_revision','fields')}
        proof=verify_for_preview(store,session,scope,*key,body,reference)
        used+=proof['review_bytes']
        if used>524288:fail('MERGE_PREVIEW_LIMIT','Complete endpoint review documents exceed their shared budget.')
        impact=impacts[key];impact['endpoint_review']=reference;impact['endpoint_review_proof']=proof
        impact['projection_roles']=sorted(set(impact['projection_roles'])|set(row['fields']))
        verified.append(key)
    missing=sorted(set(choices)-set(verified));blockers=set(plan['blockers'])
    if not missing and not required['unavailable']:
        blockers.discard('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED')
        blockers.discard('RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED')
    # Recheck all projected literal/semantic reservations, including reviewed
    # current candidates absent from the old fixed-key projection.
    from .entity_merge_components import projected_key_owners
    from .assertion_identity import identity_owners
    from .assertion_interpretation import AssertionInterpretation
    members={row['entity_id'] for side in ('source','target') for row in plan['identity_components'][side]['members']}
    destination=plan['identity_components']['target']['canonical_id']
    owners,_=projected_key_owners(store,scope,members,destination,limit)
    scheduled={};collisions={tuple(sorted((row['assertion_id'],row['other_assertion_id']))) for row in plan['identity_collisions']}
    api=AssertionInterpretation(store)
    for key,impact in impacts.items():
        if not impact['projection_roles']:continue
        record=store.get_assertion(session,scope,*key);body=dict(record['body'])
        if record.get('content_suppressed') or credential_like(encode(body)):
            blockers.add('SOURCE_USE_BLOCKED' if record.get('content_suppressed') else 'CREDENTIAL_CONTENT');continue
        meaning=api._interpret_in_snapshot(scope,*key)
        for field,endpoint in meaning['endpoints'].items():
            if not endpoint['pinned'] and field not in impact['projection_roles'] and endpoint['interpreted_entity_id']!=record['body'][field]:
                blockers.add('OTHER_ENDPOINT_NORMALIZATION_REVIEW_REQUIRED')
            body[field]=destination if field in impact['projection_roles'] else endpoint['interpreted_entity_id']
        old_subject=meaning['endpoints'].get('subject_id',{}).get('interpreted_entity_id')
        old_object=meaning['endpoints'].get('object_entity_id',{}).get('interpreted_entity_id')
        if body.get('subject_id')==body.get('object_entity_id') and (record['body'].get('subject_id')!=record['body'].get('object_entity_id') or old_subject!=old_object):
            blockers.add('SELF_RELATION_REVIEW_REQUIRED')
        _,identity_key=store._body(scope,body)
        others=set(owners.get(identity_key,set()))|identity_owners(store,scope,body,identity_key)|scheduled.get(identity_key,set())
        for other in others-{key[0]}:collisions.add(tuple(sorted((key[0],other))))
        if len(collisions)>1000:fail('MERGE_PREVIEW_LIMIT','Reviewed key collision inventory exceeds its complete budget.')
        scheduled.setdefault(identity_key,set()).add(key[0])
    if collisions:blockers.add('ASSERTION_IDENTITY_COLLISION')
    plan['identity_collisions']=[dict(assertion_id=a,other_assertion_id=b) for a,b in sorted(collisions)]
    plan['blockers']=sorted(blockers)
    plan['reviewed_endpoint_migration']=dict(schema='seraph.reviewed-merge-endpoints/1',references=reviews,
        verified_versions=[dict(assertion_id=a,assertion_revision=v) for a,v in sorted(verified)],
        missing_versions=[dict(assertion_id=a,assertion_revision=v) for a,v in missing],
        original_literal_keys_preserved=True,fixed_historical_meaning_rewritten=False,acceptance_transferred=False)
