"""Scoped memory compatibility over the native Seraph command and recall paths."""

from contextvars import ContextVar
import re

from .core import digest, encode, fail, identifier, revision, text
from .privacy import credential_like

MEMORY_PREFIX = 'agent_memory_'
CHANNELS = frozenset({'hermes', 'magpie'})
channel_context = ContextVar('seraph_agent_memory_channel', default=None)
WRITE_TOOLS = frozenset(MEMORY_PREFIX + name for name in ('save', 'update', 'forget'))


def content_text(value):
    content = text(value, 'content', 20000)
    try:
        content.encode('utf-8')
    except UnicodeError:
        fail('INPUT_INVALID', 'Use valid Unicode memory text.')
    if credential_like(content):
        fail('CREDENTIAL_CONTENT', 'Do not put credentials into memory.')
    return content


class AgentMemory:
    def __init__(self, service):
        self.store = service.store
        self.context_builder = service.memory_context
        self.retrieval = service.retrieval
        self.knowledge = service.knowledge_views
        self.lifecycle = service.knowledge_lifecycle

    def context(self, session, scope_id, *, task, budget_chars=8000, knowledge_limit=20):
        with self.store.transaction(read_only=True):
            return self.context_builder.build(
                session, scope_id, task=task, budget_chars=budget_chars,
                knowledge_limit=knowledge_limit, include_profile=False,
            )

    def search(self, session, scope_id, *, query, layer='L3', limit=20, cursor=None):
        return self.retrieval.search(session, scope_id, query=query, layer=layer,
                                     limit=limit, cursor=cursor)

    def _command(self, session, scope_id, operation_id, verb, permission, payload, apply):
        channel = channel_context.get()
        if channel not in CHANNELS:
            fail('FORBIDDEN', 'An explicit Agent memory credential is required.')
        if isinstance(operation_id, str) and credential_like(operation_id):
            fail('CREDENTIAL_CONTENT', 'Use an opaque, non-secret operation ID.')

        def action():
            result = apply()
            self.store._event(scope_id, 'assertion', result['assertion_id'], result['revision'],
                              f'agent_memory.{verb}.{channel}', operation_id)
            if verb in ('save', 'update'):
                self.store.db.execute('''INSERT INTO operations_memory_contributions
                    VALUES (?,?,?,?,?,?) ON CONFLICT(scope_id,source_id,source_revision) DO NOTHING''',
                    (scope_id, result['source_id'], result['source_revision'], session.principal_id,
                     verb, self.store.clock()))
            return result

        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')
            return self.store._command(session, scope_id, permission, operation_id,
                                       f'agent_memory.{verb}', payload, action)

    def save(self, session, scope_id, *, content, operation_id):
        content = content_text(content)

        def apply():
            episode = identifier()
            source = self.store.record_source(
                session, scope_id, system='agent.memory/1', external_id=episode,
                content=content, operation_id='agent-memory-source:' + episode,
            )
            created = self.store.create_assertion(
                session, scope_id, body={'kind': 'fact', 'text': content, 'episode_id': episode},
                source_id=source['source_id'], source_revision=source['revision'],
                operation_id='agent-memory-assertion:' + episode,
            )
            return {**created, 'source_id': source['source_id'],
                    'source_revision': source['revision'], 'layer': 'L2'}

        return self._command(session, scope_id, operation_id, 'save', 'write',
                             {'content': content}, apply)

    def update(self, session, scope_id, *, assertion_id, expected_assertion_revision,
               expected_acceptance_revision, content, reason, operation_id):
        assertion_id = text(assertion_id, 'assertion_id')
        revision(expected_assertion_revision)
        revision(expected_acceptance_revision, zero=True)
        content = content_text(content)
        reason = text(reason, 'reason', 2000)
        if credential_like(encode([assertion_id, reason])):
            fail('CREDENTIAL_CONTENT', 'Use non-secret memory metadata.')
        payload = dict(assertion_id=assertion_id, expected_assertion_revision=expected_assertion_revision,
                       expected_acceptance_revision=expected_acceptance_revision, content=content, reason=reason)

        def apply():
            state = self.lifecycle._state(session, scope_id, assertion_id)
            if (state['assertion_revision'] != expected_assertion_revision
                    or state['acceptance_revision'] != expected_acceptance_revision):
                fail('REVISION_CONFLICT', 'Knowledge or acceptance changed. Reload before updating.')
            if state['acceptance_status'] == 'retracted':
                fail('KNOWLEDGE_ALREADY_RETRACTED', 'A withdrawn memory requires native governance.')
            current = self.store.get_assertion(session, scope_id, assertion_id)
            updated = self.knowledge.edit(
                session, scope_id, assertion_id=assertion_id, body={**current['body'], 'text': content},
                evidence_text=content, expected_assertion_revision=expected_assertion_revision,
                expected_acceptance_revision=expected_acceptance_revision, layer='L2', reason=reason,
                operation_id='agent-memory-update:' + digest(operation_id),
            )
            version = self.store.get_assertion(session, scope_id, assertion_id, updated['revision'])
            return {**updated, 'source_id': version['source_id'], 'source_revision': version['source_revision']}

        return self._command(session, scope_id, operation_id, 'update', 'write', payload, apply)

    def forget_preview(self, session, scope_id, *, assertion_id):
        with self.store.transaction(read_only=True):
            return self.lifecycle.preview(session, scope_id, assertion_id=text(assertion_id, 'assertion_id'))

    def forget(self, session, scope_id, *, assertion_id, expected_assertion_revision,
               expected_acceptance_revision, plan_digest, reason, operation_id):
        assertion_id = text(assertion_id, 'assertion_id')
        revision(expected_assertion_revision)
        revision(expected_acceptance_revision, zero=True)
        reason = text(reason, 'reason', 2000)
        if not isinstance(plan_digest, str) or not re.fullmatch('[0-9a-f]{64}', plan_digest):
            fail('INPUT_INVALID', 'Use the plan digest returned by withdrawal preview.')
        payload = dict(assertion_id=assertion_id, expected_assertion_revision=expected_assertion_revision,
                       expected_acceptance_revision=expected_acceptance_revision, plan_digest=plan_digest, reason=reason)

        def apply():
            result = self.lifecycle.apply(session, scope_id, **payload,
                                          operation_id='agent-memory-forget:' + digest(operation_id))
            return {'assertion_id': assertion_id, 'revision': expected_assertion_revision,
                    **result['receipt']}

        return self._command(session, scope_id, operation_id, 'forget', 'accept', payload, apply)
