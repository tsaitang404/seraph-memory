"""Real process signals drain admitted work before closing SQLite."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import unittest
import test_platform_core as fixtures

CHILD='''import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv.pop(1))
folder=Path(sys.argv.pop(1));blocked=sys.argv.pop(1)=='block'
from seraph_platform import PlatformStore
from seraph_platform.service import main
original=PlatformStore._event
def event(self,*args,**kwargs):
    if blocked and args[5]=='shutdown-write':
        (folder/'entered').touch(mode=0o600)
        deadline=time.monotonic()+8
        while not (folder/'release').exists():
            if time.monotonic()>deadline:raise RuntimeError('Synthetic barrier timeout')
            time.sleep(.01)
    return original(self,*args,**kwargs)
PlatformStore._event=event
raise SystemExit(main())
'''


class ServiceShutdownTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.folder=Path(self.f.temp.name);self.token=secrets.token_urlsafe(40)
        self.f.store.close();self.children=[];self.addCleanup(self.cleanup)
        self.credentials=self.folder/'credentials.json'
        fd=os.open(self.credentials,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as output:
            json.dump({'credentials':[{'sha256':hashlib.sha256(self.token.encode()).hexdigest(),
                'principal_id':self.f.agent.principal_id,'scope_ids':[self.f.scope],'expires_at':time.time()+120}]},output)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));self.port=sock.getsockname()[1]

    def cleanup(self):
        for child in self.children:
            if child.poll() is None:child.kill()
            child.communicate(timeout=10)

    def request(self,operation='shutdown-write'):
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=10)
        try:
            body=json.dumps({'name':'source_record','arguments':{'scope_id':self.f.scope,
                'system':'shutdown.fixture','external_id':operation,'content':'Synthetic shutdown source','operation_id':operation}})
            connection.request('POST','/v1/tools/call',body,{'Content-Type':'application/json','Authorization':'Bearer '+self.token})
            response=connection.getresponse();data=json.loads(response.read())
            self.assertEqual(response.status,200)
            return data['result']
        finally:connection.close()

    def start(self,blocked=False,*,lexical_index=False,read_connections=0,read_execution_slots=0,prepared_bodies=False,source_refresh=False):
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE',str(fixtures.ROOT))
        child=subprocess.Popen([sys.executable,'-I','-c',CHILD,site,str(self.folder),'block' if blocked else 'normal',
            '--database',str(self.f.path),'--credentials',str(self.credentials),'--port',str(self.port)]+(['--enable-lexical-index'] if lexical_index else [])+(['--read-connections',str(read_connections)] if read_connections else [])+(['--read-execution-slots',str(read_execution_slots)] if read_execution_slots else [])+(['--enable-prepared-bodies'] if prepared_bodies else [])+(['--enable-l2-source-refresh'] if source_refresh else []),
            cwd=self.folder,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.children.append(child);deadline=time.monotonic()+8
        while True:
            self.assertIsNone(child.poll(),'Service exited before readiness')
            try:
                connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=.2)
                try:
                    connection.request('POST','/v1/tools/list','{}',{'Content-Type':'application/json','Authorization':'Bearer '+self.token})
                    response=connection.getresponse();response.read()
                    if response.status==200:return child
                finally:connection.close()
            except OSError:pass
            self.assertLess(time.monotonic(),deadline,'Service readiness timed out');time.sleep(.02)

    def stopped(self,child):
        out,err=child.communicate(timeout=6)
        self.assertEqual(child.returncode,0);self.assertEqual(out,b'');self.assertEqual(err,b'')

    def test_idle_sigterm_and_sigint_allow_same_database_to_restart(self):
        for value in (signal.SIGTERM,signal.SIGINT):
            child=self.start();self.request(operation='before-'+str(value))
            child.send_signal(value);self.stopped(child)
        with closing(sqlite3.connect(self.f.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],2)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_sigterm_during_transaction_commits_inflight_and_refuses_queued_write(self):
        child=self.start(blocked=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            result=pool.submit(self.request)
            deadline=time.monotonic()+5
            while not (self.folder/'entered').exists():
                self.assertLess(time.monotonic(),deadline);time.sleep(.01)
            child.send_signal(signal.SIGTERM);time.sleep(.1)
            self.assertIsNone(child.poll(),'Signal interrupted the in-flight transaction')
            with socket.create_connection(('127.0.0.1',self.port),timeout=2) as queued:
                payload=json.dumps({'name':'source_record','arguments':{'scope_id':self.f.scope,
                    'system':'shutdown.fixture','external_id':'queued','content':'Queued source','operation_id':'must-not-admit'}}).encode()
                headers=(f'POST /v1/tools/call HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                    f'Authorization: Bearer {self.token}\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n').encode()
                queued.sendall(headers+payload)
                (self.folder/'release').touch(mode=0o600)
                self.assertEqual(result.result(timeout=5)['revision'],1)
                self.stopped(child)
        with closing(sqlite3.connect(self.f.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM operations WHERE operation_id='shutdown-write'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM operations WHERE operation_id='must-not-admit'").fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],1)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_incomplete_request_finishes_socket_timeout_before_sigterm_exit(self):
        child=self.start()
        with socket.create_connection(('127.0.0.1',self.port),timeout=2) as idle:
            headers=(f'POST /v1/tools/call HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                f'Authorization: Bearer {self.token}\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n').encode()
            idle.sendall(headers);time.sleep(.1)
            child.send_signal(signal.SIGTERM);self.stopped(child)
        with closing(sqlite3.connect(self.f.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],0)
