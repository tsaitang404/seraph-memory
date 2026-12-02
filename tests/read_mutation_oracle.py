"""Expensive full-database test oracle, not an authorized runtime fast path.

Only use synthetic fixtures: this intentionally reads all tables and scopes.
Keep only hashes/counts and never print row values. Include FTS shadow tables,
SQLite sequence state and schema definitions so tests do not assume outbox is
complete. A production incremental certificate must be independently designed.
"""
from dataclasses import dataclass
import hashlib,json


def _digest(value):
    def binary(item):
        if type(item) is bytes:return {'sqlite_blob':item.hex()}
        raise TypeError('Unsupported SQLite inventory value.')
    encoded=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False,default=binary).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class MutationInventory:
    schema_digest: str
    tables: tuple

    @classmethod
    def capture(cls, store):
        with store.transaction(read_only=True):
            objects=store.db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name').fetchall()
            names=[name for kind,name,_,_ in objects if kind=='table']
            rows=[]
            for name in names:
                # Names come from the catalog; quote even unexpected identifiers.
                query='SELECT * FROM "'+name.replace('"','""')+'"'
                hashes=sorted(_digest(tuple(row)) for row in store.db.execute(query))
                rows.append((name,len(hashes),_digest(hashes)))
            return cls(_digest([tuple(row) for row in objects]),tuple(sorted(rows)))

    def changed_tables(self, prior):
        old={name:(count,checksum) for name,count,checksum in prior.tables}
        current={name:(count,checksum) for name,count,checksum in self.tables}
        return frozenset(name for name in old.keys()|current.keys() if old.get(name)!=current.get(name))
