#!/usr/bin/env python3
"""Generate reviewed idempotent package-cache commands locally. Never executes SSH."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path

NAME='seraph-memory-0.3.0-13-any.pkg.tar.zst'
SHA='a8e14678968467fd6ed50db291b05d3497130244218fc8f208a792f56530ec49'
CHUNK_SIZE=2048
MAX_COMMAND_CHARS=6700
REMOTE=r'''
import base64,hashlib,json,os,stat
from pathlib import Path

def run(p):
    assert p['name']=='seraph-memory-0.3.0-13-any.pkg.tar.zst'
    base=Path(os.environ.get('XDG_CACHE_HOME') or Path.home()/'.cache')
    assert base.is_absolute() and base.resolve()==base and base.is_dir() and base.stat().st_uid==os.getuid() and not base.stat().st_mode&0o022
    directory=base/'seraph-memory/packages'
    for path in (base/'seraph-memory',directory):
        if not path.exists():
            if p['operation']=='probe':return {'exists':False,'changed':False}
            path.mkdir(mode=0o700)
        assert not path.is_symlink() and path.is_dir() and path.stat().st_uid==os.getuid() and not path.stat().st_mode&0o077
    final=directory/p['name'];partial=directory/(p['name']+'.part')
    def read_file(path):
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno())
            assert stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_size<=p['total_bytes']
            return f.read()
    if final.exists() or final.is_symlink():
        data=read_file(final)
        assert len(data)==p['total_bytes'] and hashlib.sha256(data).hexdigest()==p['sha256']
        changed=False
        if p['operation']=='finalize' and (partial.exists() or partial.is_symlink()):
            duplicate=read_file(partial)
            assert len(duplicate)==p['total_bytes'] and hashlib.sha256(duplicate).hexdigest()==p['sha256']
            partial.unlink();changed=True
        return {'complete':True,'changed':changed,'sha256':p['sha256']}
    if p['operation']=='probe':
        if not partial.exists() and not partial.is_symlink():return {'exists':False,'changed':False}
        data=read_file(partial)
        return {'exists':True,'bytes':len(data),'prefix_sha256':hashlib.sha256(data).hexdigest(),'changed':False}
    if p['operation']=='chunk':
        data=base64.b64decode(p['data'],validate=True)
        assert hashlib.sha256(data).hexdigest()==p['chunk_sha256'] and 0<len(data)<=2048
        assert type(p['offset']) is int and 0<=p['offset']<=p['total_bytes']-len(data)
        flags=os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK
        if not partial.exists() and not partial.is_symlink():
            assert p['offset']==0
            flags|=os.O_CREAT|os.O_EXCL
        fd=os.open(partial,flags,0o600)
        with os.fdopen(fd,'r+b') as f:
            info=os.fstat(f.fileno());assert stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_size<=p['total_bytes'] and info.st_nlink==1
            old=f.read();offset=p['offset']
            assert len(old)>=offset and hashlib.sha256(old[:offset]).hexdigest()==p['prefix_sha256']
            available=min(len(data),len(old)-offset)
            assert old[offset:offset+available]==data[:available]
            if available<len(data):
                assert len(old)==offset+available
                f.seek(len(old));f.write(data[available:]);f.flush();os.fsync(f.fileno())
            return {'bytes':max(len(old),offset+len(data)),'changed':available<len(data)}
    assert p['operation']=='finalize'
    data=read_file(partial)
    assert len(data)==p['total_bytes'] and hashlib.sha256(data).hexdigest()==p['sha256']
    os.link(partial,final,follow_symlinks=False)  # No-clobber publication.
    partial.unlink()
    return {'complete':True,'sha256':p['sha256'],'changed':True}
'''


def command(payload):
    return "env PYTHONDONTWRITEBYTECODE=1 python3 -B - <<'PY'\n"+REMOTE+'\npayload=json.loads('+json.dumps(json.dumps(payload))+')\nprint(json.dumps(run(payload)))\nPY'


def prepare(data):
    common={'name':NAME,'total_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    chunks=[]
    for offset in range(0,len(data),CHUNK_SIZE):
        part=data[offset:offset+CHUNK_SIZE]
        payload=dict(common,operation='chunk',offset=offset,data=base64.b64encode(part).decode(),
                     chunk_sha256=hashlib.sha256(part).hexdigest(),prefix_sha256=hashlib.sha256(data[:offset]).hexdigest())
        prepared=command(payload)
        assert len(prepared)<=MAX_COMMAND_CHARS,'Transport command exceeds the verified bound'
        chunks.append({'offset':offset,'bytes':len(part),'command':prepared})
    return {'execution_authorized':False,'package':common,'probe':command(dict(common,operation='probe')),
            'chunks':chunks,'finalize':command(dict(common,operation='finalize')),
            'on_uncertain_result':'Probe actual bytes/prefix digest before replaying a known conditional chunk; never blindly append.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();data=args.package.read_bytes()
    if args.package.name!=NAME or hashlib.sha256(data).hexdigest()!=SHA:raise SystemExit('Use the exact reviewed candidate.')
    root=Path(__file__).resolve().parents[1]/'artifacts'
    output=args.output.absolute()
    if not output.resolve().is_relative_to(root) or not output.parent.is_dir():raise SystemExit('Use an existing local artifacts directory.')
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(prepare(data),f,indent=2);f.write('\n')
    print(json.dumps({'execution_authorized':False,'chunks':(len(data)+CHUNK_SIZE-1)//CHUNK_SIZE,'package_sha256':SHA}))


if __name__=='__main__':main()
