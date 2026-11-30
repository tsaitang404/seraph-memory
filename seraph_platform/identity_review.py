"""Read-only candidate review. Ranking hints are NEVER identity authorization."""
from collections import Counter, defaultdict
import csv
import hashlib
from html.parser import HTMLParser
import io
import json
import re
import sqlite3
import unicodedata
from pathlib import Path


RULE_VERSION='seraph.identity-review/1'
RECOMMENDATIONS={
 'no_candidate':'当前候选池未找到足够线索；先确认是独有实体还是补充资料，不等于应当新建。',
 'name_candidate':'核对命名空间、资源 ID、对象类型和部署含义；同名或别名不足以批准绑定。',
 'ambiguous_candidates':'存在多个名称/别名候选；逐个核对，不默认采用排名第一项。',
 'weak_candidates':'仅有文字近似等弱线索，不建议直接绑定；需补充独立身份依据。',
 'type_conflict':'保持类型边界；DNS 记录、域名、Zone 等即使同名也不是同一对象。',
 'source_metadata_conflict':'先核对来源标签与标题类别的矛盾，暂不选择目标实体。',
 'supported_candidate':'类型和关系上下文支持候选，仍须确认具体资源身份，本轮不批准绑定。',
}
PREFIX_TYPES={
 'DNS':'dns_record','Zone':'zone','服务':'service','网站':'website','主机':'server','MCP服务':'service',
 'MCP Portal':'mcp_portal','Access应用':'access_application','访问策略':'access_policy','Worker':'worker',
 'Worker自定义域名':'worker_domain','Worker路由':'worker_route','Durable Object':'durable_object',
 '用户API令牌':'user_token','账户API令牌':'account_token','服务令牌':'service_token','认证提供商':'identity_provider',
 'Turnstile':'turnstile','AI Search':'ai_search','AI Gateway':'ai_gateway','KV':'kv','R2':'bucket','D1':'database',
 'Cron':'cron','Pages':'pages','客户端':'client','账户':'account','Tunnel':'tunnel',
}
TYPE_ALIASES={'主机':'server','服务器':'server','host':'server','服务':'service','网站':'website',
 '域名':'domain','DNS记录':'dns_record','dns':'dns_record','设备':'device','资源':'resource','系统':'system',
 '工具':'tool','项目':'project','仓库':'repo','文件':'file','未知':'unknown','人员':'person','账号':'account'}
PREDICATES={'运行于':'runs_on','部署于':'deployed_on','使用':'uses','属于':'part_of','解析到':'resolves_to',
 '反代到':'proxies_to','托管':'hosts','依赖':'depends_on','管理':'manages','拥有':'has','域名':'has_domain'}
DISPLAY_LINKS={'internalLink','relationMapLink','资产总览','包含DNS记录','对应服务入口','entity'}
SENSITIVE=re.compile(r'-----BEGIN .*PRIVATE KEY|\b(?:Bearer\s+\S+|gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{20,})|(?:password|passwd|secret|api[_ -]?key|token|cookie|密码|口令|密钥|验证码)\s*[:=：]\s*\S+|https?://[^/\s]+:[^@\s]+@|[?&](?:token|key|secret)=',re.I)
OPAQUE=re.compile(r'(?<![\w])[A-Za-z0-9_+/-]{28,}={0,2}(?![\w])')


def dump(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(v):return hashlib.sha256(dump(v).encode()).hexdigest()
def norm(v):return ' '.join(unicodedata.normalize('NFKC',str(v or '')).split())
def folded(v):return norm(v).casefold()
def kind(v):return TYPE_ALIASES.get(norm(v),folded(v) or 'unknown')


def display(value,limit=220,strict=False):
    value=str(value or '')
    if SENSITIVE.search(value) or (strict and re.search(r'password|passwd|secret|api[_ -]?key|token|cookie|密码|口令|密钥|验证码',value,re.I)):return '[敏感内容已隐藏；按来源 ID 本地核对]'
    value=OPAQUE.sub('[长标识已隐藏]',value)
    return norm(value)[:limit]


class Plain(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
        if tag in ('p','div','li','br','tr','h1','h2','h3'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)


def plain(raw):
    parser=Plain();parser.feed(str(raw or ''));return norm(''.join(parser.parts))


def labels(note):
    values={};conflicts=[]
    for a in note.get('attributes',[]):
        if a.get('type')!='label':continue
        k=a.get('name');v=a.get('value')
        if k in values and values[k]!=v:conflicts.append(k)
        values[k]=v
    return values,conflicts


def note_identity(note):
    title=norm(note.get('title'));attrs,conflicts=labels(note);prefix='';bare=title;inferred='unknown'
    if '·' in title:
        p,body=title.split('·',1);p=p.strip()
        if p in PREFIX_TYPES:prefix=p;bare=body.strip();inferred=PREFIX_TYPES[p]
    forms=[title]
    if bare and bare not in forms:forms.append(bare)
    rr=None
    if inferred=='dns_record':
        m=re.match(r'^(A|AAAA|CNAME|TXT|MX|NS|SRV|CAA)\s+(.+)$',bare)
        if m:rr=m[1];forms.append(m[2].strip())
    explicit=kind(attrs.get('entityType'))
    effective=inferred if explicit in ('resource','service') and inferred not in ('unknown',explicit) and compatibility(explicit,inferred)=='broad' else explicit if explicit!='unknown' else inferred
    return {'forms':forms,'type':effective,'explicit_type':explicit,'prefix_type':inferred,'prefix':prefix,
            'rr_type':rr,'label_conflicts':conflicts,'type_source_conflict':compatibility(explicit,inferred)=='conflict'}


def compatibility(a,b):
    a,b=kind(a),kind(b)
    if 'unknown' in (a,b):return 'unknown'
    if a==b:return 'exact'
    if 'resource' in (a,b) or 'asset' in (a,b):return 'broad'
    if {a,b} in ({'service','website'},{'service','mcp_portal'}):return 'broad'
    return 'conflict'


def aliases(entity):
    raw=entity.get('aliases') or ''
    if isinstance(raw,list):return [str(x) for x in raw if isinstance(x,str)]
    try:
        parsed=json.loads(raw)
        if isinstance(parsed,list):return [str(x) for x in parsed if isinstance(x,str)]
    except (ValueError,TypeError):pass
    return [x.strip() for x in re.split(r'[,;，；\n]',str(raw)) if x.strip() and x.strip()!='-']


def grams(value):
    value=folded(value)
    return {value[i:i+2] for i in range(len(value)-1)} if len(value)>1 else {value}


def similarity(a,b):
    a,b=folded(a),folded(b)
    if len(a)<4 or len(b)<4:return 0.0
    x,y=grams(a),grams(b)
    return len(x&y)/max(1,len(x|y))


class CandidateMatcher:
    def __init__(self,entities,relations,notes,bound_entities,target_entities=None):
        self.entities={str(e['entity_id']):e for e in entities}
        self.notes={n['noteId']:n for n in notes};self.bound=bound_entities
        self.target_entities=target_entities or {};self.index=defaultdict(list);self.adjacency=defaultdict(list)
        for key,e in self.entities.items():
            self.index[folded(e['name'])].append((key,e['name'],'name'))
            for alias in aliases(e):self.index[folded(alias)].append((key,alias,'alias'))
        for note_id,keys in self.bound.items():
            note=self.notes.get(note_id)
            if not note:continue
            for key in keys:
                if key in self.entities:self.index[folded(note.get('title'))].append((key,note.get('title'),'bound_note_title'))
        for relation in relations:
            self.adjacency[str(relation['target_entity'])].append((str(relation['source_entity']),relation,'forward'))
            self.adjacency[str(relation['source_entity'])].append((str(relation['target_entity']),relation,'reverse_projection_hint'))
        # Inbound Trilium links must also contribute context, without reversing them silently.
        self.links=defaultdict(list)
        for n in notes:
            for attr in n.get('attributes',[]):
                if attr.get('type')=='relation' and isinstance(attr.get('value'),str):
                    self.links[n['noteId']].append((attr['value'],attr,'outgoing'))
                    self.links[attr['value']].append((n['noteId'],attr,'incoming'))

    def _graph(self,note_id):
        evidence=defaultdict(list)
        for neighbor,attr,direction in self.links[note_id]:
            name=attr.get('name','')
            if name in DISPLAY_LINKS or name.startswith(('runOn','disabled')):continue
            predicate=PREDICATES.get(name,name)
            for anchor in self.bound.get(neighbor,[]):
                for candidate,rel,orientation in self.adjacency[anchor]:
                    if rel['relation']!=predicate:continue
                    expected='forward' if direction=='outgoing' else 'reverse_projection_hint'
                    exact=orientation==expected
                    evidence[candidate].append({'neighbor_note_id':neighbor,'neighbor_legacy_entity_id':anchor,
                        'attribute_id':attr.get('attributeId'),'legacy_relation_id':rel.get('relation_id'),
                        'predicate':display(name,80),'predicate_alias_used':name!=predicate,
                        'orientation':'consistent' if exact else 'reverse_projection_hint'})
        return evidence

    def candidates(self,note,limit=5):
        identity=note_identity(note);scores={};reasons=defaultdict(list);evidence=self._graph(note['noteId'])
        def add(key,score,reason):
            scores[key]=max(scores.get(key,0),score)
            if reason not in reasons[key]:reasons[key].append(reason)
        for form in identity['forms']:
            for key,value,origin in self.index.get(folded(form),[]):
                exact=norm(form)==norm(value)
                add(key,(120 if form==identity['forms'][0] else 112) if exact and origin=='name' else 106 if exact else 96,
                    ('exact_' if exact else 'casefold_')+origin)
        # Similarity proposes candidates only; it is not an identity key or confidence score.
        for key,e in self.entities.items():
            if key in scores:continue
            value=max((similarity(f,e['name']) for f in identity['forms']),default=0)
            if value>=.56:add(key,round(value*65),'text_similarity_hint')
        for key,proof in evidence.items():
            neighbors={p['neighbor_note_id'] for p in proof}
            if key not in scores and len(neighbors)>=2:add(key,40,'graph_only_hint')
        rows=[]
        for key,base in scores.items():
            e=self.entities[key];comp=compatibility(identity['type'],e.get('entity_type'))
            proof=sorted(evidence.get(key,[]),key=lambda x:(x['neighbor_note_id'],str(x['legacy_relation_id'])))
            distinct={p['neighbor_note_id'] for p in proof if p['orientation']=='consistent'}
            score=base+(8 if comp=='exact' else -45 if comp=='conflict' else 0)+min(24,len(distinct)*8)
            rows.append({'legacy_entity_id':key,'platform_entity_id':self.target_entities.get(key),
                'name':display(e['name']),'entity_type':display(e.get('entity_type')),'type_compatibility':comp,
                'rank_score':score,'rank_is_probability':False,'reasons':reasons[key],
                'graph_support_count':len(proof),'graph_support':proof[:6],
                'entity_record_sha256':sha(e),'requires_review':True})
        rows.sort(key=lambda r:(not any(x.startswith(('exact_','casefold_')) for x in r['reasons']),r['type_compatibility']=='conflict',-r['rank_score'],r['legacy_entity_id']))
        exact=[r for r in rows if any(x.startswith(('exact_','casefold_')) for x in r['reasons'])]
        if identity['label_conflicts'] or identity['type_source_conflict']:status='source_metadata_conflict'
        elif not rows:status='no_candidate'
        elif exact and all(r['type_compatibility']=='conflict' for r in exact):status='type_conflict'
        elif len(exact)>1:status='ambiguous_candidates'
        elif len(exact)==1 and exact[0]['type_compatibility']=='exact' and any(p['orientation']=='consistent' and not p['predicate_alias_used'] for p in exact[0]['graph_support']):
            status='supported_candidate'
        elif exact:status='name_candidate'
        else:status='weak_candidates'
        return {'status':status,'note_type':identity['type'],'note_type_conflict':identity['type_source_conflict'],
                'candidate_count_total':len(rows),'candidates_truncated':len(rows)>limit,
                'exact_name_candidate_count':len(exact),'candidates':rows[:limit]}


def fact_candidates(note,facts,allowed=None):
    body=plain(note.get('content',''));raw=norm(note.get('content',''));title=norm(note.get('title'))
    found=[]
    for f in facts:
        key=str(f['fact_id']);content=norm(f.get('content'));why=[];score=0
        if allowed is not None and key not in allowed:continue
        if content and content in (body,raw):why.append('same_normalized_text_different_id');score=120
        elif len(content)>=16 and (content in body or content in raw):why.append('current_fact_text_contained_in_note');score=100
        if title and norm(f.get('title'))==title:why.append('same_fact_title_hint');score=max(score,75)
        if allowed is not None:why.append('same_triple_has_this_fact_source');score=max(score,110)
        if score:
            found.append({'legacy_fact_id':key,'title':display(f.get('title') or f.get('content'),120,strict=True),
                'text_excerpt':display(f.get('content'),180,strict=True),'record_sha256':sha(f),'rank_score':score,
                'rank_is_probability':False,'reasons':why,'requires_review':True})
    found.sort(key=lambda x:(-x['rank_score'],x['legacy_fact_id']))
    return {'candidate_count_total':len(found),'candidates_truncated':len(found)>5,'candidates':found[:5]}


def readonly(path):
    path=Path(path).absolute()
    wal=Path(str(path)+'-wal')
    if wal.exists() and wal.stat().st_size:raise ValueError('Snapshot has pending WAL; obtain a closed consistent local copy first.')
    conn=sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)
    conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
    return conn


def review_data(entities,facts,relations,notes,ledger,bound,target_entities,source_refs,bound_note_ids=None):
    note_map={n['noteId']:n for n in notes};entity_ids={str(e['entity_id']) for e in entities};fact_ids={str(f['fact_id']) for f in facts}
    matcher=CandidateMatcher(entities,relations,notes,bound,target_entities)
    by_note={r['legacy_id']:r for r in ledger if r['kind']=='note'}
    bound_note_ids=set(bound) if bound_note_ids is None else set(bound_note_ids)
    targets=[]
    for note in sorted(notes,key=lambda n:n['noteId']):
        key=note['noteId'];attrs,_=labels(note)
        if key in bound_note_ids or note.get('type')=='book' or 'syncKey' in attrs:continue
        item=by_note.get(key)
        if not item or item['status']!='imported':continue
        candidate=matcher.candidates(note)
        targets.append({'review_id':'note:'+key,'note_id':key,'title':display(note.get('title')),
            'source':{'ledger_ordinal':item['ordinal'],'note_record_sha256':sha(note),'platform_source_id':source_refs.get(key)},
            **candidate,'decision':'pending','selected_legacy_entity_id':None,'selected_platform_entity_id':None,
            'recommendation':RECOMMENDATIONS[candidate['status']],
            'action':'classify_note_purpose' if candidate['status']=='no_candidate' else 'review_candidates_only',
            'notes':'名字、类型或关系相似不是身份确认；本轮不创建、合并或绑定。'})
    dangling=[];note_exceptions=[]
    for row in ledger:
        if row['status']!='review':continue
        if row['kind']=='note' and row['reason_code'] in ('NOTE_CONTENT_NOT_EXPORTED','AMBIGUOUS_NOTE_ATTRIBUTES'):
            record=json.loads(row['record_json'])
            note_exceptions.append({'review_id':f"invalid:note:{row['legacy_id']}",'kind':'note',
                'legacy_id':row['legacy_id'],'note_id':row['legacy_id'],'title':display(record.get('title')),
                'reason':row['reason_code'],'ledger_ordinal':row['ordinal'],'record_sha256':sha(record),
                'decision':'pending','automatic_repair_allowed':False,
                'recommendation':'保留原始元数据与已有正文，先核实缺失内容或冲突属性；禁止自动绑定、补空、合并、晋升或回写。'})
            continue
        if row['reason_code'] not in ('MISSING_ENTITY','MISSING_FACT'):
            raise ValueError('Unexpected review reason; explicit handling is required.')
        record=json.loads(row['record_json']);kind_=row['kind'];reason=row['reason_code'];missing=''
        entry={'review_id':f"invalid:{kind_}:{row['legacy_id']}",'kind':kind_,'legacy_id':row['legacy_id'],
            'reason':reason,'ledger_ordinal':row['ordinal'],'record_sha256':sha(record),
            'decision':'pending','deletion_reason_known':False,'online_status_checked':False,
            'action':'verify_original_identity_or_keep_historical_source','automatic_repair_allowed':False}
        if kind_=='note':
            note=note_map[row['legacy_id']];attrs,_=labels(note)
            missing=attrs.get('entityId' if reason=='MISSING_ENTITY' else 'factId',attrs.get('syncKey'))
            entry.update(note_id=note['noteId'],title=display(note.get('title')))
            if reason=='MISSING_ENTITY':entry['entity_candidates']=matcher.candidates(note)
            else:entry['fact_candidates']=fact_candidates(note,facts)
        elif kind_=='relation' and reason=='MISSING_FACT':
            missing=record.get('fact_id')
            entry['relation']={k:display(record.get(k),160) for k in ('source_entity','relation','target_entity','source_label','target_label')}
            matching={str(r.get('fact_id')) for r in relations if str(r.get('source_entity'))==str(record.get('source_entity')) and
                      str(r.get('target_entity'))==str(record.get('target_entity')) and r.get('relation')==record.get('relation') and str(r.get('fact_id')) in fact_ids}
            entry['fact_candidates']=fact_candidates({},facts,matching)
            entry['source_and_target_exist']=str(record.get('source_entity')) in entity_ids and str(record.get('target_entity')) in entity_ids
        else:raise ValueError('Unexpected dangling reference category.')
        ids=entity_ids if reason=='MISSING_ENTITY' else fact_ids
        valid=type(missing) in (str,int) and bool(re.fullmatch(r'\d+',str(missing)))
        exact=str(missing) in ids
        numeric=bool(re.fullmatch(r'\d+',str(missing))) and str(int(str(missing))) in ids
        entry.update(missing_legacy_id=str(missing) if valid else '[非数字旧 ID；按来源摘要核对]',missing_reference_sha256=sha(str(missing)),absence_confirmed_in_snapshot=valid and not exact and not numeric,reference_format_valid=valid,
                     representation_mismatch=not exact and numeric)
        if entry['absence_confirmed_in_snapshot'] is False:
            entry['action']='review_identifier_representation_not_deletion'
        if kind_=='relation':
            entry['recommendation']='保留原始关系行；同三元组的其他来源也不等于原来源延续，应重新核实证据后再决定采信或撤回。'
        elif reason=='MISSING_ENTITY':
            entry['recommendation']='先核实是否曾删除或合并旧实体；以下仅为候选，不自动重定向或补建替代对象。'
        else:
            entry['recommendation']='保留历史笔记和原文，核实是否为有意删除的事实；不能仅凭旧镜像自动恢复知识。'
        if not valid or entry['representation_mismatch']:entry['recommendation']='先核对旧编号格式和源库实例，不能直接认定为删除。'
        dangling.append(entry)
    grouped=defaultdict(list)
    for row in dangling:grouped[(row['reason'],row['missing_legacy_id'])].append(row['review_id'])
    for row in dangling:row['same_missing_id_references']=grouped[row['reason'],row['missing_legacy_id']]
    report={'schema':RULE_VERSION,'identity_candidates':targets,'invalid_references':dangling,
            'invalid_reference_groups':[{'reason':reason,'missing_legacy_id':key,'review_ids':ids,'reference_count':len(ids)} for (reason,key),ids in sorted(grouped.items())],
            'automatic_mutations':False,'online_calls':False}
    if note_exceptions:
        report['schema']='seraph.identity-review/2'
        report['note_exceptions']=note_exceptions
    return report


def add_prior_context(report,prior):
    metadata=prior.get('dataset',{}).get('report',{})
    entities={str(e['legacyEntityId']) for e in prior.get('entities',[]) if 'legacyEntityId' in e}
    facts={str(m['id']).split(':',1)[1] for m in prior.get('memories',[]) if str(m.get('id','')).startswith('fact:')}
    complete_entities=metadata.get('databaseEntities')==len(entities)
    complete_facts=metadata.get('databaseFacts')==len(facts)
    missing_notes={m.get('noteId') for m in prior.get('memories',[]) if m.get('sourceFactMissing')}
    for row in report['invalid_references']:
        ids=entities if row['reason']=='MISSING_ENTITY' else facts
        complete=complete_entities if row['reason']=='MISSING_ENTITY' else complete_facts
        value=row['missing_legacy_id']
        present=value in ids or bool(re.fullmatch(r'\d+',value) and str(int(value)) in ids)
        row['prior_export_context']={'captured_at':metadata.get('capturedAt'),
            'target_id_present':present,'legacy_id_coverage_complete':complete,
            'absence_observed':complete and not present,
            'note_already_flagged_missing_fact':row.get('note_id') in missing_notes,
            'use':'历史导出背景，不能据此推断删除原因、恢复已删知识或批准新身份。'}
    report['prior_export']={'captured_at':metadata.get('capturedAt'),'source_label':display(metadata.get('source')),
        'entity_id_coverage_complete':complete_entities,'fact_id_coverage_complete':complete_facts,
        'binding_authority':False}
    return report


def csv_text(rows,columns):
    out=io.StringIO();writer=csv.writer(out);writer.writerow(columns)
    for row in rows:
        values=[]
        for key in columns:
            value=row.get(key,'')
            if isinstance(value,(list,dict)):value=dump(value)
            value=str(value)
            if value.startswith(('=','+','-','@','\t','\r')):value="'"+value
            values.append(value)
        writer.writerow(values)
    return '\ufeff'+out.getvalue()


def render_html(report):
    data=dump(report).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'"><title>本地笔记身份核查</title>
<style>body{font:14px system-ui;margin:30px;color:#202b36;background:#f5f7f8}h1{font-size:24px}header,p{max-width:1100px}button,input,select{font:inherit;padding:9px;margin:4px;border:1px solid #cdd7da;border-radius:5px;background:white}button{cursor:pointer}table{border-collapse:collapse;width:100%;background:white}td,th{padding:12px;text-align:left;vertical-align:top;border-bottom:1px solid #dbe1e4}th{position:sticky;top:0;background:#edf3f1}small{color:#65767b}pre{white-space:pre-wrap;word-break:break-word;max-width:900px}details{margin:8px 0}#warning{border-left:4px solid #a46c1f;padding:12px;background:#fff8e8}#summary{margin:16px 0;color:#17654f}.muted{color:#65767b}</style>
<header><h1>本地笔记身份匹配与失效引用</h1><p id="warning">私有核查文件。所有结果仅为候选，不代表已确认身份。没有自动绑定、合并、补建或线上调用。原文和数据库未修改。</p><p>候选排名不是置信度；DNS 记录、域名、Zone 等不同类型不会仅因同名而视为同一实体。请同时核对来源范围、对象类型和关系证据。</p></header>
<div id="summary"></div><button id="identity">笔记候选</button><button id="invalid">失效引用</button><button id="exceptions">笔记异常</button><input id="search" placeholder="搜索标题、来源 ID 或候选名" size="40"><select id="status"><option value="">全部状态</option></select><span id="count"></span><table><thead><tr><th>来源</th><th>本地核对</th><th>候选与依据</th></tr></thead><tbody id="rows"></tbody></table>
<script type="application/json" id="data">'''+data+'''</script><script>
const data=JSON.parse(document.getElementById('data').textContent);data.note_exceptions??=[];let view='identity_candidates';
const names={supported_candidate:'证据较完整候选，待确认',name_candidate:'同名/别名候选，待确认',ambiguous_candidates:'多个候选',type_conflict:'存在类型冲突',source_metadata_conflict:'来源元数据冲突',weak_candidates:'仅弱线索',no_candidate:'未找到合适候选',MISSING_ENTITY:'旧实体 ID 缺失',MISSING_FACT:'旧事实 ID 缺失'};
const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n};
const status=r=>r.status||r.reason;
function options(){const s=document.getElementById('status');s.replaceChildren(el('option','全部状态'));s.firstChild.value='';[...new Set(data[view].map(status))].sort().forEach(v=>{const o=el('option',names[v]||v);o.value=v;s.append(o)})}
function draw(){const q=document.getElementById('search').value.toLowerCase(),s=document.getElementById('status').value;
const rows=data[view].filter(r=>(!s||status(r)===s)&&(!q||JSON.stringify(r).toLowerCase().includes(q)));document.getElementById('count').textContent=`当前 ${rows.length} / ${data[view].length}`;
const body=document.getElementById('rows');body.replaceChildren();rows.forEach(r=>{const tr=el('tr'),a=el('td'),b=el('td'),c=el('td');a.append(el('strong',r.title||r.review_id),el('p',r.note_id||r.legacy_id),el('small','来源账本项 '+(r.ledger_ordinal??r.source?.ledger_ordinal)));
b.append(el('strong',names[status(r)]||status(r)));if(r.recommendation)b.append(el('p',r.recommendation));if(r.note_type)b.append(el('p','对象类型：'+r.note_type));if(r.missing_legacy_id)b.append(el('p','缺失旧 ID：'+r.missing_legacy_id));if(r.prior_export_context?.absence_observed)b.append(el('small','前次导出也未见该旧 ID · '+r.prior_export_context.captured_at));if(r.absence_confirmed_in_snapshot!==undefined)b.append(el('p',r.absence_confirmed_in_snapshot?'已在当前副本核实不存在；删除原因未知':'编号表示可能不一致，不能认定已删除'));
const candidates=r.candidates||r.entity_candidates?.candidates||r.fact_candidates?.candidates||[];if(!candidates.length)c.append(el('p','无足够候选；先确认资料用途，不自动新建对象。'));
candidates.forEach(x=>{const d=el('details'),h=el('summary',`${x.name||x.title} · 旧 ID ${x.legacy_entity_id||x.legacy_fact_id} · ${x.type_compatibility||'事实候选'}`);d.append(h,el('pre',JSON.stringify(x,null,2)));c.append(d)});const full=el('details');full.append(el('summary','完整审计信息'),el('pre',JSON.stringify(r,null,2)));c.append(full);tr.append(a,b,c);body.append(tr)})}
document.getElementById('identity').onclick=()=>{view='identity_candidates';options();draw()};document.getElementById('invalid').onclick=()=>{view='invalid_references';options();draw()};document.getElementById('exceptions').onclick=()=>{view='note_exceptions';options();draw()};document.getElementById('search').oninput=draw;document.getElementById('status').onchange=draw;
document.getElementById('summary').textContent=`${data.identity_candidates.length} 篇笔记 · ${data.invalid_references.length} 条失效引用 · ${data.note_exceptions.length} 条笔记异常 · 仅本地核查，决策全部待确认`;options();draw();
</script></html>'''
