"""Connection-local main-database revision observations, never authorization.

SQLite documents data_version as comparable only on the same connection:
https://www.sqlite.org/pragma.html#pragma_data_version
Capture after anchoring the managed read snapshot. Only native mode=ro readers
are eligible; writer commits do not change their own data_version.
"""
from dataclasses import dataclass
import threading


@dataclass(frozen=True, eq=False)
class ReaderDatabaseVersion:
    store: object
    connection: object
    transaction: object
    thread: int
    data_version: int
    changes: int

    @classmethod
    def capture(cls, store):
        if (not getattr(store, '_reader', False) or not store.db.in_transaction
                or store._transaction_token is None or store._depth < 1):
            raise ValueError('A managed native read-only snapshot is required.')
        if (store.db.execute('PRAGMA query_only').fetchone()[0] != 1
                or store.db.execute('PRAGMA read_uncommitted').fetchone()[0] != 0
                or [row[1] for row in store.db.execute('PRAGMA database_list')] != ['main']):
            raise ValueError('Only an isolated read-only main database can be certified.')
        # Schema reads pin the SQLite snapshot before observing its local
        # data_version; identity verification also rejects path/schema changes.
        store.verify_reader_identity()
        value = store.db.execute('PRAGMA main.data_version').fetchone()
        if value is None or type(value[0]) is not int:
            raise ValueError('Database revision observation is unavailable.')
        return cls(store, store.db, store._transaction_token, threading.get_ident(), value[0], store.db.total_changes)

    def active(self):
        return (self.thread == threading.get_ident() and self.store.db is self.connection
                and self.store._transaction_token is self.transaction
                and self.connection.in_transaction and self.store._depth > 0
                and self.connection.total_changes == self.changes)

    def matches_prior(self, prior):
        """Compare DB observations only, with this observation currently active.

        Caller must separately recheck identity/authorization, query binding,
        complete temporal coverage and result ownership before any reuse.
        """
        return (type(prior) is ReaderDatabaseVersion and self.active()
                and prior.store is self.store and prior.connection is self.connection
                and prior.changes == self.changes
                and prior.data_version == self.data_version)
