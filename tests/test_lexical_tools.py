"""Actual loopback HTTP/MCP boundaries with existing synthetic owner identity."""
from contextlib import closing
import hashlib,json,secrets,unittest
import test_platform_service as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.service import Credential

class LexicalToolTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ServiceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;self.token=secrets.token_urlsafe(32)
        self.credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),h.owner.principal_id,
            frozenset({h.scope,h.private}),h.now+3600)
        h.service.credentials+=(self.credential,)
    def call(self,name,**args):
        h=self.h
        return h.request({'name':name,'arguments':{'scope_id':h.private,**args}},token=self.token)
    def seed(self):
        h=self.h
        source=h.store.record_source(h.owner,h.private,system='synthetic',external_id='private',content='Synthetic observation',operation_id='source')
        h.store.create_assertion(h.owner,h.private,body={'text':'Synthetic searchable observation'},
            source_id=source['source_id'],source_revision=1,operation_id='assertion')
    def test_read_default_and_inspection_are_read_only_with_owner_only_metadata(self):
        h=self.h;before=h.store.db.total_changes
        status,policy=self.call('lexical_policy_get');self.assertEqual(status,200)
        self.assertFalse(policy['result']['values']['enabled'])
        status,info=self.call('lexical_maintenance_inspect');self.assertEqual(status,200)
        value=info['result'];self.assertFalse(value['anchor_configured']);self.assertEqual(value['jobs'],[])
        self.assertFalse(value['worker_observed']);self.assertFalse(value['retrieval_enabled'])
        self.assertNotIn('expected_documents',value);self.assertEqual(h.store.db.total_changes,before)
        self.assertEqual(h.call('lexical_policy_get')[0],403)
    def test_existing_owner_credential_ceiling_applies_even_with_legacy_permissions(self):
        h=self.h
        partial=Credential('0'*64,h.owner.principal_id,frozenset({h.private}),h.now+100)
        with self.assertRaises(PlatformError) as error:
            h.service.call(partial,'lexical_maintenance_inspect',{'scope_id':h.private})
        self.assertEqual(error.exception.code,'NOT_FOUND')
        readonly=Credential('1'*64,h.owner.principal_id,self.credential.scope_ids,h.now+100,frozenset({'read'}))
        with self.assertRaises(PlatformError) as error:
            h.service.call(readonly,'lexical_policy_get',{'scope_id':h.private})
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        self.assertEqual(self.call('lexical_policy_get',principal_id=h.owner.principal_id)[0],400)
    def test_http_explicit_queue_policy_and_damaged_completed_recovery(self):
        h=self.h;self.seed()
        status,enqueued=self.call('lexical_maintenance_enqueue',mode='rebuild',operation_id='enqueue')
        self.assertEqual(status,200);job=enqueued['result']
        self.assertEqual(self.call('lexical_maintenance_enqueue',mode='rebuild',operation_id='enqueue')[1],enqueued)
        self.assertEqual(job['state'],'queued')
        status,completed=self.call('lexical_maintenance_run_one');self.assertEqual(status,200)
        done=completed['result'];self.assertEqual(done['state'],'succeeded')
        args={'values':{'enabled':True,'min_interval_seconds':300},'expected_revision':0,'reason':'Synthetic policy','operation_id':'policy'}
        status,saved=self.call('lexical_policy_configure',**args);self.assertEqual(status,200)
        self.assertFalse(saved['result']['worker_started']);self.assertEqual(self.call('lexical_policy_configure',**args)[1],saved)
        self.assertEqual(self.call('lexical_policy_get',policy_revision=1)[1]['result']['revision'],1)
        self.assertEqual(self.call('lexical_policy_configure',**{**args,'operation_id':'stale'})[1]['error'],'REVISION_CONFLICT')
        with h.store.transaction():h.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('delete-all')")
        with closing(PlatformStore(h.store.path)) as other:self.assertEqual(other.lexical_startup_status['state'],'quarantined')
        inspected=self.call('lexical_maintenance_inspect')[1]['result'];self.assertFalse(inspected['checkpoint_current'])
        self.assertTrue(inspected['jobs'][0]['provenance_verified'])
        recovery={'job_id':job['id'],'expected_fencing_token':done['fencing_token'],'reason':'Synthetic recovery','operation_id':'recover'}
        status,requeued=self.call('lexical_maintenance_recover_completed',**recovery)
        self.assertEqual(status,200);self.assertEqual(requeued['result']['id'],job['id'])
        self.assertEqual(self.call('lexical_maintenance_run_one')[1]['result']['state'],'succeeded')
        self.assertEqual(self.call('lexical_maintenance_recover_completed',**recovery)[1],requeued)
        self.assertTrue(self.call('lexical_maintenance_inspect')[1]['result']['checkpoint_current'])
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM scopes').fetchone()[0],2)
    def test_mcp_invokes_same_tools_and_publishes_strict_owner_descriptions(self):
        h=self.h;before=h.store.db.total_changes
        message={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'lexical_policy_get','arguments':{'scope_id':h.private}}}
        status,result=h.request(message,path='/mcp',token=self.token,extra={'Accept':'application/json, text/event-stream'})
        self.assertEqual(status,200);self.assertFalse(result['result']['isError'])
        self.assertEqual(json.loads(result['result']['content'][0]['text'])['schema'],'seraph.lexical-policy/1')
        self.assertEqual(h.store.db.total_changes,before)
        descriptors={d['name']:d for d in h.service.descriptors()}
        for name in [n for n in descriptors if n.startswith('lexical_')]:
            self.assertIn('Owner',descriptors[name]['description'])
            self.assertFalse(descriptors[name]['inputSchema']['additionalProperties'])
            self.assertIn('scope_id',descriptors[name]['inputSchema']['required'])
        self.assertEqual(descriptors['lexical_policy_configure']['inputSchema']['properties']['expected_revision']['minimum'],0)
        self.assertEqual(descriptors['lexical_maintenance_enqueue']['inputSchema']['properties']['mode']['enum'],['refresh','rebuild'])
        self.assertEqual(descriptors['lexical_maintenance_run_one']['inputSchema']['properties']['lease_seconds']['maximum'],3600)
    def test_shared_anchor_scope_and_live_revocation_are_not_bypassed(self):
        h=self.h;before=h.store.db.total_changes
        self.assertEqual(self.call('lexical_maintenance_enqueue',scope_id=h.scope,operation_id='shared')[1]['error'],'LEXICAL_INDEX_SCOPE')
        self.assertEqual(h.store.db.total_changes,before)
        with h.store.transaction():h.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(h.owner.principal_id,))
        self.assertEqual(self.call('lexical_maintenance_inspect')[0],401)
