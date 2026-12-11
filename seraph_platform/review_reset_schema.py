"""Pinned review parent rebuild; append-only unassessed restoration semantics."""
import hashlib
import json
from functools import lru_cache
from contextlib import closing
from pathlib import Path
from .core import fail

TRIGGERS=('review_no_update','review_no_delete','read_mutation_track_review_revisions_insert',
          'read_mutation_track_review_revisions_update','read_mutation_track_review_revisions_delete')


def rebuild_hint(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='platform_meta'").fetchone():return False
    row=db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
    return bool(row and row[0] in ('71','72','73'))


def related(db):
    rows=db.execute("""SELECT name,sql FROM sqlite_master WHERE name='review_revisions' OR tbl_name='review_revisions'
        OR (type IN ('table','trigger','view') AND instr(lower(sql),'review_revisions')>0)""").fetchall()
    from .scope_mutation_tracking import without_owned_hooks
    return {name:(sql.replace('CREATE TABLE "review_revisions"','CREATE TABLE review_revisions',1) if name=='review_revisions' and sql else sql) for name,sql in without_owned_hooks(rows).items()}


@lru_cache(maxsize=1)
def predecessor_schema():
    from .trilium_mapping_schema import _empty_predecessor
    with closing(_empty_predecessor()) as db:
        for number in (71,72,73):db.executescript(Path(__file__).with_name(f'migration_v{number}.sql').read_text())
        return related(db)


@lru_cache(maxsize=1)
def target_schema():
    old=predecessor_schema();result=dict(old)
    table=old['review_revisions']
    needle="status IN ('needs_review','verified','rejected')"
    if table.count(needle)!=1:fail('SCHEMA_VERSION','Unexpected predecessor review status contract.')
    table=table.replace(needle,"status IN ('needs_review','verified','rejected','unassessed')")
    tail="CHECK(status!='verified' OR confidence IS NOT NULL)"
    if table.count(tail)!=1:fail('SCHEMA_VERSION','Unexpected predecessor review confidence contract.')
    result['review_revisions']=table.replace(tail,tail+",\n CHECK(status!='unassessed' OR (confidence IS NULL AND evidence_json='[]'))")
    return result


def inventory(db):
    result={}
    for table,order in (('review_revisions','assertion_id,revision'),('review_heads','assertion_id')):
        count=0;hashed=hashlib.sha256()
        for row in db.execute('SELECT * FROM '+table+' ORDER BY '+order):
            data=json.dumps(tuple(row),ensure_ascii=False,separators=(',',':')).encode()
            hashed.update(str(len(data)).encode()+b':'+data);count+=1
        result[table]=(count,hashed.hexdigest())
    return result


def preflight(store):
    if store.db.execute('PRAGMA foreign_keys').fetchone()[0]:fail('SCHEMA_VERSION','Controlled review rebuild is unavailable.')
    if related(store.db)!=predecessor_schema():fail('SCHEMA_VERSION','Review schema has unreviewed changes; nothing was rebuilt.')
    return inventory(store.db)


def verify(store,before=None):
    if related(store.db)!=target_schema():fail('SCHEMA_VERSION','Review reset schema is missing or incompatible.')
    if before is not None and inventory(store.db)!=before:fail('MIGRATION_INTEGRITY','Review rebuild changed existing review history or heads.')
