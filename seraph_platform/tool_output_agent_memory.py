"""Native result contracts for the Agent memory compatibility tools."""

from .core import digest
from .tool_output_context import consistent as context_consistent
from .tool_output_knowledge import consistent as search_consistent


def schemas(obj, native):
    identity = {'type': 'string', 'minLength': 1}
    rev = {'type': 'integer', 'minimum': 1}
    counter = {'type': 'integer', 'minimum': 0}
    flag = {'type': 'boolean'}
    false = {'type': 'boolean', 'enum': [False]}
    true = {'type': 'boolean', 'enum': [True]}
    candidate = {'assertion_id': identity, 'revision': rev, 'layer': {'type': 'string', 'enum': ['L2']},
                 'source_id': identity, 'source_revision': rev}
    state = {
        'assertion_id': identity, 'assertion_revision': rev,
        'accepted_revision': {'anyOf': [{'type': 'null'}, rev]},
        'acceptance_revision': counter,
        'acceptance_status': {'anyOf': [{'type': 'null'}, {'type': 'string', 'enum': ['accepted', 'disputed', 'retracted']}]},
    }
    sha = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
    return {
        'agent_memory_search': native['memory_search'],
        'agent_memory_context': native['memory_context_build'],
        'agent_memory_save': obj(candidate),
        'agent_memory_update': obj(candidate),
        'agent_memory_forget_preview': obj({
            **state, 'schema': {'type': 'string', 'enum': ['seraph.knowledge-withdrawal/1']},
            'scope_id': identity, 'target_assertion_revision': rev,
            'evidence_refs_digest': sha, 'plan_digest': sha, 'already_retracted': flag,
            'impact': obj({
                'known_evidence_refs': counter, 'related_entities': counter, 'stored_vectors': counter,
                'active_jobs': obj({'queued': rev, 'running': rev, 'retry_wait': rev}, optional=(
                    'queued', 'running', 'retry_wait',
                )),
                'known_trilium_maps': counter,
                'coverage': {'type': 'string', 'enum': ['current_core_records_only']},
                'l1_context_coverage': {'type': 'string', 'enum': ['not_inferred_from_free_text']},
                'impact_counts_are_observations': true,
            }),
            'network_request_made': false, 'source_and_history_preserved': true,
            'physical_deletion_performed': false,
        }),
        'agent_memory_forget': obj({
            'assertion_id': identity, 'revision': rev, 'acceptance': native['assertion_accept'],
            'derived_jobs_superseded': counter, 'network_request_made': false,
            'physical_deletion_performed': false, 'source_and_history_preserved': true,
            'in_flight_remote_calls_cancelled': false, 'agent_files_updated': false,
            'external_notes_updated': false, 'backups_erased': false,
        }),
    }


def consistent(name, value, arguments):
    if name == 'agent_memory_context':
        return context_consistent(value, None if arguments is None else {**arguments, 'include_profile': False})
    if name == 'agent_memory_search':
        args = None if arguments is None else {'layer': 'L3', **arguments}
        return search_consistent('memory_search', value, args)
    if name == 'agent_memory_save':
        return value['revision'] == value['source_revision'] == 1
    if name == 'agent_memory_forget_preview':
        facts = {key: item for key, item in value.items() if key not in {
            'plan_digest', 'impact', 'already_retracted', 'network_request_made',
            'physical_deletion_performed', 'source_and_history_preserved',
        }}
        return (value['already_retracted'] == (value['acceptance_status'] == 'retracted')
                and value['plan_digest'] == digest(facts)
                and (arguments is None or (value['scope_id'] == arguments['scope_id']
                      and value['assertion_id'] == arguments['assertion_id'].strip())))
    if arguments is not None and value['assertion_id'] != arguments['assertion_id'].strip():
        return False
    if name == 'agent_memory_update':
        return arguments is None or value['revision'] == arguments['expected_assertion_revision'] + 1
    accepted = value['acceptance']
    return (accepted['status'] == 'retracted' and accepted['assertion_id'] == value['assertion_id']
            and accepted['accepted_revision'] <= value['revision']
            and (arguments is None or (value['revision'] == arguments['expected_assertion_revision']
                 and accepted['acceptance_revision'] == arguments['expected_acceptance_revision'] + 1)))
