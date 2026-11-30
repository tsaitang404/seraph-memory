"""Operator helpers for frozen SQLite export and a minimal Hermes config edit.

These helpers do not stop services, initialize platforms, or perform networking.
The caller must own the maintenance window and hold both source write fences.
"""
import json
import yaml


def export_trilium(db, roots, extra_note_ids=()):
    if not roots or len(set(roots)) != len(roots):
        raise ValueError('EXPLICIT_UNIQUE_ROOTS_REQUIRED')
    names = ('noteId', 'title', 'isProtected', 'type', 'mime', 'blobId',
             'dateCreated', 'dateModified', 'utcDateCreated', 'utcDateModified')
    attr_names = ('attributeId', 'noteId', 'type', 'name', 'value', 'position',
                  'utcDateModified', 'isInheritable')
    owned_cache, parents_cache = {}, {}
    def attributes(note_id, chain=()):
        # Match the installed BNote backend: owned, parent inheritable, then
        # template/inherit relations. Clone paths deduplicate by attribute ID.
        if note_id in chain:
            return []
        if len(chain) > 200:
            raise ValueError('ATTRIBUTE_INHERITANCE_DEPTH_LIMIT')
        if note_id not in owned_cache:
            if not db.execute('SELECT 1 FROM notes WHERE noteId=? AND isDeleted=0', (note_id,)).fetchone():
                return []
            owned_cache[note_id] = [dict(zip(attr_names, tuple(row))) for row in db.execute(
                'SELECT '+','.join(attr_names)+' FROM attributes WHERE noteId=? AND isDeleted=0 ORDER BY position,attributeId', (note_id,))]
            parents_cache[note_id] = [row[0] for row in db.execute(
                'SELECT parentNoteId FROM branches WHERE noteId=? AND isDeleted=0 ORDER BY parentNoteId,branchId', (note_id,))]
        next_chain = (*chain, note_id)
        combined = list(owned_cache[note_id])
        if note_id not in ('root', '_hidden'):
            for parent in parents_cache[note_id]:
                combined.extend(a for a in attributes(parent, next_chain) if a['isInheritable'])
        templates = []
        for attribute in combined:
            if attribute['type'] == 'relation' and attribute['name'] in ('template', 'inherit'):
                templates.extend(a for a in attributes(attribute['value'], next_chain)
                                 if not (a['type'] == 'label' and a['name'] in ('template', 'workspaceTemplate')))
        unique = {}
        for attribute in (*combined, *templates):
            unique.setdefault(attribute['attributeId'], {**attribute, 'isInheritable': bool(attribute['isInheritable'])})
        return list(unique.values())
    todo = set(roots) | set(extra_note_ids)
    notes, missing = {}, set()
    while todo:
        note_id = min(todo)
        todo.remove(note_id)
        if note_id in notes or note_id in missing:
            continue
        row = db.execute('SELECT '+','.join(names)+' FROM notes WHERE noteId=? AND isDeleted=0', (note_id,)).fetchone()
        if row is None:
            if note_id in roots:
                raise ValueError('ROOT_NOT_FOUND')
            missing.add(note_id)
            continue
        note = dict(zip(names, tuple(row)))
        if note['isProtected']:
            raise ValueError('PROTECTED_NOTE_REQUIRES_SEPARATE_EXPORT')
        note['isProtected'] = False
        if note['type'] not in ('text', 'code', 'book', 'noteMap', 'relationMap', 'search', 'render'):
            raise ValueError('BINARY_NOTE_REQUIRES_SEPARATE_EXPORT')
        children = db.execute('SELECT branchId,noteId FROM branches WHERE parentNoteId=? AND isDeleted=0 ORDER BY notePosition,branchId', (note_id,)).fetchall()
        parents = db.execute('SELECT branchId,parentNoteId FROM branches WHERE noteId=? AND isDeleted=0 ORDER BY parentNoteId,branchId', (note_id,)).fetchall()
        note['childBranchIds'] = [r[0] for r in children]
        note['childNoteIds'] = [r[1] for r in children]
        note['parentBranchIds'] = [r[0] for r in parents]
        note['parentNoteIds'] = [r[1] for r in parents]
        note['attributes'] = attributes(note_id)
        if note['type'] != 'book':
            blob = None if note['blobId'] is None else db.execute('SELECT content FROM blobs WHERE blobId=?', (note['blobId'],)).fetchone()
            if blob is None or blob[0] is None:
                note['captureContent'] = {'state': 'unavailable', 'reason': 'SQLITE_NULL_BLOB' if note['blobId'] is None else 'SQLITE_MISSING_BLOB'}
            else:
                content = blob[0]
                if isinstance(content, bytes):
                    content = content.decode('utf-8')
                if not isinstance(content, str) or len(content.encode()) > 16000000:
                    raise ValueError('NOTE_CONTENT_LIMIT')
                note['content'] = content
        notes[note_id] = note
        todo.update(set(note['childNoteIds']) - set(notes) - missing)
        if len(notes) + len(todo) > 10000:
            raise ValueError('NOTE_COUNT_LIMIT')
    return {'notes': [notes[k] for k in sorted(notes)]}, sorted(missing)


def patch_profile(original, platform):
    """Change only plugins.seraph.platform, preserving unrelated bytes/secrets."""
    before = yaml.safe_load(original)
    if not isinstance(before, dict) or not isinstance(before.get('plugins', {}).get('seraph'), dict):
        raise ValueError('EXISTING_SERAPH_CONFIGURATION_REQUIRED')
    if before['plugins']['seraph'].get('platform') == platform and ('platform' in before['plugins']['seraph'] or platform is None):
        return original
    def mapping(node, key):
        matches = [(k, v) for k, v in node.value if k.value == key]
        if len(matches) != 1:
            raise ValueError('UNIQUE_CONFIGURATION_KEY_REQUIRED')
        return matches[0]
    node = yaml.compose(original)
    _, plugins = mapping(node, 'plugins')
    seraph_key, seraph = mapping(plugins, 'seraph')
    lines = original.splitlines(keepends=True)
    entries = [(k, v) for k, v in seraph.value if k.value == 'platform']
    if len(entries) > 1:
        raise ValueError('DUPLICATE_PLATFORM_CONFIGURATION')
    if entries:
        start, end = entries[0][0].start_mark.line, entries[0][1].end_mark.line
    else:
        start = end = seraph.end_mark.line
    text = '' if platform is None else yaml.safe_dump({'platform': platform}, sort_keys=False, allow_unicode=True)
    indent = seraph_key.start_mark.column + 2
    inserted = ''.join(' ' * indent + line for line in text.splitlines(keepends=True))
    updated = ''.join(lines[:start]) + inserted + ''.join(lines[end:])
    after = yaml.safe_load(updated)
    expected = json.loads(json.dumps(before))
    if platform is None:
        expected['plugins']['seraph'].pop('platform', None)
    else:
        expected['plugins']['seraph']['platform'] = platform
    if after != expected:
        raise ValueError('UNRELATED_CONFIGURATION_CHANGED')
    return updated
