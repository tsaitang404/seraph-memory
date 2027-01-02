"""Local HTTP contract tests for the opt-in Hermes channel credential."""
import copy
import json
import tempfile
import threading
import types
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from seraph_platform.client import ClientError
from seraph_platform.hermes_adapter import NativeHermesProvider
from seraph_platform.hermes_entrypoint import register


class ChannelCredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.reference = 'secret://seraph/' + str(uuid.uuid4())
        self.binding = {'id':self.reference.rsplit('/',1)[1], 'instance_id':'synthetic-instance',
                        'channel':'hermes','principal_id':str(uuid.uuid4()),'scope_id':'synthetic-scope',
                        'permissions':['read'],'layer':'L3','final_caller_verified':False}
        self.current = copy.deepcopy(self.binding)
        self.requests = []
        self.token = 'synthetic-test-token-000000000000'
        case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                case.requests.append((self.path, payload, self.headers.get('Authorization')))
                if self.headers.get('Authorization') != 'Bearer ' + case.token:
                    self.send_error(401)
                    return
                if self.path == '/v1/tools/list':
                    result = {'tools':[{'name':name,'description':name,'inputSchema':{
                        'type':'object','properties':{'scope_id':{'type':'string'},
                            **({'query':{'type':'string'},'layer':{'type':'string'}} if name=='memory_search' else {})},
                        'required':['scope_id',*(['query'] if name=='memory_search' else [])]}}
                        for name in ('memory_capabilities','memory_search','source_record')]}
                elif self.path == '/v1/tools/call':
                    name = payload['name']
                    if name == 'memory_capabilities':
                        result: dict = {'scope_id':'synthetic-scope'}
                        if case.current is not None:
                            result['credential_binding'] = case.current
                    elif name == 'memory_search':
                        result = {'items':[], 'layer':payload['arguments']['layer']}
                    else:
                        self.send_error(403)
                        return
                else:
                    self.send_error(404)
                    return
                body = json.dumps({'result':result}).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.credential_file = self.home/'credentials.json'
        self.credential_file.write_text(json.dumps({self.reference:self.token}))
        self.credential_file.chmod(0o600)
        self.config = {'endpoint':f'http://127.0.0.1:{self.server.server_port}',
                       'scope_id':'synthetic-scope','credential_ref':self.reference,
                       'credential_file':str(self.credential_file),'archive_sessions':False,
                       'instance_id':'synthetic-instance','channel':'hermes','read_only_l3':True}
        self.constants = patch.dict('sys.modules',{'hermes_constants':types.SimpleNamespace(get_hermes_home=lambda:self.home)})
        self.constants.start()
        self.addCleanup(self.constants.stop)
        self.provider_class = patch('seraph_platform.hermes_entrypoint.provider_class',return_value=NativeHermesProvider)
        self.provider_class.start()
        self.addCleanup(self.provider_class.stop)

    def make_provider(self, config=None):
        providers=[]
        register(types.SimpleNamespace(register_memory_provider=providers.append),config or self.config)
        return providers[0]

    def test_only_l3_read_tools_exposed_and_direct_transport(self):
        provider=self.make_provider()
        schemas=provider.get_tool_schemas()
        self.assertEqual({s['name'] for s in schemas},{'seraph_memory_capabilities','seraph_memory_search'})
        search=next(s for s in schemas if s['name']=='seraph_memory_search')['parameters']
        self.assertEqual(search['properties']['layer'],{'type':'string','enum':['L3'],'default':'L3'})
        self.assertIn('layer',search['required'])
        self.assertNotIn('scope_id',search['properties'])
        self.assertEqual(json.loads(provider.handle_tool_call('seraph_memory_search',{'query':'synthetic'}))['result']['layer'],'L3')
        self.assertEqual(json.loads(provider.handle_tool_call('seraph_memory_search',{'query':'synthetic','layer':'L2'})),{'error':'CLIENT_ARGUMENTS'})
        self.assertEqual(json.loads(provider.handle_tool_call('seraph_source_record',{})),{'error':'CLIENT_UNKNOWN_TOOL'})
        self.assertEqual({entry[1]['name'] for entry in self.requests if entry[0]=='/v1/tools/call'},
                         {'memory_capabilities','memory_search'})
        self.assertEqual(provider.prefetch('synthetic'),'')
        self.assertEqual(provider.pre_compress_checkpoint_api_version,1)
        self.assertIn('read-only L3',provider.system_prompt_block())

    def test_mapping_required_on_initialization_and_each_use(self):
        for alteration in (None, {'id':str(uuid.uuid4())}, {'instance_id':'other'},
                           {'channel':'magpie'}, {'scope_id':'other'}, {'permissions':['read','write']},
                           {'layer':'L2'}, {'final_caller_verified':True}, {'principal_id':''}):
            with self.subTest(alteration=alteration):
                self.current = None if alteration is None else {**self.binding,**alteration}
                provider=self.make_provider()
                with self.assertRaises(ClientError) as error:
                    provider.get_tool_schemas()
                self.assertEqual(error.exception.code,'CLIENT_BINDING_INVALID')
                self.assertIsNone(provider._schemas)
        self.current=copy.deepcopy(self.binding)
        provider=self.make_provider()
        provider.initialize('synthetic-session')
        self.current={**self.binding,'instance_id':'changed'}
        self.assertEqual(json.loads(provider.handle_tool_call('seraph_memory_search',{'query':'anything'})),
                         {'error':'CLIENT_BINDING_INVALID'})
        self.assertIsNone(provider._schemas)
        self.assertEqual(provider.system_prompt_block(),'')
        with self.assertRaises(ClientError):
            provider.get_tool_schemas()
        self.assertFalse(any(p=='/v1/tools/call' and data['name']=='memory_search'
                             for p,data,_ in self.requests))

    def test_rotation_and_missing_file_fail_closed(self):
        provider=self.make_provider()
        provider.initialize('session')
        self.credential_file.write_text(json.dumps({self.reference:'invalid-synthetic-token'}))
        self.assertEqual(json.loads(provider.handle_tool_call('seraph_memory_search',{'query':'x'})),
                         {'error':'CLIENT_AUTHENTICATION'})
        self.assertIsNone(provider._schemas)
        self.credential_file.unlink()
        with self.assertRaises(ClientError) as error:
            provider.get_tool_schemas()
        self.assertEqual(error.exception.code,'CLIENT_CREDENTIAL_UNAVAILABLE')

    def test_config_rejects_mixed_modes_and_legacy_rollback(self):
        for change in ({'channel':'magpie'},{'read_only_l3':False},{'instance_id':''},
                       {'credential_ref':'secret://magpie/'+self.binding['id']},
                       {'credential_ref':'secret://seraph/not-a-uuid'},
                       {'archive_sessions':True},{'file_bindings':{}},
                       {'legacy_instance_id':'old'},{'legacy_retrieval_mode':'native-structural'},
                       {'context_prefetch':True}):
            with self.subTest(change=change):
                with self.assertRaises(ClientError) as error:
                    self.make_provider({**self.config,**change})
                self.assertEqual(error.exception.code,'CLIENT_CONFIGURATION')
        for key in ('instance_id','channel','read_only_l3'):
            with self.subTest(missing=key):
                with self.assertRaises(ClientError):
                    self.make_provider({k:v for k,v in self.config.items() if k!=key})
        legacy={k:v for k,v in self.config.items() if k not in ('instance_id','channel','read_only_l3')}
        provider=self.make_provider(legacy)
        self.assertEqual(len(provider.get_tool_schemas()),3)
        self.assertNotEqual(provider.identity_signature(),self.make_provider().identity_signature())


if __name__=='__main__':
    unittest.main()
