"""Revision-bound edits through immutable imported integer entity identities."""
from .core import fail,text,revision,digest
from .legacy_access import LegacyAccess
from .privacy import credential_like


class LegacyEntityTools:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,instance_id,entity_id):
        instance_id=text(instance_id,'instance_id')
        if type(entity_id) is not int or not 0<=entity_id<=9223372036854775807:
            fail('INPUT_INVALID','Use an exact nonnegative integer entity ID.')
        with self.store.transaction():
            mapping=LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance_id,
                kind='entity',legacy_id=str(entity_id))
            if len(mapping['targets'])!=1 or mapping['targets'][0]['kind']!='entity':
                fail('MAPPING_INTEGRITY','An integer entity must resolve to exactly one existing entity.')
            native=mapping['targets'][0]['id']
            entity=self.store.get_entity(session,scope_id,native)
            result=dict(entity_id=entity_id,native_entity_id=native,entity_revision=entity['current_revision'],
                name=entity['name'],description=entity['description'],entity_type=entity['type_key'],
                identity_only=True,retrieval_approved=False)
            target=mapping['targets'][0]
            if target.get('requires_identity_review'):
                result.update(canonical_entity_id=target['canonical_id'],canonical_entity_revision=target['canonical_revision'],entity_resolution=target['entity_resolution'],requires_identity_review=True,legacy_edit_blocked=True)
            return result

    def retype(self,session,scope_id,*,instance_id,entity_id,entity_type,expected_revision,reason,operation_id):
        instance_id=text(instance_id,'instance_id');entity_type=text(entity_type,'entity_type',100)
        reason=text(reason,'reason',2000);revision(expected_revision)
        if type(entity_id) is not int or not 0<=entity_id<=9223372036854775807:
            fail('INPUT_INVALID','Use an exact nonnegative integer entity ID.')
        if credential_like(entity_type) or credential_like(reason):
            fail('CREDENTIAL_CONTENT','Do not put credentials in entity types or correction reasons.')
        payload=dict(instance_id=instance_id,entity_id=entity_id,entity_type=entity_type,
            expected_revision=expected_revision,reason=reason)
        def apply():
            entity=self.get(session,scope_id,instance_id=instance_id,entity_id=entity_id)
            if entity.get('legacy_edit_blocked'):fail('CANONICAL_IDENTITY_REVIEW_REQUIRED','Legacy entity redirects; review the canonical identity before editing.')
            result=self.store.retype_entity(session,scope_id,entity['native_entity_id'],type_key=entity_type,
                expected_revision=expected_revision,reason=reason,
                operation_id='legacy-entity-retype:'+digest(operation_id))
            return dict(entity_id=entity_id,native_entity_id=entity['native_entity_id'],updated=True,
                changed=result['changed'],entity_revision=result['revision'],fresh_read_required=True)
        return self.store._command(session,scope_id,'write',operation_id,'legacy.entity_retype',payload,apply)
