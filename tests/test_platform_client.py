"""Agent client against the real authenticated local service, synthetic data."""
import unittest
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from seraph_platform.client import PlatformClient, ClientError
import test_platform_service as fixtures


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.resolutions = []
        def resolve(reference):
            self.resolutions.append(reference)
            return self.fixture.token
        self.client = PlatformClient(
            f'http://127.0.0.1:{self.fixture.server.server_port}',
            self.fixture.scope, 'secret://agent', resolve)

    def test_real_write_replay_read_and_identity_ceiling(self):
        self.assertIn('memory_search', [x['name'] for x in self.client.tools()['tools']])
        args = dict(system='agent.fixture', external_id='1', content='Synthetic memory', operation_id='agent-source')
        source = self.client.call('source_record', args)
        self.assertEqual(source, self.client.call('source_record', args))
        fact = self.client.call('assertion_create', dict(body={'text':'Synthetic memory'},
            source_id=source['source_id'], source_revision=1, operation_id='agent-fact'))
        result = self.client.call('memory_search', {'query':'Synthetic'})
        self.assertEqual(result['items'][0]['assertion_id'], fact['assertion_id'])
        for field in ('scope_id', 'principal_id', 'session'):
            with self.assertRaises(ClientError) as caught:
                self.client.call('memory_search', {field:'other', 'query':'Synthetic'})
            self.assertEqual(caught.exception.code, 'CLIENT_ARGUMENTS')
        self.assertTrue(all(x == 'secret://agent' for x in self.resolutions))

    def test_expired_authentication_and_no_credential_leak(self):
        self.fixture.now += 3601
        with self.assertRaises(ClientError) as caught:
            self.client.tools()
        self.assertEqual(str(caught.exception), 'CLIENT_AUTHENTICATION')
        self.assertNotIn(self.fixture.token, str(caught.exception))

    def test_endpoint_validation(self):
        for endpoint in ('http://example.com', 'https://user:secret@example.com',
                         'https://example.com/?token=secret', 'https://example.com/path',
                         'https://example.com/#fragment', 'https://example.com\n'):
            with self.assertRaises(ClientError):
                PlatformClient(endpoint, 'scope', 'secret://agent', lambda _: 'x'*32)

    def test_redirect_and_untrusted_response_are_not_retried(self):
        seen = []
        mode = ['redirect']
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.path)
                self.rfile.read(int(self.headers['Content-Length']))
                if mode[0] == 'redirect':
                    self.send_response(307)
                    self.send_header('Location', '/stolen')
                    body = b''
                else:
                    self.send_response(200)
                    body = b'{"result":1,"result":2}'
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.01}, daemon=True)
        thread.start()
        try:
            client = PlatformClient(f'http://127.0.0.1:{server.server_port}',
                                    'scope', 'secret://agent', lambda _: self.fixture.token)
            for state, error in [('redirect', 'CLIENT_REMOTE_ERROR'), ('duplicate', 'CLIENT_RESPONSE_INVALID')]:
                mode[0] = state
                with self.assertRaises(ClientError) as caught:
                    client.tools()
                self.assertEqual(caught.exception.code, error)
            self.assertEqual(seen, ['/v1/tools/list', '/v1/tools/list'])
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == '__main__':
    unittest.main()
