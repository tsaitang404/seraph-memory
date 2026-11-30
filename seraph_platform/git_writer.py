"""Deterministic single-Skill commits, exact-tip push and read-only reconciliation."""
import base64
import json
import re
import tempfile
from pathlib import Path
from .core import fail,PlatformError,encode
from .git_transport import GitFetcher,configuration
from .skill_git import object_id,verify,path_parts,SkillGit,LIMIT,decode
from .skill_git_reader import read_skill


def entries(raw,width):
    result={};offset=0
    while offset<len(raw):
        end=raw.find(b'\0',offset)
        if end<0 or end+1+width>len(raw):fail('GIT_PUBLICATION_TREE','Malformed Git tree.')
        header=raw[offset:end].split(b' ',1)
        if len(header)!=2 or header[1] in result:fail('GIT_PUBLICATION_TREE','Ambiguous Git tree.')
        result[header[1]]=(header[0],raw[end+1:end+1+width].hex());offset=end+1+width
    return result


def raw_tree(items):
    # Git sorts a tree name as if it had a trailing slash.
    keys=sorted(items,key=lambda k:k+(b'/' if items[k][0]==b'40000' else b''))
    return b''.join(items[k][0]+b' '+k+b'\0'+bytes.fromhex(items[k][1]) for k in keys)


def commit_bytes(tree,parent,publication_id,timestamp,skill_id,release_version):
    if not re.fullmatch('[0-9a-f]{64}',publication_id) or type(timestamp) is not int or timestamp<1:fail('GIT_PUBLICATION_ID','Invalid stable publication identity or timestamp.')
    return (f'tree {tree}\nparent {parent}\nauthor Seraph Platform <seraph@localhost.invalid> {timestamp} +0000\ncommitter Seraph Platform <seraph@localhost.invalid> {timestamp} +0000\n\nPublish {skill_id} {release_version}\n\nSeraph-Publication: {publication_id}\n').encode()


def validate_candidate(proposal,document,base_commit,publication_id,timestamp):
    if not isinstance(proposal,dict) or set(proposal)!={'proof','base_commit','base_trees','previous_content','publication_id','timestamp'}:fail('GIT_PUBLICATION_PROOF','Use an exact single-file proposal.')
    candidate,meta=verify(proposal['proof']);SkillGit(None)._document(candidate)
    if candidate!=document or proposal['base_commit']!=base_commit or proposal['publication_id']!=publication_id or proposal['timestamp']!=timestamp:fail('GIT_PUBLICATION_PROOF','Candidate differs from the approved published Skill.')
    parts=path_parts(proposal['proof']['path']);expected=['skills',document['skill_id'],'skill.json']
    if parts!=expected:fail('GIT_PUBLICATION_PATH','Only the canonical published Skill path may change.')
    algo=meta['algorithm'];width=20 if algo=='sha1' else 32
    commit=decode(proposal['proof']['commit']);new_trees=[decode(t) for t in proposal['proof']['trees']]
    if not isinstance(proposal['base_trees'],list) or not 2<=len(proposal['base_trees'])<=len(parts)+1:fail('GIT_PUBLICATION_PROOF','Supply a bounded base tree chain.')
    old_commit=decode(proposal['base_trees'][0])
    if object_id('commit',old_commit,algo)!=base_commit:fail('GIT_PUBLICATION_PROOF','Base commit digest differs.')
    old_trees=[decode(t) for t in proposal['base_trees'][1:]]
    if len(old_trees)>len(parts) or sum(map(len,old_trees))+len(old_commit)>LIMIT:fail('GIT_PUBLICATION_PROOF','Invalid bounded base tree chain.')
    expected_tree=old_commit.split(b'\n',1)[0].removeprefix(b'tree ').decode('ascii');missing=False;old_blob=None
    for index,(part,new_raw) in enumerate(zip(parts,new_trees)):
        if missing:
            old={}
            if index<len(old_trees):fail('GIT_PUBLICATION_PROOF','Unexpected base descendant after a missing directory.')
        else:
            if index>=len(old_trees) or object_id('tree',old_trees[index],algo)!=expected_tree:fail('GIT_PUBLICATION_PROOF','Base tree chain differs.')
            old=entries(old_trees[index],width)
        new=entries(new_raw,width);key=part.encode();old_item=old.get(key);new_item=new.get(key)
        if {k:v for k,v in old.items() if k!=key}!={k:v for k,v in new.items() if k!=key}:fail('GIT_PUBLICATION_SCOPE','Candidate changes entries outside the selected Skill path.')
        required=b'100644' if index==len(parts)-1 else b'40000'
        if not new_item or new_item[0]!=required or old_item and old_item[0]!=required:fail('GIT_PUBLICATION_PATH','Refuse links, executable files or submodules.')
        if old_item:expected_tree=old_item[1];old_blob=old_item[1] if index==len(parts)-1 else None
        else:missing=True
    previous=proposal['previous_content']
    if old_blob:
        if not isinstance(previous,str) or object_id('blob',previous.encode(),algo)!=old_blob:fail('GIT_PUBLICATION_PROOF','Previous content does not match the base tree.')
        try:old_document=json.loads(previous)
        except ValueError:fail('SKILL_GIT_DOCUMENT','Previous target is not a Skill package.')
        SkillGit(None)._document(old_document)
        if old_document['skill_id']!=document['skill_id']:fail('GIT_PUBLICATION_PATH','Existing package has another Skill identity.')
        if old_document['release_version']==document['release_version'] and old_document['content_digest']!=document['content_digest']:fail('GIT_RELEASE_DIVERGED','A release label cannot be reused for different instructions.')
    elif previous is not None:fail('GIT_PUBLICATION_PROOF','Missing target must not invent previous content.')
    wanted=commit_bytes(object_id('tree',new_trees[0],algo),base_commit,publication_id,timestamp,document['skill_id'],document['release_version'])
    if commit!=wanted:fail('GIT_PUBLICATION_PROOF','Only the deterministic direct-child commit is allowed.')
    return meta


class GitWriter(GitFetcher):
    def _fetch(self,git,repo,values):
        git(repo,'fetch','--quiet','--no-tags','--no-recurse-submodules',values['endpoint'],values['branch'])
        return git(repo,'rev-parse','--verify','FETCH_HEAD',read=True).decode().strip()
    def _build(self,git,repo,base_commit,document,content,publication_id,timestamp):
        algo='sha1' if len(base_commit)==40 else 'sha256';width=len(base_commit)//2
        def obj(kind,oid):
            if int(git(repo,'cat-file','-s',oid,read=True))>LIMIT:fail('GIT_PUBLICATION_SIZE','Selected Skill or directory exceeds the bounded proposal size.')
            return git(repo,'cat-file',kind,oid,read=True)
        original=obj('commit',base_commit);root=original.split(b'\n',1)[0].removeprefix(b'tree ').decode();parts=['skills',document['skill_id'],'skill.json'];chain=[original];previous=None
        blob=git(repo,'hash-object','-w','--stdin',read=True,data=content.encode()).decode().strip()
        def change(tree,index):
            nonlocal previous
            raw=obj('tree',tree) if tree else b''
            if tree:chain.append(raw)
            old=entries(raw,width);key=parts[index].encode();item=old.get(key)
            mode=b'100644' if index==len(parts)-1 else b'40000'
            if item and item[0]!=mode:fail('GIT_PUBLICATION_PATH','Existing target is not a regular Skill path.')
            if index==len(parts)-1:
                if item:previous=obj('blob',item[1]).decode('utf-8')
                new_id=blob
            else:new_id=change(item[1] if item else None,index+1)
            old[key]=(mode,new_id);raw=raw_tree(old)
            return git(repo,'hash-object','-t','tree','-w','--stdin',read=True,data=raw).decode().strip()
        tree=change(root,0);raw=commit_bytes(tree,base_commit,publication_id,timestamp,document['skill_id'],document['release_version'])
        oid=git(repo,'hash-object','-t','commit','-w','--stdin',read=True,data=raw).decode().strip()
        proposal={'proof':read_skill(repo,oid,'/'.join(parts)),'base_commit':base_commit,'base_trees':[base64.b64encode(v).decode() for v in chain],'previous_content':previous,'publication_id':publication_id,'timestamp':timestamp}
        validate_candidate(proposal,document,base_commit,publication_id,timestamp)
        return proposal
    def prepare(self,values,base_commit,document,content,publication_id,timestamp,*,before_request=lambda:None):
        SkillGit(None)._document(document)
        if content!=encode(document)+'\n':fail('GIT_PUBLICATION_PROOF','Use the canonical published Skill content.')
        if not isinstance(base_commit,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',base_commit):fail('GIT_PUBLICATION_PROOF','Use a complete base commit ID.')
        commit_bytes(base_commit,base_commit,publication_id,timestamp,document['skill_id'],document['release_version'])
        values=configuration(values);git=self._runner(values)
        with tempfile.TemporaryDirectory(prefix='git-prepare-',dir=self.scratch) as folder:
            repo=Path(folder);git(repo,'init','--bare','--quiet',*(['--object-format=sha256'] if len(base_commit)==64 else []));before_request()
            tip=self._fetch(git,repo,values);before_request()
            if tip!=base_commit:fail('GIT_REF_CHANGED','Branch moved before preparing the candidate.')
            return self._build(git,repo,base_commit,document,content,publication_id,timestamp)
    def observe(self,values,proposal,*,before_request=lambda:None):
        if not isinstance(proposal,dict) or 'proof' not in proposal:fail('GIT_PUBLICATION_PROOF','Supply a verified publication proposal.')
        document,_=verify(proposal['proof'])
        validate_candidate(proposal,document,proposal.get('base_commit'),proposal.get('publication_id'),proposal.get('timestamp'))
        values=configuration(values);git=self._runner(values);target=proposal['proof']['commit_id'];base=proposal['base_commit']
        with tempfile.TemporaryDirectory(prefix='git-confirm-',dir=self.scratch) as folder:
            repo=Path(folder);git(repo,'init','--bare','--quiet',*(['--object-format=sha256'] if len(target)==64 else []));before_request();tip=self._fetch(git,repo,values);before_request()
            if tip==base:return {'state':'not_applied','tip':tip,'proof':None}
            try:
                git(repo,'merge-base','--is-ancestor',target,tip)
                proof=read_skill(repo,target,proposal['proof']['path'])
            except PlatformError:return {'state':'conflict','tip':tip,'proof':None}
            if proof!=proposal['proof']:fail('GIT_PUBLICATION_PROOF','Observed target commit differs from the prepared proof.')
            return {'state':'confirmed','tip':tip,'proof':proof}
    def push(self,values,proposal,document,content,*,before_request=lambda:None,before_push=lambda:None):
        values=configuration(values);target=proposal['proof']['commit_id'];base=proposal['base_commit'];git=self._runner(values)
        validate_candidate(proposal,document,base,proposal['publication_id'],proposal['timestamp'])
        with tempfile.TemporaryDirectory(prefix='git-push-',dir=self.scratch) as folder:
            repo=Path(folder);git(repo,'init','--bare','--quiet',*(['--object-format=sha256'] if len(target)==64 else []));before_request();tip=self._fetch(git,repo,values);before_request()
            if tip==target:return {'state':'confirmed','tip':tip,'proof':read_skill(repo,target,proposal['proof']['path'])}
            if tip!=base:fail('GIT_REF_CHANGED','Branch moved; prepare and approve a new candidate.')
            rebuilt=self._build(git,repo,base,document,content,proposal['publication_id'],proposal['timestamp'])
            if rebuilt!=proposal:fail('GIT_PUBLICATION_PROOF','Rebuilt candidate differs from approval.')
            before_request();before_push()
            try:
                # The verified target is a direct child of base. Exact lease enforces
                # compare-and-set even if the remote tip is concurrently reset.
                git(repo,'push','--quiet','--porcelain','--force-with-lease='+values['branch']+':'+base,values['endpoint'],target+':'+values['branch'])
            except PlatformError:fail('GIT_PUSH_UNKNOWN','Push result is unknown; observe the branch before any retry.')
        try:return self.observe(values,proposal,before_request=before_request)
        except PlatformError:fail('GIT_PUSH_UNKNOWN','Push confirmation is unavailable; observe the branch before any retry.')
