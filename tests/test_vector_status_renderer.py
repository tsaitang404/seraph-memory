"""Actual authenticated L2 status rendering; synthetic loopback data only."""
import json,os,socket,ssl,subprocess,tempfile,threading,unittest,secrets
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.models import ModelConfiguration
from test_vector_index import VectorTests

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.environ.get('SERAPH_VECTOR_STATUS_RENDERER')=='1','Explicit isolated renderer required')
class VectorStatusRendererTests(unittest.TestCase):
    def test_l2_storage_coverage_refresh_filter_and_reload(self):
        f=VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build()
        f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
                       expected_acceptance_revision=0,reason='Synthetic fixture',operation_id='accept')
        f.store.revise_assertion(f.admin,f.scope,f.dog['assertion_id'],body={'text':'dog revised fixture'},
            source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='revise')
        f.build(expected_assertion_revision=2,operation='dog-v2')
        f.values['embedding']['model']='next-space'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=f.values,expected_revision=1,
            reason='Synthetic generation',operation_id='generation')
        f.build(f.cat,operation='cat-gen2',expected_model_revision=2)
        calls=f.transport.calls;changes=f.store.db.total_changes
        scratch=ROOT/'artifacts/vector-status-renderer';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close)
            password=secrets.token_urlsafe(24)
            accounts.create('reader',password,principal_id=f.agent.principal_id,scope_ids=[f.scope])
            cert=state/'cert.pem';key=state/'key.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1',
                '-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
            origin='https://127.0.0.1:'+str(port)
            server=website(ToolService(f.store,[],model_transport=f.transport),accounts,origin=origin,port=port)
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
            server.socket=tls.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
            try:
                environment=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),
                                 XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state))
                environment.pop('ELECTRON_RUN_AS_NODE',None)
                config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,
                    password=password,certificate=str(cert))));config.chmod(0o600)
                result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',
                    str(ROOT/'scripts/validate_vector_status_renderer.cjs'),str(config)],
                    text=True,capture_output=True,env=environment,timeout=55)
                self.assertEqual(result.returncode,0,'Renderer acceptance failed: '+result.stderr[-1200:])
                target=os.environ.get('SERAPH_VECTOR_STATUS_SCREENSHOT')
                if target:
                    target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
                    with target.open('xb') as output:output.write((state/'status.png').read_bytes())
            finally:server.shutdown();thread.join();server.server_close()
        self.assertEqual(f.transport.calls,calls);self.assertEqual(f.store.db.total_changes,changes)


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(VectorStatusRendererTests)
