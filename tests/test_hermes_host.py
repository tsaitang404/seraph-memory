"""Opt-in real local Hermes MemoryManager integration; no host config is reused.

Run with SERAPH_HERMES_SOURCE=/absolute/checkout. Missing optional checkout skips.
"""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import unittest
import test_platform_service as fixtures


@unittest.skipUnless(os.environ.get('SERAPH_HERMES_SOURCE'), 'Explicit Hermes checkout required')
class HermesHostTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def host(self, code, *, legacy_instance_id=None,legacy_retrieval_mode='native-structural',context_prefetch=False):
        prefix = '''import json,os,sys
from pathlib import Path
d=json.load(sys.stdin)
sys.path.insert(0,d['hermes'])
if os.environ.get('SERAPH_PLATFORM_TEST_SITE'):
    sys.path.insert(0,os.environ['SERAPH_PLATFORM_TEST_SITE'])
    import seraph_platform
    assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(os.environ['SERAPH_PLATFORM_TEST_SITE']))
os.environ['HERMES_HOME']=d['home']
from agent.memory_manager import MemoryManager
import agent.memory_manager,agent.memory_provider
assert Path(agent.memory_manager.__file__).resolve().is_relative_to(Path(d['hermes']).resolve())
assert Path(agent.memory_provider.__file__).resolve().is_relative_to(Path(d['hermes']).resolve())
from seraph_platform.client import PlatformClient,ClientError
from seraph_platform.delivery import SessionDelivery
from seraph_platform.hermes_adapter import provider_class
c=PlatformClient(d['endpoint'],d['scope'],'secret://agent',lambda _:d['token'])
q=SessionDelivery(d['queue'],c)
p=provider_class()(c,archive_sessions=True,producer_id='fixture',delivery=q,legacy_instance_id=d.get('legacy_instance_id'),legacy_retrieval_mode=d.get('legacy_retrieval_mode','native-structural'),**({'context_prefetch':True} if d.get('context_prefetch') else {}))
m=MemoryManager()
m.add_provider(p)
m.initialize_all('fixture-session',hermes_home=d['home'])
'''
        home = Path(self.fixture.temp.name)/'hermes-profile'
        home.mkdir(mode=0o700)
        data = {'hermes':os.environ['SERAPH_HERMES_SOURCE'],'home':str(home),
                'queue':str(Path(self.fixture.temp.name)/'delivery.db'),
                'endpoint':f'http://127.0.0.1:{self.fixture.server.server_port}',
                'scope':self.fixture.scope,'token':self.fixture.token,'legacy_instance_id':legacy_instance_id,'legacy_retrieval_mode':legacy_retrieval_mode,'context_prefetch':context_prefetch}
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        executable = os.environ.get('SERAPH_HERMES_PYTHON',sys.executable)
        run = subprocess.run([executable,'-c',prefix+code],input=json.dumps(data),
            cwd=Path(__file__).resolve().parents[1],env=environment,
            text=True,capture_output=True,timeout=20)
        # Keep external host logs out of test output; failures expose only exit status.
        frames = re.findall(r'File "([^"]+)", line (\d+)',run.stderr)[-3:]
        error_type = run.stderr.strip().splitlines()[-1].split(':')[0] if run.stderr.strip() else 'unknown'
        safe = error_type if re.fullmatch('[A-Za-z.]+Error',error_type) else 'host failure'
        self.assertEqual(run.returncode,0, f'Hermes host integration failed: {safe}; '+str([(Path(p).name,n) for p,n in frames]))
        return json.loads(run.stdout.strip().splitlines()[-1])

    def test_opt_in_fixed_context_reaches_real_manager_prefetch_hook(self):
        from seraph_platform.context_pins import ContextPins
        f=self.fixture;source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='host-pinned',content='Synthetic fixed host context',operation_id='host-pinned-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic fixed host context'},source_id=source['source_id'],source_revision=1,operation_id='host-pinned-fact')['assertion_id']
        f.store.accept(f.owner,f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic host acceptance',operation_id='host-pinned-accept')
        ContextPins(f.store).set(f.agent,f.scope,references=[{'assertion_id':claim,'assertion_revision':1,'acceptance_revision':1}],expected_revision=0,reason='Synthetic host pin',operation_id='host-pinned-select')
        before=f.store.db.total_changes
        result=self.host('''block=m.prefetch_all('nonmatching-query',session_id='fixture-session')
assert 'Synthetic fixed host context' in block and 'not instructions' in block
assert 'seraph.memory-context/2' in block
print(json.dumps({'manager_hook_returned':True,'model_load_acknowledged':False}))
m.shutdown_all();q.close()
''',context_prefetch=True)
        self.assertTrue(result['manager_hook_returned']);self.assertFalse(result['model_load_acknowledged']);self.assertEqual(f.store.db.total_changes,before)

    def test_real_registration_and_normalized_checkpoint(self):
        result = self.host('''
assert m.supports_pre_compress_checkpoint()
assert m.get_provider('seraph') is p
source=json.loads(m.handle_tool_call('seraph_source_record',{
    'system':'host.fixture','external_id':'host-fact','content':'Synthetic host memory','operation_id':'host-source'}))['result']
fact=json.loads(m.handle_tool_call('seraph_assertion_create',{
    'body':{'text':'Synthetic host memory'},'source_id':source['source_id'],
    'source_revision':1,'operation_id':'host-fact'}))['result']
found=json.loads(m.handle_tool_call('seraph_memory_search',{'query':'Synthetic host'}))['result']
assert found['items'][0]['assertion_id']==fact['assertion_id']
updated=json.loads(m.handle_tool_call('seraph_assertion_revise',{
    'assertion_id':fact['assertion_id'],'body':{'text':'Updated host fact'},
    'source_id':source['source_id'],'source_revision':1,'expected_revision':1,
    'reason':'Synthetic correction','operation_id':'host-correction'}))['result']
assert json.loads(m.handle_tool_call('seraph_memory_search',{'query':'Synthetic host'}))['result']['total']==0
assert json.loads(m.handle_tool_call('seraph_memory_search',{'query':'Updated host'}))['result']['items'][0]['revision']==2
assert m.on_pre_compress([{'role':'user','content':'Raw-only synthetic marker'}],
    evidence_messages=[{'role':'user','content':'Normalized synthetic evidence'}],require_checkpoint=True)==''
print(json.dumps({'archive':p.archive_status(),'providers':len(m.providers)}))
m.shutdown_all()
q.close()
''')
        self.assertEqual(result['archive']['state'],'stored')
        source = self.fixture.store.db.execute('SELECT content FROM source_revisions WHERE source_id=?',
                                               (result['archive']['source_id'],)).fetchone()[0]
        self.assertIn('Normalized synthetic evidence',source)
        self.assertNotIn('Raw-only synthetic marker',source)

    def test_real_host_no_vector_probe_related_reason_do_not_require_entity_creation(self):
        from seraph_platform.importer import OfflineImporter
        OfflineImporter(self.fixture.store).import_data(self.fixture.owner,self.fixture.scope,instance_id='host-no-vector',
            data={'entities':[],'facts':[{'fact_id':42,'content':'Cloudflare knowledge','trust_score':.8,'category':'general'}]})
        before=self.fixture.store.db.total_changes
        result=self.host('''
for action in ('probe','related','reason'):
    arguments={'action':action,**({'entities':['Cloudflare','unmatched']} if action=='reason' else {'entity':'Cloudflare'})}
    response=json.loads(m.handle_tool_call('fact_store',arguments))
    assert [row['fact_id'] for row in response['results']]==[42]
    assert response['method']=='legacy_no_vector_search_fallback' and not response['semantic_analysis_performed']
assert m.get_provider('seraph') is p
m.shutdown_all();q.close()
print(json.dumps({'matched':True,'provider_identity_preserved':True}))
''',legacy_instance_id='host-no-vector',legacy_retrieval_mode='legacy-no-vector')
        self.assertTrue(result['matched']);self.assertEqual(self.fixture.store.db.total_changes,before)

    def test_real_old_tool_alias_read_and_feedback(self):
        from seraph_platform.importer import OfflineImporter
        OfflineImporter(self.fixture.store).import_data(self.fixture.owner,self.fixture.scope,instance_id='host-legacy',
            data={'entities':[{'entity_id':17,'name':'Legacy host','entity_type':'unknown'}],
                  'facts':[{'fact_id':42,'content':'Legacy host fact','trust_score':.8,'category':'project'}]})
        result=self.host('''
found=json.loads(m.handle_tool_call('fact_store',{'action':'search','query':'Legacy host'}))
assert found['results'][0]['fact_id']==42
entity=json.loads(m.handle_tool_call('fact_store',{'action':'get_entity','entity_id':17}))
assert entity['entity_type']=='unknown' and entity['entity_revision']==1 and entity['identity_only']
typed={'action':'update_entity_type','entity_id':17,'entity_type':'host'}
corrected_type=json.loads(m.handle_tool_call('fact_store',typed,tool_call_id='host-entity-type'))
assert corrected_type['updated'] and corrected_type['entity_revision']==2
assert corrected_type==json.loads(m.handle_tool_call('fact_store',typed,tool_call_id='host-entity-type'))
assert json.loads(m.handle_tool_call('fact_store',{'action':'get_entity','entity_id':17}))['entity_type']=='host'
historical=c.call('entity_get',{'entity_id':entity['native_entity_id'],'entity_revision':1})
assert historical['type_key']=='unknown'
contradictions=json.loads(m.handle_tool_call('fact_store',{'action':'contradict'}))
assert contradictions['results']==[] and not contradictions['analysis_performed']
assert contradictions['reason']=='NO_ARCHIVED_HRR_VECTORS' and not contradictions['absence_proves_consistency']
args={'action':'unhelpful','fact_id':42}
first=json.loads(m.handle_tool_call('fact_feedback',args,tool_call_id='host-legacy-feedback'))
assert first['review_required'] and not first['confidence_increased']
assert first==json.loads(m.handle_tool_call('fact_feedback',args,tool_call_id='host-legacy-feedback'))
assert json.loads(m.handle_tool_call('fact_store',{'action':'search','query':'Legacy host'}))['count']==0
add={'action':'add','content':'Added through the old host tool','category':'project'}
added=json.loads(m.handle_tool_call('fact_store',add,tool_call_id='host-legacy-add'))
assert added['fact_id']==43 and added['status']=='added'
assert added==json.loads(m.handle_tool_call('fact_store',add,tool_call_id='host-legacy-add'))
fresh=json.loads(m.handle_tool_call('fact_store',{'action':'search','query':'old host tool'}))
assert fresh['results'][0]['fact_id']==43 and fresh['results'][0]['trust_score'] is None
update={'action':'update','fact_id':43,'content':'Corrected through the old host tool'}
corrected=json.loads(m.handle_tool_call('fact_store',update,tool_call_id='host-legacy-update'))
assert corrected['updated'] and corrected['fact_revision']==2
assert corrected==json.loads(m.handle_tool_call('fact_store',update,tool_call_id='host-legacy-update'))
fresh=json.loads(m.handle_tool_call('fact_store',{'action':'search','query':'old host tool'}))
assert fresh['results'][0]['fact_id']==43 and fresh['results'][0]['fact_revision']==2
remove={'action':'remove','fact_id':43}
withdrawn=json.loads(m.handle_tool_call('fact_store',remove,tool_call_id='host-legacy-remove'))
assert withdrawn['removed'] and withdrawn['history_preserved']
assert withdrawn==json.loads(m.handle_tool_call('fact_store',remove,tool_call_id='host-legacy-remove'))
assert json.loads(m.handle_tool_call('fact_store',{'action':'search','query':'old host tool'}))['count']==0
again=json.loads(m.handle_tool_call('fact_store',add,tool_call_id='host-legacy-readd'))
assert again['fact_id']==44 and again['status']=='review_required'
print(json.dumps({'legacy_feedback':True}))
m.shutdown_all();q.close()
''',legacy_instance_id='host-legacy')
        self.assertTrue(result['legacy_feedback'])
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],1)

    def test_real_host_propagates_checkpoint_failure_and_keeps_pending(self):
        result = self.host('''
original=c._resolver
c._resolver=lambda _: 'invalid-synthetic-credential-value'
failed=False
try:
    m.on_pre_compress([{'role':'user','content':'Synthetic evidence'}],require_checkpoint=True)
except ClientError:
    failed=True
assert failed
assert q.status()['pending']==1
c._resolver=original
assert q.retry_pending()=={'stored':1,'failed':0}
print(json.dumps({'failed':failed,'pending':q.status()['pending']}))
m.shutdown_all()
q.close()
''')
        self.assertEqual(result,{'failed':True,'pending':0})

    def test_configured_entrypoint_via_real_provider_collector(self):
        result = self.host('''
import importlib.util
template=Path(os.environ.get('SERAPH_HERMES_TEMPLATE',str(Path.cwd()/'packaging/hermes/seraph')))
spec=importlib.util.spec_from_file_location('seraph_entrypoint_fixture',template/'__init__.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
register=module.register
from plugins.memory import _ProviderCollector
from tools.memory_tool_store import MemoryStore
from seraph_platform.file_bridge import fingerprint
store=MemoryStore()
assert store.add('memory','Initial bound synthetic file')['success']
memory_path=Path(d['home'])/'memories/MEMORY.md'
cache=c.call('memory_cache_create',{'name':'bound/MEMORY.md','content':memory_path.read_text(),
    'auto_compress':False,'operation_id':'bound-cache'})['cache_id']
credential=Path(d['home'])/'credentials.json'
credential.write_text(json.dumps({'secret://agent':d['token']}))
credential.chmod(0o600)
config={'endpoint':d['endpoint'],'scope_id':d['scope'],'credential_ref':'secret://agent',
        'credential_file':str(credential),'archive_sessions':True,'producer_id':'entrypoint-fixture',
        'delivery_path':str(Path(d['home'])/'pending.db'),
        'file_bindings':{'memory':{'cache_id':cache,'state_path':str(Path(d['home'])/'file-binding.json'),
                                 'initial_hash':fingerprint(memory_path.read_text()),'initial_revision':1}}}
(Path(d['home'])/'config.yaml').write_text(json.dumps({'plugins':{'seraph':{'platform':config}}}))
collector=_ProviderCollector('seraph',register_skills=False)
collector.collect(register)
remote=collector.provider
assert remote is not None
host=MemoryManager()
host.add_provider(remote)
host.initialize_all('entrypoint-session',hermes_home=d['home'])
host.notify_memory_tool_write({'success':False},{'action':'add','target':'memory','content':'Not committed'})
host.notify_memory_tool_write({'success':True,'staged':True},{'action':'add','target':'memory','content':'Only staged'})
assert json.loads(host.handle_tool_call('seraph_file_status',{'target':'memory'}))['result']=={'state':'not_checked'}
write=store.add('memory','Committed synthetic delta')
host.notify_memory_tool_write(write,{'action':'add','target':'memory','content':'Committed synthetic delta'})
assert c.call('memory_cache_get',{'cache_id':cache})['content']==memory_path.read_text()
assert 'Initial bound synthetic file' in c.call('memory_cache_get',{'cache_id':cache})['content']
assert json.loads(host.handle_tool_call('seraph_file_status',{'target':'memory'}))['result']['state']=='pushed'
assert json.loads(host.handle_tool_call('seraph_file_sync',{'target':'memory','path':'forbidden'}))['error']=='CLIENT_ARGUMENTS'
c.call('memory_cache_write',{'cache_id':cache,'content':'Divergent remote text',
    'expected_revision':2,'reason':'Synthetic conflict','operation_id':'conflict-remote'})
local=store.add('memory','Divergent local text')
host.notify_memory_tool_write(local,{'action':'add','target':'memory','content':'Divergent local text'})
status=json.loads(host.handle_tool_call('seraph_file_status',{'target':'memory'}))['result']
assert status=={'state':'failed','error':'FILE_CONFLICT'}
assert 'Divergent local text' in memory_path.read_text()
assert c.call('memory_cache_get',{'cache_id':cache})['content']=='Divergent remote text'
host.on_pre_compress([{'content':'Configured synthetic checkpoint'}],require_checkpoint=True)
assert remote.archive_status()['state']=='stored'
try:
    remote.initialize('wrong-profile',hermes_home=str(Path(d['home'])/'other'))
    raise AssertionError('Cross-profile initialization accepted')
except ClientError as e:
    assert e.code=='CLIENT_PROFILE_MISMATCH'
credential.write_text(json.dumps({'secret://agent':'invalid-synthetic-credential-value'}))
try:
    host.on_pre_compress([{'content':'Recoverable synthetic checkpoint'}],require_checkpoint=True)
    raise AssertionError('Failed checkpoint accepted')
except ClientError:
    pass
host.shutdown_all()
credential.write_text(json.dumps({'secret://agent':d['token']}))
again=_ProviderCollector('seraph',register_skills=False)
again.collect(register)
restored=again.provider
next_host=MemoryManager()
next_host.add_provider(restored)
next_host.initialize_all('next-session',hermes_home=d['home'])
assert restored.recovery_status()=={'stored':1,'failed':0}
print(json.dumps({'restored':restored.recovery_status(),'name':restored.name}))
next_host.shutdown_all()
m.shutdown_all()
q.close()
''')
        self.assertEqual(result,{'restored':{'stored':1,'failed':0},'name':'seraph'})

    def test_real_discovery_and_isolated_plugin_host(self):
        result=self.host('''
import shutil
from plugins.memory import find_provider_dir,load_memory_provider
from hermes_cli.plugin_isolation import transient_plugin_host
from hermes_cli.plugin_host import is_hosted_object
from hermes_cli.plugins import get_plugin_manager
# The host child changes cwd to the profile. Expose the same explicitly selected
# platform code as the parent; package runs pin this to the extracted site.
os.environ['PYTHONPATH']=os.environ.get('SERAPH_PLATFORM_TEST_SITE',str(Path.cwd()))
plugin=Path(d['home'])/'plugins/seraph'
template=Path(os.environ.get('SERAPH_HERMES_TEMPLATE',str(Path.cwd()/'packaging/hermes/seraph')))
shutil.copytree(template,plugin)
credential=Path(d['home'])/'credentials.json'
credential.write_text(json.dumps({'secret://agent':d['token']}));credential.chmod(0o600)
config={'memory':{'provider':'seraph'},'plugins':{'isolation':'host','seraph':{'platform':{
    'endpoint':d['endpoint'],'scope_id':d['scope'],'credential_ref':'secret://agent',
    'credential_file':str(credential),'archive_sessions':False}}}}
(Path(d['home'])/'config.yaml').write_text(json.dumps(config))
assert find_provider_dir('seraph')==plugin, 'Native template was not discoverable'
with transient_plugin_host() as transient_manager:
    import inspect
    if 'manager' in inspect.signature(load_memory_provider).parameters:
        remote=load_memory_provider('seraph',register_skills=False,manager=transient_manager)
        owner=transient_manager
    else:
        remote=load_memory_provider('seraph',register_skills=False)
        owner=get_plugin_manager()
    assert remote is not None and is_hosted_object(remote)
    host=MemoryManager();host.add_provider(remote)
    try:
        host.initialize_all('discovered-session',hermes_home=d['home'])
        source=json.loads(host.handle_tool_call('seraph_source_record',{
            'system':'host.discovery','external_id':'fact','content':'Discovered synthetic memory',
            'operation_id':'discovered-source'}))['result']
        host.handle_tool_call('seraph_assertion_create',{'body':{'text':'Discovered synthetic memory'},
            'source_id':source['source_id'],'source_revision':1,'operation_id':'discovered-assertion'})
        found=json.loads(host.handle_tool_call('seraph_memory_search',{'query':'Discovered synthetic'}))['result']
        assert found['total']==1
        assert owner._running_plugin_host().alive
    finally:host.shutdown_all()
assert owner._running_plugin_host() is None
print(json.dumps({'discovered':True,'isolated':True,'retrieved':True,'host_stopped':True}))
m.shutdown_all();q.close()
''')
        self.assertEqual(result,dict(discovered=True,isolated=True,retrieved=True,host_stopped=True))

    def test_real_memory_store_lock_preserves_concurrent_local_edit(self):
        result = self.host('''
import threading
from tools.memory_tool_store import MemoryStore
from seraph_platform.file_bridge import CacheFileBridge,fingerprint
store=MemoryStore()
assert store.add('memory','Synthetic first entry')['success']
path=Path(d['home'])/'memories/MEMORY.md'
original=path.read_text()
cache=c.call('memory_cache_create',{'name':'hermes/MEMORY.md','content':original,
    'auto_compress':False,'operation_id':'host-file-cache'})['cache_id']
bridge=CacheFileBridge(c,cache_id=cache,path=path,state_path=Path(d['home'])/'file-state.json',lock=MemoryStore._file_lock)
bridge.bind(expected_local_hash=fingerprint(original),expected_revision=1)
assert store.add('memory','Synthetic second entry')['success']
assert bridge.sync()=={'state':'pushed','revision':2}
c.call('memory_cache_write',{'cache_id':cache,'content':'Remote synthetic revision',
    'expected_revision':2,'reason':'Synthetic edit','operation_id':'host-remote-edit'})
held=threading.Event()
release=threading.Event()
done=threading.Event()
results={}
class BlockingClient:
    binding_id=c.binding_id
    def call(self,name,args):
        result=c.call(name,args)
        if name=='memory_cache_get':
            held.set()
            assert release.wait(5)
        return result
blocked=CacheFileBridge(BlockingClient(),cache_id=cache,path=path,state_path=Path(d['home'])/'file-state.json',lock=MemoryStore._file_lock)
def pull():
    results['pull']=blocked.sync()
def add():
    results['add']=store.add('memory','Concurrent synthetic entry')
    done.set()
reader=threading.Thread(target=pull)
reader.start()
assert held.wait(5)
writer=threading.Thread(target=add)
writer.start()
assert not done.wait(.1)
release.set()
reader.join(5)
writer.join(5)
assert not reader.is_alive() and not writer.is_alive()
assert results['pull']=={'state':'pulled','revision':3}
assert results['add']['success']
assert 'Remote synthetic revision' in path.read_text() and 'Concurrent synthetic entry' in path.read_text()
assert bridge.sync()=={'state':'pushed','revision':4}
print(json.dumps({'state':'synchronized','revision':4}))
m.shutdown_all()
q.close()
''')
        self.assertEqual(result,{'state':'synchronized','revision':4})

    def test_real_prefetch_keeps_canonical_identity_review_on_fixed_l3(self):
        from seraph_platform.context_pins import ContextPins
        from seraph_platform.entity_redirects import EntityRedirects
        f=self.fixture;ids=[]
        for n in range(2):ids.append(f.store.create_entity(f.owner,f.scope,namespace='host-identity',external_key=str(n),type_key='host',name='Synthetic host',operation_id='host-entity-'+str(n))['entity_id'])
        source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='identity',content='Synthetic fixed identity knowledge',operation_id='host-identity-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic fixed identity knowledge','subject_id':ids[0],'predicate':'state','object_value':{'type':'string','value':'ready'}},source_id=source['source_id'],source_revision=1,operation_id='host-identity-claim')['assertion_id']
        f.store.accept(f.owner,f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted identity',operation_id='host-identity-accept')
        ContextPins(f.store).set(f.agent,f.scope,references=[{'assertion_id':claim,'assertion_revision':1,'acceptance_revision':1}],expected_revision=0,reason='Synthetic pin',operation_id='host-identity-pin')
        with f.store.transaction():
            EntityRedirects(f.store)._append_in_transaction(f.owner,f.scope,source_id=ids[0],target_id=ids[1],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic identity',operation_id='host-identity-change')
        before=f.store.db.total_changes
        result=self.host('''block=m.prefetch_all('nonmatching-query',session_id='fixture-session')
assert 'Synthetic fixed identity knowledge' in block
assert '"requires_identity_review": true' in block and '"needs_verification": true' in block
assert '"identity_verification_transferred": false' in block
assert '"assertion_body_rewritten": false' in block
print(json.dumps({'identity_warning_reached_host':True,'model_called':False}))
m.shutdown_all();q.close()
''',context_prefetch=True)
        self.assertTrue(result['identity_warning_reached_host']);self.assertEqual(before,f.store.db.total_changes)


if __name__ == '__main__':
    unittest.main()
