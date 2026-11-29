"""Immutable evidence snapshots shared by cache editing and background dispatch."""
from .core import digest


class SourceArchives:
    def __init__(self, store): self.store=store

    def ensure(self, session, scope_id, source_id, source_revision):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'write')
            old=self.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE scope_id=? AND source_id=? AND source_revision=?',(scope_id,source_id,source_revision)).fetchone()
            if old: return old[0]
            original=self.store.get_source(session,scope_id,source_id,source_revision)
            archived=self.store.record_source(session,scope_id,system='memory.archive/1',
                external_id=digest([source_id,source_revision,original['content_hash']]),content=original['content'],
                external_revision='1',observed_at=original['observed_at'],operation_id=f'archive:{source_id}:{source_revision}')
            self.store.db.execute('INSERT INTO l1_archives VALUES (?,?,?,?,?)',(scope_id,source_id,source_revision,archived['source_id'],self.store.clock()))
            return archived['source_id']
