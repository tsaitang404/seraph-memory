#!/usr/bin/env python3
"""Offline snapshot compatibility rehearsal, NOT a production migration command.

Reads an existing redacted prototype snapshot. All target data is written to a
new temporary DB under this repository's artifacts and removed before return.
Only structural counts/error codes are emitted, never source text or IDs.
"""
from collections import Counter
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from seraph_platform import PlatformStore, Session, PlatformError, JobQueue


def masked(value):
    return any(marker in str(value) for marker in ('涉及凭据的内容未导入', '已隐藏不透明值', '已脱敏', '保留来源标识'))


def assess(snapshot):
    entities, memories = snapshot['entities'], snapshot['memories']
    scratch = ROOT / 'artifacts' / 'migration-assessment'
    scratch.mkdir(parents=True, exist_ok=True)
    skipped, failures = Counter(), Counter()
    mapping, assertions = {}, set()
    entity_count = memory_count = 0
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        store = PlatformStore(Path(tmp) / 'rehearsal.db')
        try:
            owner = store.bootstrap('Offline rehearsal', 'Local assessor')
            session = Session(owner['principal_id'])
            scope = store.create_scope(session, 'redacted-snapshot')
            with store.transaction():
                for index, entity in enumerate(entities):
                    if masked(entity.get('name', '')):
                        skipped['redacted_entities'] += 1
                        continue
                    try:
                        result = store.create_entity(session, scope, namespace='prototype.entity/1',
                            external_key=entity['id'], type_key=entity.get('type') or 'unknown',
                            name=entity.get('name', ''), operation_id=f'entity-{index}')
                        mapping[entity['id']] = result['entity_id']
                        entity_count += 1
                    except PlatformError as exc:
                        failures['entity:'+exc.code] += 1
                for index, memory in enumerate(memories):
                    content = memory.get('text', '')
                    if masked(content):
                        skipped['redacted_memories'] += 1
                        continue
                    if not content.strip():
                        skipped['empty_memories'] += 1
                        continue
                    structured = bool(memory.get('subject') and memory.get('target'))
                    if structured and any(memory[k] not in mapping for k in ('subject','target')):
                        skipped['relations_with_unavailable_entities'] += 1
                        continue
                    body = {'text':content, 'kind':memory.get('kind', 'fact')}
                    if structured:
                        body.update(subject_id=mapping[memory['subject']], predicate=memory.get('predicate'),
                                    object_entity_id=mapping[memory['target']])
                    try:
                        # A source + its assertion are one unit, including rejected long notes.
                        with store.transaction():
                            source = store.record_source(session, scope, system='prototype.snapshot/1',
                                external_id=memory['id'], content=content, operation_id=f'source-{index}')
                            result = store.create_assertion(session, scope, body=body,
                                source_id=source['source_id'], source_revision=1, operation_id=f'assertion-{index}')
                        memory_count += 1
                        assertions.add(result['assertion_id'])
                    except PlatformError as exc:
                        failures['memory:'+exc.code] += 1
            queue = JobQueue(store)
            dispatched = 0
            while True:
                batch = queue.dispatch(session, scope, consumer='rehearsal.extract.v1',
                                       event_types=['source.recorded'], limit=1000)
                dispatched += len(batch)
                if not batch:
                    break
            report = {
                'sourceReadOnly':True, 'targetTemporary':True, 'productionMigration':False,
                'inputEntities':len(entities), 'inputMemories':len(memories),
                'loadedEntities':entity_count, 'loadedMemoryRecords':memory_count,
                'uniqueAssertions':len(assertions), 'reusedAssertionIdentities':memory_count-len(assertions),
                'skipped':dict(skipped), 'failures':dict(failures),
                'sourceJobsDispatched':dispatched,
                'acceptedL3Records':store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],
                'foreignKeyViolations':len(store.db.execute('PRAGMA foreign_key_check').fetchall()),
                'integrity':store.db.execute('PRAGMA integrity_check').fetchone()[0],
            }
        finally:
            store.close()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path, help='Existing redacted prototype JSON, read only')
    args = parser.parse_args()
    print(json.dumps(assess(json.loads(args.snapshot.read_text())), ensure_ascii=False, indent=2))
