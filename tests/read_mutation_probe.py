"""Connection-local TEMP trigger experiment for synthetic fixtures only.

Never a runtime certificate: other connections are invisible, schema changes
require fallback, and SQLite's own bookkeeping tables are not trigger targets.
Shadow tables are deliberately excluded: simultaneous shadow triggers crashed
the isolated FTS safety probe on this host. All events contain table/operation
only, no row values or credentials.
"""


def quoted(name):return '"'+name.replace('"','""')+'"'


class MutationProbe:
    def __init__(self, store):
        self.store=store;self.db=store.db;self.triggers=[];self.tables=();self.unsupported_tables=();self.schema_version=None

    def __enter__(self):
        if getattr(self.store,'_reader',False) or self.db.in_transaction:
            raise ValueError('Use an idle synthetic native writer.')
        self.db.execute('CREATE TEMP TABLE seraph_mutation_probe (ordinal INTEGER PRIMARY KEY,table_name TEXT NOT NULL,operation TEXT NOT NULL)')
        try:
            self.schema_version=self.db.execute('PRAGMA main.schema_version').fetchone()[0]
            inventory=list(self.db.execute('PRAGMA main.table_list'))
            self.tables=tuple(sorted(row[1] for row in inventory if row[2]=='table' and not row[1].startswith('sqlite_')))
            self.unsupported_tables=tuple(sorted(row[1] for row in inventory if row[2] in ('shadow','virtual')))
            for number,table in enumerate(self.tables):
                for operation in ('INSERT','UPDATE','DELETE'):
                    name='seraph_mutation_probe_'+str(number)+'_'+operation.lower()
                    literal="'"+table.replace("'","''")+"'"
                    self.db.execute('CREATE TEMP TRIGGER '+quoted(name)+' AFTER '+operation+' ON main.'+quoted(table)+
                        " BEGIN INSERT INTO seraph_mutation_probe(table_name,operation) VALUES ("+literal+",'"+operation+"'); END")
                    self.triggers.append(name)
            return self
        except BaseException:
            self.__exit__(None,None,None);raise

    def events(self):
        return tuple(tuple(row) for row in self.db.execute('SELECT table_name,operation FROM temp.seraph_mutation_probe ORDER BY ordinal'))

    def schema_unchanged(self):
        return self.schema_version==self.db.execute('PRAGMA main.schema_version').fetchone()[0]

    def __exit__(self,*args):
        for name in reversed(self.triggers):self.db.execute('DROP TRIGGER IF EXISTS temp.'+quoted(name))
        self.triggers=[]
        self.db.execute('DROP TABLE IF EXISTS temp.seraph_mutation_probe')
