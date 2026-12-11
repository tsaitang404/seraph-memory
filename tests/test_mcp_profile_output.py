"""Authenticated profile reads keep exact user configuration and private overrides."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.profiles import Profiles
from seraph_platform.tool_outputs import validate

class ProfileOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.p=Profiles(self.f.store)
    def preset(self,name='Synthetic profile',operation='profile-output-preset'):
        return self.p.create(self.f.agent,self.f.scope,name=name,description='',operation_id=operation)['preset_id']
    def file(self,preset,*,session=None,**kw):
        args=dict(path='USER.md',category='user',visibility='shared',content='Synthetic user preferences\n完整内容',enabled=True,load_order=20,operation_id='profile-output-file')
        args.update(kw);return self.p.file_create(session or self.f.agent,self.f.scope,preset_id=preset,**args)['file_id']
    def select(self,preset,expected=0,operation='profile-output-select'):
        revision=self.p.get(self.f.agent,self.f.scope,preset_id=preset)['preset']['revision']
        return self.p.select(self.f.agent,self.f.scope,preset_id=preset,expected_revision=expected,expected_preset_revision=revision,
            reason='Synthetic',operation_id=operation)
    def test_empty_selection_and_context_are_readonly_in_both_protocols(self):
        before=self.f.store.db.total_changes
        for protocol in ('2025-11-25','2025-03-26'):
            selected=self.h.rpc('profile_selection_get',version=protocol);value=self.h.rpc('profile_context',version=protocol)
            self.assertEqual(selected,{'preset_id':None,'revision':0});self.assertEqual(value['files'],[])
            self.assertIsNone(value['preset']);self.assertEqual(value['host_delivery'],'not_verified')
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_private_override_and_disabled_suppression_preserve_other_user_view(self):
        preset=self.preset();self.file(preset)
        private=self.file(preset,visibility='private',content='Caller private preference',operation_id='profile-output-private')
        self.select(preset);before=self.f.store.db.total_changes
        value=self.h.rpc('profile_context');self.assertEqual(value['files'][0]['file_id'],private)
        other=self.p.context(self.f.owner,self.f.scope,preset_id=preset);validate('profile_context',other,arguments=dict(scope_id=self.f.scope,preset_id=preset))
        self.assertNotEqual(other['files'][0]['file_id'],private)
        self.assertEqual(self.f.store.db.total_changes,before)
        self.p.file_edit(self.f.agent,self.f.scope,file_id=private,content='Caller private preference',enabled=False,load_order=20,
            expected_revision=1,reason='Synthetic',operation_id='profile-output-disable')
        self.assertEqual(self.h.rpc('profile_context')['files'],[])
    def test_explicit_inspection_does_not_switch_selection_and_switch_retains_identity(self):
        first=self.preset();second=self.preset('Second profile','profile-output-second');self.select(first)
        inspected=self.h.rpc('profile_context',dict(preset_id=' '+second+' '))
        self.assertEqual(inspected['preset']['preset_id'],second);self.assertEqual(inspected['selection']['preset_id'],first)
        self.select(second,1,'profile-output-switch')
        self.assertEqual(self.h.rpc('profile_selection_get'),{'preset_id':second,'revision':2})
    def test_exact_file_history_and_copy_provenance_are_preserved(self):
        preset=self.preset();key=self.file(preset)
        self.p.file_edit(self.f.agent,self.f.scope,file_id=key,content='Changed user preferences',enabled=True,load_order=10,
            expected_revision=1,reason='Synthetic',operation_id='profile-output-edit')
        for protocol in ('2025-11-25','2025-03-26'):
            old=self.h.rpc('profile_file_get',dict(file_id=key,file_revision=1),version=protocol)
            self.assertEqual(old['content'],'Synthetic user preferences\n完整内容');self.assertEqual(old['current_revision'],2)
        copied=self.p.create(self.f.agent,self.f.scope,name='Copied profile',description='',copy_from=preset,expected_copy_revision=3,
            operation_id='profile-output-copy')['preset_id']
        value=self.h.rpc('profile_context',dict(preset_id=copied));file=value['files'][0]
        self.assertEqual(file['copied_from'],{'file_id':key,'revision':2})
        self.assertIsNotNone(file['copied_from_json'])
    def test_other_principal_private_file_is_not_exposed_even_to_admin(self):
        import test_mcp_record_output as records
        preset=self.preset();private=self.file(preset,session=self.f.owner,visibility='private',operation_id='profile-output-owner-private')
        result=records.RecordOutputTests.raw(self,'profile_file_get',dict(file_id=private))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'NOT_FOUND')
        caller_private=self.file(preset,visibility='private',operation_id='profile-output-caller-private')
        with self.assertRaises(PlatformError) as error:self.p.file_get(self.f.owner,self.f.scope,file_id=caller_private)
        self.assertEqual(error.exception.code,'NOT_FOUND')
    def test_bad_versions_order_visibility_and_delivery_claims_are_rejected(self):
        preset=self.preset();self.file(preset)
        self.file(preset,path='SOUL.md',category='identity',load_order=10,operation_id='profile-output-soul')
        self.select(preset);value=self.h.rpc('profile_context')
        for update in ({'agent_load_confirmed':True},{'host_delivery':'verified'},{'delivery_requests':['synthetic-job']},
                {'files':value['files']*2},{'files':list(reversed(value['files']))}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('profile_context',bad)
        file=value['files'][0]
        for update in ({'revision':3},{'owner_id':'foreign'},{'copied_from':{'file_id':'foreign','revision':1}},
                {'path_key':'wrong'},{'id':'different'},{'copied_from_json':'null'},
                {'path':'../USER.md','path_key':'../user.md'}):
            bad=copy.deepcopy(file);bad.update(update)
            with self.assertRaises(PlatformError):validate('profile_file_get',bad)
        with self.assertRaises(PlatformError):validate('profile_selection_get',{'preset_id':preset,'revision':0})
    def test_contract_failure_never_returns_partial_profile_configuration(self):
        import test_mcp_record_output as records
        preset=self.preset();self.file(preset);self.select(preset);original,description=self.f.service.tools['profile_context']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['agent_load_confirmed']=True;return value
        self.f.service.tools['profile_context']=(broken,description)
        result=records.RecordOutputTests.raw(self,'profile_context',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
