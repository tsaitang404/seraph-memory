"""Bounded FK metadata census inside an authorized, read-only transaction.

This follows declared database dependencies, not opaque JSON, source text or
plugin behavior. Returned fingerprints cover selected metadata, not row bodies.
"""
import json,math,hashlib
from collections import defaultdict
from .core import fail


def quoted(value):return '"'+value.replace('"','""')+'"'


class EntityReferenceInventory:
    STATES=frozenset({'prepared','pending','queued','running','retry_wait','failed','completed','cancelled',
        'confirmed','conflict','unchanged','push','pull','applied','expected_present','target_present',
        'accepted','disputed','retracted','verified','needs_review','rejected','unassessed','superseded','stale'})

    def __init__(self,store):
        self.store=store;self.db=store.db
        if not self.db.in_transaction or not self.db.execute('PRAGMA query_only').fetchone()[0]:
            fail('MERGE_PREVIEW_CONTEXT','Reference inventory requires an active read-only snapshot.')
        self.schema_version=self.db.execute('PRAGMA schema_version').fetchone()[0]
        tables=[r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        self.info={t:list(self.db.execute('PRAGMA table_info('+quoted(t)+')')) for t in tables}
        self.columns={t:{r[1] for r in rows} for t,rows in self.info.items()}
        self.primary={t:[r[1] for r in sorted(rows,key=lambda r:r[5]) if r[5]] for t,rows in self.info.items()}
        self.incoming=defaultdict(list);self.edges=[]
        for child in tables:
            groups=defaultdict(list)
            for row in self.db.execute('PRAGMA foreign_key_list('+quoted(child)+')'):groups[row['id']].append(row)
            for rows in groups.values():
                rows.sort(key=lambda r:r['seq']);parent=rows[0]['table'];pairs=[]
                for row in rows:
                    target=row['to']
                    if target is None:
                        keys=self.primary.get(parent,[])
                        if row['seq']>=len(keys):fail('MAPPING_INTEGRITY','Foreign-key target inventory is invalid.')
                        target=keys[row['seq']]
                    pairs.append((row['from'],target));self.edges.append((child,row['from'],parent,target))
                self.incoming[parent].append((child,tuple(pairs)))

    def entity_columns(self):
        known={('entities','id')}
        while True:
            added={(t,c) for t,c,p,k in self.edges if (p,k) in known}-known
            if not added:return known-{('entities','id')}
            known.update(added)

    def _fields(self,table):
        if not self.primary.get(table):fail('MERGE_REFERENCE_SCHEMA','Dependent table has no declared primary key.')
        return sorted(set(self.primary[table])|(self.columns[table]&{'scope_id','revision','current_revision','mapping_revision','state','status'}))

    def _metadata(self,row,fields):
        result={key:row[key] for key in fields}
        if any(type(v) not in (str,int,float,type(None)) or type(v) is float and not math.isfinite(v) for v in result.values()):
            fail('MERGE_REFERENCE_SCHEMA','Reference metadata contains an unsupported scalar type.')
        return result

    @staticmethod
    def _serialized(value):
        try:return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        except (TypeError,ValueError,UnicodeError):fail('MERGE_REFERENCE_SCHEMA','Reference metadata cannot be encoded safely.')

    def census(self,scope,roots,*,max_rows=20000,max_edges=80000,max_bytes=8*1024*1024):
        """Roots are (table, primary-key dict, source/target origin set).

        Bounds cover unique rows, matched FK edges and serialized metadata;
        they are not a process RSS guarantee. No partial census is returned.
        """
        if not self.db.in_transaction or not self.db.execute('PRAGMA query_only').fetchone()[0]:
            fail('MERGE_PREVIEW_CONTEXT','Reference inventory requires an active read-only snapshot.')
        if self.db.execute('PRAGMA schema_version').fetchone()[0]!=self.schema_version:
            fail('MERGE_REFERENCE_SCHEMA','Rebuild the reference inventory after a schema change.')
        if any(type(v) is not int or v<1 for v in (max_rows,max_edges,max_bytes)):fail('INPUT_INVALID','Use positive reference inventory budgets.')
        seen=defaultdict(dict);frontier=defaultdict(list);row_count=edge_count=byte_count=0
        def add(table,row,origins,pending):
            nonlocal row_count,byte_count
            fields=self._fields(table);metadata=self._metadata(row,fields)
            key=tuple(metadata[c] for c in self.primary[table])
            if any(v is None for v in key):fail('MAPPING_INTEGRITY','Reference primary key is incomplete.')
            old=seen[table].get(key)
            delta=set(origins)-(old[1] if old else set())
            if not delta:return
            combined=set(origins)|(old[1] if old else set())
            if old is not None and old[0]!=metadata:fail('MAPPING_INTEGRITY','Reference metadata changed inside the snapshot.')
            cost=len(self._serialized([list(key),metadata,sorted(combined)]))+64
            byte_count+=cost-(old[2] if old else 0)
            if old is None:row_count+=1
            if row_count>max_rows or byte_count>max_bytes:fail('MERGE_PREVIEW_LIMIT','Reference census exceeds its complete-inventory budget.')
            seen[table][key]=(metadata,combined,cost)
            pending[table].append((metadata,delta))
        for table,key,origins in roots:
            if table not in self.info or not origins or not set(origins)<={'source','target'}:fail('INPUT_INVALID','Use known reference roots and origins.')
            pk=self.primary[table];fields=self._fields(table)
            if set(key)!=set(pk):fail('INPUT_INVALID','Supply exact declared primary-key fields.')
            where=' AND '.join(quoted(c)+'=?' for c in pk)
            args=tuple(key[c] for c in pk)
            if 'scope_id' in self.columns[table]:where+=' AND scope_id=?';args+=(scope,)
            row=self.db.execute('SELECT '+','.join(quoted(c) for c in fields)+' FROM '+quoted(table)+' WHERE '+where,args).fetchone()
            if row is None:fail('MAPPING_INTEGRITY','A scoped reference root is unavailable.')
            add(table,row,origins,frontier)
        while frontier:
            following=defaultdict(list)
            for parent,deltas in frontier.items():
                pk=self.primary[parent]
                for offset in range(0,len(deltas),64):
                    batch=deltas[offset:offset+64]
                    payload=json.dumps([[row[c] for c in pk] for row,_ in batch],ensure_ascii=False,allow_nan=False)
                    root_join=' AND '.join('p.'+quoted(c)+"=json_extract(k.value,'$["+str(i)+"]')" for i,c in enumerate(pk))
                    for child,pairs in self.incoming[parent]:
                        fields=self._fields(child)
                        join=' AND '.join('p.'+quoted(to)+'=c.'+quoted(source) for source,to in pairs)
                        base=' FROM json_each(?) k JOIN '+quoted(parent)+' p ON '+root_join+' JOIN '+quoted(child)+' c ON '+join
                        if 'scope_id' in self.columns[child]:
                            if self.db.execute('SELECT 1'+base+' WHERE c.scope_id IS NOT ? LIMIT 1',(payload,scope)).fetchone():
                                fail('MAPPING_INTEGRITY','A cross-scope dependent reference prevents complete inventory.')
                            where=' WHERE c.scope_id=?';args=(payload,scope)
                        else:where='';args=(payload,)
                        sql='SELECT '+','.join('c.'+quoted(c) for c in fields)+',k.key AS __parent_slot'+base+where+' LIMIT ?'
                        rows=self.db.execute(sql,(*args,max_edges-edge_count+1)).fetchall()
                        edge_count+=len(rows)
                        if edge_count>max_edges:fail('MERGE_PREVIEW_LIMIT','Reference traversal exceeds its matched-edge budget.')
                        for row in rows:add(child,row,batch[row[-1]][1],following)
            frontier=following
        tables=[]
        for table,records in sorted(seen.items()):
            states=defaultdict(lambda:defaultdict(int));metadata=[]
            for key,(row,origins,_) in records.items():
                for field in ('state','status'):
                    if field in row:states[field][row[field] if row[field] in self.STATES else 'other']+=1
                metadata.append([list(key),row,sorted(origins)])
            metadata.sort(key=lambda value:json.dumps(value[0],sort_keys=True,ensure_ascii=False))
            fingerprint=hashlib.sha256()
            for value in metadata:
                encoded=self._serialized(value);fingerprint.update(len(encoded).to_bytes(8,'big'));fingerprint.update(encoded)
            tables.append({'table':table,'rows':len(records),'source_rows':sum('source' in v[1] for v in records.values()),
                           'target_rows':sum('target' in v[1] for v in records.values()),'states':{field:dict(sorted(values.items())) for field,values in sorted(states.items())},
                           'metadata_fingerprint':fingerprint.hexdigest()})
        return {'schema':'seraph.entity-reference-census/1','tables':tables,'rows':row_count,'matched_edges':edge_count,
                'serialized_metadata_budget_cost':byte_count,'coverage':'declared_foreign_keys_only'}
