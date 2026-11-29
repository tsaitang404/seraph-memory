#!/usr/bin/env python3
"""Read pacman-owned Hermes Python sources over SSH into private local artifacts.

Never reads a user profile, configuration, credential file or database. The
remote process only reads installed code and package metadata; no remote files
are created. Captures must be explicitly named and cannot replace prior ones.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[1]
REMOTE=r'''
import hashlib,io,json,os,subprocess,sys,tarfile
package='python-hermes-agent'
version=subprocess.check_output(['pacman','-Q',package],text=True).strip()
prefix='/usr/lib/python3.14/site-packages/'
listed=subprocess.check_output(['pacman','-Qlq',package],text=True).splitlines()
paths=sorted(p for p in listed if p.startswith(prefix) and p.endswith('.py'))
if not paths:raise SystemExit(2)
hashes={};output=io.BytesIO();total=0
with tarfile.open(fileobj=output,mode='w:gz') as archive:
    for path in paths:
        if os.path.islink(path) or not os.path.realpath(path).startswith(prefix):raise SystemExit(3)
        data=open(path,'rb').read();total+=len(data)
        if total>134217728:raise SystemExit(4)
        name=path[len(prefix):]
        if name in hashes:raise SystemExit(5)
        hashes[name]=hashlib.sha256(data).hexdigest()
        item=tarfile.TarInfo(name);item.size=len(data);item.mode=0o644
        archive.addfile(item,io.BytesIO(data))
    if version!=subprocess.check_output(['pacman','-Q',package],text=True).strip():raise SystemExit(6)
    for name,sha in hashes.items():
        if hashlib.sha256(open(prefix+name,'rb').read()).hexdigest()!=sha:raise SystemExit(7)
    data=json.dumps({'package':version,'files':hashes,'source_bytes':total,'consistent':True}).encode()
    item=tarfile.TarInfo('CAPTURE-MANIFEST.json');item.size=len(data);item.mode=0o600
    archive.addfile(item,io.BytesIO(data))
sys.stdout.buffer.write(output.getvalue())
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',args.host):
        raise SystemExit('Use an explicit SSH host alias.')
    output=args.output.resolve()
    if not output.is_relative_to(ROOT/'artifacts') or output.exists():
        raise SystemExit('Use a new private directory under project artifacts.')
    output.parent.mkdir(parents=True,exist_ok=True);output.parent.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        stage=Path(folder);archive=stage/'installed-source.tar.gz'
        fd=os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as stream:
            run=subprocess.run(['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                '-o','UpdateHostKeys=no','-o','ControlMaster=no','-o','ConnectTimeout=10',args.host,'python3','-'],
                input=REMOTE.encode(),stdout=stream,stderr=subprocess.PIPE,timeout=120)
        if run.returncode:raise SystemExit('Read-only installed-source capture failed.')
        source=stage/'source';source.mkdir(mode=0o700)
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers()
            if (any(not item.isfile() or Path(item.name).is_absolute() or '..' in Path(item.name).parts for item in members)
                    or sum(item.size for item in members)>135266304):
                raise SystemExit('Invalid installed-source archive.')
            tar.extractall(source,filter='data')
        manifest=json.loads((source/'CAPTURE-MANIFEST.json').read_text())
        actual={str(path.relative_to(source)) for path in source.rglob('*.py')}
        assert actual==set(manifest['files'])
        for name,sha in manifest['files'].items():
            assert hashlib.sha256((source/name).read_bytes()).hexdigest()==sha
        report={'host':args.host,'package':manifest['package'],'source_files':len(actual),
            'source_bytes':manifest['source_bytes'],'consistent':manifest['consistent'],
            'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
            'remote_changes_performed':False,'profiles_or_credentials_copied':False}
        (stage/'capture-report.json').write_text(json.dumps(report,indent=2)+'\n')
        (stage/'capture-report.json').chmod(0o600)
        shutil.move(str(stage),str(output))
    print(json.dumps({**report,'local_directory':str(output)},indent=2))


if __name__=='__main__':main()
