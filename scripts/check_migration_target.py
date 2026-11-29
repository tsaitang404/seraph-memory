#!/usr/bin/env python3
"""Read-only fixed-scope SSH preflight; no configs, credentials or memories read."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
REMOTE=r'''
import hashlib,json,os,platform,subprocess
from pathlib import Path
def run(argv):
    p=subprocess.run(argv,capture_output=True,text=True,timeout=10,
        env=dict(os.environ,GIT_OPTIONAL_LOCKS='0',SYSTEMD_COLORS='0'))
    return p.returncode,p.stdout
def units(names,user=False):
    result={}
    for name in names:
        command=['systemctl']+(['--user'] if user else [])+['show',name,'--no-pager',
            '--property=Id,LoadState,ActiveState,SubState,UnitFileState,MainPID,ExecMainStatus,Type,TimeoutStopUSec']
        code,raw=run(command)
        fields=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
        result[name]={'query_status':code,'properties':fields,'coverage_known':bool(fields.get('LoadState'))}
    return result
os_release={}
for line in Path('/etc/os-release').read_text().splitlines():
    if '=' in line:
        key,value=line.split('=',1)
        if key in ('ID','NAME','PRETTY_NAME'):os_release[key]=value.strip('"')
packages={}
for name in ('python','python-hermes-agent','trilium-next-server','seraph-memory'):
    code,raw=run(['pacman','-Q',name])
    packages[name]={'installed':code==0,'version':raw.strip() if code==0 else None,'query_status':code}
code,raw=run(['ss','-H','-ltn'])
ports=set()
if code==0:
    for line in raw.splitlines():
        fields=line.split()
        if len(fields)>=4:
            value=fields[3].rsplit(':',1)[-1]
            if value.isdecimal():ports.add(int(value))
legacy=Path.home()/'.hermes/plugins/seraph'
files=('__init__.py','store.py','retrieval.py','api_server.py','scripts/hermes-memory-sync.py')
hashes={}
for name in files:
    path=legacy/name
    if path.is_file() and not path.is_symlink():hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
commit_code,commit=run(['git','--no-optional-locks','-C',str(legacy),'rev-parse','HEAD'])
status_code,status=run(['git','--no-optional-locks','-C',str(legacy),'status','--porcelain','--untracked-files=no'])
space={}
for label,path in (('home',Path.home()),('var_lib',Path('/var/lib'))):
    info=os.statvfs(path);space[label]={'available_bytes':info.f_bavail*info.f_frsize}
print(json.dumps({'os':os_release,'architecture':platform.machine(),'python':platform.python_version(),
    'packages':packages,'listener_query_status':code,'listener_ports':sorted(ports) if code==0 else None,
    'legacy_plugin':{'commit':commit.strip() if commit_code==0 else None,
        'tracked_changes':len(status.splitlines()) if status_code==0 else None,'files_sha256':hashes},
    'system_units':units(['trilium-next-server.service']),
    'user_units':units(['hermes-dashboard.service','hermes-gateway.service','seraph-api.service','hermes-trillium-sync.service'],True),
    'disk_space':space,'remote_changes_performed':False,'credentials_or_memories_read':False}))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',required=True)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',args.host):raise SystemExit('Use a known SSH alias.')
    output=args.output.resolve()
    if not output.is_relative_to(ROOT/'artifacts') or output.exists():raise SystemExit('Use a new report under project artifacts.')
    output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if output.parent.is_symlink() or output.parent.stat().st_mode&0o077 or output.parent.stat().st_uid not in (os.getuid(),0):
        raise SystemExit('Use a private owned report directory.')
    run=subprocess.run(['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UpdateHostKeys=no',
        '-o','ControlMaster=no','-o','ConnectTimeout=10',args.host,'env','PYTHONDONTWRITEBYTECODE=1','python3','-'],
        input=REMOTE.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
    if run.returncode:raise SystemExit('Read-only target inspection failed; no alternate identity or configuration change attempted.')
    report=json.loads(run.stdout)
    report.update(host=args.host,captured_at=datetime.now(timezone.utc).isoformat(),read_only=True)
    hashes=report['legacy_plugin']['files_sha256']
    report['legacy_plugin']['core_files_match_local']=len(hashes)==5 and all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==value for name,value in hashes.items())
    report['target_source_offline_validation_requires_refresh']=report['packages']['python-hermes-agent']['version']!='python-hermes-agent 0.23.1-1'
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as stream:json.dump(report,stream,indent=2);stream.write('\n')
    print(json.dumps({'host':args.host,'architecture':report['architecture'],'python':report['python'],
        'packages':report['packages'],'legacy_core_files_match_local':report['legacy_plugin']['core_files_match_local'],
        'target_source_offline_validation_requires_refresh':report['target_source_offline_validation_requires_refresh'],
        'system_unit_states':{key:value['properties'].get('ActiveState','unknown') for key,value in report['system_units'].items()},
        'user_unit_states':{key:value['properties'].get('ActiveState','unknown') for key,value in report['user_units'].items()},
        'read_only':True,'remote_changes_performed':False},indent=2))


if __name__=='__main__':main()
