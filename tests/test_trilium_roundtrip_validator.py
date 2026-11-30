"""Local synthetic HTTP check for the online validation orchestration."""
import importlib.util,json,tempfile,threading,unittest
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('roundtrip',ROOT/'scripts/validate_trilium_roundtrip.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class RoundtripTests(unittest.TestCase):
    def test_existing_files_symlinks_and_stale_sqlite_sidecars_refuse_before_io(self):
        scratch=ROOT/'artifacts/trilium-runtime';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            folder=Path(folder);database=folder/'synthetic.db';victim=folder/'preserve';victim.write_bytes(b'preserve')
            def forbidden(*_):raise AssertionError('Must not call remote mutation')
            def attempt():module.validate_roundtrip(database,endpoint='http://127.0.0.1:1/custom/seraph-memory',resolver=forbidden,seed=forbidden,edit=forbidden)
            database.symlink_to(victim)
            with self.assertRaises(ValueError):attempt()
            self.assertEqual(victim.read_bytes(),b'preserve');database.unlink()
            sidecar=folder/'synthetic.db-wal';sidecar.write_bytes(b'preserve')
            with self.assertRaises(ValueError):attempt()
            self.assertFalse(database.exists());self.assertEqual(sidecar.read_bytes(),b'preserve')

    def test_native_push_conflict_pull_and_reopen(self):
        state={'content':'','revision':0};requests=[]
        def edit(note_id,content):
            self.assertEqual(note_id,'seraphMemoryValidation');state['content']=content;state['revision']+=1
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(body['action'])
                status=200
                if body['action']=='capabilities':result={'protocol':'seraph.trilium-cas/1','write_enabled':True,'atomic_observe':True,'concurrency':'synchronous_transaction','replay':'desired_state','operation_ledger':False}
                elif body['action']=='observe':result={'protocol':'seraph.trilium-cas/1','note_id':'seraphMemoryValidation','blob_id':str(state['revision']),'content':state['content']}
                elif body['expected_blob_id']!=str(state['revision']) or body['expected_content']!=state['content']:status=409;result={'error':'NOTE_CHANGED'}
                else:
                    edit(body['note_id'],body['content']);result={'note_id':body['note_id'],'blob_id':str(state['revision']),'state':'updated'}
                self.send_response(status);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(result).encode())
        server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        scratch=ROOT/'artifacts/trilium-runtime';scratch.mkdir(parents=True,exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(dir=scratch) as folder:
                report=module.validate_roundtrip(Path(folder)/'synthetic.db',endpoint=f'http://127.0.0.1:{server.server_port}/custom/seraph-memory',resolver=lambda _:'synthetic-validation-token',seed=edit,edit=edit)
                self.assertTrue(report['push_confirmed']);self.assertTrue(report['external_revision_pull_verified']);self.assertTrue(report['reopen_verified'])
                self.assertEqual(requests.count('compare_replace'),2)
        finally:server.shutdown();thread.join(5);server.server_close()
