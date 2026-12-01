"""Opt-in signed/managed Caddy against the actual Seraph callback HTTP adapter."""
import importlib.util,json,os,socket,subprocess,tempfile,threading,time,unittest
from http.client import HTTPConnection
from pathlib import Path
import test_upstream_web as fixtures
from seraph_platform.web_server import website

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.environ.get('SERAPH_CADDY_BINARY'),'Explicit verified Caddy binary required')
class CallbackProxyPrivacyTests(unittest.TestCase):
    def test_actual_callback_and_failed_completion_are_not_in_access_or_error_logs(self):
        f=fixtures.UpstreamWebTests();f.setUp();self.addCleanup(f.doCleanups)
        server=website(f.service,f.accounts,origin=f.broker.origin,upstream_authorization=f.broker)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def close_server():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(close_server)
        spec=importlib.util.spec_from_file_location('caddy_privacy_probe',ROOT/'scripts/validate_caddy_privacy.py')
        probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)
        marker='synthetic-real-callback-private-749d3'
        with tempfile.TemporaryDirectory(prefix='callback-proxy-',dir=f.f.folder) as folder:
            work=Path(folder);dead=socket.socket();dead.bind(('127.0.0.1',0))
            with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
            config=probe.snippet()+'''\n{
 admin off
 auto_https off
 persist_config off
 log default {
  output stdout
  import seraph_oauth_log_privacy
 }
}
http://127.0.0.1:PORT {
 log {
  output stdout
  import seraph_oauth_log_privacy
 }
 handle /proxy-failure* {
  reverse_proxy 127.0.0.1:DEAD
 }
 handle {
  reverse_proxy 127.0.0.1:BACKEND {
   header_up Host fictional.invalid
  }
 }
}
'''.replace('PORT',str(port)).replace('DEAD',str(dead.getsockname()[1])).replace('BACKEND',str(server.server_port))
            path=work/'Caddyfile';path.write_text(config);process=None
            env={**os.environ,'XDG_CONFIG_HOME':str(work/'config'),'XDG_DATA_HOME':str(work/'data'),'XDG_CACHE_HOME':str(work/'cache'),'TMPDIR':str(work)}
            try:
                with (work/'stdout').open('wb') as stdout,(work/'stderr').open('wb') as stderr:
                    process=subprocess.Popen([str(Path(os.environ['SERAPH_CADDY_BINARY']).resolve()),'run','--config',str(path),'--adapter','caddyfile'],stdout=stdout,stderr=stderr,env=env)
                    deadline=time.monotonic()+10
                    while True:
                        self.assertIsNone(process.poll(),'Caddy stopped before callback validation')
                        try:
                            with socket.create_connection(('127.0.0.1',port),timeout=.2):break
                        except OSError:
                            self.assertLess(time.monotonic(),deadline);time.sleep(.02)
                    before=len(f.f.f.requests)
                    for method,uri,expected in [('GET','/oauth/upstream/callback?code='+marker+'&state='+marker,200),('POST','/api/upstream-oauth/complete',401),('GET','/proxy-failure?state='+marker,502)]:
                        connection=HTTPConnection('127.0.0.1',port,timeout=5)
                        try:
                            connection.request(method,uri,json.dumps({'code':marker,'state':marker}) if method=='POST' else None,{'Authorization':'Bearer '+marker,'Cookie':'synthetic='+marker,'Referer':'https://fictional.invalid/?state='+marker,'Content-Type':'application/json','Origin':f.broker.origin})
                            response=connection.getresponse();body=response.read();self.assertEqual(response.status,expected)
                            if expected==200:
                                self.assertNotIn(marker.encode(),body);self.assertEqual(response.getheader('Cache-Control'),'no-store');self.assertEqual(response.getheader('Referrer-Policy'),'no-referrer')
                        finally:connection.close()
                    self.assertEqual(len(f.f.f.requests),before)
                    self.assertEqual(f.f.vault.db.execute('SELECT count(*) FROM upstream_authorizations').fetchone()[0],0)
                    process.terminate();process.wait(10)
                raw=(work/'stdout').read_bytes()+(work/'stderr').read_bytes();self.assertNotIn(marker.encode(),raw)
                records=[json.loads(line) for line in raw.splitlines()]
                self.assertEqual(sum(str(r.get('logger','')).startswith('http.log.access.') for r in records),3)
                self.assertTrue(any(str(r.get('logger','')).startswith('http.log.error') and r.get('status')==502 for r in records))
            finally:
                if process is not None and process.poll() is None:process.terminate();process.wait(10)
                dead.close()
