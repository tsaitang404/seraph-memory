#!/usr/bin/env python3
"""One-shot synthetic loopback smoke test. No real data or configuration is read."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import sysconfig
import threading
import time

sys.dont_write_bytecode=True

MANIFEST_SHA='55496b60af46cf11268abd0b4ae533b67e4a6aadecb2faa1d0f6fea91d6b80b8'
RELEASE='0.3.0-13'


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release',default=RELEASE,help='Exact reviewed pacman package release')
    parser.add_argument('--manifest-sha256',default=MANIFEST_SHA,help='Exact reviewed release-manifest digest')
    parser.add_argument('--work-dir',type=Path,required=True)
    parser.add_argument('--extracted-root',type=Path,help='Local archive validation only; never claims an installed-package check')
    args=parser.parse_args(argv)
    work=args.work_dir.absolute();parent=work.parent
    if (parent.resolve()!=parent or not parent.is_dir() or parent.stat().st_uid!=os.getuid()
            or parent.stat().st_mode&0o077 or work.exists() or work.is_symlink()):
        raise SystemExit('Use a new validation directory under a private owned canonical parent.')
    installed=args.extracted_root is None
    if installed:
        check=subprocess.run(['/usr/bin/pacman','-Q','seraph-memory'],capture_output=True,text=True,check=True)
        assert check.stdout.strip()=='seraph-memory '+args.release
        site=Path(sysconfig.get_path('purelib')).resolve()
        manifest_path=Path('/usr/share/doc/seraph-memory/RELEASE-MANIFEST.json')
        owner=subprocess.run(['/usr/bin/pacman','-Qoq',str(site/'seraph_platform/__init__.py')],capture_output=True,text=True,check=True)
        assert owner.stdout.strip()=='seraph-memory'
    else:
        root=args.extracted_root.resolve();site=next(root.glob('usr/lib/python*/site-packages'))
        manifest_path=root/'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json'
    raw=manifest_path.read_bytes();assert hashlib.sha256(raw).hexdigest()==args.manifest_sha256
    manifest=json.loads(raw);assert manifest['pkgrel']==args.release.rsplit('-',1)[1]
    expected={name:sha for name,sha in manifest['files'].items() if name.startswith('seraph_platform/') and name.endswith(('.py','.sql'))}
    actual={str(p.relative_to(site)) for p in (site/'seraph_platform').iterdir() if p.suffix in ('.py','.sql')}
    assert actual==set(expected)
    for name,sha in expected.items():assert hashlib.sha256((site/name).read_bytes()).hexdigest()==sha
    sys.path.insert(0,str(site))
    import seraph_platform
    assert Path(seraph_platform.__file__).resolve().is_relative_to(site)
    from seraph_platform import PlatformStore,Session
    from seraph_platform.service import ToolService,Credential,local_server
    from seraph_platform.hermes_file_import import HermesFileImport,read_files
    from seraph_platform.cache import MemoryCache
    work.mkdir(mode=0o700)
    store=server=thread=None;result=None
    try:
        database=work/'synthetic.db';store=PlatformStore(database)
        owner=Session(store.bootstrap('Seraph validation','Validation owner')['principal_id'])
        shared=store.create_scope(owner,'Synthetic shared');private=store.create_scope(owner,'Synthetic private')
        a=store.provision_principal(owner,'Synthetic A');b=store.provision_principal(owner,'Synthetic B')
        store.set_grants(owner,a,shared,['read','write','work']);store.set_grants(owner,a,private,['read','write'])
        store.set_grants(owner,b,shared,['read'])
        memories=work/'memories';memories.mkdir(mode=0o700)
        original={'memory':'Synthetic full memory.\r\n','user':'Synthetic user preference.\n'}
        for target,filename in [('memory','MEMORY.md'),('user','USER.md')]:
            path=memories/filename;path.write_bytes(original[target].encode());path.chmod(0o600)
        importer=HermesFileImport(store)
        values=dict(instance='installation-validation',contents=read_files(memories))
        changes=store.db.total_changes
        plan=importer.preview(owner,shared,**values)
        assert store.db.total_changes==changes
        imported=importer.apply(owner,shared,**values,expected_plan_digest=plan['plan_digest'],operation_id='validation-files')
        assert importer.apply(owner,shared,**values,expected_plan_digest=plan['plan_digest'],operation_id='validation-files')==imported
        assert read_files(memories)==original
        tokens={name:secrets.token_urlsafe(48) for name in ('a','b','expired')}
        credentials=[Credential(hashlib.sha256(tokens[name].encode()).hexdigest(),b if name=='b' else a,
            frozenset([shared] if name=='b' else [shared,private]),time.time()+900 if name!='expired' else time.time()-1)
            for name in tokens]
        server=local_server(ToolService(store,credentials))
        port=server.server_port
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def request(name,arguments,identity='a',error=False):
            connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
            try:
                connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call',
                    'params':{'name':name,'arguments':arguments}}),{'Content-Type':'application/json',
                    'Authorization':'Bearer '+tokens[identity],'Accept':'application/json, text/event-stream',
                    'MCP-Protocol-Version':'2025-11-25'})
                response=connection.getresponse();value=json.loads(response.read())
                if identity=='expired':assert response.status==401;return None
                assert response.status==200
                value=value['result'];assert value['isError']==error
                return value['content'][0]['text'] if error else json.loads(value['content'][0]['text'])
            finally:connection.close()
        arguments=dict(scope_id=shared,system='validation.synthetic/1',external_id='source',content='Synthetic verification fact.',operation_id='validation-source')
        first=request('source_record',arguments);assert request('source_record',arguments)==first
        assert request('source_get',dict(scope_id=shared,source_id=first['source_id'],source_revision=1),'b')['content']==arguments['content']
        assert request('source_get',dict(scope_id=private,source_id=first['source_id'],source_revision=1),'b',True)=='NOT_FOUND'
        request('source_get',dict(scope_id=shared,source_id=first['source_id'],source_revision=1),'expired')
        request('assertion_create',dict(scope_id=shared,body={'text':'Synthetic verification fact.'},source_id=first['source_id'],source_revision=1,operation_id='validation-fact'))
        assert request('memory_search',dict(scope_id=shared,query='Synthetic',layer='L2'))['total']==1
        server.shutdown();thread.join(10);assert not thread.is_alive();server.server_close();server=None
        store.close();store=PlatformStore(database)
        for target,binding in imported['file_bindings'].items():
            row=MemoryCache(store).get(owner,shared,binding['cache_id'])
            assert row['content']==original[target] and not row['auto_compress']
        assert store.get_source(Session(a),shared,first['source_id'],1)['content']==arguments['content']
        assert store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not store.db.execute('PRAGMA foreign_key_check').fetchall()
        store.close();store=None
        result={'release':args.release,'installed_package_checked':installed,'package_manifest_verified':True,
            'module_origin_verified':True,'scoped_mcp_read_write_verified':True,'idempotency_verified':True,
            'private_scope_ceiling_verified':True,'expired_credential_rejected':True,'candidate_retrieval_verified':True,
            'reopen_persistence_verified':True,'real_memory_read_or_written':False,'external_model_or_trilium_called':False,
            'complete_l1_file_import_replay_and_reopen_verified':True,'agent_file_contents_unchanged':True,
            'token_values_written_or_logged':False,'persistent_service_created':False,'all_threads_stopped':True}
    finally:
        if server is not None:
            if thread is not None and thread.is_alive():server.shutdown()
            server.server_close()
        if thread is not None:thread.join(10)
        if store is not None:store.close()
        shutil.rmtree(work)
    assert not work.exists()
    result['temporary_fixture_cleaned']=True
    print(json.dumps(result))


if __name__=='__main__':main()
