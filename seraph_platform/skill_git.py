"""Processing-Skill Git object exchange, without network access or code execution.

Object inclusion proves content addressing, not repository ownership, signatures,
review or upstream branch membership. Those require a separately trusted fetcher.
"""
import base64
import hashlib
import json
import re
from .core import fail,text,digest,encode,identifier,revision
from .models import strict_json
from .skills import SkillRegistry,CONTRACTS,BUILTINS
from .privacy import credential_like

SCHEMA='seraph.processing-skill/1'
LIMIT=131072


def path_parts(path):
    if not isinstance(path,str) or len(path)>256:fail('SKILL_GIT_PATH','Use a bounded relative Skill JSON path.')
    parts=path.split('/')
    if not parts or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',p) or p.lower()=='.git' for p in parts) or not parts[-1].endswith('.json'):
        fail('SKILL_GIT_PATH','Use ordinary relative components without traversal.')
    return parts


def object_id(kind,raw,algorithm):
    return hashlib.new(algorithm,(kind+' '+str(len(raw))).encode()+b'\0'+raw).hexdigest()


def decode(value):
    if not isinstance(value,str) or len(value)>LIMIT*2:fail('SKILL_GIT_PROOF','Invalid bounded object encoding.')
    try:return base64.b64decode(value,validate=True)
    except (ValueError,TypeError):fail('SKILL_GIT_PROOF','Invalid object encoding.')


def verify(proof):
    if not isinstance(proof,dict) or set(proof)!={'algorithm','commit_id','path','commit','trees','blob'}:fail('SKILL_GIT_PROOF','Supply exact bounded Git objects.')
    algorithm=proof['algorithm'];oid=proof['commit_id'];parts=path_parts(proof['path'])
    if algorithm not in ('sha1','sha256') or not isinstance(oid,str) or not re.fullmatch('[0-9a-f]{'+('40' if algorithm=='sha1' else '64')+'}',oid):fail('SKILL_GIT_PROOF','Use a complete exact object ID.')
    if not isinstance(proof['trees'],list) or len(proof['trees'])!=len(parts):fail('SKILL_GIT_PROOF','Supply the exact path tree chain.')
    commit=decode(proof['commit']);trees=[decode(t) for t in proof['trees']];blob=decode(proof['blob'])
    if len(commit)>65536 or sum(map(len,trees))+len(blob)+len(commit)>LIMIT:fail('SKILL_GIT_PROOF','Object proof exceeds the bounded exchange size.')
    if credential_like(commit.decode('utf-8',errors='replace')):fail('SKILL_SECRET','Credential-like commit metadata cannot enter Skill exchange.')
    if object_id('commit',commit,algorithm)!=oid:fail('SKILL_GIT_PROOF','Commit digest differs.')
    first=commit.split(b'\n',1)[0]
    if not first.startswith(b'tree '):fail('SKILL_GIT_PROOF','Commit has no root tree.')
    try:expected=first[5:].decode('ascii')
    except UnicodeError:fail('SKILL_GIT_PROOF','Invalid root tree.')
    width=20 if algorithm=='sha1' else 32
    for index,(raw,part) in enumerate(zip(trees,parts)):
        if object_id('tree',raw,algorithm)!=expected:fail('SKILL_GIT_PROOF','Tree inclusion differs.')
        offset=0;entries={}
        while offset<len(raw):
            end=raw.find(b'\0',offset)
            if end<0 or end+1+width>len(raw):fail('SKILL_GIT_PROOF','Malformed tree entry.')
            header=raw[offset:end].split(b' ',1)
            if len(header)!=2 or header[1] in entries:fail('SKILL_GIT_PROOF','Ambiguous tree entry.')
            entries[header[1]]=(header[0],raw[end+1:end+1+width].hex());offset=end+1+width
        item=entries.get(part.encode())
        if not item or item[0]!=(b'100644' if index==len(parts)-1 else b'40000'):fail('SKILL_GIT_PROOF','Path must address a regular non-executable JSON blob, not links or submodules.')
        expected=item[1]
    if object_id('blob',blob,algorithm)!=expected:fail('SKILL_GIT_PROOF','Blob inclusion differs.')
    try:
        raw=blob.decode('utf-8');document=strict_json(raw)
    except (UnicodeError,ValueError):fail('SKILL_GIT_DOCUMENT','Skill JSON must be UTF-8 without duplicate keys.')
    return document,{'algorithm':algorithm,'commit_id':oid,'path':proof['path'],'blob_id':expected,'proof_digest':digest(proof),'repository_membership_verified':False,'signature_verified':False}


class SkillGit:
    def __init__(self,store):self.store=store;self.skills=SkillRegistry(store)
    def _document(self,document):
        if not isinstance(document,dict) or set(document)!={'schema','skill_id','source_revision','release_version','manifest','content_digest'} or document['schema']!=SCHEMA:fail('SKILL_GIT_DOCUMENT','Use the processing-Skill interchange contract.')
        key=self.skills._key(document['skill_id']);revision(document['source_revision'],zero=True)
        manifest=document['manifest']
        if not isinstance(manifest,dict) or set(manifest)!={'purpose','instructions','input_contract','output_contract'}:fail('SKILL_GIT_DOCUMENT','The package cannot alter permissions or execute code.')
        purpose=manifest['purpose']
        if not isinstance(purpose,str) or purpose not in CONTRACTS or (manifest['input_contract'],manifest['output_contract'])!=CONTRACTS[purpose]:fail('SKILL_GIT_DOCUMENT','Core contracts cannot be changed by Git.')
        text(manifest['instructions'],'instructions',32000)
        if credential_like(encode(document)):fail('SKILL_SECRET','Credential-like values must not enter Git exchange.')
        if digest(manifest)!=document['content_digest']:fail('SKILL_GIT_DOCUMENT','Manifest digest differs.')
        text(document['release_version'],'release_version',64)
        return key
    def export(self,session,scope_id,*,skill_id,skill_revision=None):
        with self.store.transaction():
            r=self.skills.get(session,scope_id,skill_id,skill_revision=skill_revision)
            if r['state'] not in ('published','builtin'):fail('SKILL_NOT_PUBLISHED','Only immutable published Skills or builtin templates may be exported.')
            document={'schema':SCHEMA,'skill_id':r['skill_id'],'source_revision':r['revision'],'release_version':r['release_version'],'manifest':r['manifest'],'content_digest':r['content_digest']}
            self._document(document)
            return {'path':'skills/'+r['skill_id']+'/skill.json','document':document,'content':encode(document)+'\n','git_commit_created':False,'repository_written':False}
    def preview(self,session,scope_id,*,repository_label,proof):
        label=text(repository_label,'repository_label',200)
        if credential_like(label) or any(x in label for x in ('://','@','?','#')):fail('SKILL_GIT_REPOSITORY','Use a non-secret logical repository label, not an authenticated URL.')
        document,provenance=verify(proof);key=self._document(document)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            head=self.skills._head(scope_id,key)
            current=self.skills.get(session,scope_id,key,published=False) if head or key in BUILTINS else None
            link=self.store.db.execute('SELECT * FROM skill_git_links WHERE scope_id=? AND repository_label=? AND commit_id=? AND path=? AND direction=?',(scope_id,label,provenance['commit_id'],provenance['path'],'import')).fetchone()
            observed=self.store.db.execute("""SELECT o.* FROM git_repository_observations o JOIN plugin_heads h ON h.scope_id=o.scope_id AND h.plugin_id='git' AND h.revision=o.configuration_revision WHERE o.scope_id=? AND o.repository_label=? AND o.proof_digest=? ORDER BY o.observed_at DESC,o.job_id LIMIT 1""",(scope_id,label,provenance['proof_digest'])).fetchone()
            if observed:provenance={**provenance,'repository_membership_verified':True,'observed_at':observed['observed_at'],'observed_branch':observed['branch'],'configuration_revision':observed['configuration_revision'],'observation_job_id':observed['job_id'],'current_ref_unchecked':True}
            result={'repository_label':label,'skill_id':key,'expected_revision':head['revision'] if head else 0,'document':document,'provenance':provenance,'current_instructions':current['manifest']['instructions'] if current else None,'already_imported':bool(link),'imported_revision':link['skill_revision'] if link else None,'publication_unchanged':True}
            return {**result,'plan_digest':digest(result)}
    def import_draft(self,session,scope_id,*,repository_label,proof,plan_digest,expected_revision,reason,operation_id):
        reason=text(reason,'reason',1500);revision(expected_revision,zero=True)
        def action():
            plan=self.preview(session,scope_id,repository_label=repository_label,proof=proof)
            if plan['plan_digest']!=plan_digest or plan['expected_revision']!=expected_revision:fail('REVISION_CONFLICT','Read the current Git import plan.')
            if plan['already_imported']:return {'skill_id':plan['skill_id'],'revision':plan['imported_revision'],'already_imported':True,'published':False}
            m=plan['document']['manifest'];r=self.skills.save_draft(session,scope_id,plan['skill_id'],purpose=m['purpose'],instructions=m['instructions'],expected_revision=expected_revision,reason=reason,operation_id='skill-git-draft:'+digest(operation_id))
            link=self._link(session,scope_id,plan,r['revision'],'import',reason,operation_id)
            return {'skill_id':r['skill_id'],'revision':r['revision'],'state':'draft','link_id':link,'already_imported':False,'published':False,'repository_membership_verified':plan['provenance']['repository_membership_verified']}
        payload=dict(repository_label=repository_label,proof_digest=digest(proof),plan_digest=plan_digest,expected_revision=expected_revision,reason=reason)
        return self.store._command(session,scope_id,'write',operation_id,'skill.git_import',payload,action)
    def bind_release(self,session,scope_id,*,repository_label,proof,skill_revision,expected_revision,reason,operation_id):
        revision(skill_revision);revision(expected_revision);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session)
            plan=self.preview(session,scope_id,repository_label=repository_label,proof=proof)
            if plan['expected_revision']!=expected_revision:fail('REVISION_CONFLICT','Skill head changed; review the release binding again.')
            release=self.skills.get(session,scope_id,plan['skill_id'],skill_revision=skill_revision)
            if release['state']!='published' or release['content_digest']!=plan['document']['content_digest'] or release['release_version']!=plan['document']['release_version']:fail('SKILL_GIT_RELEASE','The committed package must exactly match this published content and release label.')
            p=plan['provenance'];old=self.store.db.execute("SELECT id,skill_revision FROM skill_git_links WHERE scope_id=? AND repository_label=? AND commit_id=? AND path=? AND direction='release'",(scope_id,repository_label,p['commit_id'],p['path'])).fetchone()
            if old:
                if old['skill_revision']!=skill_revision:fail('SKILL_GIT_RELEASE','Existing commit binding addresses another release.')
                key=old['id']
            else:key=self._link(session,scope_id,plan,skill_revision,'release',reason,operation_id)
            return {'link_id':key,'skill_id':plan['skill_id'],'skill_revision':skill_revision,'repository_membership_verified':p['repository_membership_verified'],'signature_verified':False,'repository_written':False}
        return self.store._command(session,scope_id,'write',operation_id,'skill.git_bind_release',dict(repository_label=repository_label,proof_digest=digest(proof),skill_revision=skill_revision,expected_revision=expected_revision,reason=reason),action)

    def _link(self,session,scope,plan,version,direction,reason,operation):
        p=plan['provenance'];key=identifier()
        self.store.db.execute('INSERT INTO skill_git_links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,scope,plan['skill_id'],version,plan['repository_label'],p['algorithm'],p['commit_id'],p['path'],p['blob_id'],p['proof_digest'],direction,session.principal_id,reason,self.store.clock()))
        if p.get('observation_job_id'):self.store.db.execute('INSERT INTO skill_git_link_observations VALUES (?,?)',(key,p['observation_job_id']))
        self.store._event(scope,'skill_git',key,1,'skill.git_'+direction,operation);return key
    def links(self,session,scope_id,*,skill_id,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded provenance pages.')
        with self.store.transaction():
            self.skills.get(session,scope_id,skill_id,published=False)
            rows=self.store.db.execute('SELECT * FROM skill_git_links WHERE scope_id=? AND skill_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,skill_id,after,limit+1)).fetchall()
            items=[]
            for r in rows[:limit]:
                observed=self.store.db.execute('SELECT o.* FROM skill_git_link_observations l JOIN git_repository_observations o ON o.job_id=l.observation_job_id WHERE l.link_id=?',(r['id'],)).fetchone()
                if observed is None:
                    published=self.store.db.execute('SELECT c.confirmed_at AS observed_at,c.branch FROM skill_git_publication_links l JOIN git_publication_confirmations c ON c.publication_id=l.publication_id WHERE l.link_id=?',(r['id'],)).fetchone()
                    if published is not None:observed=published
                items.append({**dict(r),'repository_membership_verified':bool(observed),'signature_verified':False,'observed_at':observed['observed_at'] if observed else None,'observed_branch':observed['branch'] if observed else None,'current_ref_unchecked':True})
            return {'items':items,'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
