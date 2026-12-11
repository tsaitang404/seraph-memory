"""Schema77 durable scope epochs; no business rows or dynamic installation.

Scope ownership follows declared foreign keys up to the nearest scoped parent.
Unowned/global control tables retain the ordinary global mutation fence.
"""
import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from .core import fail, digest

TABLE = 'scope_mutation_epochs'
PREFIX = 'scope_mutation_track_'
TABLE_SQL = '''CREATE TABLE scope_mutation_epochs (
 scope_id TEXT NOT NULL PRIMARY KEY REFERENCES scopes(id),
 revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=1)
)'''


def quoted(value): return '"'+value.replace('"','""')+'"'


def guards():
    return {
        'scope_epoch_no_replace': f"CREATE TRIGGER scope_epoch_no_replace BEFORE INSERT ON {TABLE} WHEN NEW.revision<>1 OR EXISTS(SELECT 1 FROM {TABLE} WHERE scope_id=NEW.scope_id) BEGIN SELECT RAISE(ABORT,'Scope epochs only initialize once.'); END",
        'scope_epoch_monotonic': f"CREATE TRIGGER scope_epoch_monotonic BEFORE UPDATE ON {TABLE} WHEN NEW.scope_id<>OLD.scope_id OR typeof(NEW.revision)<>'integer' OR NEW.revision<>OLD.revision+1 BEGIN SELECT RAISE(ABORT,'Scope epochs only advance.'); END",
        'scope_epoch_no_delete': f"CREATE TRIGGER scope_epoch_no_delete BEFORE DELETE ON {TABLE} BEGIN SELECT RAISE(ABORT,'Retain scope epoch.'); END",
    }


@dataclass(frozen=True)
class ScopeMutationPlan:
    # Each route is a chain of FK joins ending at scope_id (or scopes.id).
    routes: dict
    global_tables: tuple

    @classmethod
    def inspect(cls, db):
        rows = db.execute('PRAGMA main.table_list').fetchall()
        names = sorted(r[1] for r in rows if r[0]=='main' and r[2]=='table'
            and not r[1].startswith('sqlite_') and r[1] not in (TABLE, 'read_mutation_events', 'operations'))
        if len(names)>512: fail('SCOPE_TRACKING_LIMIT', 'Complete scope schema exceeds its table budget.')
        info = {name:db.execute('PRAGMA table_info('+quoted(name)+')').fetchall() for name in names}
        primary = {name:[r[1] for r in sorted(info[name], key=lambda r:r[5]) if r[5]] for name in names}
        edges = {}
        for name in names:
            groups = {}
            for row in db.execute('PRAGMA foreign_key_list('+quoted(name)+')'):
                if row[2] in info: groups.setdefault(row[0], []).append(row)
            edges[name] = []
            for rows in groups.values():
                rows.sort(key=lambda r:r[1]); parent=rows[0][2]
                pairs=tuple((r[3],r[4] or primary[parent][r[1]]) for r in rows)
                edges[name].append((parent,pairs))
        def own(name):
            if name=='scopes': return 'id'
            return 'scope_id' if any(r[1]=='scope_id' for r in info[name]) else None
        def paths(name, seen):
            if len(seen)>32: fail('SCOPE_TRACKING_LIMIT', 'Scope ownership exceeds its complete path budget.')
            result=[]
            for parent,pairs in edges[name]:
                if parent in seen: continue
                column=own(parent)
                if column: result.append((((parent,pairs),),column))
                else:
                    for chain,column in paths(parent,seen|{parent}):result.append((((parent,pairs),)+chain,column))
                if len(result)>128: fail('SCOPE_TRACKING_LIMIT', 'Scope ownership exceeds its route budget.')
            return result
        routes={};global_tables=[]
        for name in names:
            column=own(name)
            inherited=paths(name,{name})
            # Composite FKs equating the owner's scope column are already
            # covered by the direct value, even while a deferred parent is absent.
            if column:
                inherited=[(chain,end) for chain,end in inherited if not (len(chain)==1 and (column,end) in chain[0][1])]
            found=([ ((),column) ] if column else [])+inherited
            # A nullable queue pointer is an observation, not exclusive ownership.
            # Keep global index/meta controls globally fenced even if a pointer exists.
            if name in ('lexical_canonical_generation',): found=[]
            if found:routes[name]=tuple(found)
            else:global_tables.append(name)
        return cls(routes,tuple(global_tables))

    @staticmethod
    def owners(routes, record):
        selects=[]
        for chain,column in routes:
            if not chain:
                selects.append(f'SELECT {record}.{quoted(column)} AS scope_id')
                continue
            clauses=[];previous=record
            for index,(parent,pairs) in enumerate(chain):
                alias='scope_parent_'+str(index)
                conditions=' AND '.join(f'{alias}.{quoted(target)}={previous}.{quoted(source)}' for source,target in pairs)
                clauses.append(('FROM ' if index==0 else 'JOIN ')+quoted(parent)+' '+alias+(' WHERE ' if index==0 else ' ON ')+conditions)
                previous=alias
            # FROM ... WHERE ... cannot precede subsequent JOIN clauses.
            first=clauses[0];where=first.split(' WHERE ',1)[1];clauses[0]=first.split(' WHERE ',1)[0]
            selects.append('SELECT '+previous+'.'+quoted(column)+' AS scope_id '+' '.join(clauses)+' WHERE '+where)
        return ' UNION '.join(selects)

    def trigger_statements(self):
        for name,routes in sorted(self.routes.items()):
            for operation in ('INSERT','UPDATE','DELETE'):
                records=('OLD','NEW') if operation=='UPDATE' else ('OLD',) if operation=='DELETE' else ('NEW',)
                owners=' UNION '.join(self.owners(routes,r) for r in records)
                select='SELECT scope_id FROM ('+owners+') WHERE scope_id IS NOT NULL'
                timing='AFTER' if operation=='INSERT' else 'BEFORE'
                trigger=PREFIX+name+'_'+operation.lower()
                yield 'CREATE TRIGGER '+quoted(trigger)+' '+timing+' '+operation+' ON '+quoted(name)+' BEGIN\n '+f'UPDATE {TABLE} SET revision=revision+1 WHERE scope_id IN ({select});\n '+f'INSERT INTO {TABLE}(scope_id,revision) SELECT scope_id,1 FROM ({owners}) WHERE scope_id IN (SELECT id FROM scopes) AND scope_id NOT IN (SELECT scope_id FROM {TABLE});\nEND'

    def statements(self):
        return (TABLE_SQL,*guards().values(),f'INSERT INTO {TABLE}(scope_id,revision) SELECT id,1 FROM scopes',*self.trigger_statements())


@lru_cache(maxsize=1)
def expected_objects():
    sql=Path(__file__).with_name('migration_v77.sql').read_text();result={};statement=''
    for line in sql.splitlines(keepends=True):
        statement+=line
        if sqlite3.complete_statement(statement):
            match=re.search(r'CREATE (?:TABLE|TRIGGER) (?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_]*))',statement)
            if match:result[match[1] or match[2]]=statement[match.start():].strip().rstrip(';')
            statement=''
    if statement.strip():fail('SCOPE_TRACKING_SCHEMA','Incomplete native scope tracking definition.')
    for number in (79,85,86,87,88,89,91):
        extension=Path(__file__).with_name(f'migration_v{number}.sql').read_text(); statement=''
        for line in extension.splitlines(keepends=True):
            statement+=line
            if sqlite3.complete_statement(statement):
                match=re.search(r'CREATE TRIGGER \"(scope_mutation_track_[^\"]+)\"',statement)
                if match: result[match[1]]=statement[match.start():].strip().rstrip(';')
                statement=''
    result['sqlite_autoindex_'+TABLE+'_1']=None
    return result


def without_owned_hooks(rows):
    """Separate independently pinned scope observers from a business contract.

    Only the exact native SQL is excluded. Unknown/weakened lookalike hooks
    remain visible to the older closed-schema check and are rejected.
    """
    expected=expected_objects()
    return {name:sql for name,sql in rows if not (name.startswith(PREFIX) and expected.get(name)==sql)}


def audit(store):
    expected=expected_objects()
    actual={r[0]:r[1] for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name=? OR name GLOB ? OR name IN ('scope_epoch_no_replace','scope_epoch_monotonic','scope_epoch_no_delete')",(TABLE,PREFIX+'*'))}
    # The exact persisted hooks also have to cover the current complete schema.
    plan=ScopeMutationPlan.inspect(store.db)
    computed={re.search(r'CREATE TRIGGER "([^"]+)"',s)[1]:s for s in plan.trigger_statements()
        if re.search(r'CREATE TRIGGER "([^"]+)"',s)[1] in expected}
    hooks={k:v for k,v in actual.items() if k.startswith(PREFIX)}
    # Preserve supported historical extensions without dynamically installing
    # observers. Their ordinary journal remains a conservative global fence.
    native={name[len(PREFIX):].rsplit('_',1)[0] for name in expected if name.startswith(PREFIX)}
    global_tables=tuple(sorted(set(plan.global_tables)|(set(plan.routes)-native)))
    return dict(intact=actual==expected and hooks==computed,global_tables=global_tables)


def verify_schema(store):
    if not audit(store)['intact']:fail('SCHEMA_VERSION','Native scope epoch tracking is missing or incompatible.')
    if store.db.execute('SELECT 1 FROM scopes s LEFT JOIN scope_mutation_epochs e ON e.scope_id=s.id WHERE e.scope_id IS NULL LIMIT 1').fetchone():
        fail('SCHEMA_VERSION','A native scope is missing its durable mutation epoch.')


def capture(store, scope):
    if not store.db.in_transaction or store._transaction_token is None:fail('SPLIT_EXECUTION_CONTEXT','Inspect scope epochs in an authorized snapshot.')
    state=audit(store)
    if not state['intact']:fail('SCOPE_TRACKING_REQUIRED','Complete native scope tracking is required.')
    row=store.db.execute('SELECT revision FROM scope_mutation_epochs WHERE scope_id=?',(scope,)).fetchone()
    if row is None:fail('SCOPE_TRACKING_REQUIRED','The scope mutation epoch is unavailable.')
    from .core import encode
    control=store.db.execute('SELECT coalesce(max(sequence),0) FROM read_mutation_events WHERE table_name IN (SELECT value FROM json_each(?))',(encode(state['global_tables']),)).fetchone()[0]
    return dict(schema='seraph.scope-mutation-guard/1',scope_id=scope,revision=row[0],global_control_frontier=control,
        ownership_policy_fingerprint=digest(dict(globals=state['global_tables'],hooks=sorted(expected_objects()))))
