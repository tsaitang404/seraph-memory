"""Explicit local Git object reader. Never checkout, fetch, execute hooks or write Git."""
import base64
import os
from pathlib import Path
import re
import subprocess
from .core import fail
from .skill_git import path_parts,verify,LIMIT,SkillGit


def read_skill(repository,commit_id,path):
    parts=path_parts(path);repository=Path(repository)
    if not repository.is_absolute() or repository.is_symlink() or not repository.is_dir():fail('SKILL_GIT_REPOSITORY','Choose an existing local repository directory explicitly.')
    if not isinstance(commit_id,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',commit_id):fail('SKILL_GIT_PROOF','Use an exact complete commit ID, not a branch or revision expression.')
    environment={'PATH':os.defpath,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_SYSTEM':os.devnull,'GIT_NO_LAZY_FETCH':'1','GIT_TERMINAL_PROMPT':'0','GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'}
    def git(*args):
        try:
            r=subprocess.run(['/usr/bin/git','--no-replace-objects','-C',str(repository),'-c','core.hooksPath='+os.devnull,'-c','core.fsmonitor=false','-c','protocol.allow=never',*[v for protocol in ('file','http','https','ssh','git','ext') for v in ('-c','protocol.'+protocol+'.allow=never')],*args],env=environment,capture_output=True,timeout=5)
        except (OSError,subprocess.TimeoutExpired):fail('SKILL_GIT_READ','Local Git object read failed.')
        if r.returncode or len(r.stdout)>LIMIT:fail('SKILL_GIT_READ','Local object is unavailable or exceeds the exchange limit.')
        return r.stdout
    def read(kind,oid):
        size=git('cat-file','-s',oid)
        try:length=int(size)
        except ValueError:fail('SKILL_GIT_READ','Invalid object size.')
        if length<0 or length>LIMIT:fail('SKILL_GIT_READ','Object exceeds the exchange limit.')
        raw=git('cat-file',kind,oid)
        if len(raw)!=length:fail('SKILL_GIT_READ','Object changed while reading.')
        return raw
    commit=read('commit',commit_id)
    try:tree=commit.split(b'\n',1)[0].removeprefix(b'tree ').decode('ascii')
    except UnicodeError:fail('SKILL_GIT_PROOF','Malformed commit.')
    width=len(commit_id)//2;trees=[]
    for index,part in enumerate(parts):
        if not re.fullmatch('[0-9a-f]{'+str(len(commit_id))+'}',tree):fail('SKILL_GIT_PROOF','Malformed object identity.')
        raw=read('tree',tree);trees.append(raw);offset=0;match=None
        while offset<len(raw):
            end=raw.find(b'\0',offset)
            if end<0 or end+1+width>len(raw):fail('SKILL_GIT_PROOF','Malformed tree.')
            mode,name=raw[offset:end].split(b' ',1);oid=raw[end+1:end+1+width].hex();offset=end+1+width
            if name==part.encode():match=(mode,oid)
        if not match or match[0]!=(b'100644' if index==len(parts)-1 else b'40000'):fail('SKILL_GIT_PATH','Existing path must be a regular JSON file, without links.')
        tree=match[1]
    blob=read('blob',tree);b64=lambda value:base64.b64encode(value).decode('ascii')
    proof={'algorithm':'sha1' if width==20 else 'sha256','commit_id':commit_id,'path':path,'commit':b64(commit),'trees':[b64(t) for t in trees],'blob':b64(blob)}
    document,_=verify(proof)
    SkillGit(None)._document(document)  # Pure interchange validation; no database access.
    return proof


def main():
    import argparse,json,hashlib
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository',type=Path,required=True)
    parser.add_argument('--commit',required=True)
    parser.add_argument('--path',required=True)
    parser.add_argument('--output',type=Path,required=True,help='New private proof file; never overwrite')
    args=parser.parse_args();proof=read_skill(args.repository,args.commit,args.path)
    raw=(json.dumps(proof,sort_keys=True,separators=(',',':'))+'\n').encode()
    fd=os.open(args.output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'wb') as out:out.write(raw)
    print(json.dumps({'proof_sha256':hashlib.sha256(raw).hexdigest(),'repository_written':False,'network_called':False,'repository_membership_verified':False}))

if __name__=='__main__':main()
