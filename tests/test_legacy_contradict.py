"""Missing archived HRR is observable absence of analysis, not consistency."""
import json
import unittest
from seraph_platform import PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_fact_tools import LegacyFactTools
import test_hermes_legacy_tools as fixtures


class LegacyContradictTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LegacyAliasTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.agent,self.scope=self.f.store,self.f.session,self.f.scope
        self.reader=LegacyFactTools(self.store)

    def read(self,**changes):
        args=dict(instance_id='fixture',action='contradict');args.update(changes)
        return self.reader.read(self.agent,self.scope,**args)

    def test_empty_result_explicitly_denies_analysis_consistency_and_side_effects(self):
        before=self.f.base.f.counts();changes=self.store.db.total_changes
        result=self.read()
        self.assertEqual(result['results'],[]);self.assertEqual(result['archived_fact_rows'],2)
        self.assertEqual(result['reason'],'NO_ARCHIVED_HRR_VECTORS')
        for field in ('analysis_performed','semantic_analysis_performed','absence_proves_consistency',
                'new_or_corrected_facts_examined','automatic_changes'):
            self.assertFalse(result[field])
        self.assertEqual(before,self.f.base.f.counts());self.assertEqual(changes,self.store.db.total_changes)

    def test_alias_and_authenticated_schema_do_not_inject_search_trust_filter(self):
        schema=next(item for item in self.f.provider.get_tool_schemas() if item['name']=='fact_store')
        self.assertIn('contradict',schema['parameters']['properties']['action']['enum'])
        descriptor=next(item for item in self.f.client.tools()['tools'] if item['name']=='legacy_fact_read')
        self.assertIn('contradict',descriptor['inputSchema']['properties']['action']['enum'])
        result=json.loads(self.f.provider.handle_tool_call('fact_store',{'action':'contradict'}))
        self.assertEqual(result,self.read())
        self.assertEqual(self.read(category='tool',limit=1)['count'],0)

    def test_present_hrr_values_never_fall_back_to_new_conflict_algorithm(self):
        for index,vector in enumerate(({'encoding':'base64','bytes':'SFJSMQ=='},'',False)):
            instance='vectors-'+str(index)
            scope=self.store.create_scope(self.f.base.f.admin,'vector-fixture-'+str(index))
            self.store.set_grants(self.f.base.f.admin,self.agent.principal_id,scope,['read','write'])
            OfflineImporter(self.store).import_data(self.f.base.f.admin,scope,instance_id=instance,
                data={'entities':[],'facts':[{'fact_id':1,'content':'Vector fixture','hrr_vector':vector}]})
            before=self.store.db.total_changes
            with self.assertRaises(PlatformError) as caught:
                self.reader.read(self.agent,scope,instance_id=instance,action='contradict')
            self.assertEqual(caught.exception.code,'LEGACY_HRR_UNSUPPORTED')
            self.assertEqual(before,self.store.db.total_changes)

    def test_bad_selection_and_filters_reject(self):
        for changes in ({'query':'test'},{'entity':'Host'},{'entities':['Host']},{'min_trust':.3},
                {'category':'unknown'},{'limit':True},{'limit':101}):
            with self.assertRaises(PlatformError):self.read(**changes)
        for extra in ({'query':'test'},{'min_trust':.3},{'instance_id':'other'}):
            result=json.loads(self.f.provider.handle_tool_call('fact_store',{'action':'contradict',**extra}))
            self.assertEqual(result['error'],'CLIENT_ARGUMENTS')

    def test_scope_instance_and_revoked_grants_remain_required(self):
        with self.assertRaises(PlatformError):self.read(instance_id='missing')
        with self.assertRaises(PlatformError):
            self.reader.read(self.agent,self.f.base.f.private,instance_id='fixture',action='contradict')
        self.store.set_grants(self.f.base.f.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.read()

    def test_new_facts_are_not_silently_claimed_to_have_been_examined(self):
        self.reader.add(self.agent,self.scope,instance_id='fixture',content='New fact without HRR',operation_id='new')
        result=self.read()
        self.assertEqual(result['archived_fact_rows'],2)
        self.assertFalse(result['new_or_corrected_facts_examined'])
