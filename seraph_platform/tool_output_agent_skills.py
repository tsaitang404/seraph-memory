"""Agent skill input and result contracts shared by native HTTP and MCP."""

from .agent_skills import FEEDBACK, MAX_ATTACHMENTS, MAX_ATTACHMENT_BYTES, NAME, OUTCOMES, OUTCOME_ID, ROLES

STRING = {'type': 'string'}
ID = {'type': 'string', 'minLength': 1}
NAME_SCHEMA = {'type': 'string', 'maxLength': 64, 'pattern': '^' + NAME + '$'}
SHA = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
REV = {'type': 'integer', 'minimum': 1}
NULL = {'type': 'null'}
STATE = {'type': 'string', 'enum': ['pending', 'approve', 'reject']}
DECISION = {'type': 'string', 'enum': ['approve', 'reject']}
KIND = {'type': 'string', 'enum': list(FEEDBACK)}
OUTCOME = {'type': 'string', 'enum': list(OUTCOMES)}


def nullable(schema):
    return {'anyOf': [schema, NULL]}


def files_schema(obj):
    return {'type': 'array', 'maxItems': MAX_ATTACHMENTS, 'items': obj({
        'path': {'type': 'string', 'maxLength': 240},
        'content': {'type': 'string', 'maxLength': MAX_ATTACHMENT_BYTES},
    })}


def input_property(name, key):
    if name not in ROLES:
        return None
    if key == 'name':
        return NAME_SCHEMA if name != 'get_skill' else {'type': 'string', 'maxLength': 64,
            'description': 'Exact skill name. Omit name and file for the catalog.'}
    if key == 'file':
        return {'type': 'string', 'maxLength': 240, 'description': 'Exact bundle-relative file. Default SKILL.md.'}
    if key == 'attachments':
        return nullable(files_schema(lambda values: {'type': 'object', 'properties': values,
                                                     'required': list(values), 'additionalProperties': False}))
    if key in ('target_revision', 'before_revision'):
        return nullable(REV)
    if key in ('skill_revision', 'expected_revision', 'expected_document_revision', 'expected_source_revision'):
        return REV
    if key == 'review_all':
        return {'type': 'boolean'}
    if key == 'plan_digest':
        return SHA
    if key == 'decision':
        return DECISION
    if key == 'kind':
        return KIND
    if key == 'outcome':
        return OUTCOME
    if key == 'operation_id' and name == 'agent_skill_outcome_record':
        return {'type': 'string', 'pattern': '^' + OUTCOME_ID + '$',
                'description': 'Stable execution UUID. Reuse for retries of the same observation.'}
    if key == 'limit':
        return {'type': 'integer', 'minimum': 1, 'maximum': 100}
    if key == 'after':
        return {'type': 'string', 'maxLength': 64}
    if key == 'query':
        return {'type': 'string', 'minLength': 1, 'maxLength': 64}
    return None


def schemas(obj):
    def page(entry, cursor):
        return obj({'items': {'type': 'array', 'maxItems': 100, 'items': obj(entry)}, 'next_after': nullable(cursor)})

    version = {'name': NAME_SCHEMA, 'revision': REV, 'bundle_digest': SHA}
    body = obj({**version, 'file': ID, 'content': STRING,
                'attachments': {'type': 'array', 'maxItems': MAX_ATTACHMENTS, 'items': ID}})
    proposal = {'proposal_id': ID, 'name': NAME_SCHEMA, 'base_revision': REV,
                'target_revision': nullable(REV), 'state': STATE}
    return {
        'get_skill': obj({'text': STRING}),
        'agent_skill_list': page(version, NAME_SCHEMA),
        'agent_skill_search': page(version, NAME_SCHEMA),
        'agent_skill_get': body,
        'agent_skill_version_get': body,
        'agent_skill_history': page({'revision': REV, 'bundle_digest': SHA, 'created_at': {'type': 'number'}}, REV),
        'agent_skill_register': obj(version),
        'agent_skill_proposal_base': obj({'name': NAME_SCHEMA, 'revision': REV,
                                         'document_revision': REV, 'source_revision': REV}),
        'agent_skill_propose': obj({'proposal_id': ID, 'name': NAME_SCHEMA, 'plan_digest': SHA,
                                   'state': {'type': 'string', 'enum': ['pending']}}),
        'agent_skill_proposals': page(proposal, ID),
        'agent_skill_proposal_get': obj({**proposal, 'document_revision': REV, 'source_revision': REV,
                                        'plan_digest': SHA, 'content': STRING, 'attachments': files_schema(obj)}),
        'agent_skill_decide': obj({'proposal_id': ID, 'name': NAME_SCHEMA, 'state': DECISION, 'revision': nullable(REV)}),
        'agent_skill_feedback': obj({'name': NAME_SCHEMA, 'revision': REV, 'kind': KIND}),
        'agent_skill_outcome_record': obj({'report_id': ID, 'name': NAME_SCHEMA, 'revision': REV, 'outcome': OUTCOME}),
    }


def consistent(name, value, arguments):
    if arguments is None:
        return True
    if 'name' in value and 'name' in arguments and value['name'] != arguments['name']:
        return False
    if name in ('agent_skill_get', 'agent_skill_version_get') and value['file'] != arguments.get('file', 'SKILL.md'):
        return False
    if name in ('agent_skill_version_get', 'agent_skill_feedback', 'agent_skill_outcome_record') and value['revision'] != arguments['skill_revision']:
        return False
    if name == 'agent_skill_outcome_record':
        return value['outcome'] == arguments['outcome']
    if name == 'agent_skill_feedback':
        return value['kind'] == arguments['kind']
    if name == 'agent_skill_register':
        return value['revision'] == 1
    if name == 'agent_skill_decide':
        return (value['proposal_id'] == arguments['proposal_id'].strip() and value['state'] == arguments['decision']
                and (value['revision'] is None) == (value['state'] == 'reject'))
    if name == 'agent_skill_proposal_get':
        return value['proposal_id'] == arguments['proposal_id'].strip()
    return True
