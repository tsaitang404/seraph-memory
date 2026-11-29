#!/usr/bin/env python3
"""Read-only bounded service/caller references. Never exports config values."""
import argparse
import inspect
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def summarize_unit_text(content):
    """Allowlist metadata only; no assignment values, shell bodies or arguments."""
    directives=set();environment_keys=set();executables=set();flags=set();opaque=False
    for line in content.splitlines():
        stripped=line.strip()
        if not stripped or stripped.startswith(('#',';')) or '=' not in stripped:continue
        key,value=stripped.split('=',1);key=key.strip()
        if not re.fullmatch('[A-Za-z][A-Za-z0-9]*',key):continue
        directives.add(key)
        if key=='Environment':
            try:parts=shlex.split(value)
            except ValueError:parts=[];opaque=True
            for part in parts:
                name=part.split('=',1)[0]
                if '=' in part and re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',name):environment_keys.add(name)
        if key.startswith('Exec'):
            try:parts=shlex.split(value)
            except ValueError:parts=[];opaque=True
            if parts:
                executable=parts[0].lstrip('-+!:@')
                if re.fullmatch('/(?:usr/)?(?:s?bin)/[A-Za-z0-9._+-]+',executable):executables.add(executable)
                else:opaque=True
                if any(part in ('-c','--command') for part in parts):opaque=True
                # Flag names only, never positional values or --flag=value suffixes.
                for part in parts[1:]:
                    name=part.split('=',1)[0]
                    if re.fullmatch('--[A-Za-z][A-Za-z0-9-]*',name):flags.add(name)
    return {'directive_names':sorted(directives),'environment_key_names':sorted(environment_keys),
            'system_executables':sorted(executables),'flag_names':sorted(flags),'opaque_execution':opaque,
            'references_default_hermes_env':'.hermes/.env' in content,
            'explicit_exit_78_marker':bool(re.search(r'\bexit\s+78\b|\b(?:sys\.exit|SystemExit)\s*\(\s*78\s*\)',content))}


REMOTE=r'''
import json,os,re,shlex,stat,subprocess
from pathlib import Path
HOME=Path.home()
PATTERN=re.compile(r'(?i)seraph|hermes-memory-sync|hermes-trillium-sync|memory_store\.db|/v1/memories|\b8787\b')
units={};files=[];unknown=[];seen=set()
def run(argv):
 try:p=subprocess.run(argv,capture_output=True,text=True,timeout=15,env=dict(os.environ,SYSTEMD_COLORS='0'))
 except FileNotFoundError:return 127,''
 except subprocess.TimeoutExpired:return 124,''
 return p.returncode,p.stdout

def inspect_file(path,unit=False,required=False):
 if str(path) in seen:return
 seen.add(str(path))
 try:
  if path.is_symlink():
   unknown.append({'path':str(path),'reason':'symlink_not_followed'});return
  info=path.stat()
  if not stat.S_ISREG(info.st_mode):
   unknown.append({'path':str(path),'reason':'not_regular_file'});return
  if info.st_size>262144:
   unknown.append({'path':str(path),'reason':'bounded_file_limit'});return
  content=path.read_text()
 except (OSError,UnicodeError):
  unknown.append({'path':str(path),'reason':'unreadable'});return
 matches=[n for n,line in enumerate(content.splitlines(),1) if PATTERN.search(line)]
 if not matches and not required:return
 record={'path':str(path),'reference_lines':matches}
 if unit:record['unit_metadata']=summarize_unit_text(content)
 files.append(record)

for name in ('seraph-api.service','hermes-trillium-sync.service','hermes-gateway.service','hermes-dashboard.service'):
 code,raw=run(['systemctl','--user','show',name,'--no-pager',
  '--property=FragmentPath,DropInPaths,ActiveState,SubState,UnitFileState,TriggeredBy,Triggers,MainPID,ExecMainStatus'])
 values=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
 units[name]={'query_status':code,'properties':values}
 path=values.get('FragmentPath')
 if path:inspect_file(Path(path),unit=True,required=True)
 for path in values.get('DropInPaths','').split():inspect_file(Path(path),unit=True,required=True)

for directory in (HOME/'.config/systemd/user',Path('/etc/systemd/user'),Path('/etc/cron.d')):
 if not directory.is_dir():
  unknown.append({'path':str(directory),'reason':'directory_missing_or_unreadable'});continue
 try:paths=sorted(directory.glob('*'))
 except OSError:unknown.append({'path':str(directory),'reason':'directory_unreadable'});continue
 if len(paths)>1000:unknown.append({'path':str(directory),'reason':'bounded_directory_limit'});continue
 for path in paths:
  if path.suffix in ('.service','.timer','.path') or directory==Path('/etc/cron.d'):
   if path.is_file():inspect_file(path,unit=path.suffix in ('.service','.timer','.path'))
for path in (Path('/etc/crontab'),HOME/'.hermes/config.yaml'):
 if path.exists():inspect_file(path)
code,cron=run(['crontab','-l'])
if code not in (0,1):unknown.append({'tool':'crontab','reason':'query_unavailable','status':code})
cron_lines=[i for i,line in enumerate(cron.splitlines(),1) if PATTERN.search(line)]
cron_metadata={'query_status':code,'reference_lines':cron_lines,'values_exported':False}

# Inspect code references only, not memory/session history or arbitrary home files.
plugin=HOME/'.hermes/plugins/seraph'
paths=sorted(plugin.glob('*.py'))+sorted((plugin/'scripts').glob('*.py'))
if len(paths)>200:unknown.append({'path':str(plugin),'reason':'bounded_code_limit'})
else:
 for path in paths:inspect_file(path)

# Environment source metadata, never values, including existing credential locations.
settings=HOME/'.hermes/.env'
environment={}
try:
 if settings.is_symlink() or not stat.S_ISREG(settings.stat().st_mode) or settings.stat().st_size>262144:raise ValueError()
 content=settings.read_text()
 names={m.group(1) for m in re.finditer(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=',content,re.M)}
 environment={'path':str(settings),'exists':True,'relevant_key_names':sorted(name for name in names if name.startswith(('SERAPH_','TRILIUM_'))),
              'values_exported':False,'permission_bits':oct(settings.stat().st_mode&0o777)}
except (OSError,UnicodeError,ValueError):environment={'path':str(settings),'coverage_known':False,'values_exported':False}

# Point-in-time references are not a complete inventory of all future writers.
opened=[];inaccessible=0
for proc in Path('/proc').iterdir():
 if not proc.name.isdecimal():continue
 try:
  matches=[]
  for fd in (proc/'fd').iterdir():
   try:target=os.readlink(fd)
   except OSError:continue
   if target in tuple(str(HOME/'.hermes/memory_store.db')+suffix for suffix in ('','-wal','-shm')):matches.append(fd.name)
  if matches:opened.append({'pid':int(proc.name),'matching_fd_count':len(matches)})
 except OSError:inaccessible+=1
print(json.dumps({'units':units,'reference_files':files,'cron':cron_metadata,'environment_source':environment,
 'current_database_openers':opened,'inaccessible_process_fd_directories':inaccessible,'unknown_coverage':unknown,
 'complete_writer_inventory':False,'config_values_exported':False,'remote_changes_performed':False}))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',args.host):raise SystemExit('Use an existing SSH alias.')
    output=args.output.absolute()
    if not output.resolve().is_relative_to(ROOT/'artifacts') or output.exists():raise SystemExit('Use a new report in project artifacts.')
    parent=output.parent
    if parent.is_symlink() or not parent.is_dir() or parent.stat().st_mode&0o077 or parent.stat().st_uid not in (os.getuid(),0):
        raise SystemExit('Use an existing private owned directory.')
    code='import re,shlex\n'+inspect.getsource(summarize_unit_text)+'\n'+REMOTE
    try:
        result=subprocess.run(['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UpdateHostKeys=no',
            '-o','ControlMaster=no','-o','ConnectTimeout=10','-o','ServerAliveInterval=10',
            '-o','ServerAliveCountMax=2',args.host,'env','PYTHONDONTWRITEBYTECODE=1','python3','-'],
            input=code.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
    except subprocess.TimeoutExpired:
        raise SystemExit('Read-only reference inspection timed out; no partial report was stored.') from None
    if result.returncode:raise SystemExit('Read-only reference inspection failed; no secret-bearing stderr was relayed.')
    report=json.loads(result.stdout)
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as out:json.dump(report,out,indent=2);out.write('\n')
    print(json.dumps({'reference_files':len(report['reference_files']),'unknown_coverage_items':len(report['unknown_coverage']),
        'current_database_openers':len(report['current_database_openers']),'config_values_exported':False,
        'complete_writer_inventory':False,'remote_changes_performed':False}))


if __name__=='__main__':main()
