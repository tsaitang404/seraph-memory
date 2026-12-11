"""Native-table rich-text codec. Raw material outside managed tables is opaque."""
from dataclasses import dataclass
from html import escape, unescape
from html.parser import HTMLParser
import hashlib
import json
import re
import uuid
from .client import ClientError
from .models import strict_json
from .trilium_merge import _validate, _same

ENTITY = 'Seraph 实体 · 1'
ASSERTION = 'Seraph 关系 · 1'
FIELDS = {'kind':'知识类型','text':'知识内容','subject_id':'主体','predicate':'关系类型',
          'object_entity_id':'关联实体','object_value':'属性值','polarity':'极性',
          'qualifiers':'限定条件','episode_id':'事件标识','valid_from':'开始时间','valid_until':'结束时间'}
REQUIRED = {'kind','text','polarity','qualifiers','episode_id','valid_from','valid_until'}
STATUSES = {'accepted':'已采信','disputed':'待查实','retracted':'已撤回'}
NULLABLE = {'episode_id','valid_from','valid_until'}
JSON_TEXT_SUFFIX = '（JSON 文本）'


@dataclass
class _DecodedText:
    value: str
    links: list


def _fail():
    raise ClientError('TRILIUM_HTML_INVALID')


class _Text(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.soft_end = False
        self.feed(raw)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag not in {'p','div','br','strong','b','em','i','u','s','span','code','a','sub','sup'}:
            _fail()
        if len({key for key,_ in attrs}) != len(attrs): _fail()
        if any(key.lower().startswith('on') for key,_ in attrs):
            _fail()
        if tag == 'br':
            self.parts.append('\n'); self.soft_end = False
        if tag == 'a':
            href = dict(attrs).get('href','')
            if href.lstrip().lower().startswith(('javascript:','data:','vbscript:')): _fail()
            self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ('p','div') and self.parts and not self.parts[-1].endswith('\n'):
            self.parts.append('\n'); self.soft_end = True

    def handle_data(self, value):
        self.parts.append(value); self.soft_end = False

    @property
    def value(self):
        value = ''.join(self.parts)
        value = value[:-1] if self.soft_end else value
        # CKEditor can serialize a trailing soft break/empty cell as NBSP.
        # Its unmarked filler is indistinguishable from intentional text; do
        # not silently import it as a factual edit or strip user whitespace.
        if value.endswith('\n\xa0'):
            raise ClientError('TRILIUM_HTML_AMBIGUOUS_TEXT')
        return value


class _Tables(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=False)
        self.raw = raw
        self.offsets = [0]
        for match in re.finditer('\n',raw):
            self.offsets.append(match.end())
        self.current = None
        self.depth = 0
        self.tables = []
        self.feed(raw)
        self.close()
        if self.current is not None:
            # Even an unfinished manual table may contain a lost managed marker.
            _fail()

    def position(self):
        line,column = self.getpos()
        return self.offsets[line-1]+column

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            if self.current is None:
                self.current = {'start':self.position(),'rows':[],'row':None,'cell':None,'bad':False}
            else:
                self.current['bad'] = True
            self.depth += 1
        if self.current is None or self.depth != 1:
            return
        if any(key.lower().startswith('on') for key,_ in attrs):
            self.current['bad'] = True
        if len({key for key,_ in attrs}) != len(attrs):
            self.current['bad'] = True
        if tag == 'tr':
            if self.current['row'] is not None:
                self.current['bad'] = True
            self.current['row'] = []
        if tag in ('td','th'):
            if self.current['row'] is None or self.current['cell'] is not None:
                self.current['bad'] = True
            if any(key in ('rowspan','colspan') and value != '1' for key,value in attrs):
                self.current['bad'] = True
            self.current['cell'] = self.position()+len(self.get_starttag_text())

    def handle_endtag(self, tag):
        if self.current is None:
            return
        if self.depth == 1:
            if tag in ('td','th'):
                start = self.current['cell']
                if start is None or self.current['row'] is None:
                    self.current['bad'] = True
                else:
                    self.current['row'].append(self.raw[start:self.position()])
                self.current['cell'] = None
            elif tag == 'tr':
                if self.current['row'] is None or self.current['cell'] is not None:
                    self.current['bad'] = True
                else:
                    self.current['rows'].append(self.current['row'])
                self.current['row'] = None
        if tag == 'table':
            self.depth -= 1
            if self.depth == 0:
                end = self.raw.find('>',self.position())
                if end < 0: _fail()
                self.current['end'] = end+1
                self.tables.append(self.current)
                self.current = None


@dataclass(frozen=True)
class DecodedNote:
    document: dict
    manual_html: str
    content_hash: str
    blocks: tuple


def _identity(value):
    try:
        if str(uuid.UUID(value)) != value: _fail()
        return value
    except (ValueError,TypeError,AttributeError):
        _fail()


def decode(raw, *, note_entities=None):
    if not isinstance(raw,str): _fail()
    try:
        if len(raw.encode())>4194304: _fail()
        tables = _Tables(raw).tables
        entity = None
        assertions,blocks = {},[]
        for table in tables:
            rows = table['rows']
            if not rows or not rows[0]:
                continue
            # Unmanaged rich tables remain opaque, including unsupported contents.
            header = ' '.join(unescape(re.sub('<[^>]*>','',rows[0][0])).split())
            if header not in (ENTITY,ASSERTION):
                continue
            if table['bad'] or any(len(row)!=2 for row in rows): _fail()
            cells = [[_Text(cell) for cell in row] for row in rows]
            marker = ' '.join(cells[0][0].value.split())
            key = _identity(cells[0][1].value.strip())
            values = {}
            for label,value in cells[1:]:
                name = label.value.strip()
                if name.endswith(JSON_TEXT_SUFFIX):
                    name = name[:-len(JSON_TEXT_SUFFIX)]
                    if name not in {'名称','类型（只读）','说明',*FIELDS.values()} or name in {'限定条件','属性值'} or value.links:
                        _fail()
                    text = strict_json(value.value)
                    if not isinstance(text,str): _fail()
                    value = _DecodedText(text,[])
                if name in values: _fail()
                values[name] = value
            if marker == ENTITY:
                if entity is not None or set(values) != {'名称','类型（只读）','说明'}: _fail()
                entity = {'id':key,'fields':{'name':values['名称'].value,'type_key':values['类型（只读）'].value,
                                             'description':values['说明'].value}}
                kind = 'entity'
            else:
                if key in assertions or '状态' not in values: _fail()
                labels = {value:name for name,value in FIELDS.items()}
                if set(values)-set(labels)-{'状态'}: _fail()
                status = {v:k for k,v in STATUSES.items()}.get(values.pop('状态').value.strip())
                if status is None: _fail()
                body = {}
                for label,cell in values.items():
                    field = labels[label]
                    value = cell.value
                    if field in ('qualifiers','object_value'):
                        value = strict_json(value)
                    elif field in NULLABLE:
                        value = None if not value.strip() else value
                    elif field in ('subject_id','object_entity_id'):
                        if cell.links:
                            if len(cell.links)!=1 or not cell.links[0].startswith('#root/'): _fail()
                            path = cell.links[0][6:].split('/')
                            if any(not re.fullmatch('[A-Za-z0-9]{1,64}',part) for part in path): _fail()
                            note_id = path[-1]  # Clone paths are placement, not entity identity.
                            if not note_entities or note_id not in note_entities: _fail()
                            value = note_entities[note_id]
                        value = _identity(value.strip())
                    body[field] = value
                if not REQUIRED <= set(body): _fail()
                assertions[key] = {'body':body,'status':status}
                kind = 'assertion'
            blocks.append({'kind':kind,'id':key,'start':table['start'],'end':table['end']})
        if entity is None:
            raise ClientError('TRILIUM_TEMPLATE_MISSING')
        document = _validate({'schema':'seraph.trilium/1','entity_id':entity['id'],
                              'entity':entity['fields'],'assertions':assertions})
        manual,offset = [],0
        for block in blocks:
            manual.append(raw[offset:block['start']]); offset = block['end']
        manual.append(raw[offset:])
        return DecodedNote(document,''.join(manual),hashlib.sha256(raw.encode()).hexdigest(),tuple(blocks))
    except ClientError:
        raise
    except (ValueError,TypeError,UnicodeError,RecursionError):
        _fail()


def _literal(value):
    return escape(value,quote=True).replace('\n','<br>')


def _json_literal(value):
    # Compact ASCII JSON has no structural spaces. Escape string spaces too:
    # HTML/CKEditor cannot collapse them or turn them into unmarked NBSP.
    return _literal(json.dumps(value,ensure_ascii=True,sort_keys=True,
        separators=(',',':'),allow_nan=False).replace(' ','\\u0020'))


def _string_row(label,value):
    if not value or value != value.strip() or re.search(r'[^\S ]| {2,}|\xa0',value):
        return label+JSON_TEXT_SUFFIX,'<code>'+_json_literal(value)+'</code>'
    return label,_literal(value)


def _table(marker, key, rows):
    return '<table><tbody><tr><th>'+marker+'</th><td><code>'+key+'</code></td></tr>'+''.join(
        '<tr><th>'+_literal(label)+'</th><td>'+value+'</td></tr>' for label,value in rows)+'</tbody></table>'


def _entity_table(document):
    fields = document['entity']
    return _table(ENTITY,document['entity_id'],[_string_row(label,fields[key]) for label,key in
        [('名称','name'),('类型（只读）','type_key'),('说明','description')]])


def _assertion_table(key, assertion, entity_notes):
    body = assertion['body']
    if set(body)-set(FIELDS) or not REQUIRED <= set(body): _fail()
    rows = [('状态',STATUSES[assertion['status']])]
    for field,label in FIELDS.items():
        if field not in body: continue
        value = body[field]
        if field in ('qualifiers','object_value'):
            rendered = '<code>'+_json_literal(value)+'</code>'
        elif field in NULLABLE and value is None:
            rendered = ''
        else:
            if not isinstance(value,str): _fail()
            label,rendered = _string_row(label,value)
            if field in ('subject_id','object_entity_id') and value in entity_notes:
                note_id = entity_notes[value]['note_id']
                if not re.fullmatch('[A-Za-z0-9]{1,64}',note_id): _fail()
                rendered = '<a class="reference-link" href="#root/'+note_id+'">'+_literal(entity_notes[value]['label'])+'</a>'
        rows.append((label,rendered))
    return _table(ASSERTION,key,rows)


def compose(document, *, manual_html='', entity_notes=None):
    document = _validate(document)
    if not isinstance(manual_html,str): _fail()
    tables = [_entity_table(document)] + [_assertion_table(key,value,entity_notes or {}) for key,value in sorted(document['assertions'].items())]
    result = ''.join('<figure class="table">'+table+'</figure>' for table in tables)+manual_html
    if len(result.encode())>4194304: _fail()
    return result


def rewrite(raw, document, *, entity_notes=None, note_entities=None):
    old = decode(raw,note_entities=note_entities)
    document = _validate(document)
    if document['entity_id'] != old.document['entity_id']:
        raise ClientError('TRILIUM_IDENTITY_OR_INPUT_INVALID')
    return _rewrite_blocks(raw,old,document,entity_notes)


def rewrite_identity(raw, document, *, expected_entity_id, entity_notes=None):
    """Explicit reviewed identity rebind, retaining every opaque byte in place.

    Ordinary rewrite still rejects identity changes. This helper grants neither
    identity approval nor delivery permission; the host must pin those inputs.
    """
    old=decode(raw)
    document=_validate(document)
    if old.document['entity_id']!=expected_entity_id:
        raise ClientError('TRILIUM_IDENTITY_OR_INPUT_INVALID')
    return _rewrite_blocks(raw,old,document,entity_notes)


def _rewrite_blocks(raw,old,document,entity_notes):
    if set(old.document['assertions'])-set(document['assertions']):
        raise ClientError('TRILIUM_BLOCK_REMOVAL_REQUIRES_REVIEW')
    parts,offset = [],0
    for block in old.blocks:
        parts.append(raw[offset:block['start']])
        if block['kind']=='entity':
            changed = old.document['entity_id']!=document['entity_id'] or not _same(old.document['entity'],document['entity'])
            replacement = _entity_table(document) if changed else raw[block['start']:block['end']]
        else:
            key = block['id']
            changed = not _same(old.document['assertions'][key],document['assertions'][key])
            replacement = _assertion_table(key,document['assertions'][key],entity_notes or {}) if changed else raw[block['start']:block['end']]
        parts.append(replacement); offset = block['end']
    parts.append(raw[offset:])
    for key in sorted(set(document['assertions'])-set(old.document['assertions'])):
        # Figure wrappers are opaque manual bytes to this codec. Inventing a
        # new wrapper would change the manual-region fingerprint and prevent a
        # pure managed-block addition from passing native CAS staging.
        parts.append(_assertion_table(key,document['assertions'][key],entity_notes or {}))
    result = ''.join(parts)
    if len(result.encode())>4194304: _fail()
    return result
