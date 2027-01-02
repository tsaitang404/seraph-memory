"""Project-owned Agent skill releases over existing SKILL.md document bindings."""

from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3

from .config_sync import ConfigDocuments, document_text, validate_path
from .core import digest, encode, fail, identifier, revision, text

NAME = r'[a-z0-9]+(?:-[a-z0-9]+)*'
SEGMENT = r'[A-Za-z0-9_-][A-Za-z0-9_.-]*'
MAX_ATTACHMENTS = 32
MAX_ATTACHMENT_BYTES = 65_536
MAX_BUNDLE_BYTES = 120_000
FEEDBACK = ('helpful', 'needs_revision', 'unsafe')
OUTCOMES = ('succeeded', 'failed', 'unknown')
OUTCOME_ID = r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'
TABLES = ('agent_skills', 'agent_skill_versions', 'agent_skill_proposals',
          'agent_skill_decisions', 'agent_skill_feedback')
ROLES = {
    'get_skill': ('magpie_get', ('read',), False, 'Load an approved Agent skill, an exact relative attachment, or the first catalog page without a name.'),
    'agent_skill_list': ('list', ('read',), False, 'Page metadata for approved Agent skills in an explicit project.'),
    'agent_skill_search': ('search', ('read',), False, 'Search approved skill names in a project without storing the query.'),
    'agent_skill_get': ('get', ('read',), False, 'Read the current approved SKILL.md or one relative text attachment and its manifest.'),
    'agent_skill_history': ('history', ('read',), False, 'Page approved Agent skill version metadata without any bodies.'),
    'agent_skill_version_get': ('version_get', ('read',), False, 'Read an exact approved Agent skill version or its relative text attachment.'),
    'agent_skill_register': ('register', ('read', 'write', 'accept'), True, 'Explicitly publish version 1 from an existing reconciled SKILL.md binding.'),
    'agent_skill_proposal_base': ('proposal_base', ('read', 'write'), False, 'Read the approved skill and bound document versions required for a proposal.'),
    'agent_skill_propose': ('propose', ('read', 'write'), False, 'Stage a replacement bundle or an exact historical rollback for independent approval.'),
    'agent_skill_proposals': ('proposals', ('read',), False, 'Page your skill proposals. Explicit all-owner review requires administrator authority.'),
    'agent_skill_proposal_get': ('proposal_get', ('read',), False, 'Inspect your proposal or one you are authorized to review and obtain its exact plan digest.'),
    'agent_skill_decide': ('decide', ('read', 'write', 'accept'), True, 'Approve or reject another principal’s exact proposal. Approval stages the bound SKILL.md through existing document CAS.'),
    'agent_skill_feedback': ('feedback', ('read', 'write'), False, 'Record one structured observation for the caller and an approved revision.'),
    'agent_skill_outcome_record': ('outcome_record', ('read', 'write'), False,
        'Report the caller’s observed result for an exact approved skill revision; accepts only a result enum and an opaque execution UUID. Does not verify the execution or promote knowledge.'),
}
WRITE_TOOLS = frozenset({'agent_skill_register', 'agent_skill_propose', 'agent_skill_decide',
                         'agent_skill_feedback', 'agent_skill_outcome_record'})


def _schema_objects(db):
    return dict(db.execute('SELECT name,sql FROM sqlite_master WHERE tbl_name IN (?,?,?,?,?)', TABLES))


@lru_cache(maxsize=1)
def expected_schema_objects():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(Path(__file__).with_name('migration_v104.sql').read_text())
        return _schema_objects(db)


def verify_schema(store):
    if _schema_objects(store.db) != expected_schema_objects():
        fail('SCHEMA_VERSION', 'Agent skill storage is missing or incompatible.')


def skill_name(value):
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(NAME, value):
        fail('AGENT_SKILL_NAME', 'Use an exact lowercase skill name with hyphens.')
    return value


def attachment_path(value):
    if not isinstance(value, str) or len(value) > 240:
        fail('AGENT_SKILL_PATH', 'Use an exact bounded relative attachment path.')
    parts = value.split('/')
    reserved = {'con', 'prn', 'aux', 'nul', *(f'{prefix}{n}' for prefix in ('com', 'lpt') for n in range(10))}
    if (len(parts) > 8 or value.casefold() == 'skill.md'
            or any(not re.fullmatch(SEGMENT, part) or part.endswith('.') or part.split('.')[0].casefold() in reserved for part in parts)):
        fail('AGENT_SKILL_PATH', 'Use an exact bounded relative attachment path.')
    return value


def bundle_text(value) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 and c not in '\t\n\r' or 127 <= ord(c) <= 159 for c in value):
        fail('AGENT_SKILL_TEXT', 'Use UTF-8 text without binary control characters.')
    try:
        return document_text(value)
    except UnicodeError:
        fail('AGENT_SKILL_TEXT', 'Use valid UTF-8 text.')


def attachments_for(content, files):
    content = bundle_text(content)
    size = len(content.encode())
    if size > MAX_BUNDLE_BYTES:
        fail('AGENT_SKILL_ATTACHMENTS', 'The complete bundle exceeds the UTF-8 byte limit.')
    if not content.strip():
        fail('AGENT_SKILL_TEXT', 'SKILL.md must contain instructions.')
    if not isinstance(files, list) or len(files) > MAX_ATTACHMENTS:
        fail('AGENT_SKILL_ATTACHMENTS', 'Use a bounded list of relative UTF-8 attachments.')
    paths = set()
    result = []
    for item in files:
        if not isinstance(item, dict) or set(item) != {'path', 'content'}:
            fail('AGENT_SKILL_ATTACHMENTS', 'Each attachment requires exactly a path and its text.')
        path = attachment_path(item['path'])
        content = bundle_text(item['content'])
        file_size = len(content.encode())
        size += file_size
        if file_size > MAX_ATTACHMENT_BYTES or size > MAX_BUNDLE_BYTES:
            fail('AGENT_SKILL_ATTACHMENTS', 'An attachment or the complete bundle exceeds the UTF-8 byte limit.')
        key = path.casefold()
        if key.startswith('skill.md/') or any(key == old or key.startswith(old + '/') or old.startswith(key + '/') for old in paths):
            fail('AGENT_SKILL_PATH', 'Attachment names and directory prefixes must be unambiguous.')
        paths.add(key)
        result.append({'path': path, 'content': content})
    # A case-folded directory has one spelling even across distinct children.
    directories = {}
    for entry in result:
        parts = entry['path'].split('/')
        for end in range(1, len(parts)):
            folder = '/'.join(parts[:end])
            if directories.setdefault(folder.casefold(), folder) != folder:
                fail('AGENT_SKILL_PATH', 'Attachment directory names must have one spelling.')
    return sorted(result, key=lambda item: item['path'])


def page_size(limit):
    if type(limit) is not int or not 1 <= limit <= 100:
        fail('INPUT_INVALID', 'Use a page size from 1 to 100.')
    return limit


def page(rows, limit, key):
    return {'items': [dict(row) for row in rows[:limit]],
            'next_after': rows[limit - 1][key] if len(rows) > limit else None}


class AgentSkills:
    def __init__(self, store):
        self.store = store
        self.documents = ConfigDocuments(store)

    def _catalog(self, session, scope, query, after, limit):
        page_size(limit)
        if after:
            skill_name(after)
        elif after != '':
            fail('INPUT_INVALID', 'Use the returned catalog cursor.')
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope, 'read')
            rows = self.store.db.execute('''SELECT s.name,v.revision,v.bundle_digest
                FROM agent_skills s JOIN agent_skill_versions v
                  ON v.scope_id=s.scope_id AND v.name=s.name AND v.revision=(
                    SELECT max(latest.revision) FROM agent_skill_versions latest
                    WHERE latest.scope_id=s.scope_id AND latest.name=s.name)
                WHERE s.scope_id=? AND s.name>? AND instr(s.name,?)>0 AND NOT EXISTS (
                    SELECT 1 FROM forgetting_source_blocks b WHERE b.scope_id=v.scope_id
                      AND b.source_id=v.source_id AND b.source_revision=v.source_revision)
                ORDER BY s.name LIMIT ?''', (scope, after, query, limit + 1)).fetchall()
            return page(rows, limit, 'name')

    def list(self, session, scope_id, *, after='', limit=50):
        return self._catalog(session, scope_id, '', after, limit)

    def search(self, session, scope_id, *, query, after='', limit=50):
        return self._catalog(session, scope_id, text(query, 'query', 64).lower(), after, limit)

    def _version(self, scope, name, version=None):
        skill_name(name)
        if version is None:
            row = self.store.db.execute('''SELECT * FROM agent_skill_versions
                WHERE scope_id=? AND name=? ORDER BY revision DESC LIMIT 1''', (scope, name)).fetchone()
        else:
            revision(version)
            row = self.store.db.execute('''SELECT * FROM agent_skill_versions
                WHERE scope_id=? AND name=? AND revision=?''', (scope, name, version)).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Approved Agent skill version is unavailable.')
        return row

    def _bundle(self, session, scope, row):
        source = self.store.get_source(session, scope, row['source_id'], row['source_revision'])
        content = source['content']
        files = attachments_for(content, json.loads(row['attachments_json']))
        if digest([content, files]) != row['bundle_digest']:
            fail('AGENT_SKILL_INTEGRITY', 'The stored skill bundle differs from its approved digest.')
        return content, files

    def _read(self, session, scope, name, version, file):
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope, 'read')
            row = self._version(scope, name, version)
            content, attachments = self._bundle(session, scope, row)
            if file != 'SKILL.md':
                attachment_path(file)
                entry = next((item for item in attachments if item['path'] == file), None)
                if entry is None:
                    fail('NOT_FOUND', 'Approved Agent skill attachment is unavailable.')
                content = entry['content']
            from .operational_observations import note_skill_delivery
            note_skill_delivery(name, row['revision'], file == 'SKILL.md')
            return {'name': name, 'revision': row['revision'], 'bundle_digest': row['bundle_digest'],
                    'file': file, 'content': content, 'attachments': [item['path'] for item in attachments]}

    def get(self, session, scope_id, *, name, file='SKILL.md'):
        return self._read(session, scope_id, name, None, file)

    def magpie_get(self, session, scope_id, *, name='', file=''):
        if name == '' and file == '':
            result = self.list(session, scope_id)
            return {'text': encode(result)}
        selected = self.get(session, scope_id, name=name, file='SKILL.md' if file == '' else file)
        return {'text': selected['content']}

    def version_get(self, session, scope_id, *, name, skill_revision, file='SKILL.md'):
        revision(skill_revision)
        return self._read(session, scope_id, name, skill_revision, file)

    def history(self, session, scope_id, *, name, before_revision=None, limit=50):
        skill_name(name)
        page_size(limit)
        if before_revision is not None:
            revision(before_revision)
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            self._version(scope_id, name)
            rows = self.store.db.execute('''SELECT v.revision,v.bundle_digest,v.created_at
                FROM agent_skill_versions v WHERE scope_id=? AND name=?
                  AND (? IS NULL OR revision<?) AND NOT EXISTS (
                    SELECT 1 FROM forgetting_source_blocks b WHERE b.scope_id=v.scope_id
                      AND b.source_id=v.source_id AND b.source_revision=v.source_revision)
                ORDER BY revision DESC LIMIT ?''', (scope_id, name, before_revision, before_revision, limit + 1)).fetchall()
            return page(rows, limit, 'revision')

    def _document(self, session, scope, document_id, check_idle=False):
        document = self.documents.get(session, scope, document_id=text(document_id, 'document_id'))
        path = validate_path(document['relative_path'])
        if document['plugin_id'] != 'hermes' or not path.startswith('skills/') or document['cache_id']:
            fail('AGENT_SKILL_BINDING', 'Select an existing bound Hermes SKILL.md document.')
        if document['baseline']['state'] != 'synced':
            fail('DOCUMENT_CONFLICT', 'Resolve the existing document synchronization hold first.')
        if check_idle and self.store.db.execute('''SELECT 1 FROM plugin_sync_attempts a
                LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id
                WHERE a.document_id=? AND r.attempt_id IS NULL LIMIT 1''', (document_id,)).fetchone():
            fail('PLUGIN_DELIVERY_ACTIVE', 'Reconcile the existing document delivery before skill approval.')
        return document

    def _document_for(self, session, scope, name, check_idle=False):
        row = self.store.db.execute('SELECT document_id FROM agent_skills WHERE scope_id=? AND name=?',
                                    (scope, name)).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Agent skill document binding is unavailable.')
        return self._document(session, scope, row['document_id'], check_idle)

    def _append(self, session, scope, name, version, document, source, content, files, operation):
        bundle_digest = digest([content, files])
        self.store.db.execute('INSERT INTO agent_skill_versions VALUES (?,?,?,?,?,?,?,?,?)',
            (scope, name, version, source['source_id'], source['revision'], encode(files), bundle_digest,
             session.principal_id, self.store.clock()))
        self.store._event(scope, 'agent_skill', document['id'], version, 'agent_skill.published', operation)
        return {'name': name, 'revision': version, 'bundle_digest': bundle_digest}

    def _review_authority(self, session, scope):
        self.store._admin(session)
        self.store._authorize(session, scope, 'read')
        self.store._authorize(session, scope, 'write')

    def register(self, session, scope_id, *, name, document_id, expected_document_revision,
                 expected_source_revision, operation_id, attachments=None):
        skill_name(name)
        document_id = text(document_id, 'document_id')
        revision(expected_document_revision)
        revision(expected_source_revision)
        files = attachments_for('SKILL.md', [] if attachments is None else attachments)
        payload = dict(name=name, document_id=document_id, document_revision=expected_document_revision,
                       source_revision=expected_source_revision, attachments=files)
        with self.store.transaction():
            self._review_authority(session, scope_id)

            def apply():
                document = self._document(session, scope_id, document_id, check_idle=True)
                source = document['source']
                if (document['revision'], source['revision']) != (expected_document_revision, expected_source_revision):
                    fail('REVISION_CONFLICT', 'Read the current document and source revisions before registration.')
                if source['content'] != document['baseline']['content']:
                    fail('REVISION_CONFLICT', 'Reconcile the platform document before its first publication.')
                if self.store.db.execute('''SELECT 1 FROM agent_skills WHERE (scope_id=? AND name=?) OR document_id=?''',
                                         (scope_id, name, document_id)).fetchone():
                    fail('AGENT_SKILL_EXISTS', 'Use the existing skill name or document binding.')
                files = attachments_for(source['content'], payload['attachments'])
                self.store.db.execute('INSERT INTO agent_skills VALUES (?,?,?)', (scope_id, name, document_id))
                return self._append(session, scope_id, name, 1, document, source, source['content'], files, operation_id)

            return self.store._command(session, scope_id, 'accept', operation_id, 'agent_skill.register', payload, apply)

    def proposal_base(self, session, scope_id, *, name):
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            self.store._authorize(session, scope_id, 'write')
            current = self._version(scope_id, name)
            self.store.get_source(session, scope_id, current['source_id'], current['source_revision'])
            document = self._document_for(session, scope_id, name)
            return {'name': name, 'revision': current['revision'], 'document_revision': document['revision'],
                    'source_revision': document['source']['revision']}

    def propose(self, session, scope_id, *, name, expected_revision, expected_document_revision,
                expected_source_revision, operation_id, content=None, attachments=None, target_revision=None):
        skill_name(name)
        revision(expected_revision)
        revision(expected_document_revision)
        revision(expected_source_revision)
        if target_revision is None:
            validated = attachments_for(content, [] if attachments is None else attachments)
            if attachments is not None:
                attachments = validated
        else:
            revision(target_revision)
            if target_revision >= expected_revision or content is not None or attachments is not None:
                fail('INPUT_INVALID', 'A rollback uses only an earlier approved version.')
        payload = dict(name=name, base_revision=expected_revision, document_revision=expected_document_revision,
                       source_revision=expected_source_revision, content=content, attachments=attachments,
                       target_revision=target_revision)
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')

            def apply():
                current = self._version(scope_id, name)
                document = self._document_for(session, scope_id, name)
                if (current['revision'], document['revision'], document['source']['revision']) != (
                        expected_revision, expected_document_revision, expected_source_revision):
                    fail('REVISION_CONFLICT', 'Read the current skill, document and source versions before proposing.')
                chosen = current if target_revision is None else self._version(scope_id, name, target_revision)
                old_content, old_files = self._bundle(session, scope_id, chosen)
                candidate = old_content if target_revision is not None else content
                files = attachments_for(candidate, old_files if attachments is None else attachments)
                if digest([candidate, files]) == current['bundle_digest'] and candidate == document['source']['content']:
                    fail('AGENT_SKILL_NO_CHANGE', 'The proposed bundle and platform document already match.')
                key = identifier()
                plan = digest([scope_id, key, document['id'], expected_revision, expected_document_revision,
                               expected_source_revision, target_revision, candidate, files])
                self.store.db.execute('INSERT INTO agent_skill_proposals VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                    (key, scope_id, name, expected_revision, expected_document_revision, expected_source_revision,
                     target_revision, candidate, encode(files), plan, session.principal_id, self.store.clock()))
                self.store._event(scope_id, 'agent_skill_proposal', key, 1, 'agent_skill.proposed', operation_id)
                return {'proposal_id': key, 'name': name, 'plan_digest': plan, 'state': 'pending'}

            return self.store._command(session, scope_id, 'write', operation_id, 'agent_skill.propose', payload, apply)

    def proposals(self, session, scope_id, *, name, after='', limit=50, review_all=False):
        skill_name(name)
        page_size(limit)
        if type(review_all) is not bool or not isinstance(after, str) or len(after) > 64:
            fail('INPUT_INVALID', 'Use an explicit review mode and the returned proposal cursor.')
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            if review_all:
                self.store._admin(session)
            rows = self.store.db.execute('''SELECT p.id AS proposal_id,p.name,p.base_revision,p.target_revision,
                    coalesce(d.decision,'pending') AS state
                FROM agent_skill_proposals p LEFT JOIN agent_skill_decisions d ON d.proposal_id=p.id
                WHERE p.scope_id=? AND p.name=? AND p.id>? AND (? OR p.principal_id=?)
                ORDER BY p.id LIMIT ?''', (scope_id, name, after, review_all, session.principal_id, limit + 1)).fetchall()
            return page(rows, limit, 'proposal_id')

    def _proposal(self, scope, key):
        row = self.store.db.execute('''SELECT p.*,coalesce(d.decision,'pending') AS state
            FROM agent_skill_proposals p LEFT JOIN agent_skill_decisions d ON d.proposal_id=p.id
            WHERE p.id=? AND p.scope_id=?''', (text(key, 'proposal_id'), scope)).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Agent skill proposal is unavailable.')
        return row

    def _proposal_bundle(self, session, scope, proposal):
        name = proposal['name']
        binding = self.store.db.execute('''SELECT d.id,d.source_id FROM agent_skills s
            JOIN plugin_documents d ON d.id=s.document_id AND d.scope_id=s.scope_id
            WHERE s.scope_id=? AND s.name=?''', (scope, name)).fetchone()
        base = self._version(scope, name, proposal['base_revision'])
        if binding is None:
            fail('AGENT_SKILL_INTEGRITY', 'The original skill document binding is unavailable.')
        self.store.get_source(session, scope, base['source_id'], base['source_revision'])
        self.store.get_source(session, scope, binding['source_id'], proposal['source_revision'])
        if proposal['target_revision'] is not None:
            target = self._version(scope, name, proposal['target_revision'])
            self.store.get_source(session, scope, target['source_id'], target['source_revision'])
        content = proposal['content']
        files = attachments_for(content, json.loads(proposal['attachments_json']))
        if digest([scope, proposal['id'], binding['id'], proposal['base_revision'], proposal['document_revision'],
                   proposal['source_revision'], proposal['target_revision'], content, files]) != proposal['plan_digest']:
            fail('AGENT_SKILL_INTEGRITY', 'The stored skill proposal differs from its exact plan.')
        return content, files

    def proposal_get(self, session, scope_id, *, proposal_id):
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            proposal = self._proposal(scope_id, proposal_id)
            if proposal['principal_id'] != session.principal_id:
                self.store._admin(session)
            content, files = self._proposal_bundle(session, scope_id, proposal)
            return {'proposal_id': proposal['id'], 'name': proposal['name'], 'base_revision': proposal['base_revision'],
                    'document_revision': proposal['document_revision'], 'source_revision': proposal['source_revision'],
                    'target_revision': proposal['target_revision'], 'plan_digest': proposal['plan_digest'],
                    'state': proposal['state'], 'content': content, 'attachments': files}

    def decide(self, session, scope_id, *, proposal_id, plan_digest, decision, operation_id):
        proposal_id = text(proposal_id, 'proposal_id')
        if decision not in ('approve', 'reject'):
            fail('INPUT_INVALID', 'Choose approve or reject explicitly.')
        if not isinstance(plan_digest, str) or not re.fullmatch('[0-9a-f]{64}', plan_digest):
            fail('INPUT_INVALID', 'Use the exact proposal plan digest.')
        payload = dict(proposal_id=proposal_id, plan_digest=plan_digest, decision=decision)
        with self.store.transaction():
            self._review_authority(session, scope_id)

            def apply():
                proposal = self._proposal(scope_id, proposal_id)
                if proposal['principal_id'] == session.principal_id:
                    fail('FORBIDDEN', 'Skill proposals require an independent approving principal.')
                if proposal['state'] != 'pending' or proposal['plan_digest'] != plan_digest:
                    fail('REVISION_CONFLICT', 'Review the exact pending proposal before deciding.')
                result = {'proposal_id': proposal_id, 'name': proposal['name'], 'state': decision, 'revision': None}
                if decision == 'approve':
                    result['revision'] = self._publish(session, scope_id, proposal, operation_id)
                self.store.db.execute('INSERT INTO agent_skill_decisions VALUES (?,?,?,?)',
                    (proposal_id, decision, session.principal_id, self.store.clock()))
                self.store._event(scope_id, 'agent_skill_proposal', proposal_id, 2, 'agent_skill.' + decision, operation_id)
                return result

            return self.store._command(session, scope_id, 'accept', operation_id, 'agent_skill.decide', payload, apply)

    def _publish(self, session, scope, proposal, operation_id):
        name = proposal['name']
        current = self._version(scope, name)
        document = self._document_for(session, scope, name, check_idle=True)
        source = document['source']
        if (current['revision'], document['revision'], source['revision']) != (
                proposal['base_revision'], proposal['document_revision'], proposal['source_revision']):
            fail('REVISION_CONFLICT', 'The skill or bound document changed since this proposal was prepared.')
        content, files = self._proposal_bundle(session, scope, proposal)
        if content != source['content']:
            source = self.documents.write(session, scope, document_id=document['id'], content=content,
                expected_revision=source['revision'], reason='Approved Agent skill proposal',
                operation_id='agent-skill-document:' + digest(operation_id))
        if proposal['target_revision'] is not None:
            target = self._version(scope, name, proposal['target_revision'])
            source = {'source_id': target['source_id'], 'revision': target['source_revision']}
        return self._append(session, scope, name, current['revision'] + 1, document, source, content, files, operation_id)['revision']

    def outcome_record(self, session, scope_id, *, name, skill_revision, outcome, operation_id):
        from .source_blocks import blocked
        skill_name(name)
        revision(skill_revision)
        if outcome not in OUTCOMES or not isinstance(operation_id, str) or not re.fullmatch(OUTCOME_ID, operation_id):
            fail('INPUT_INVALID', 'Use an outcome enum and a stable execution UUID.')
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')
            row = self._version(scope_id, name, skill_revision)
            if blocked(self.store, scope_id, row['source_id'], row['source_revision']):
                fail('NOT_FOUND', 'Approved Agent skill version is unavailable.')

            def apply():
                report_id = identifier()
                self.store.db.execute('INSERT INTO operations_skill_outcomes VALUES (?,?,?,?,?,?,?)',
                    (report_id, scope_id, session.principal_id, name, skill_revision, outcome, self.store.clock()))
                return {'report_id': report_id, 'name': name, 'revision': skill_revision, 'outcome': outcome}

            return self.store._command(session, scope_id, 'write', operation_id, 'agent_skill.outcome',
                {'name': name, 'revision': skill_revision, 'outcome': outcome}, apply)

    def feedback(self, session, scope_id, *, name, skill_revision, kind, operation_id):
        skill_name(name)
        revision(skill_revision)
        if kind not in FEEDBACK:
            fail('INPUT_INVALID', 'Use an allowed structured skill feedback kind.')
        payload = dict(name=name, revision=skill_revision, kind=kind)
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')

            def apply():
                row = self._version(scope_id, name, skill_revision)
                self.store.get_source(session, scope_id, row['source_id'], row['source_revision'])
                key = (scope_id, name, skill_revision, session.principal_id)
                previous = self.store.db.execute('''SELECT kind FROM agent_skill_feedback
                    WHERE scope_id=? AND name=? AND revision=? AND principal_id=?''', key).fetchone()
                if previous is None:
                    self.store.db.execute('INSERT INTO agent_skill_feedback VALUES (?,?,?,?,?,?)',
                                          (*key, kind, self.store.clock()))
                    self.store._event(scope_id, 'agent_skill_feedback', name, skill_revision, 'agent_skill.feedback', operation_id)
                elif previous['kind'] != kind:
                    fail('REVISION_CONFLICT', 'Feedback for this principal and release is already recorded.')
                return payload

            return self.store._command(session, scope_id, 'write', operation_id, 'agent_skill.feedback', payload, apply)
