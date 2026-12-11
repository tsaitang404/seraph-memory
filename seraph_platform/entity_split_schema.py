"""Public split preview input schemas; core validation remains authoritative."""


def split_array_schema(field, *, writing=False):
    identifier = {'type': 'string', 'minLength': 1, 'maxLength': 200}
    version = {'type': 'integer', 'minimum': 1}
    properties = {
        'targets': dict(entity_id=identifier, expected_revision=version),
        'routes': dict(assertion_id=identifier, expected_revision=version,
                       field={'type': 'string', 'enum': ['subject_id', 'object_entity_id']},
                       target_entity_id=identifier),
        'support_reviews': dict(assertion_id=identifier, decision_source_id=identifier,
                                decision_source_revision=version),
    }[field]
    required = list(properties)
    if field == 'routes': properties['reinterpret_fixed'] = {'type':'boolean','const':True,'description':'Explicit same-stored-ID reinterpretation of an inventoried separated fixed source into this listed destination. Requires exact endpoint and support reviews; omission retains the original fixed meaning.'}
    return dict(type='array' if field == 'targets' or writing else ['array', 'null'],
                minItems=1 if field == 'targets' or writing else 0,
                maxItems={'targets': 64, 'routes': 2000, 'support_reviews': 1000}[field],
                items=dict(type='object', properties=properties,
                           required=required, additionalProperties=False))


def identity_decisions_schema():
    fields = dict(entity_id={'type':'string','minLength':1,'maxLength':200},
                  expected_entity_revision={'type':'integer','minimum':1},
                  expected_redirect_revision={'type':'integer','minimum':0},
                  expected_keys_fingerprint={'type':'string','pattern':'^[0-9a-f]{64}$'},
                  action={'type':'string','enum':['retain_redirect_edge','release_alias']})
    return dict(type=['array','null'], minItems=1, maxItems=1024,
                items=dict(type='object', properties=fields, required=list(fields), additionalProperties=False))


def knowledge_dispositions_schema():
    fields = dict(assertion_id={'type':'string','minLength':1,'maxLength':200},
                  assertion_revision={'type':'integer','minimum':1},
                  expected_body_fingerprint={'type':'string','pattern':'^[0-9a-f]{64}$'},
                  expected_acceptance_revision={'type':'integer','minimum':0},
                  action={'type':'string','enum':['preserve_current_interpretation','require_reverification']})
    return dict(type=['array','null'], minItems=0, maxItems=1000,
                items=dict(type='object', properties=fields, required=list(fields), additionalProperties=False))
