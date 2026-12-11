"""Bounded native ordinary-table log intervals, never incremental read authority.

FTS shadows, SQLite bookkeeping, source validity and query/time semantics are
outside this observation. No automatic consumer or Agent tool is provided.
"""
from dataclasses import dataclass,field
import hashlib,json,sqlite3,sys
from .reader_version import ReaderDatabaseVersion
from .read_mutation_tracking import OrdinaryMutationPlan,RETENTION_EVENTS


@dataclass(frozen=True,slots=True)
class OrdinaryMutationInterval:
    first_exclusive: int
    last_inclusive: int
    events: tuple = field(repr=False)
    accounted_bytes: int


@dataclass(frozen=True,slots=True)
class OrdinaryMutationCheckpoint:
    version: object = field(repr=False)
    principal_id: str
    scope_id: str
    schema_version: int
    schema_fingerprint: bytes = field(repr=False)
    tables: tuple = field(repr=False)
    first_sequence: int
    high_water: int
    tail: tuple = field(repr=False)

    @classmethod
    def capture(cls,store,session,scope_id,*,max_schema_bytes=2*1024*1024):
        if type(max_schema_bytes) is not int or not 512<=max_schema_bytes<=8*1024*1024:raise ValueError('Use a bounded schema observation budget.')
        store._authorize(session,scope_id,'read');version=ReaderDatabaseVersion.capture(store)
        try:
            plan=OrdinaryMutationPlan.inspect(store.db)
            if len(plan.tables)>4096 or not plan.audit(store.db)['ordinary_tracking_intact']:return None
            schema=[tuple(row) for row in store.db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name')]
            encoded=json.dumps(schema,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')
            if len(encoded)>max_schema_bytes:return None
            # One statement, same snapshot and complete count. Separate scalar
            # aggregates permit SQLite's endpoint/Count opcodes; combining all
            # three aggregates forces a row-by-row journal scan.
            first,last,count=store.db.execute('SELECT (SELECT min(sequence) FROM read_mutation_events),(SELECT max(sequence) FROM read_mutation_events),(SELECT count(*) FROM read_mutation_events)').fetchone()
            if count==0:first=last=0
            if (type(first) is not int or type(last) is not int or count>RETENTION_EVENTS
                or (count and (first<1 or last-first+1!=count))):return None
            tail=()
            if count:
                row=store.db.execute('SELECT sequence,CASE WHEN length(CAST(table_name AS BLOB))<=200 THEN table_name END,operation FROM read_mutation_events WHERE sequence=?',(last,)).fetchone()
                if row is None or row[1] not in plan.tables or row[2] not in ('INSERT','UPDATE','DELETE'):return None
                tail=tuple(row)
            schema_version=store.db.execute('PRAGMA main.schema_version').fetchone()[0]
            return cls(version,session.principal_id,scope_id,schema_version,hashlib.sha256(encoded).digest(),plan.tables,first,last,tail)
        except (sqlite3.DatabaseError,ValueError,TypeError,UnicodeError):return None

    def since(self,prior,session,*,max_events=4096,max_bytes=1024*1024):
        if (type(max_events) is not int or not 0<=max_events<=RETENTION_EVENTS
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):raise ValueError('Use bounded mutation interval budgets.')
        if (type(prior) is not OrdinaryMutationCheckpoint or session.principal_id!=self.principal_id
            or prior.principal_id!=self.principal_id or prior.scope_id!=self.scope_id
            or prior.version.store is not self.version.store or prior.version.connection is not self.version.connection
            or not self.version.active()):return None
        self.version.store._authorize(session,self.scope_id,'read')
        if (self.schema_version!=prior.schema_version or self.schema_fingerprint!=prior.schema_fingerprint
            or self.tables!=prior.tables or type(prior.high_water) is not int or not 0<=prior.high_water<=self.high_water
            or self.high_water-prior.high_water>max_events
            or (self.high_water>prior.high_water and self.first_sequence>prior.high_water+1)):return None
        db=self.version.store.db
        try:
            if prior.high_water and prior.high_water>=self.first_sequence:
                row=db.execute('SELECT sequence,CASE WHEN length(CAST(table_name AS BLOB))<=200 THEN table_name END,operation FROM read_mutation_events WHERE sequence=?',(prior.high_water,)).fetchone()
                if row is None or tuple(row)!=prior.tail:return None
            events=[];cost=512;expected=prior.high_water+1;known_tables=frozenset(self.tables)
            cursor=db.execute('SELECT sequence,CASE WHEN length(CAST(table_name AS BLOB))<=200 THEN table_name END,operation FROM read_mutation_events WHERE sequence>? AND sequence<=? ORDER BY sequence LIMIT ?',
                              (prior.high_water,self.high_water,max_events+1))
            try:
                for sequence,table,operation in cursor:
                    if type(sequence) is not int or sequence!=expected or table not in known_tables or operation not in ('INSERT','UPDATE','DELETE'):return None
                    event=(sequence,table,operation)
                    cost+=sys.getsizeof(event)+sys.getsizeof(sequence)+sys.getsizeof(table)+sys.getsizeof(operation)+8
                    if len(events)>=max_events or cost>max_bytes:return None
                    events.append(event);expected+=1
            finally:cursor.close()
            if expected!=self.high_water+1:return None
            return OrdinaryMutationInterval(prior.high_water,self.high_water,tuple(events),cost)
        except (sqlite3.DatabaseError,ValueError,TypeError):return None
