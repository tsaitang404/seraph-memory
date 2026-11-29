#!/usr/bin/env python3
"""Read-only, redacted local prototype snapshot. Never writes to the source host."""
import argparse
import concurrent.futures
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime, timezone


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'): self.skip += 1
        if tag in ('p', 'li', 'h1', 'h2', 'h3', 'br', 'tr'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script', 'style'): self.skip = max(0, self.skip - 1)
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


SENSITIVE = re.compile(r'password|passwd|api[ _-]?key|\btoken\b|secret|cookie|authorization|bearer|private[ _-]?key|密码|口令|密钥|私钥|验证码|凭据|登录态', re.I)
OPAQUE = re.compile(r'(?<![\w/])[A-Za-z0-9_+/=-]{24,}(?![\w/])')


def redact(value):
    text = str(value or '')
    if '<' in text and '>' in text:
        p = PlainText(); p.feed(text); text = ''.join(p.parts)
    text = html.unescape(text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    if SENSITIVE.search(text):
        return '[涉及凭据的内容未导入；保留来源标识]', True
    def mask(match):
        return '[已隐藏不透明值]'
    safe = OPAQUE.sub(mask, text)
    return safe, safe != text


REMOTE = r'''
import sqlite3,json,pathlib,importlib.util,concurrent.futures,datetime,sys
sys.dont_write_bytecode=True
root=pathlib.Path('/home/joy/.hermes')
c=sqlite3.connect('file:'+str(root/'memory_store.db')+'?mode=ro',uri=True)
c.row_factory=sqlite3.Row;c.execute('pragma query_only=on');c.execute('begin')
data={table:[dict(r) for r in c.execute(sql)] for table,sql in {
 'facts':'select fact_id,title,content,category,tags,trust_score,created_at,updated_at from facts',
 'entities':'select entity_id,name,entity_type,aliases,description from entities',
 'relations':'select * from entity_relations',
 'note_map':'select note_id,fact_id from note_map'
}.items()};c.rollback();c.close()
spec=importlib.util.spec_from_file_location('memory_sync',root/'scripts/hermes-memory-sync.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
notes={};todo=['jzN463VdmSxQ','3ErVow83xDos']
def read(i):
 n=m.etapi('GET','/notes/'+i)
 if not isinstance(n,dict) or 'error' in n:raise RuntimeError('note metadata read failed: '+i)
 out={k:n.get(k) for k in ['noteId','title','type','parentNoteIds','childNoteIds','utcDateModified']}
 out['attributes']=[a for a in n.get('attributes',[]) if a.get('type')=='relation' or a.get('name') in ['syncKey','entityType','knowledgeSource','用途判定']]
 if n['type']=='text':
  content=m.etapi('GET','/notes/'+i+'/content')
  if isinstance(content,dict) and 'error' in content:raise RuntimeError('note content read failed: '+i)
  out['content']=content.get('text','') if isinstance(content,dict) else str(content)
 return out
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
 while todo:
  batch=list(pool.map(read,[i for i in sorted(set(todo)) if i not in notes]));todo=[]
  for n in batch:
   notes[n['noteId']]=n;todo.extend(i for i in n.get('childNoteIds',[]) if i not in notes)
data['notes']=notes
print(json.dumps(data,ensure_ascii=False))
'''


def transform(raw):
    now = datetime.now(timezone.utc).isoformat()
    report = {'capturedAt': now, 'source': 'soul / Seraph + Trilium', 'readOnly': True,
              'databaseFacts': len(raw['facts']), 'databaseEntities': len(raw['entities']),
              'databaseRelations': len(raw['relations']), 'graphNotes': len(raw['notes']),
              'redactedRecords': 0, 'orphanRelations': 0, 'reversedProjectionRefs': 0}
    def safe(value):
        text, changed = redact(value)
        if changed: report['redactedRecords'] += 1
        return text
    entities = {}
    for e in raw['entities']:
        id = f"entity:{e['entity_id']}"
        entities[id] = {'id': id, 'name': safe(e['name']), 'type': safe(e['entity_type']) or 'unknown',
                        'description': safe(e.get('description')), 'noteId': None,
                        'legacyEntityId': e['entity_id'], 'imported': True}
    notes = raw['notes']; note_entities = {}; fact_notes = {}; fact_variants = {}
    for id, n in notes.items():
        if n['type'] != 'text': continue
        attrs = n.get('attributes', [])
        sk = next((a['value'] for a in attrs if a['name'] == 'syncKey'), None)
        if '3ErVow83xDos' in n.get('parentNoteIds', []):
            if sk:
                fact_notes[str(sk)] = id
                fact_variants.setdefault(str(sk), []).append({'noteId':id,'text':safe(n.get('content','')),'updatedAt':n.get('utcDateModified')})
            continue
        key = f'entity:{sk}' if sk and f'entity:{sk}' in entities else f'note:{id}'
        note_entities[id] = key
        if key not in entities:
            entities[key] = {'id': key, 'name': safe(n['title']), 'type': next((safe(a['value']) for a in attrs if a['name'] == 'entityType'), '知识实体'), 'description': '', 'noteId': id, 'imported': True}
        entities[key]['noteId'] = id
    memories = []
    def memory(id, text, evidence, **extra):
        return {'id': id, 'revision': 1, 'text': text, 'status': 'candidate', 'core': False,
                'pinned': False, 'importance': 'normal', 'scope': 'project:imported',
                'evidence': evidence, 'history': [], 'imported': True, **extra}
    for f in raw['facts']:
        memories.append(memory(f"fact:{f['fact_id']}", safe(f['content']),
            [{'id': f"seraph:fact:{f['fact_id']}", 'kind': 'legacy-fact', 'text': f"soul 记忆库 · 原事实 #{f['fact_id']}", 'strong': False}],
            legacyTrust=f.get('trust_score'), sourceFactId=f['fact_id'],
            noteId=fact_notes.get(str(f['fact_id'])), sourceVariants=fact_variants.get(str(f['fact_id']),[]),
            createdAt=f.get('created_at'), updatedAt=f.get('updated_at')))
    fact_ids = {str(f['fact_id']) for f in raw['facts']}
    orphan_fact_notes = 0
    for key, variants in fact_variants.items():
        if key in fact_ids: continue
        for v in variants:
            orphan_fact_notes += 1
            memories.append(memory('orphan-note:'+v['noteId'],v['text'],
                [{'id':'trilium:'+v['noteId'],'kind':'orphan-fact-note','text':'Trilium 事实笔记；原引擎事实不存在','strong':False}],
                sourceFactId=key,noteId=v['noteId'],sourceFactMissing=True,updatedAt=v['updatedAt']))
    report['orphanFactNotes'] = orphan_fact_notes
    for id, key in note_entities.items():
        n = notes[id]; text = safe(n.get('content', ''))
        if not text: continue
        memories.append(memory('note-content:'+id, entities[key]['name']+'\n'+text,
            [{'id': 'trilium:'+id, 'kind': 'note', 'text': 'Trilium · '+entities[key]['name'], 'strong': False}],
            entityId=key, noteId=id, updatedAt=n.get('utcDateModified')))
    edges = {}
    raw_keys = {(f"entity:{r['source_entity']}", str(r['relation']), f"entity:{r['target_entity']}") for r in raw['relations']}
    def edge(src, relation, target, evidence):
        if src not in entities or target not in entities:
            report['orphanRelations'] += 1; return
        key = (src, relation, target)
        if key not in edges:
            id = 'graph:'+hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:24]
            edges[key] = memory(id, f"{entities[src]['name']} {safe(relation)} {entities[target]['name']}", [],
                                core=True, subject=src, predicate=safe(relation), target=target)
        if evidence['id'] not in {e['id'] for e in edges[key]['evidence']}: edges[key]['evidence'].append(evidence)
    for r in raw['relations']:
        edge(f"entity:{r['source_entity']}", str(r['relation']), f"entity:{r['target_entity']}",
             {'id': f"seraph:relation:{r['relation_id']}", 'kind':'legacy-relation',
              'text':f"soul 关系 #{r['relation_id']} · 事实 #{r['fact_id']}", 'strong':False,
              'sourceFactId': r['fact_id']})
    ignored = {'internalLink','relationMapLink','资产总览','包含DNS记录','对应服务入口'}
    for id, key in note_entities.items():
        for a in notes[id].get('attributes', []):
            if a['type'] != 'relation' or a['name'] in ignored or a['name'].startswith(('runOn','disabled')): continue
            target = note_entities.get(a['value'])
            if not target: continue
            src, rel, dst = key, a['name'], target
            reversed_ref = (src,rel,dst) not in raw_keys and (dst,rel,src) in raw_keys
            if reversed_ref:
                src, dst = dst, src; report['reversedProjectionRefs'] += 1
            edge(src,rel,dst,{'id':'trilium:attribute:'+a['attributeId'], 'kind':'note-relation',
                 'text':'Trilium 原生关系 · '+safe(a['name']), 'strong':False,
                 'noteId':id, 'projectionDirectionMismatch':reversed_ref})
    memories.extend(edges.values())
    report.update({'uniqueEntities':len(entities), 'uniqueRelations':len(edges), 'importedMemories':len(memories),
                   'mappedGraphEntities':sum(1 for k in note_entities.values() if k.startswith('entity:')),
                   'unmappedGraphEntities':sum(1 for k in note_entities.values() if k.startswith('note:'))})
    return {'schemaVersion':1,'dataset':{'kind':'snapshot','name':'soul + Trilium','projectName':'导入知识库','report':report},
            'agents':[{'id':id,'name':name,'projects':['imported'],'capabilities':[]} for id,name in [('hermes','Hermes'),('dsh','DSH'),('openclaw','OpenClaw · 小龙虾')]],
            'entities':list(entities.values()),'memories':memories,'skills':[]}


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--host',default='soul')
    parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parents[1]/'prototype/data/imported.json')
    args = parser.parse_args()
    r = subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=8','-o','ControlPath=none',args.host,'python3','-'],
                       input=REMOTE,text=True,capture_output=True,timeout=240)
    if r.returncode: raise RuntimeError('Remote read failed; source data was not imported.')
    result = transform(json.loads(r.stdout))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    fd = os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as out: json.dump(result,out,ensure_ascii=False)
    os.chmod(args.output,0o600)
    print(json.dumps(result['dataset']['report'],ensure_ascii=False))


if __name__ == '__main__': main()
