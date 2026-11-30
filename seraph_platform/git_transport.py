"""Bounded HTTPS Git fetch into a disposable object store; no checkout or push."""
import base64
import os
from pathlib import Path
import re
import subprocess
import signal
import tempfile
from urllib.parse import urlsplit
from .core import fail
from .privacy import credential_like
from .skill_git_reader import read_skill
from .skill_git import object_id,decode


def configuration(value):
    fields={'repository_label','endpoint','branch','auth','username','credential_ref'}
    if not isinstance(value,dict) or set(value)!=fields or any(not isinstance(v,str) for v in value.values()):fail('GIT_CONFIGURATION','Use exact non-secret Git repository settings.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}',value['repository_label']):fail('GIT_CONFIGURATION','Use a stable logical repository name.')
    try:u=urlsplit(value['endpoint']);port=u.port
    except ValueError:fail('GIT_CONFIGURATION','Invalid repository endpoint.')
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or any(c.isspace() or ord(c)<32 for c in value['endpoint']):fail('GIT_CONFIGURATION','Use a credential-free HTTPS repository URL.')
    branch=value['branch']
    if not re.fullmatch(r'refs/heads/[A-Za-z0-9][A-Za-z0-9._/-]{0,150}',branch) or any(v in branch for v in ('..','//','@{')) or branch.endswith(('/','.','.lock')) or any(p.startswith('.') for p in branch.split('/')):fail('GIT_CONFIGURATION','Use an exact refs/heads/ branch without revision expressions.')
    if value['auth']=='none':
        if value['username'] or value['credential_ref']:fail('GIT_CONFIGURATION','No-auth must not retain a credential identity.')
    elif value['auth']=='basic-token':
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}',value['username']) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',value['credential_ref']):fail('GIT_CONFIGURATION','Use an existing secret reference and non-secret Git username.')
    else:fail('GIT_CONFIGURATION','Unsupported Git authentication mode.')
    if credential_like(str({k:v for k,v in value.items() if k!='credential_ref'})):fail('GIT_CONFIGURATION','Never store credential values in repository settings.')
    return dict(value)


def verify_snapshot(snapshot):
    if not isinstance(snapshot,dict) or set(snapshot)!={'commit_id','commit'}:fail('GIT_FETCH_RESULT','Use an exact branch commit snapshot.')
    oid=snapshot['commit_id']
    if not isinstance(oid,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',oid):fail('GIT_FETCH_RESULT','Invalid branch commit identity.')
    raw=decode(snapshot['commit'])
    if len(raw)>65536 or object_id('commit',raw,'sha1' if len(oid)==40 else 'sha256')!=oid or not raw.startswith(b'tree '):fail('GIT_FETCH_RESULT','Branch commit snapshot differs.')
    if credential_like(raw.decode('utf-8',errors='replace')):fail('SKILL_SECRET','Credential-like commit metadata cannot enter repository observations.')
    return oid


class GitFetcher:
    def __init__(self,*,scratch,resolver,ca_file=None):
        self.scratch=Path(scratch);self.resolver=resolver;self.ca_file=ca_file
        if not self.scratch.is_dir() or self.scratch.is_symlink() or self.scratch.stat().st_uid!=os.getuid() or self.scratch.stat().st_mode&0o077:fail('GIT_HOST_DIRECTORY','Use an existing private owned scratch parent.')
    def _runner(self,values):
        values=configuration(values)
        env={'PATH':os.defpath,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_SYSTEM':os.devnull,'GIT_TERMINAL_PROMPT':'0','GIT_NO_LAZY_FETCH':'1','GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1'}
        configs={'core.hooksPath':os.devnull,'core.fsmonitor':'false','credential.helper':'','credential.interactive':'false','http.followRedirects':'false','http.sslVerify':'true','protocol.allow':'never','protocol.https.allow':'always','fetch.recurseSubmodules':'false'}
        if self.ca_file:configs['http.sslCAInfo']=str(self.ca_file)
        if values['auth']=='basic-token':
            token=self.resolver(values['credential_ref'])
            if not isinstance(token,str) or not token or len(token)>8192 or any(ord(c)<32 or ord(c)==127 for c in token):fail('GIT_CREDENTIAL_UNAVAILABLE','The configured existing credential is unavailable.')
            header='Basic '+base64.b64encode((values['username']+':'+token).encode()).decode()
            origin=urlsplit(values['endpoint']);configs['http.'+origin.scheme+'://'+origin.netloc+'/.extraHeader']='Authorization: '+header
        env['GIT_CONFIG_COUNT']=str(len(configs))
        for index,(key,val) in enumerate(configs.items()):env['GIT_CONFIG_KEY_'+str(index)]=key;env['GIT_CONFIG_VALUE_'+str(index)]=val
        def git(repo,*args,read=False,data=None):
            process=None
            try:
                process=subprocess.Popen(['/usr/bin/git','--no-replace-objects','-C',str(repo),*args],env=env,stdout=subprocess.PIPE if read else subprocess.DEVNULL,stderr=subprocess.DEVNULL,stdin=subprocess.PIPE if data is not None else None,start_new_session=True)
                output,_=process.communicate(input=data,timeout=60)
            except subprocess.TimeoutExpired:
                if process:
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    process.communicate()
                fail('GIT_FETCH_FAILED','Repository read timed out; owned subprocesses were stopped.')
            except OSError:fail('GIT_FETCH_FAILED','Repository read could not start; no upstream diagnostics retained.')
            if process.returncode:fail('GIT_FETCH_FAILED','Repository read failed; check endpoint, branch and existing credential without logging secrets.')
            return output
        return git

    def fetch(self,values,commit_id,path,*,before_request=lambda:None):
        values=configuration(values)
        if not isinstance(commit_id,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',commit_id):fail('SKILL_GIT_PROOF','Use an exact expected branch commit.')
        from .skill_git import path_parts
        if path:
            path_parts(path)
        elif path!='':fail('SKILL_GIT_PATH','Use an empty path for branch-only observation.')
        git=self._runner(values)
        with tempfile.TemporaryDirectory(prefix='git-read-',dir=self.scratch) as directory:
            repo=Path(directory);repo.chmod(0o700)
            git(repo,'init','--bare','--quiet',*(['--object-format=sha256'] if len(commit_id)==64 else []))
            before_request()
            git(repo,'fetch','--quiet','--no-tags','--depth=1','--filter=blob:limit=128k','--no-recurse-submodules',values['endpoint'],values['branch'])
            observed=git(repo,'rev-parse','--verify','FETCH_HEAD',read=True).decode().strip()
            before_request()
            if observed!=commit_id:fail('GIT_REF_CHANGED','The configured branch points to a different commit; review before retrying.')
            if path:proof=read_skill(repo,observed,path);snapshot=None
            else:
                if int(git(repo,'cat-file','-s',observed,read=True))>65536:fail('GIT_FETCH_RESULT','Branch commit metadata exceeds the observation limit.')
                snapshot={'commit_id':observed,'commit':base64.b64encode(git(repo,'cat-file','commit',observed,read=True)).decode()};verify_snapshot(snapshot);proof=None
            return {'proof':proof,'snapshot':snapshot,'commit_id':observed,'branch':values['branch'],'repository_label':values['repository_label'],'endpoint':values['endpoint'],'credential_used':values['auth']!='none','credential_validity_verified':False,'signature_verified':False}
