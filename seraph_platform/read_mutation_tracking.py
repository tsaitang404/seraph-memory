"""Persistent ordinary-table tracking SQL plan, never automatic installation.

No writer/service currently installs this plan. FTS virtual/shadow tables and
SQLite bookkeeping are explicitly outside its coverage. A later versioned
migration and independent FTS observation are required before incremental reads.
"""
from dataclasses import dataclass

_TABLE='read_mutation_events'
_PREFIX='read_mutation_track_'
_GUARDS=('read_mutation_events_no_update','read_mutation_events_no_delete','read_mutation_events_no_replace')
JOURNAL_SQL='''CREATE TABLE read_mutation_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT CHECK(typeof(sequence)='integer' AND sequence>0),
 table_name TEXT NOT NULL CHECK(typeof(table_name)='text' AND length(table_name)>0),
 operation TEXT NOT NULL CHECK(operation IN ('INSERT','UPDATE','DELETE'))
)'''


def _quoted(value):return '"'+value.replace('"','""')+'"'
def _literal(value):return "'"+value.replace("'","''")+"'"


def _guards():
    for operation in ('UPDATE','DELETE'):
        yield _GUARDS[0 if operation=='UPDATE' else 1],f"CREATE TRIGGER {_GUARDS[0 if operation=='UPDATE' else 1]} BEFORE {operation} ON {_TABLE} BEGIN SELECT RAISE(ABORT,'Mutation history is immutable.'); END"
    yield _GUARDS[2],f"CREATE TRIGGER {_GUARDS[2]} BEFORE INSERT ON {_TABLE} WHEN EXISTS(SELECT 1 FROM {_TABLE} WHERE sequence=NEW.sequence) BEGIN SELECT RAISE(ABORT,'Mutation history is immutable.'); END"


def _tracking(tables):
    for table in tables:
        for operation in ('INSERT','UPDATE','DELETE'):
            name=_PREFIX+table+'_'+operation.lower()
            yield name,'CREATE TRIGGER '+_quoted(name)+' AFTER '+operation+' ON '+_quoted(table)+f' BEGIN INSERT INTO {_TABLE}(table_name,operation) VALUES ('+_literal(table)+','+_literal(operation)+'); END'


def _base_schema(db):
    return tuple(tuple(row) for row in db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name')
        if not row[1].startswith('sqlite_') and row[2]!=_TABLE
        and not (row[0]=='trigger' and (row[1].startswith(_PREFIX) or row[1] in _GUARDS)))


@dataclass(frozen=True,slots=True)
class OrdinaryMutationPlan:
    tables: tuple
    unsupported: tuple
    base_schema: tuple

    @classmethod
    def inspect(cls,db):
        inventory=tuple(tuple(row) for row in db.execute('PRAGMA main.table_list') if row[0]=='main')
        tables=tuple(sorted(row[1] for row in inventory if row[2]=='table' and not row[1].startswith('sqlite_') and row[1]!=_TABLE))
        unsupported=tuple(sorted((row[1],row[2]) for row in inventory if row[2] in ('virtual','shadow') or row[1].startswith('sqlite_')))
        return cls(tables,unsupported,_base_schema(db))

    def statements(self):
        return (JOURNAL_SQL,*(sql for _,sql in _guards()),*(sql for _,sql in _tracking(self.tables)))

    def audit(self,db):
        current=type(self).inspect(db)
        expected=dict((*_guards(),*_tracking(self.tables)))
        actual={name:sql for name,sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'") if name.startswith(_PREFIX) or name in _GUARDS}
        table=db.execute('SELECT sql FROM sqlite_master WHERE type=\'table\' AND name=?',(_TABLE,)).fetchone()
        return {'schema':'seraph.ordinary-mutation-plan/1','ordinary_tables':len(self.tables),
                'ordinary_tracking_intact':current.tables==self.tables and current.base_schema==self.base_schema and table is not None and table[0]==JOURNAL_SQL and actual==expected,
                'unsupported_objects':current.unsupported,'safe_for_incremental_reads':False}
