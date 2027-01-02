"""Exercise actual PKGBUILD build/package functions without makepkg/install."""
import json
import hashlib
import http.client
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('cc') and shutil.which('bash'),'Local compiler and shell required')
class NumericPackageStagingTests(unittest.TestCase):
    def test_recipe_stages_abi_extension_and_isolated_import_uses_staged_files(self):
        scratch=ROOT/'artifacts/numeric-package-staging';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            work=Path(directory);recipe=ROOT/'packaging/arch/PKGBUILD'
            version=re.search(r'^pkgver=([^\n]+)',recipe.read_text(),re.M).group(1)
            source=work/'source'/('seraph-memory-'+version);source.mkdir(parents=True)
            for folder in ('seraph_platform','packaging/arch','packaging/hermes','integrations/trilium','docs'):
                # Release preparation archives file bytes, including shared
                # assets referenced by repository symlinks. Materialize those
                # inputs here too; do not copy private prototype snapshots.
                shutil.copytree(ROOT/folder,source/folder,ignore=shutil.ignore_patterns('__pycache__','*.pyc'),symlinks=False)
            # Use only release inputs. A locally rendered pilot may contain private settings.
            pilot_files = [Path('deploy/magpie-pilot') / name for name in (
                'Caddyfile.in', 'edge.service.in', 'ingress.service.in', 'launch.py',
                'magpie.service.in', 'pilot.example.json', 'routes.caddy',
                'sysusers.conf.in', 'upstream.service.in')]
            pilot_files.extend(Path('scripts') / name for name in (
                'render_magpie_pilot.py', 'check_magpie_pilot_https.py', 'probe_magpie_pilot.py'))
            for relative in [Path('scripts/build_numeric_kernel.py'), *pilot_files]:
                (source / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, source / relative)
            shutil.copy2(ROOT/'LICENSE',source/'LICENSE')
            # Explicit synthetic marker, never a sealed release manifest.
            (source/'RELEASE-MANIFEST.json').write_text(json.dumps({'synthetic_staging_only':True}))
            destination=work/'package';destination.mkdir()
            # Model setup-python/virtualenv selecting a different Python from
            # /usr/bin/python. Every recipe phase must honor that interpreter.
            bin_dir=work/'bin';bin_dir.mkdir()
            calls=work/'python-calls.log'
            launcher=bin_dir/'python'
            launcher.write_text('#!/bin/sh\nprintf "called\\n" >> '+shlex.quote(str(calls))+
                                '\nexec '+shlex.quote(sys.executable)+' "$@"\n')
            launcher.chmod(0o755)
            environment={**os.environ,'srcdir':str(source.parent),'pkgdir':str(destination),
                         'PATH':str(bin_dir)+os.pathsep+os.environ['PATH'],
                         'TMPDIR':str(work),'CC':'cc','CFLAGS':'-O2 -Wall -Wextra -Werror','CPPFLAGS':'','LDFLAGS':''}
            result=subprocess.run(['bash','-e','-c','source "$1"; build; package','recipe',str(recipe)],
                                  cwd=work,env=environment,capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr[-2000:])
            self.assertTrue(calls.is_file(),'Recipe bypassed the selected Python')
            self.assertEqual(calls.read_text().splitlines(),['called']*4)
            site=destination/f'usr/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages'
            binaries=list((site/'seraph_platform').glob('_numeric_products*.so'))
            self.assertEqual(len(binaries),1)
            self.assertFalse(any(p.is_symlink() for p in destination.rglob('*')))
            self.assertFalse(list(destination.rglob('*.c')))
            self.assertTrue((site/'seraph_platform/web_assets/vector-status-ui.mjs').is_file())
            self.assertTrue((destination/'usr/bin/seraph-memory-web').is_file())
            share = destination / 'usr/share/seraph-memory'
            installed = {p.relative_to(share) for folder in ('deploy', 'scripts')
                         for p in (share / folder).rglob('*') if p.is_file()}
            self.assertEqual(installed, set(pilot_files))
            for relative in pilot_files:
                self.assertEqual((share / relative).read_bytes(), (ROOT / relative).read_bytes(), relative)
            code='''
import json,struct,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import seraph_platform
from seraph_platform.numeric_kernel import NativeNumericKernel
import seraph_platform._numeric_products as native
site=Path(sys.argv[1]).resolve()
assert Path(seraph_platform.__file__).resolve().is_relative_to(site)
assert Path(native.__file__).resolve().is_relative_to(site)
assert NativeNumericKernel().score((1.,0.),memoryview(struct.pack('<2d',1.,-0.)).cast('d'))==1.
print(json.dumps(dict(staged_package=True,kernel_abi=native.KERNEL_ABI)))
'''
            check=subprocess.run([sys.executable,'-I','-B','-c',code,str(site)],cwd=work,
                                 capture_output=True,text=True,timeout=20)
            self.assertEqual(check.returncode,0,check.stderr[-1500:])
            self.assertEqual(json.loads(check.stdout),dict(staged_package=True,kernel_abi=1))
            self._assert_real_native_cli(site,work)

    def _assert_real_native_cli(self,site,work):
        from test_vector_index import VectorTests
        from test_model_transport import TransportTests
        from scripts.benchmark_http_retrieval import inventory
        f=VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        provider=TransportTests();provider.setUp();self.addCleanup(provider.doCleanups)
        f.model.configure(f.admin,f.scope,values=provider.values,expected_revision=1,
                          reason='Synthetic staged CLI',operation_id='staged-model')
        f.index.transport=provider.transport
        f.build(expected_model_revision=2);f.build(f.cat,operation='cat-vector',expected_model_revision=2)
        f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,
                       expected_assertion_revision=1,expected_acceptance_revision=0,
                       reason='Synthetic CLI accepted record',operation_id='accept')
        token=secrets.token_urlsafe(32);credentials=work/'credentials.json'
        credentials.write_text(json.dumps({'credentials':[dict(sha256=hashlib.sha256(token.encode()).hexdigest(),
            principal_id=f.agent.principal_id,scope_ids=[f.scope],expires_at=time.time()+120)]}));credentials.chmod(0o600)
        with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
        code="import sys;sys.path.insert(0,sys.argv.pop(1));from seraph_platform.service import main;raise SystemExit(main())"
        command=[sys.executable,'-I','-B','-c',code,str(site),'--database',str(f.store.path),
                 '--credentials',str(credentials),'--port',str(port),'--enable-native-numeric',
                 '--enable-model-network','--read-connections','1','--enable-staged-semantic-reads']
        before=inventory(f.store)
        child=subprocess.Popen(command,cwd=work,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                               env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(work)})
        try:
            deadline=time.monotonic()+10
            while True:
                self.assertIsNone(child.poll(),'Staged native CLI stopped before listening')
                try:
                    with socket.create_connection(('127.0.0.1',port),timeout=.1):break
                except OSError:
                    self.assertLess(time.monotonic(),deadline);time.sleep(.02)
            def call(name,args,authenticated=True):
                connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                try:
                    headers={'Content-Type':'application/json'}
                    if authenticated:headers['Authorization']='Bearer '+token
                    connection.request('POST','/v1/tools/call',json.dumps(dict(name=name,arguments=args)),headers)
                    response=connection.getresponse();return response.status,json.loads(response.read())
                finally:connection.close()
            calls=len(provider.requests)
            self.assertEqual(call('memory_semantic_search',dict(scope_id=f.scope,query='dog'),False)[0],401)
            self.assertEqual(len(provider.requests),calls)
            for layer in ('L2','L3'):
                for hybrid in (False,True):
                    expected=(f.index.hybrid_search(f.agent,f.scope,query='dog',layer=layer,use_semantic=True)
                              if hybrid else f.index.search(f.agent,f.scope,query='dog',layer=layer))
                    args=dict(scope_id=f.scope,query='dog',layer=layer)
                    if hybrid:args['use_semantic']=True
                    for _ in range(2):
                        status,body=call('memory_hybrid_search' if hybrid else 'memory_semantic_search',args)
                        self.assertEqual(status,200);self.assertEqual(body['result'],expected)
            self.assertEqual(inventory(f.store),before)
        finally:
            if child.poll() is None:child.send_signal(signal.SIGTERM)
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.kill();child.wait();raise
        self.assertEqual(child.returncode,0)
