"""Bounded read-only FTS shadow fingerprint, not knowledge eligibility.

This observes the global physical lexical index on one native reader. It does
not certify ordinary tables, index coverage against canonical facts, authorization
for another request, or time. No content, tokens, or postings are returned.
"""
from dataclasses import dataclass,field
import hashlib,json,sqlite3,struct
from .reader_version import ReaderDatabaseVersion

_TABLES={
    'lexical_fts_data':(('id','block'),('id',)),
    'lexical_fts_idx':(('segid','term','pgno'),('segid','term')),
    'lexical_fts_docsize':(('id','sz'),('id',)),
    'lexical_fts_config':(('k','v'),('k',)),
}


def _quoted(name):return '"'+name.replace('"','""')+'"'


def _cell(value):
    if value is None:return b'n',b''
    if type(value) is int:return b'i',str(value).encode('ascii')
    if type(value) is float:return b'f',struct.pack('>d',value)
    if type(value) is str:return b't',value.encode('utf-8')
    if type(value) is bytes:return b'b',value
    raise ValueError('Unsupported SQLite fingerprint value.')


@dataclass(frozen=True,slots=True)
class FtsShadowSnapshot:
    version: object = field(repr=False)
    principal_id: str
    scope_id: str
    schema_version: int
    fingerprint: bytes = field(repr=False)
    table_rows: tuple = field(repr=False)
    bytes_hashed: int

    @classmethod
    def capture(cls,store,session,scope_id,*,max_rows=250000,max_bytes=64*1024*1024,max_cell_bytes=1024*1024):
        if (type(max_rows) is not int or not 1<=max_rows<=1000000
            or type(max_bytes) is not int or not 512<=max_bytes<=256*1024*1024
            or type(max_cell_bytes) is not int or not 1<=max_cell_bytes<=8*1024*1024):
            raise ValueError('Use bounded FTS snapshot budgets.')
        store._authorize(session,scope_id,'read')
        version=ReaderDatabaseVersion.capture(store)
        try:
            names=('lexical_fts',*sorted(_TABLES))
            inventory={row[1]:row[2] for row in store.db.execute('PRAGMA main.table_list') if row[0]=='main' and row[1].startswith('lexical_fts')}
            if inventory!={'lexical_fts':'virtual',**{name:'shadow' for name in _TABLES}}:return None
            definitions=[tuple(row) for row in store.db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master WHERE tbl_name IN ('+','.join('?' for _ in names)+') ORDER BY type,name',names)]
            encoded=json.dumps(definitions,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')
            used=len(encoded);total=0;counts=[];result=hashlib.sha256()
            if used>max_bytes:return None
            result.update(encoded)
            for name,(columns,primary) in sorted(_TABLES.items()):
                info=store.db.execute('PRAGMA main.table_info('+_quoted(name)+')').fetchall()
                if tuple(row[1] for row in info)!=columns or tuple(row[1] for row in sorted(info,key=lambda row:row[5]) if row[5])!=primary:return None
                marker=name.encode('ascii');result.update(len(marker).to_bytes(8,'big'));result.update(marker);used+=8+len(marker)
                if used>max_bytes:return None
                # CASE prevents a malformed/oversized cell from being copied
                # into Python merely to discover that the budget was exceeded.
                selected=','.join('CASE WHEN length(CAST('+_quoted(col)+' AS BLOB))<=? THEN '+_quoted(col)+' ELSE NULL END,length(CAST('+_quoted(col)+' AS BLOB))' for col in columns)
                sql='SELECT '+selected+' FROM '+_quoted(name)+' ORDER BY '+','.join(_quoted(col) for col in primary)+' LIMIT ?'
                cursor=store.db.execute(sql,(*(min(max_cell_bytes,max_bytes) for _ in columns),max_rows-total+1))
                count=0
                try:
                    for row in cursor:
                        if total>=max_rows:return None
                        result.update(b'r');used+=1
                        for index in range(len(columns)):
                            value,length=row[index*2:index*2+2]
                            if length is not None and length>min(max_cell_bytes,max_bytes):return None
                            tag,data=_cell(value);used+=9+len(data)
                            if used>max_bytes:return None
                            result.update(tag);result.update(len(data).to_bytes(8,'big'));result.update(data)
                        total+=1;count+=1
                finally:cursor.close()
                counts.append((name,count))
            schema_version=store.db.execute('PRAGMA main.schema_version').fetchone()[0]
            return cls(version,session.principal_id,scope_id,schema_version,result.digest(),tuple(counts),used)
        except (sqlite3.DatabaseError,ValueError,TypeError,UnicodeError):return None

    def matches_prior(self,prior,session):
        if (type(prior) is not FtsShadowSnapshot or session.principal_id!=self.principal_id
            or prior.principal_id!=self.principal_id or prior.scope_id!=self.scope_id
            or prior.version.store is not self.version.store or prior.version.connection is not self.version.connection
            or not self.version.active()):return False
        self.version.store._authorize(session,self.scope_id,'read')
        return self.schema_version==prior.schema_version and self.fingerprint==prior.fingerprint
