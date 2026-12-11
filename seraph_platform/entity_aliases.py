"""Versioned display aliases and nonunique candidate lookup, never identity proof."""
import hashlib
import sqlite3
import unicodedata
from pathlib import Path
from .core import fail, text, revision, digest, encode, PlatformError
from .models import strict_json
from .privacy import credential_like

SYSTEM = 'platform.entity-aliases/1'


def normalize(value):
    display = unicodedata.normalize('NFC', text(value, 'alias', 200))
    if any(unicodedata.category(c).startswith('C') for c in display):
        fail('INPUT_INVALID', 'Aliases cannot contain control or invisible format characters.')
    key = unicodedata.normalize('NFKC', unicodedata.normalize('NFKC', display).casefold())
    key = ' '.join(key.split())
    if not key or len(key) > 4096: fail('INPUT_INVALID', 'Alias normalization exceeds its bounded size.')
    if credential_like(display) or credential_like(key): fail('CREDENTIAL_CONTENT', 'Aliases cannot contain credentials.')
    return dict(normalized_alias=key, display_alias=display)


def normalize_many(values, *, append=False):
    if not isinstance(values, list) or not (1 if append else 0) <= len(values) <= (32 if append else 128):
        fail('INPUT_INVALID', 'Use at most 128 aliases, or append 1 to 32 aliases at once.')
    # Preserve the first display spelling; equivalent spellings are one alias.
    found = {}
    for value in values:
        item = normalize(value)
        found.setdefault(item['normalized_alias'], item)
    return [found[key] for key in sorted(found)]


def decode(source):
    try:
        raw = source['content']
        if len(raw.encode()) > 262144 or hashlib.sha256(raw.encode()).hexdigest() != source['content_hash']: raise ValueError()
        value = strict_json(raw)
        if not isinstance(value, list) or len(value) > 128: raise ValueError()
        if any(not isinstance(item, dict) or set(item) != {'normalized_alias', 'display_alias'} or normalize(item['display_alias']) != item for item in value): raise ValueError()
        if [item['normalized_alias'] for item in value] != sorted(set(item['normalized_alias'] for item in value)): raise ValueError()
    except (ValueError, TypeError, KeyError, RecursionError, UnicodeError, PlatformError):
        fail('IMPORT_INTEGRITY', 'Stored aliases differ from their canonical historical source.')
    return value


def plan_append(entity_id, current, proposed):
    combined = {item['normalized_alias']:item for item in current['aliases']}
    for item in proposed: combined.setdefault(item['normalized_alias'], item)
    result = [combined[key] for key in sorted(combined)]
    if len(result) > 128 or len(encode(result).encode()) > 262144:
        fail('INPUT_INVALID', 'Alias union exceeds capacity; no old alias was removed.')
    changed = result != current['aliases']
    return dict(entity_id=entity_id, revision=current['revision']+int(changed), aliases=result,
        previous_revision=current['revision'], previous_aliases=current['aliases'], changed=changed)


def verify_schema(store):
    sql = Path(__file__).with_name('migration_v79.sql').read_text()
    expected = {}; statement = ''
    import re
    for line in sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            match = re.search(r'CREATE (?:TABLE|INDEX|TRIGGER) (?:"([^"]+)"|(\w+))', statement)
            if match: expected[match[1] or match[2]] = statement[match.start():].strip().rstrip(';')
            statement = ''
    actual = {r[0]:r[1] for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name='entity_aliases' OR name='entity_alias_source_index'")}
    expected['sqlite_autoindex_entity_aliases_1'] = None
    if actual != expected: fail('SCHEMA_VERSION', 'Native alias index or immutable source guards are incompatible.')


class EntityAliases:
    def __init__(self, store): self.store = store

    def get(self, session, scope_id, *, entity_id, aliases_revision=None):
        with self.store.transaction(read_only=True):
            self.store.get_entity(session, scope_id, entity_id)
            if aliases_revision is not None:
                revision(aliases_revision, zero=True)
                if aliases_revision >= 2**63: fail('INPUT_INVALID', 'Use a native alias revision.')
            row = self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?', (scope_id, SYSTEM, entity_id)).fetchone()
            if aliases_revision == 0 or row is None:
                if aliases_revision not in (None, 0): fail('NOT_FOUND', 'Alias revision is unavailable.')
                return dict(entity_id=entity_id, revision=0, aliases=[])
            selected = row['current_revision'] if aliases_revision is None else aliases_revision
            source = self.store.get_source(session, scope_id, row['id'], selected)
            aliases = decode(source)
            indexed = [dict(r) for r in self.store.db.execute('SELECT normalized_alias,display_alias FROM entity_aliases WHERE source_id=? AND source_revision=? ORDER BY normalized_alias', (row['id'], selected))]
            if indexed != aliases: fail('IMPORT_INTEGRITY', 'Alias candidate index differs from its immutable source.')
            return dict(entity_id=entity_id, revision=selected, aliases=aliases)

    def _visible(self, session, scope, value):
        for prefix in ('', 'previous_'):
            if prefix+'revision' in value and value[prefix+'revision'] > 0:
                actual = self.get(session, scope, entity_id=value['entity_id'], aliases_revision=value[prefix+'revision'])
                if actual['aliases'] != value[prefix+'aliases']: fail('IMPORT_INTEGRITY', 'Alias receipt differs from its historical source.')
        return value

    def _write(self, session, scope_id, *, entity_id, aliases, expected_revision, reason, operation_id, append):
        revision(expected_revision, zero=True)
        reason = text(reason, 'reason', 2000)
        if credential_like(reason): fail('CREDENTIAL_CONTENT', 'Alias reasons cannot contain credentials.')
        proposed = normalize_many(aliases, append=append)
        payload = dict(entity_id=entity_id, aliases=proposed, expected_revision=expected_revision, reason=reason)
        with self.store.transaction():
            self.store.get_entity(session, scope_id, entity_id)
            def action():
                current = self.get(session, scope_id, entity_id=entity_id)
                if current['revision'] != expected_revision: fail('REVISION_CONFLICT', 'Aliases changed; read their independent current revision.')
                if append:
                    planned = plan_append(entity_id, current, proposed)
                    result = planned['aliases']
                else: result = proposed
                if len(result) > 128 or len(encode(result).encode()) > 262144: fail('INPUT_INVALID', 'Alias union exceeds capacity; no old alias was removed.')
                changed = result != current['aliases']
                value = dict(entity_id=entity_id, revision=current['revision']+int(changed), aliases=result,
                    previous_revision=current['revision'], previous_aliases=current['aliases'], changed=changed)
                if changed:
                    record = self.store.record_source(session, scope_id, system=SYSTEM, external_id=entity_id, content=encode(result),
                        expected_revision=expected_revision, operation_id='entity-alias-source:'+digest(operation_id))
                    if record['revision'] != value['revision']: fail('IMPORT_INTEGRITY', 'Alias source differs from planned version.')
                return value
            kind = 'entity.aliases_append' if append else 'entity.aliases_set'
            return self._visible(session, scope_id, self.store._command(session, scope_id, 'write', operation_id, kind, payload, action))

    def set(self, session, scope_id, *, entity_id, aliases, expected_revision, reason, operation_id):
        return self._write(session, scope_id, entity_id=entity_id, aliases=aliases, expected_revision=expected_revision, reason=reason, operation_id=operation_id, append=False)

    def append(self, session, scope_id, *, entity_id, aliases, expected_revision, reason, operation_id):
        return self._write(session, scope_id, entity_id=entity_id, aliases=aliases, expected_revision=expected_revision, reason=reason, operation_id=operation_id, append=True)

    def candidates(self, session, scope_id, *, alias, limit=25, after_entity_id=None):
        key = normalize(alias)['normalized_alias']
        if type(limit) is not int or not 1 <= limit <= 100: fail('INPUT_INVALID', 'Use a candidate page of 1 to 100.')
        if after_entity_id is not None and (not isinstance(after_entity_id, str) or text(after_entity_id, 'after_entity_id') != after_entity_id): fail('INPUT_INVALID', 'Use an exact entity cursor.')
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            rows = self.store.db.execute('''SELECT a.entity_id,a.source_revision FROM entity_aliases a INDEXED BY entity_alias_candidates
                JOIN sources s ON s.id=a.source_id AND s.scope_id=a.scope_id AND s.current_revision=a.source_revision
                WHERE a.scope_id=? AND a.normalized_alias=? AND a.entity_id>? ORDER BY a.entity_id LIMIT ?''',
                (scope_id, key, after_entity_id or '', limit+1)).fetchall()
            # Stop rules apply before returning even pagination metadata. No
            # guessed identity reuse, silent empty fallback or stopped aliases.
            items = []
            for row in rows:
                current = self.get(session, scope_id, entity_id=row['entity_id'], aliases_revision=row['source_revision'])
                if not any(a['normalized_alias'] == key for a in current['aliases']): fail('IMPORT_INTEGRITY', 'Candidate differs from its bound alias version.')
                items.append(dict(entity_id=row['entity_id'], aliases_revision=row['source_revision']))
            more = len(items) > limit
            return dict(normalized_alias=key, items=items[:limit], has_more=more,
                next_after=items[limit-1]['entity_id'] if more else None, candidate_only=True, identity_proven=False)
