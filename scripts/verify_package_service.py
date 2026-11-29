#!/usr/bin/env python3
"""Exercise a packaged service across process death/restarts on synthetic data.

Only loopback, temporary workspace files and extracted package code are used.
No installation, host configuration, real memories or external credentials.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/packaging'
SEED='''import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from seraph_platform import PlatformStore,Session
assert Path(__import__('seraph_platform').__file__).resolve().is_relative_to(Path(sys.argv[1]))
s=PlatformStore(sys.argv[2]);owner=Session(s.bootstrap('Lifecycle fixture','Owner')['principal_id'])
shared=s.create_scope(owner,'Shared');private=s.create_scope(owner,'Private')
a=s.provision_principal(owner,'Agent A');b=s.provision_principal(owner,'Agent B')
s.set_grants(owner,a,shared,['read','write','work']);s.set_grants(owner,a,private,['read','write'])
s.set_grants(owner,b,shared,['read'])
print(json.dumps({'a':a,'b':b,'shared':shared,'private':private,'schema':s.SCHEMA_VERSION}))
s.close()
'''
SERVE='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv.pop(1))
import seraph_platform
assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(sys.path[0]))
from seraph_platform.service import main
raise SystemExit(main())
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    args=parser.parse_args();package=args.package.resolve()
    package_sha=hashlib.sha256(package.read_bytes()).hexdigest()
    report_path=OUT/(package.name.removesuffix('-any.pkg.tar.zst')+'.service-lifecycle.verification.json')
    if report_path.exists():raise SystemExit('Preserve existing lifecycle evidence; do not overwrite it.')
    subprocess.run([sys.executable,str(ROOT/'scripts/verify_arch_package.py'),str(package)],
        cwd=ROOT,check=True,capture_output=True,text=True)
    scratch=OUT/'service-lifecycle';scratch.mkdir(exist_ok=True)
    report={};processes=[]
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        work=Path(folder).resolve();work.chmod(0o700)
        extracted=work/'root';extracted.mkdir()
        subprocess.run(['bsdtar','-xf',str(package),'-C',str(extracted)],check=True)
        site=next(extracted.glob('usr/lib/python*/site-packages'));database=work/'platform.db'
        env=dict(os.environ,PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(work))
        seed=subprocess.run([sys.executable,'-I','-c',SEED,str(site),str(database)],cwd=work,
            env=env,capture_output=True,text=True,check=True,timeout=15)
        ids=json.loads(seed.stdout)
        tokens={key:secrets.token_urlsafe(48) for key in ('a','b','expired')}
        credentials=[]
        for key in tokens:
            principal=ids['b'] if key=='b' else ids['a']
            scopes=[ids['shared']] if key=='b' else [ids['shared'],ids['private']]
            credentials.append({'sha256':hashlib.sha256(tokens[key].encode()).hexdigest(),
                'principal_id':principal,'scope_ids':scopes,'expires_at':time.time()+300 if key!='expired' else time.time()-1})
        credential_file=work/'credentials.json'
        fd=os.open(credential_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as stream:json.dump({'credentials':credentials},stream)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request(path,payload,identity='a',timeout=3):
            req=urllib.request.Request(f'http://127.0.0.1:{port}'+path,data=json.dumps(payload).encode(),
                headers={'Content-Type':'application/json','Authorization':'Bearer '+tokens[identity],
                    'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            try:
                with opener.open(req,timeout=timeout) as response:return json.load(response)
            except urllib.error.HTTPError as exc:
                status=exc.code;exc.close();raise RuntimeError('LOCAL_HTTP_'+str(status)) from None
        sequence=0
        def rpc(method,params,identity='a'):
            nonlocal sequence
            sequence+=1
            value=request('/mcp',{'jsonrpc':'2.0','id':sequence,'method':method,'params':params},identity)
            assert value.get('id')==sequence and 'error' not in value,'MCP protocol failure'
            return value['result']
        def tool(name,arguments=None,identity='a',scope=None,error=None):
            arguments={'scope_id':ids['shared'] if scope is None else scope,**(arguments or {})}
            value=rpc('tools/call',{'name':name,'arguments':arguments},identity)
            if error is not None:
                assert value['isError'] and value['content'][0]['text']==error,'Expected safe tool error'
                return None
            assert not value['isError'],'Unexpected safe tool error'
            return json.loads(value['content'][0]['text'])
        def start():
            child=subprocess.Popen([sys.executable,'-I','-c',SERVE,str(site),'--database',str(database),
                '--credentials',str(credential_file),'--port',str(port)],cwd=work,env=env,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            processes.append(child);deadline=time.monotonic()+10
            while True:
                if child.poll() is not None:raise RuntimeError('Packaged service exited before readiness')
                try:
                    request('/v1/tools/list',{},timeout=.2);break
                except (OSError,urllib.error.URLError,RuntimeError):
                    if time.monotonic()>=deadline:raise RuntimeError('Packaged service readiness timed out') from None
                    time.sleep(.05)
            initialized=rpc('initialize',{'protocolVersion':'2025-11-25','capabilities':{},
                'clientInfo':{'name':'local-lifecycle-verifier','version':'1'}})
            assert initialized['serverInfo']['name']=='seraph-memory'
            return child
        def stop(child,crash=False):
            child.send_signal(signal.SIGKILL if crash else signal.SIGINT)
            out,err=child.communicate(timeout=10)
            assert child.returncode==(-signal.SIGKILL if crash else 0),'Unexpected service termination'
            assert not out and not err,'Service emitted unexpected output; payloads are not reported'
        try:
            first=start()
            try:request('/v1/tools/list',{},identity='expired')
            except RuntimeError as exc:assert str(exc)=='LOCAL_HTTP_401'
            else:raise AssertionError('Expired credential was accepted')
            source=tool('source_record',dict(system='lifecycle.fixture',external_id='initial',content='Initial lifecycle memory',operation_id='source-initial'))
            create=dict(body={'text':'Initial lifecycle memory'},source_id=source['source_id'],source_revision=1,operation_id='create-memory')
            original=tool('assertion_create',create);assertion=original['assertion_id']
            corrected_source=tool('source_record',dict(system='lifecycle.fixture',external_id='corrected',content='Corrected lifecycle memory',operation_id='source-corrected'))
            tool('assertion_revise',dict(assertion_id=assertion,body={'text':'Corrected lifecycle memory'},
                source_id=corrected_source['source_id'],source_revision=1,expected_revision=1,
                reason='Synthetic correction',operation_id='correct-memory'))
            assert tool('memory_search',{'query':'Corrected lifecycle'},identity='b')['total']==1
            private_source=tool('source_record',dict(system='lifecycle.fixture',external_id='private',content='Private lifecycle memory',operation_id='private-source'),scope=ids['private'])
            tool('assertion_create',dict(body={'text':'Private lifecycle memory'},source_id=private_source['source_id'],source_revision=1,operation_id='private-memory'),scope=ids['private'])
            tool('memory_search',{'query':'Private lifecycle'},identity='b',scope=ids['private'],error='NOT_FOUND')
            tool('knowledge_feedback',dict(assertion_id=assertion,assertion_revision=2,kind='uncertain',reason='Synthetic verification',operation_id='verify-memory'))
            lease=tool('verification_claim',{'lease_seconds':1});assert lease and lease['state']=='running'
            stop(first,crash=True)
            second=start()
            assert tool('assertion_create',create)==original,'Committed retry created a new result'
            current=tool('assertion_get',{'assertion_id':assertion});assert current['current_revision']==2
            assert current['body']['text']=='Corrected lifecycle memory'
            historical=tool('assertion_get',{'assertion_id':assertion,'assertion_revision':1})
            assert historical['body']['text']=='Initial lifecycle memory'
            pending=tool('verification_get',{'job_id':lease['id']});assert pending['state']=='running'
            remaining=lease['lease_until']-time.time()+.05
            assert remaining<2
            if remaining>0:time.sleep(remaining)
            reclaimed=tool('verification_claim',{'lease_seconds':30})
            assert reclaimed['id']==lease['id'] and reclaimed['fencing_token']>lease['fencing_token']
            assert reclaimed['attempts']==lease['attempts']+1
            tool('verification_heartbeat',dict(job_id=lease['id'],fencing_token=lease['fencing_token']),error='STALE_LEASE')
            tool('verification_report',dict(job_id=reclaimed['id'],fencing_token=reclaimed['fencing_token'],
                outcome='uncertain',confidence=0,evidence=[{'source_id':corrected_source['source_id'],'source_revision':1}],
                reason='Synthetic evidence requires adjudication'))
            assert tool('verification_get',{'job_id':lease['id']})['state']=='succeeded'
            stop(second)
            third=start()
            assert tool('verification_get',{'job_id':lease['id']})['state']=='succeeded'
            assert tool('assertion_get',{'assertion_id':assertion})['current_revision']==2
            tool('memory_search',{'query':'Private lifecycle'},identity='b',scope=ids['private'],error='NOT_FOUND')
            assert tool('memory_search',{'query':'Private lifecycle'},scope=ids['private'])['total']==1
            stop(third)
        finally:
            for child in processes:
                if child.poll() is None:child.kill()
                child.communicate(timeout=10)
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            assert db.execute("SELECT COUNT(*) FROM operations WHERE operation_id='create-memory'").fetchone()[0]==1
            assert db.execute('SELECT COUNT(*) FROM assertion_revisions WHERE assertion_id=?',(assertion,)).fetchone()[0]==2
        assert hashlib.sha256(package.read_bytes()).hexdigest()==package_sha
        report={'package':package.name,'package_sha256':package_sha,'schema_version':ids['schema'],
            'separate_service_processes':3,'committed_writes_survive_sigkill':True,'retry_receipt_survives_restart':True,
            'correction_and_history_survive_restart':True,'leased_task_survives_process_death':True,
            'expired_lease_reclaimed_with_new_fence':True,'stale_worker_rejected':True,
            'verification_completion_survives_restart':True,'shared_read_and_private_scope_ceiling_verified':True,
            'expired_credential_rejected':True,'mcp_initialized_and_called':True,'graceful_sigint_verified':True,
            'integrity_and_foreign_keys_verified':True,'package_unchanged':True,'all_children_reaped':True,
            'payloads_logged':False,'synthetic_data_only':True,'system_installation_performed':False,
            'online_accessed':False,'ready_for_cutover':False,
            'harness_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    with report_path.open('x') as stream:stream.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
