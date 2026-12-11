"""Complete metadata-only review requirements; never source creation or write admission."""
from .core import fail,encode,PlatformError
from .interpretation_decision import template_for_preview


def requirements(store,session,scope,plan):
    store._admin(session);store._authorize(session,scope,'read')
    members={row['entity_id'] for side in ('source','target') for row in plan['identity_components'][side]['members']}
    destination=plan['identity_components']['target']['canonical_id']
    items=[];history=[];unavailable=[];used=0
    def charge(value):
        nonlocal used
        used+=len(encode(value).encode())
        if used>524288:fail('MERGE_PREVIEW_LIMIT','Complete endpoint review requirements exceed their shared metadata budget.')
    for impact in plan['assertion_revisions']:
        fixed=impact['retained_endpoints']
        fields=sorted(field for field,endpoint in fixed.items() if endpoint['interpreted_entity_id'] in members and endpoint['interpreted_entity_id']!=destination)
        if not fields:continue
        identity=dict(assertion_id=impact['assertion_id'],assertion_revision=impact['revision'])
        if not impact['current']:
            row=dict(**identity,accepted=impact['accepted'],action='preserve_historical_meaning');charge(row);history.append(row);continue
        record=store.get_assertion(session,scope,impact['assertion_id'],impact['revision'])
        body=dict(record['body'])
        for field in set(fields)|set(impact['projection_roles']):body[field]=destination
        try:document=template_for_preview(store,session,scope,impact['assertion_id'],impact['revision'],body,fields)
        except PlatformError as error:
            if error.code not in ('SOURCE_USE_BLOCKED','CREDENTIAL_CONTENT','MIGRATION_REVIEW_REQUIRED'):raise
            row=dict(**identity,reason=error.code);charge(row);unavailable.append(row);continue
        item=dict(**identity,fields=fields,proposed_endpoints={field:body[field] for field in ('subject_id','object_entity_id') if field in body},
            review_template=document,independent_verified_source_required=True,review_is_approval=False)
        charge(item)
        items.append(item)
    return dict(schema='seraph.entity-merge-endpoint-reviews/1',complete=True,items=items,historical_preservation=history,
        unavailable=unavailable,metadata_bytes=used,sources_created=False,knowledge_accepted=False,
        fixed_endpoint_migration_authorized=False,execution_available=False)
