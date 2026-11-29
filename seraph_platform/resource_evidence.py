"""Scoped identifier HINTS from explicitly delimited imported inventory JSON.

No networking, database writes, approval, creation or credential extraction.
These are snapshot declarations, never proof of current provider state.
"""
import json
import re
from html.parser import HTMLParser
from .identity_review import note_identity,sha

RULE_VERSION='seraph.scoped-resource-evidence/1'
HEX=re.compile(r'[a-fA-F0-9]{32}')
SCRIPT=re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}')


class Inventory(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading=None;self.heading_text=[];self.section=None;self.pre=None;self.blocks=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.hidden+=1
        if re.fullmatch('h[1-6]',tag):
            level=int(tag[1]);self.heading=level;self.heading_text=[]
            if self.section is not None and level<=self.section:self.section=None
        if tag=='pre' and self.section is not None:
            if self.pre is not None:raise ValueError('NESTED_INVENTORY')
            self.pre=[]
    def handle_data(self,data):
        if self.hidden:return
        if self.heading is not None:self.heading_text.append(data)
        if self.pre is not None:self.pre.append(data)
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.hidden=max(0,self.hidden-1)
        if tag=='pre' and self.pre is not None:
            self.blocks.append(''.join(self.pre));self.pre=None
        if re.fullmatch('h[1-6]',tag) and self.heading is not None:
            if ''.join(self.heading_text).strip()=='原始盘点记录':self.section=self.heading
            self.heading=None;self.heading_text=[]


def unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError('DUPLICATE_INVENTORY_KEY')
        out[key]=value
    return out


def inventory(note):
    if note.get('isProtected') or note.get('type')!='text' or not isinstance(note.get('content'),str):
        return None,'SOURCE_UNSUPPORTED'
    if len(note['content'].encode())>1000000:return None,'SOURCE_TOO_LARGE'
    identity=note_identity(note)
    if identity['label_conflicts'] or identity['type_source_conflict']:return None,'TYPE_CONFLICT'
    if identity['type'] not in ('dns_record','worker','zone','account'):return None,'TYPE_UNSUPPORTED'
    parser=Inventory()
    try:
        parser.feed(note['content']);parser.close()
        if parser.pre is not None:raise ValueError('UNFINISHED_INVENTORY')
        if len(parser.blocks)!=1:return None,'INVENTORY_MISSING' if not parser.blocks else 'INVENTORY_AMBIGUOUS'
        raw=json.loads(parser.blocks[0],object_pairs_hook=unique,
            parse_constant=lambda _:(_ for _ in ()).throw(ValueError('NONFINITE_INVENTORY')))
        if not isinstance(raw,dict):return None,'INVENTORY_NOT_OBJECT'
    except (ValueError,TypeError,RecursionError):return None,'INVENTORY_INVALID'
    resource_id=raw.get('id')
    pattern=SCRIPT if identity['type']=='worker' else HEX
    if not isinstance(resource_id,str) or not pattern.fullmatch(resource_id):return None,'RESOURCE_ID_UNSUPPORTED'
    if identity['type']=='worker' and resource_id!=identity['forms'][-1]:return None,'RESOURCE_TITLE_CONFLICT'
    if identity['type']=='dns_record':
        name=raw.get('name')
        if (raw.get('type')!=identity['rr_type'] or not isinstance(name,str)
                or name.casefold().rstrip('.')!=identity['forms'][-1].casefold().rstrip('.')):
            return None,'RESOURCE_TITLE_CONFLICT'
    if identity['type']=='zone':
        name=raw.get('name')
        if not isinstance(name,str) or name.casefold().rstrip('.')!=identity['forms'][-1].casefold().rstrip('.'):
            return None,'RESOURCE_TITLE_CONFLICT'
    if identity['type']!='worker':resource_id=resource_id.lower()
    return {'kind':identity['type'],'id':resource_id,'raw':raw,'inventory_sha256':sha(raw)},None


def scoped_evidence(notes):
    """Return safe evidence summaries, never inventory payloads or credentials."""
    if not isinstance(notes,list) or any(not isinstance(note,dict) or not isinstance(note.get('noteId'),str) for note in notes):
        raise ValueError('INVALID_NOTE_INPUT')
    by_id={note['noteId']:note for note in notes}
    if len(by_id)!=len(notes):raise ValueError('DUPLICATE_NOTE_ID')
    parsed={key:inventory(note) for key,note in by_id.items()};result=[]
    for key,note in by_id.items():
        evidence,error=parsed[key]
        item={'note_id':key,'source_record_sha256':sha(note),'status':error or 'SCOPED_INVENTORY_HINT',
            'resource_key_sha256':None,'scope_evidence':[],'binding_approved':False,'snapshot_only':True}
        if error:result.append(item);continue
        kind=evidence['kind'];raw=evidence['raw'];scope=None
        if kind in ('dns_record','worker'):
            anchor_kind,relation,field=('zone','所属域名','zone_id') if kind=='dns_record' else ('account','所属账户','account_id')
            scopes=set();anchors=[];invalid=False
            direct=raw.get(field)
            if direct is not None:
                if not isinstance(direct,str) or not HEX.fullmatch(direct):invalid=True
                else:scopes.add(direct.lower())
            for attr in note.get('attributes',[]):
                if attr.get('type')!='relation' or attr.get('name')!=relation:continue
                anchor=parsed.get(attr.get('value'))
                if not anchor or anchor[1] or anchor[0]['kind']!=anchor_kind:invalid=True;continue
                scopes.add(anchor[0]['id']);anchors.append({'note_id':attr['value'],'source_record_sha256':sha(by_id[attr['value']]),
                    'inventory_sha256':anchor[0]['inventory_sha256'],'relation':relation})
            if invalid or len(scopes)!=1:
                item['status']='SCOPE_CONFLICT' if len(scopes)>1 else 'SCOPE_UNRESOLVED'
                result.append(item);continue
            scope=next(iter(scopes));item['scope_evidence']=anchors
        item.update(kind=kind,resource_key_sha256=sha(['cloudflare',kind,scope,evidence['id']]),
            inventory_sha256=evidence['inventory_sha256'])
        result.append(item)
    return result
