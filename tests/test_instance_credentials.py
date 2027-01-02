"""Synthetic end-to-end channel identity and browser delivery boundaries."""
import hashlib
import http.client
import json
import secrets
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from seraph_platform import PlatformStore, Session, HermesInstances
from seraph_platform.instance_credentials import InstanceCredentials
from seraph_platform.service import Credential, ToolService, local_server
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website, COOKIE


class InstanceCredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 1800000000
        self.store = PlatformStore(Path(self.temp.name)/'db', clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.owner = Session(self.store.bootstrap('fixture', 'owner')['principal_id'])
        self.scope_a = self.store.create_scope(self.owner, 'A')
        self.scope_b = self.store.create_scope(self.owner, 'B')
        self.a = self.store.provision_principal(self.owner, 'A')
        self.b = self.store.provision_principal(self.owner, 'B')
        self.store.set_grants(self.owner, self.a, self.scope_a, ['read','write'])
        self.store.set_grants(self.owner, self.b, self.scope_b, ['read','write'])
        instances = HermesInstances(self.store)
        self.inst_a = instances.register(self.owner, self.scope_a, profile_id='a', home='/srv/a', principal_id=self.a, namespace='a', operation_id='reg-a')['id']
        self.inst_b = instances.register(self.owner, self.scope_b, profile_id='b', home='/srv/b', principal_id=self.b, namespace='b', operation_id='reg-b')['id']
        self.manager = InstanceCredentials(self.store)
        self.legacy_token = secrets.token_urlsafe(24)
        legacy = Credential(hashlib.sha256(self.legacy_token.encode()).hexdigest(), self.a,
                            frozenset({self.scope_a}), self.now + 120, frozenset({'read', 'write'}))
        self.service = ToolService(self.store, [legacy])
        self.api = local_server(self.service)
        self.thread = threading.Thread(target=self.api.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.api.shutdown(); self.thread.join(timeout=5); self.api.server_close()

    def issue(self, instance=None, scope=None, channel='hermes', operation='issue'):
        return self.manager.issue(self.owner, scope or self.scope_a, instance_id=instance or self.inst_a,
                                  channel=channel,lifetime_seconds=120,operation_id=operation)

    def native(self, token, name='memory_capabilities', arguments=None, path='/v1/tools/call'):
        connection=http.client.HTTPConnection('127.0.0.1',self.api.server_port,timeout=5)
        connection.request('POST',path,json.dumps({'name':name,'arguments':arguments if arguments is not None else {'scope_id':self.scope_a}}),
                           {'Content-Type':'application/json','Authorization':'Bearer '+token})
        response=connection.getresponse();status=response.status;payload=json.loads(response.read());connection.close()
        return status,payload

    def test_operational_instance_attribution_uses_live_channel_binding(self):
        from seraph_platform.mcp import dispatch
        from seraph_platform.observability import snapshot
        self.service.record_operational_observations = True
        bound = self.issue()
        for token in (bound['token'], self.legacy_token):
            credential = self.service.authenticate('Bearer ' + token)
            result = dispatch(self.service, credential, {'jsonrpc':'2.0','id':1,'method':'tools/call',
                'params':{'name':'memory_search','arguments':{'scope_id':self.scope_a,
                        'layer':'L3','query':'fixture'}}})
            self.assertFalse(result['result']['isError'])
        all_visible = snapshot(self.store, Session(self.a), self.scope_a)['operations']
        selected = snapshot(self.store, Session(self.a), self.scope_a, instance_id=self.inst_a)['operations']
        self.assertEqual(all_visible['native_mcp']['calls'], 2)
        self.assertEqual(all_visible['native_mcp']['unattributed_calls'], 1)
        self.assertEqual(selected['native_mcp']['calls'], 1)
        self.assertEqual(selected['native_mcp']['unattributed_calls'], 0)
        self.assertIsNone(selected['contributions'])
        self.assertIsNone(snapshot(self.store, Session(self.b), self.scope_b)['operations']['native_mcp'])

    def test_credential_ceiling_spoofed_labels_and_revocation(self):
        first=self.issue(); token=first['token']
        self.assertTrue(first['delivery_available']);self.assertEqual(first['channel'],'hermes')
        self.assertNotIn(token,json.dumps(self.manager.list(self.owner,self.scope_a,instance_id=self.inst_a)))
        self.assertNotIn(token,json.dumps(self.store.db.execute('SELECT * FROM operations').fetchall(),default=list))
        self.assertEqual(self.native(token)[0],200)
        binding=self.native(token)[1]['result']['credential_binding']
        self.assertEqual((binding['id'],binding['instance_id'],binding['channel']), (first['id'],self.inst_a,'hermes'))
        self.assertFalse(binding['final_caller_verified'])
        self.assertEqual(self.native(token,'memory_search',{'scope_id':self.scope_b,'query':'fixture','layer':'L3'})[0],404)
        self.assertEqual(self.native(token,'memory_search',{'scope_id':self.scope_a,'query':'fixture','layer':'L2'})[0],403)
        self.assertEqual(self.native(token,'memory_search',{'scope_id':self.scope_a,'query':'fixture','layer':'L3','instance_id':self.inst_b})[0],400)
        self.assertNotEqual(self.native(token,'source_record',{'scope_id':self.scope_a,'system':'x','external_id':'x','content':'x','operation_id':'x'})[0],200)
        self.assertIsNotNone(self.manager.list(self.owner,self.scope_a,instance_id=self.inst_a)['items'][0]['last_used_at'])
        self.store.set_grants(self.owner,self.a,self.scope_a,[])
        self.assertEqual(self.native(token)[0],401)
        self.store.set_grants(self.owner,self.a,self.scope_a,['read','write'])
        rotated=self.manager.rotate(self.owner,self.scope_a,instance_id=self.inst_a,credential_id=first['id'],lifetime_seconds=120,operation_id='rotate')
        self.assertEqual(self.native(token)[0],401)
        self.assertEqual(self.native(rotated['token'])[0],200)
        self.manager.revoke(self.owner,self.scope_a,instance_id=self.inst_a,credential_id=rotated['id'],operation_id='revoke')
        self.assertEqual(self.native(rotated['token'])[0],401)

    def test_legacy_native_write_works_after_managed_credential_revoked(self):
        managed = self.issue()
        self.manager.revoke(self.owner, self.scope_a, instance_id=self.inst_a,
                            credential_id=managed['id'], operation_id='managed-revoke')
        self.assertEqual(self.native(managed['token'])[0], 401)
        status, payload = self.native(self.legacy_token)
        self.assertEqual(status, 200)
        self.assertNotIn('credential_binding', payload['result'])
        args = {'scope_id': self.scope_a, 'system': 'synthetic', 'external_id': 'legacy',
                'content': 'synthetic legacy evidence', 'operation_id': 'legacy-write'}
        status, payload = self.native(self.legacy_token, 'source_record', args)
        self.assertEqual(status, 200)
        source = self.store.get_source(Session(self.a), self.scope_a, payload['result']['source_id'], 1)
        self.assertEqual(source['content'], args['content'])

    def test_idempotence_and_magpie_fail_closed(self):
        first=self.issue(operation='repeat')
        replay=self.issue(operation='repeat')
        self.assertEqual(first['id'],replay['id']);self.assertFalse(replay['delivery_available']);self.assertNotIn('token',replay)
        self.assertEqual(self.native(first['token'])[0],200)
        from seraph_platform.core import PlatformError
        with self.assertRaises(PlatformError) as error:self.issue(operation='duplicate')
        self.assertEqual(error.exception.code,'BINDING_EXISTS')
        with self.assertRaises(PlatformError) as error:self.issue(channel='direct',operation='direct')
        self.assertEqual(error.exception.code,'INPUT_INVALID')
        magpie=self.issue(channel='magpie',operation='magpie')
        self.assertEqual(magpie['state'],'blocked_native_isolation')
        self.assertEqual(self.native(magpie['token'])[0],401)
        template=self.manager.template(self.owner,self.scope_a,instance_id=self.inst_a,credential_id=magpie['id'])
        self.assertFalse(template['enabled']);self.assertEqual(template['library_template']['agents'],[])
        self.assertNotIn(magpie['token'],json.dumps(template))
        self.now+=121
        self.assertEqual(self.native(first['token'])[0],401)

    def test_independent_instances_channels_and_paused_instance(self):
        from seraph_platform.core import PlatformError
        first=self.issue(operation='a-hermes')
        second=self.issue(instance=self.inst_b,scope=self.scope_b,operation='b-hermes')
        magpie=self.issue(channel='magpie',operation='a-magpie')
        self.assertEqual(self.native(first['token'])[0],200)
        self.assertEqual(self.native(second['token'],arguments={'scope_id':self.scope_b})[0],200)
        self.assertEqual(self.native(second['token'])[0],404)
        self.assertEqual(self.native(magpie['token'])[0],401)
        self.manager.revoke(self.owner,self.scope_a,instance_id=self.inst_a,credential_id=magpie['id'],operation_id='revoke-a-magpie')
        rows=self.manager.list(self.owner,self.scope_a,instance_id=self.inst_a)['items']
        self.assertEqual({row['channel']:row['state'] for row in rows},{'hermes':'active','magpie':'revoked'})
        self.assertEqual(self.native(first['token'])[0],200)
        HermesInstances(self.store).update(self.owner,self.scope_a,instance_id=self.inst_a,
            expected_revision=1,status='paused',reason='Synthetic pause',operation_id='pause-a')
        self.assertEqual(self.native(first['token'])[0],401)
        self.assertEqual(self.native(second['token'],arguments={'scope_id':self.scope_b})[0],200)
        with self.assertRaises(PlatformError) as error:self.issue(operation='inactive')
        self.assertEqual(error.exception.code,'INSTANCE_INACTIVE')

    def test_upgrade_from_v102_preserves_existing_instance_and_rejects_tampered_digest(self):
        import sqlite3
        from seraph_platform.core import PlatformError
        source=Path(self.temp.name)/'v102.db'
        with closing(sqlite3.connect(source)) as old:
            self.store.db.backup(old)
            old.execute('DROP TABLE instance_credential_events')
            old.execute('DROP TABLE instance_credentials')
            from test_schema_fixture import without_agent_skill_schema
            without_agent_skill_schema(old)
            old.execute("DELETE FROM platform_meta WHERE key=?", ('migration_' + str(103) + '_digest',))
            old.execute("UPDATE platform_meta SET value='102' WHERE key='schema_version'")
            old.commit()
        migrated=PlatformStore(source,clock=lambda:self.now)
        self.assertEqual(migrated.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],PlatformStore.SCHEMA_VERSION)
        self.assertEqual(migrated.db.execute('SELECT id FROM hermes_instances WHERE id=?',(self.inst_a,)).fetchone()[0],self.inst_a)
        self.assertEqual(migrated.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        migrated.close()
        with closing(sqlite3.connect(source)) as old:
            old.execute("UPDATE platform_meta SET value='tampered' WHERE key=?", ('migration_' + str(103) + '_digest',))
            old.commit()
        with self.assertRaises(PlatformError) as error:PlatformStore(source,clock=lambda:self.now)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')

    def test_browser_csrf_admin_once_delivery_and_scope_rejection(self):
        accounts=WebAccounts(Path(self.temp.name)/'accounts.db')
        self.addCleanup(accounts.close)
        accounts.create('owner','fixture-password',principal_id=self.owner.principal_id,scope_ids=[self.scope_a,self.scope_b])
        site=website(self.service,accounts,origin='https://seraph.example')
        self.addCleanup(site.server_close)
        thread=threading.Thread(target=site.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        self.addCleanup(lambda:(site.shutdown(),thread.join(timeout=5)))
        def request(path,body=None,cookie=None,csrf=None):
            conn=http.client.HTTPConnection('127.0.0.1',site.server_port,timeout=5)
            headers={'Host':'seraph.example','Origin':'https://seraph.example','Content-Type':'application/json'}
            if cookie:headers['Cookie']=COOKIE+'='+cookie
            if csrf:headers['X-CSRF-Token']=csrf
            conn.request('POST' if body is not None else 'GET',path,None if body is None else json.dumps(body),headers)
            response=conn.getresponse();status=response.status;data=json.loads(response.read());headers=dict(response.getheaders());conn.close()
            return status,data,headers
        status,_,h=request('/auth/login',{'username':'owner','password':'fixture-password'})
        self.assertEqual(status,200)
        cookie=h['Set-Cookie'].split(';',1)[0].split('=',1)[1]
        csrf=request('/api/session',cookie=cookie)[1]['csrf']
        self.assertEqual(request('/api/instance-credentials?scope='+self.scope_a,cookie=cookie)[0],200)
        payload={'scope_id':self.scope_a,'instance_id':self.inst_a,'channel':'hermes','lifetime_seconds':120,'operation_id':'web-issue'}
        self.assertEqual(request('/api/instance-credentials/issue',payload,cookie=cookie)[0],403)
        status,first,_=request('/api/instance-credentials/issue',payload,cookie=cookie,csrf=csrf)
        self.assertEqual(status,200);self.assertIn('token',first)
        replay=request('/api/instance-credentials/issue',payload,cookie=cookie,csrf=csrf)[1]
        self.assertNotIn('token',replay)
        status,listed,_=request('/api/instance-credentials?scope='+self.scope_a+'&instance='+self.inst_a,cookie=cookie)
        self.assertEqual(status,200);self.assertNotIn(first['token'],json.dumps(listed))
        self.assertNotEqual(request('/api/instance-credentials?scope='+self.scope_b+'&instance='+self.inst_a,cookie=cookie)[0],200)
        conn=http.client.HTTPConnection('127.0.0.1',site.server_port,timeout=5)
        conn.request('GET','/instance-credentials-ui.mjs',headers={'Host':'seraph.example'})
        asset=conn.getresponse();self.assertEqual(asset.status,200);asset.read();conn.close()
