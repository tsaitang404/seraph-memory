"""Pure endpoint partition validation; not an authorized preview or executor.

The caller must supply a complete, authorized current assertion inventory.
No identity, acceptance, evidence, alias, note or external key is transferred here.
"""
from copy import deepcopy

from .core import fail, revision, text, digest, encode


FIELDS = frozenset(('subject_id', 'object_entity_id'))
MAX_ASSERTIONS = 1000


def exact_id(value, field):
    result = text(value, field)
    if result != value:
        fail('INPUT_INVALID', 'Use exact existing identifiers without surrounding whitespace.')
    return result


def partition_routes(*, source_entity_id, target_entity_ids, assertions, routes, source_component_ids=None, retained_source_endpoints=None):
    """Require an explicit retain/move choice for every source endpoint.

    Assertion records are {assertion_id, revision, body}. Route records are
    {assertion_id, expected_revision, field, target_entity_id}. Retaining an
    endpoint means explicitly selecting its original member ID (or the source
    root). Component membership must come from the caller's complete snapshot.
    The source remains valid; a one-to-many split cannot create one redirect.
    """
    source = exact_id(source_entity_id, 'source_entity_id')
    if source_component_ids is None:
        source_component_ids = [source]
    if type(source_component_ids) is not list or not 1 <= len(source_component_ids) <= 512:
        fail('INPUT_INVALID', 'Supply a complete source component within its member budget.')
    members = [exact_id(item, 'source_component_id') for item in source_component_ids]
    if len(set(members)) != len(members) or source not in members:
        fail('INPUT_INVALID', 'Use distinct component members including the requested source.')
    members = set(members)
    if type(target_entity_ids) is not list or not 1 <= len(target_entity_ids) <= 64:
        fail('INPUT_INVALID', 'Choose from 1 to 64 distinct existing destination entities.')
    targets = [exact_id(item, 'target_entity_id') for item in target_entity_ids]
    if members.intersection(targets) or len(set(targets)) != len(targets):
        fail('INPUT_INVALID', 'Destinations must be distinct from each other and the source.')
    if type(assertions) is not list or len(assertions) > MAX_ASSERTIONS:
        fail('SPLIT_PLAN_LIMIT', 'Supply a complete assertion inventory within the split budget.')
    if type(routes) is not list or len(routes) > 2 * MAX_ASSERTIONS:
        fail('SPLIT_PLAN_LIMIT', 'Supply explicit endpoint choices within the split budget.')
    encode(dict(assertions=assertions, routes=routes))
    retained_source_endpoints = {} if retained_source_endpoints is None else retained_source_endpoints
    if type(retained_source_endpoints) is not dict or len(retained_source_endpoints) > MAX_ASSERTIONS:
        fail('INPUT_INVALID', 'Use bounded native fixed-source endpoint metadata.')
    records, required, fixed_required = {}, set(), set()
    for record in assertions:
        if type(record) is not dict or set(record) != {'assertion_id', 'revision', 'body'}:
            fail('INPUT_INVALID', 'Use exact current assertion inventory records.')
        key = exact_id(record['assertion_id'], 'assertion_id')
        revision(record['revision'])
        if key in records or type(record['body']) is not dict:
            fail('INPUT_INVALID', 'Assertion inventory must contain unique structured records.')
        # Validate finite JSON and the existing command byte bound before copying.
        digest(record['body'])
        endpoints = {(key, field) for field in FIELDS
                     if isinstance(record['body'].get(field), str) and record['body'][field] in members}
        extra = retained_source_endpoints.get(key, {})
        if type(extra) is not dict or set(extra) - FIELDS or any(type(v) is not str or record['body'].get(f) != v for f,v in extra.items()):
            fail('INPUT_INVALID', 'Native fixed-source fields must match the original stored endpoints.')
        fixed_required.update((key,f) for f in extra)
        endpoints.update((key,f) for f in extra)
        if not endpoints:
            fail('INPUT_INVALID', 'Every inventoried assertion must refer to the source component.')
        required.update(endpoints)
        records[key] = record
    if set(retained_source_endpoints) - set(records):
        fail('INPUT_INVALID', 'Do not supply fixed-source metadata for unrelated assertions.')
    choices, reinterpreted = {}, set()
    for route in routes:
        if type(route) is not dict or set(route) - {'reinterpret_fixed'} != {'assertion_id', 'expected_revision', 'field', 'target_entity_id'} or ('reinterpret_fixed' in route and route['reinterpret_fixed'] is not True):
            fail('INPUT_INVALID', 'Use exact endpoint assignment records.')
        key = exact_id(route['assertion_id'], 'assertion_id')
        field = route['field']
        if type(field) is not str or field not in FIELDS or (key, field) not in required:
            fail('INPUT_INVALID', 'Assign only inventoried source endpoints.')
        if (key, field) in choices:
            fail('INPUT_INVALID', 'Each endpoint must have exactly one explicit assignment.')
        expected = revision(route['expected_revision'])
        if expected != records[key]['revision']:
            fail('REVISION_CONFLICT', 'An assertion changed; generate a new complete split plan.')
        destination = exact_id(route['target_entity_id'], 'target_entity_id')
        original = records[key]['body'][field]
        if destination != original and destination != source and destination not in targets:
            fail('INPUT_INVALID', 'Retain the original endpoint or select the source or a listed destination.')
        if 'reinterpret_fixed' in route:
            if (key,field) not in fixed_required or original != destination or destination not in targets:
                fail('INPUT_INVALID', 'Same-literal reinterpretation requires an explicit native fixed source and listed destination.')
            reinterpreted.add((key,field))
        choices[key, field] = destination
    if set(choices) != required:
        fail('SPLIT_ASSIGNMENT_REQUIRED', 'Explicitly retain or move every source endpoint.')
    moved = {destination for (key,field),destination in choices.items() if destination in targets and (destination != records[key]['body'][field] or (key,field) in reinterpreted)}
    if moved != set(targets):
        fail('SPLIT_ASSIGNMENT_REQUIRED', 'Every listed destination must receive an endpoint.')
    changes = []
    for key, record in sorted(records.items()):
        body = deepcopy(record['body'])
        for field in FIELDS:
            if (key, field) in choices:
                body[field] = choices[key, field]
        semantic = sorted(field for aid,field in reinterpreted if aid == key)
        if body != record['body'] or semantic:
            change = dict(assertion_id=key, expected_revision=record['revision'], before_body_digest=digest(record['body']), body=body)
            if semantic: change['semantic_reinterpretation_fields'] = semantic
            changes.append(change)
    return dict(schema='seraph.entity-split-endpoint-partition/1', source_entity_id=source,
                source_component_ids=sorted(members),
                target_entity_ids=sorted(targets), assignments=[
                    dict(assertion_id=key, expected_revision=records[key]['revision'],
                         field=field, target_entity_id=value, **({'reinterpret_fixed':True} if (key,field) in reinterpreted else {}))
                    for (key, field), value in sorted(choices.items())],
                changes=changes, source_redirect_created=False,
                authorization_granted=False, execution_available=False)
