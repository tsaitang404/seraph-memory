#!/usr/bin/env python3
"""Synthetic loopback Caddy privacy test; never loads production configuration."""
import argparse,hashlib,json,os,socket,stat,subprocess,tempfile,threading,time
from contextlib import ExitStack
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path

START='<!-- seraph-oauth-log-privacy:start -->'
END='<!-- seraph-oauth-log-privacy:end -->'
ROOT=Path(__file__).resolve().parents[1]


def snippet():
    text=(ROOT/'docs/design/caddy-log-privacy.md').read_text()
    if text.count(START)!=1 or text.count(END)!=1:raise ValueError('Use the unique reviewed documentation snippet')
    value=text.split(START)[1].split(END)[0].strip()
    if not value.startswith('```caddyfile\n') or not value.endswith('\n```'):raise ValueError('Unexpected snippet format')
    return value[len('```caddyfile\n'):-len('\n```')]


def run_case(binary,parent,protected):
    marker='synthetic-caddy-private-marker-46a07d'
    seen=[]
    class Backend(BaseHTTPRequestHandler):
        def setup(self):super().setup();self.connection.settimeout(5)
        def log_message(self,*args):pass
        def do_GET(self):self.respond()
        def do_POST(self):self.respond()
        def respond(self):
            seen.append((self.path,dict(self.headers),self.rfile.read(int(self.headers.get('Content-Length','0')))))
            self.send_response(302);self.send_header('Location','https://callback.invalid/return?code='+marker)
            self.send_header('Set-Cookie','synthetic='+marker+'; HttpOnly');self.send_header('Content-Length','0');self.end_headers()
    with tempfile.TemporaryDirectory(prefix='caddy-privacy-',dir=parent) as folder,ExitStack() as cleanup:
        work=Path(folder);backend=HTTPServer(('127.0.0.1',0),Backend);cleanup.callback(backend.server_close)
        thread=threading.Thread(target=backend.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        cleanup.callback(thread.join,5);cleanup.callback(backend.shutdown)
        dead=socket.socket();cleanup.callback(dead.close);dead.bind(('127.0.0.1',0));dead_port=dead.getsockname()[1]
        with socket.socket() as reserve:reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
        encoder='import seraph_oauth_log_privacy' if protected else 'format json'
        config='''SNIPPET
{
 admin off
 auto_https off
 persist_config off
 log default {
  output stdout
  ENCODER
 }
}
http://127.0.0.1:PORT {
 log {
  output stdout
  ENCODER
 }
 handle /proxy-failure* {
  reverse_proxy 127.0.0.1:DEAD
 }
 handle {
  reverse_proxy 127.0.0.1:BACKEND
 }
}
'''.replace('ENCODER',encoder).replace('SNIPPET',snippet() if protected else '').replace('PORT',str(port)).replace('DEAD',str(dead_port)).replace('BACKEND',str(backend.server_port))
        path=work/'Caddyfile';path.write_text(config)
        env={**os.environ,'XDG_CONFIG_HOME':str(work/'config'),'XDG_DATA_HOME':str(work/'data'),'XDG_CACHE_HOME':str(work/'cache'),'TMPDIR':str(work)}
        process=None
        try:
            adapted=subprocess.run([str(binary),'adapt','--config',str(path),'--adapter','caddyfile'],capture_output=True,env=env,timeout=15)
            if adapted.returncode:raise ValueError('Caddy rejected the isolated configuration')
            adapted_config=json.loads(adapted.stdout)
            if protected:
                for logger in adapted_config['logging']['logs'].values():
                    assert logger['encoder']['wrap']['message_key']==''
                    assert logger['encoder']['fields']['request']['filter']=='delete'
            with (work/'stdout').open('wb') as stdout,(work/'stderr').open('wb') as stderr:
                process=subprocess.Popen([str(binary),'run','--config',str(path),'--adapter','caddyfile'],stdout=stdout,stderr=stderr,env=env)
                deadline=time.monotonic()+10
                while True:
                    if process.poll() is not None:raise ValueError('Isolated Caddy stopped before validation')
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.2):break
                    except OSError:
                        if time.monotonic()>=deadline:raise ValueError('Isolated Caddy did not start') from None
                        time.sleep(.02)
                probes=[('GET','/oauth/upstream/callback?code='+marker+'&state='+marker),
                        ('GET','/oauth/upstream/callback?unknown='+marker+'&code='+marker+'&code='+marker),
                        ('GET','/authorize?client_id=existing&state='+marker),
                        ('POST','/token'),('POST','/auth/login'),
                        ('POST','/api/upstream-oauth/complete'),('GET','/proxy-failure?code='+marker)]
                for method,uri in probes:
                    body=json.dumps({'code':marker,'state':marker}) if method=='POST' else None
                    headers={'Authorization':'Bearer '+marker,'Proxy-Authorization':'Basic '+marker,'Cookie':'synthetic='+marker,'Referer':'https://callback.invalid/?code='+marker,'X-Synthetic-Private':marker,'Content-Type':'application/json'}
                    connection=HTTPConnection('127.0.0.1',port,timeout=5)
                    try:
                        connection.request(method,uri,body,headers);reply=connection.getresponse();reply.read()
                        assert reply.status==(502 if uri.startswith('/proxy-failure') else 302)
                        if reply.status==302:
                            assert reply.getheader('Location')=='https://callback.invalid/return?code='+marker
                            assert reply.getheader('Set-Cookie')=='synthetic='+marker+'; HttpOnly'
                    finally:connection.close()
                process.terminate();process.wait(10)
            assert len(seen)==6
            for (method,expected_uri),(uri,headers,body) in zip(probes[:-1],seen):
                assert uri==expected_uri
                assert headers['Authorization']=='Bearer '+marker and headers['Cookie']=='synthetic='+marker
                assert headers['X-Synthetic-Private']==marker and headers['Referer']=='https://callback.invalid/?code='+marker
                assert body==(json.dumps({'code':marker,'state':marker}).encode() if method=='POST' else b'')
            raw=(work/'stdout').read_bytes()+(work/'stderr').read_bytes()
            if protected:assert marker.encode() not in raw,'Synthetic marker was present in protected logs'
            else:assert marker.encode() in raw,'Negative control did not detect synthetic leakage'
            records=[]
            for line in raw.splitlines():
                try:records.append(json.loads(line))
                except (ValueError,UnicodeError):pass
            access=[r for r in records if str(r.get('logger','')).startswith('http.log.access.')]
            errors=[r for r in records if str(r.get('logger','')).startswith('http.log.error')]
            assert len(access)==len(probes) and errors and any(r.get('status')==502 for r in errors)
            if not protected:
                assert any(marker in json.dumps(r) for r in access) and any(marker in json.dumps(r) for r in errors)
            if protected:
                assert all('request' not in r and 'resp_headers' not in r and 'msg' not in r for r in access+errors)
                assert all('duration' in r and 'status' in r for r in access)
            return {'requests':len(probes),'upstream_requests_unchanged':len(seen),'access_records':len(access),'proxy_error_records':len(errors),'protected':protected,'synthetic_leak_detected':not protected}
        finally:
            if process is not None and process.poll() is None:process.terminate();process.wait(10)



def main():
    if not __debug__:raise ValueError('Run this validator without Python optimization')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--caddy',required=True,type=Path);parser.add_argument('--work-dir',required=True,type=Path);args=parser.parse_args()
    binary=args.caddy.resolve(strict=True);parent=args.work_dir.absolute();info=binary.stat();directory=parent.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.getuid()) or info.st_mode&0o022:raise ValueError('Use a verified owned Caddy binary')
    if parent.resolve()!=parent or not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.getuid() or directory.st_mode&0o077:raise ValueError('Use an existing private canonical work directory')
    control=run_case(binary,parent,False);protected=run_case(binary,parent,True)
    print(json.dumps({'schema':'seraph.caddy-log-privacy-validation/1','caddy_binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'negative_control':control,'protected':protected,'credentials_or_log_bodies_output':False,'only_loopback_listeners':True,'production_changed':False,'temporary_directories_cleaned':True}))


if __name__=='__main__':main()
