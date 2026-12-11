"""No catalog permissions inferred from names or by executing tool bodies."""
import hashlib,unittest
from dataclasses import replace
import test_platform_service as fixtures
from seraph_platform import PlatformError
from seraph_platform.service import Credential
from seraph_platform.tool_authority import REVIEWED,inventory,preview,require_complete


class ToolAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def credential(self,principal=None,permissions=None,scopes=None):
        f=self.f;c=Credential('1'*64,principal or f.agent.principal_id,
            frozenset(scopes or {f.scope}),f.now+300,permissions)
        f.service.credentials=(*f.service.credentials,c);return c
    def test_full_inventory_is_complete_but_unknown_tools_still_prevent_activation(self):
        report=inventory(self.f.service)
        self.assertEqual(len(report['reviewed']),len(REVIEWED));self.assertEqual(report['unreviewed'],[])
        self.assertTrue(report['complete']);self.assertTrue(report['runtime_filter_enabled'])
        self.assertTrue(require_complete(self.f.service)['complete'])
        def unknown(*args,**kwargs):raise AssertionError('Do not execute tool bodies')
        self.f.service.tools['synthetic_unreviewed']=(unknown,'Synthetic local audit fixture')
        report=inventory(self.f.service)
        self.assertEqual([r['name'] for r in report['unreviewed']],['synthetic_unreviewed'])
        self.assertFalse(report['complete'])
        with self.assertRaises(PlatformError) as error:require_complete(self.f.service)
        self.assertEqual(error.exception.code,'TOOL_AUTHORITY_INCOMPLETE')
    def test_readonly_ceiling_never_inherits_admin_write_from_owner(self):
        f=self.f;credential=self.credential(f.owner.principal_id,frozenset({'read'}))
        before=f.store.db.total_changes;report=preview(f.service,credential)
        self.assertIn('memory_search',report['visible_reviewed']);self.assertIn('model_configuration_configure',report['hidden_reviewed'])
        self.assertEqual(f.store.db.total_changes,before)
        self.assertFalse(report['tool_visibility_grants_permission'])
    def test_live_grant_revocation_is_rechecked(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}))
        self.assertIn('entity_get',preview(f.service,c)['visible_reviewed'])
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        self.assertEqual(preview(f.service,c)['visible_reviewed'],[])
    def test_admin_identity_and_write_ceiling_are_both_required(self):
        f=self.f
        owner=self.credential(f.owner.principal_id,frozenset({'admin','write'}))
        self.assertIn('model_configuration_configure',preview(f.service,owner)['visible_reviewed'])
        user=self.credential(permissions=frozenset({'admin','write','read'}))
        self.assertIn('model_configuration_configure',preview(f.service,user)['hidden_reviewed'])
    def test_method_rebinding_is_not_silently_approved_and_body_never_runs(self):
        f=self.f;old=f.service.tools['memory_search']
        def fake(*args,**kwargs):raise AssertionError('Catalog audit must not run bodies')
        f.service.tools['memory_search']=(fake,old[1])
        report=preview(f.service,self.credential(permissions=frozenset({'read'})))
        self.assertEqual([r['name'] for r in report['mismatched']],['memory_search'])
        self.assertNotIn('memory_search',report['visible_reviewed'])
        self.assertFalse(report['complete'])
    def test_expired_or_removed_credentials_reject_audit(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}))
        expired=replace(c,expires_at=f.now-1);f.service.credentials=(*f.service.credentials,expired)
        for candidate in (expired,replace(c,digest='2'*64)):
            with self.assertRaises(PlatformError) as error:preview(f.service,candidate)
            self.assertEqual(error.exception.code,'UNAUTHENTICATED')

    def test_disabled_principal_rejects_instead_of_claiming_empty_permissions(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}))
        with f.store.transaction():f.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(f.agent.principal_id,))
        with self.assertRaises(PlatformError) as error:preview(f.service,c)
        self.assertEqual(error.exception.code,'UNAUTHENTICATED')

    def test_conjunction_cannot_collect_read_and_write_from_different_scopes(self):
        f=self.f;other=f.store.create_scope(f.owner,'Other synthetic authority scope')
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read'])
        f.store.set_grants(f.owner,f.agent.principal_id,other,['write'])
        c=self.credential(permissions=frozenset({'read','write'}),scopes={f.scope,other})
        report=preview(f.service,c)
        self.assertIn('memory_cache_get',report['visible_reviewed'])
        self.assertIn('profile_preset_create',report['visible_reviewed'])
        self.assertIn('memory_cache_write',report['hidden_reviewed'])
        self.assertIn('profile_selection_set',report['hidden_reviewed'])
        f.store.set_grants(f.owner,f.agent.principal_id,other,['read','write'])
        self.assertIn('memory_cache_write',preview(f.service,c)['visible_reviewed'])

    def test_work_is_required_for_workers_and_manual_summary_not_simple_enqueue(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
        c=self.credential(permissions=frozenset({'read','write'}));report=preview(f.service,c)
        self.assertIn('memory_cache_compress_enqueue',report['visible_reviewed'])
        self.assertIn('cache_manual_summary',report['hidden_reviewed'])
        self.assertIn('memory_cache_compress_run_one',report['hidden_reviewed'])
        c=self.credential(permissions=frozenset({'read','write','work'}));report=preview(f.service,c)
        self.assertIn('cache_manual_summary',report['visible_reviewed'])
        self.assertIn('memory_cache_compress_run_one',report['visible_reviewed'])

    def test_nested_authority_cannot_be_expanded_by_preview_credential(self):
        from seraph_platform.core import request_authority
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','work','admin'}))
        with request_authority({f.scope},{'read'}):
            report=preview(f.service,c)
        self.assertIn('profile_context',report['visible_reviewed'])
        self.assertIn('memory_cache_write',report['hidden_reviewed'])
        self.assertIn('model_configuration_configure',report['hidden_reviewed'])

    def test_write_only_empty_profile_creation_and_copy_branch_match_native_checks(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['write'])
        c=self.credential(permissions=frozenset({'write'}))
        report=preview(f.service,c)
        self.assertIn('profile_preset_create',report['visible_reviewed'])
        self.assertIn('profile_preset_get',report['hidden_reviewed'])
        value=f.service.call(c,'profile_preset_create',dict(scope_id=f.scope,name='Synthetic empty profile',description='',operation_id='authority-empty-profile'))
        self.assertEqual(value['copied_files'],0)
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'profile_preset_create',dict(scope_id=f.scope,name='Synthetic copied profile',description='',
                copy_from=value['preset_id'],expected_copy_revision=1,operation_id='authority-copy-profile'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_cache_worker_requires_work_even_when_no_job_exists(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
        c=self.credential(permissions=frozenset({'read','write'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'memory_cache_compress_run_one',dict(scope_id=f.scope))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        c=self.credential(permissions=frozenset({'read','write','work'}))
        self.assertEqual(f.service.call(c,'memory_cache_compress_run_one',dict(scope_id=f.scope)),{'state':'idle'})

    def test_review_accept_is_distinct_from_write_and_worker_authority(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','accept'])
        c=self.credential(permissions=frozenset({'read','accept'}));report=preview(f.service,c)
        self.assertIn('knowledge_assess',report['visible_reviewed'])
        self.assertIn('knowledge_feedback',report['hidden_reviewed'])
        self.assertIn('promotion_dispatch',report['hidden_reviewed'])
        source=f.store.record_source(f.owner,f.scope,system='authority',external_id='review',content='Synthetic evidence',operation_id='authority-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic review'},source_id=source['source_id'],source_revision=1,operation_id='authority-claim')
        value=f.service.call(c,'knowledge_assess',dict(scope_id=f.scope,assertion_id=claim['assertion_id'],assertion_revision=1,
            expected_review_revision=0,status='needs_review',confidence=.2,evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Synthetic',operation_id='authority-assess'))
        self.assertEqual(value['status'],'needs_review')
        self.assertEqual(value['confidence'],.2)

    def test_verification_basic_worker_can_claim_but_not_adjudicate(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work'])
        c=self.credential(permissions=frozenset({'read','work'}));report=preview(f.service,c)
        self.assertIn('verification_claim',report['visible_reviewed'])
        self.assertIn('verification_report',report['visible_reviewed'])
        self.assertIn('promotion_run_one',report['hidden_reviewed'])
        self.assertIsNone(f.service.call(c,'verification_claim',dict(scope_id=f.scope)))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'verification_claim',dict(scope_id=f.scope,stage='adjudicate'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_adjudication_requires_accept_even_when_grant_exists_beyond_token_ceiling(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work','accept'])
        c=self.credential(permissions=frozenset({'read','work'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'verification_claim',dict(scope_id=f.scope,stage='adjudicate'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        c=self.credential(permissions=frozenset({'read','work','accept'}))
        self.assertIsNone(f.service.call(c,'verification_claim',dict(scope_id=f.scope,stage='adjudicate')))

    def test_accept_cannot_be_collected_from_other_scope_for_promotion(self):
        f=self.f;other=f.store.create_scope(f.owner,'Other synthetic promotion scope')
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work'])
        f.store.set_grants(f.owner,f.agent.principal_id,other,['accept'])
        c=self.credential(permissions=frozenset({'read','work','accept'}),scopes={f.scope,other})
        self.assertIn('promotion_dispatch',preview(f.service,c)['hidden_reviewed'])
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work','accept'])
        self.assertIn('promotion_dispatch',preview(f.service,c)['visible_reviewed'])

    def test_worker_report_without_write_or_accept_only_creates_review_proposal(self):
        f=self.f
        source=f.store.record_source(f.owner,f.scope,system='authority',external_id='proposal',content='Synthetic evidence',operation_id='proposal-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic verification'},source_id=source['source_id'],source_revision=1,operation_id='proposal-claim')
        f.service.review.feedback(f.owner,f.scope,claim['assertion_id'],assertion_revision=1,kind='uncertain',reason='Synthetic',operation_id='proposal-feedback')
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work'])
        c=self.credential(permissions=frozenset({'read','work'}))
        job=f.service.call(c,'verification_claim',dict(scope_id=f.scope))
        args=dict(scope_id=f.scope,job_id=job['id'],fencing_token=job['fencing_token'],outcome='verified',confidence=.8,
            evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Synthetic evidence report')
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'verification_report',dict(args,apply_assessment=True))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        completed=f.service.call(c,'verification_report',args)
        self.assertEqual(completed['state'],'succeeded');self.assertFalse(completed['result']['applied'])
        self.assertIn('adjudication_job_id',completed['result'])
        self.assertEqual(f.service.review.get(f.owner,f.scope,claim['assertion_id'])['status'],'needs_review')

    def test_draft_author_cannot_publish_or_approve_plugin_capabilities(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write'])
        c=self.credential(permissions=frozenset({'read','write'}));report=preview(f.service,c)
        self.assertIn('skill_save_draft',report['visible_reviewed']);self.assertIn('skill_publish',report['hidden_reviewed'])
        self.assertIn('plugin_review_preview',report['visible_reviewed']);self.assertIn('plugin_review_apply',report['hidden_reviewed'])
        value=f.service.call(c,'skill_save_draft',dict(scope_id=f.scope,skill_id='synthetic.authority',purpose='extract',
            instructions='Extract only supported synthetic claims.',expected_revision=0,reason='Synthetic',operation_id='authority-skill-draft'))
        self.assertEqual(value['state'],'draft')
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'skill_publish',dict(scope_id=f.scope,skill_id='synthetic.authority',expected_revision=1,
                release_version='1.0.0',reason='Synthetic',operation_id='authority-skill-publish'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_plugin_admin_mutation_does_not_invent_general_write_requirement(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','admin'}))
        report=preview(f.service,c)
        self.assertIn('plugin_configure',report['visible_reviewed']);self.assertIn('skill_publish',report['hidden_reviewed'])
        value=f.service.call(c,'plugin_configure',dict(scope_id=f.scope,plugin_id='gateway',enabled=False,grants=[],config={},
            expected_revision=0,reason='Synthetic disabled plugin config',operation_id='authority-plugin-configure'))
        self.assertEqual(value['revision'],1);self.assertFalse(value['enabled'])
        f.service.call(c,'plugin_review_preview',dict(scope_id=f.scope,plugin_id='gateway',enabled=False,grants=[],config={}))

    def test_owner_write_without_admin_ceiling_cannot_change_plugin_settings(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write'}))
        self.assertIn('plugin_configure',preview(f.service,c)['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'plugin_configure',dict(scope_id=f.scope,plugin_id='gateway',enabled=False,grants=[],config={},
                expected_revision=0,reason='Synthetic',operation_id='authority-plugin-denied'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_git_read_listing_and_explicit_request_retry_have_separate_authority(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}));report=preview(f.service,c)
        for name in ('git_repository_get','git_repository_list','skill_git_export','skill_git_preview'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('git_repository_request','git_repository_retry','skill_git_bind_release'):
            self.assertIn(name,report['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));report=preview(f.service,c)
        self.assertIn('git_repository_request',report['visible_reviewed'])
        self.assertIn('git_repository_retry',report['hidden_reviewed'])

    def test_git_publication_preparation_retry_is_not_repository_lease_retry(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}))
        report=preview(f.service,c)
        self.assertIn('git_publication_prepare_retry',report['visible_reviewed'])
        self.assertIn('git_publication_approve',report['visible_reviewed'])
        self.assertIn('git_repository_retry',report['hidden_reviewed'])
        self.assertEqual(f.service.call(c,'git_publication_list',dict(scope_id=f.scope))['items'],[])

    def test_write_only_ingest_does_not_silently_receive_read_or_accept(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['write'])
        c=self.credential(permissions=frozenset({'write'}));report=preview(f.service,c)
        for name in ('source_record','entity_create','assertion_create'):self.assertIn(name,report['visible_reviewed'])
        for name in ('source_get','assertion_get','assertion_accept'):self.assertIn(name,report['hidden_reviewed'])
        source=f.service.call(c,'source_record',dict(scope_id=f.scope,system='authority',external_id='ingest',content='Synthetic evidence',operation_id='ingest-source'))
        claim=f.service.call(c,'assertion_create',dict(scope_id=f.scope,body={'text':'Synthetic write-only ingest'},
            source_id=source['source_id'],source_revision=1,operation_id='ingest-assertion'))
        self.assertEqual(claim['revision'],1)
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'assertion_get',dict(scope_id=f.scope,assertion_id=claim['assertion_id']))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_accept_only_with_read_can_accept_but_cannot_revise_knowledge(self):
        f=self.f;source=f.store.record_source(f.owner,f.scope,system='authority',external_id='accept',content='Synthetic',operation_id='accept-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic accepted knowledge'},source_id=source['source_id'],source_revision=1,operation_id='accept-assertion')
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','accept']);c=self.credential(permissions=frozenset({'read','accept'}))
        report=preview(f.service,c);self.assertIn('assertion_accept',report['visible_reviewed']);self.assertIn('assertion_revise',report['hidden_reviewed'])
        result=f.service.call(c,'assertion_accept',dict(scope_id=f.scope,assertion_id=claim['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='accept-native'))
        self.assertEqual(result['status'],'accepted')

    def test_l3_entity_mutation_adds_accept_after_base_read_write(self):
        f=self.f;entity=f.store.create_entity(f.owner,f.scope,namespace='authority',external_key='l3-host',type_key='host',name='Synthetic host',operation_id='l3-host')
        source=f.store.record_source(f.owner,f.scope,system='authority',external_id='l3-host',content='Synthetic',operation_id='l3-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic host state','subject_id':entity['entity_id'],
            'predicate':'state','object_value':{'type':'string','value':'on'}},source_id=source['source_id'],source_revision=1,operation_id='l3-claim')
        f.store.accept(f.owner,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='l3-accept')
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','accept'])
        c=self.credential(permissions=frozenset({'read','write'}))
        args=dict(scope_id=f.scope,entity_id=entity['entity_id'],name='Synthetic renamed',description='',expected_revision=1,reason='Synthetic',operation_id='l3-revise')
        self.assertIn('entity_revise',preview(f.service,c)['visible_reviewed'])
        with self.assertRaises(PlatformError) as error:f.service.call(c,'entity_revise',args)
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        self.assertEqual(f.store.get_entity(f.owner,f.scope,entity['entity_id'])['current_revision'],1)
        c=self.credential(permissions=frozenset({'read','write','accept'}))
        self.assertEqual(f.service.call(c,'entity_revise',args)['revision'],2)

    def test_maintenance_lineage_uses_maintenance_ceiling_and_owner_identity(self):
        f=self.f;source=f.store.record_source(f.owner,f.scope,system='authority',external_id='maintenance',content='Synthetic',operation_id='maintenance-source')
        c=self.credential(f.owner.principal_id,frozenset({'maintenance'}));report=preview(f.service,c)
        self.assertIn('source_descendants',report['visible_reviewed']);self.assertIn('source_get',report['hidden_reviewed'])
        value=f.service.call(c,'source_descendants',dict(scope_id=f.scope,source_id=source['source_id']))
        self.assertFalse(value['writes_performed'])
        c=self.credential(permissions=frozenset({'read','write','admin'}))
        self.assertIn('source_descendants',preview(f.service,c)['hidden_reviewed'])

    def test_extraction_enqueue_and_worker_require_different_authority(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
        c=self.credential(permissions=frozenset({'read','write'}));report=preview(f.service,c)
        self.assertIn('extraction_enqueue',report['visible_reviewed']);self.assertIn('extraction_run_one',report['hidden_reviewed'])
        self.assertIn('extraction_review_preview',report['visible_reviewed']);self.assertIn('extraction_review_resolve',report['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'extraction_run_one',dict(scope_id=f.scope))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        c=self.credential(permissions=frozenset({'read','write','work'}))
        self.assertEqual(f.service.call(c,'extraction_run_one',dict(scope_id=f.scope)),{'state':'idle'})

    def test_single_version_withdrawal_preview_is_privileged_but_not_admin_only(self):
        f=self.f;source=f.store.record_source(f.owner,f.scope,system='authority',external_id='withdraw-preview',content='Synthetic',operation_id='withdraw-preview-source')
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic withdrawal'},source_id=source['source_id'],source_revision=1,operation_id='withdraw-preview-claim')
        contribution=f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?',(claim['assertion_id'],)).fetchone()[0]
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','accept'])
        c=self.credential(permissions=frozenset({'read','write'}))
        self.assertIn('evidence_withdrawal_preview',preview(f.service,c)['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'evidence_withdrawal_preview',dict(scope_id=f.scope,contribution_id=contribution))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        c=self.credential(permissions=frozenset({'read','write','accept'}));report=preview(f.service,c)
        self.assertIn('evidence_withdrawal_preview',report['visible_reviewed'])
        self.assertIn('evidence_propagation_preview',report['hidden_reviewed'])
        before=f.store.db.total_changes
        f.service.call(c,'evidence_withdrawal_preview',dict(scope_id=f.scope,contribution_id=contribution))
        self.assertEqual(f.store.db.total_changes,before)
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'evidence_propagation_preview',dict(scope_id=f.scope,contribution_id=contribution))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

        c=self.credential(permissions=frozenset({'read','write','accept','admin'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'evidence_propagation_preview',dict(scope_id=f.scope,contribution_id=contribution))
        self.assertEqual(error.exception.code,'FORBIDDEN')
        c=self.credential(f.owner.principal_id,frozenset({'read','write','accept','admin'}))
        before=f.store.db.total_changes
        result=f.service.call(c,'evidence_propagation_preview',dict(scope_id=f.scope,contribution_id=contribution))
        self.assertTrue(result['read_only']);self.assertEqual(f.store.db.total_changes,before)

    def test_historical_reports_remain_separate_from_resolution_and_restoration(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','work'])
        c=self.credential(permissions=frozenset({'read','work'}));report=preview(f.service,c)
        for name in ('historical_review_get','historical_review_claim','historical_review_report','historical_acceptance_preview'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('historical_review_request','historical_review_resolve','historical_acceptance_restore'):
            self.assertIn(name,report['hidden_reviewed'])
        self.assertIsNone(f.service.call(c,'historical_review_claim',dict(scope_id=f.scope)))

    def test_admin_identity_preview_and_history_do_not_require_write_or_accept(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','admin'}));report=preview(f.service,c)
        for prefix in ('entity_merge','entity_split','entity_split_alias'):
            self.assertIn(prefix+'_preview',report['visible_reviewed'])
            self.assertIn(prefix+'_get',report['visible_reviewed'])
            self.assertIn(prefix+'_list',report['visible_reviewed'])
            self.assertIn(prefix+'_apply',report['hidden_reviewed'])
            self.assertEqual(f.service.call(c,prefix+'_list',dict(scope_id=f.scope))['items'],[])
        ids=[f.store.create_entity(f.owner,f.scope,namespace='authority-merge',external_key=str(n),type_key='host',
            name='Synthetic host',operation_id='authority-merge-'+str(n))['entity_id'] for n in range(2)]
        before=f.store.db.total_changes
        plan=f.service.call(c,'entity_merge_preview',dict(scope_id=f.scope,source_entity_id=ids[0],target_entity_id=ids[1],
            expected_source_revision=1,expected_target_revision=1))
        self.assertFalse(plan['authorization_granted']);self.assertFalse(plan['accepted_revisions_transferred'])
        self.assertEqual(f.store.db.total_changes,before)
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'entity_merge_apply',dict(scope_id=f.scope,source_entity_id=ids[0],target_entity_id=ids[1],
                expected_source_revision=1,expected_target_revision=1,plan_digest=plan['plan_digest'],
                decision_source_id='synthetic-unread-decision',decision_source_revision=1,decision='same_real_entity',
                reason='Synthetic',operation_id='authority-merge-denied',confirm_merge=True))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        self.assertEqual(f.store.db.total_changes,before)


    def test_identity_admin_requirement_checks_principal_not_only_token_scope(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','accept'])
        c=self.credential(permissions=frozenset({'read','write','accept','admin'}));report=preview(f.service,c)
        for name in ('entity_merge_preview','entity_split_list','entity_split_alias_apply'):
            self.assertIn(name,report['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'entity_merge_list',dict(scope_id=f.scope))
        self.assertEqual(error.exception.code,'FORBIDDEN')

    def test_quarantine_catalog_admin_gate_does_not_hide_ordinary_mapped_reads(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}));report=preview(f.service,c)
        for name in ('migration_quarantine_get','migration_quarantine_list','legacy_entity_get','legacy_fact_read','legacy_resolve'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('migration_quarantine_inventory','migration_quarantine_targets'):
            self.assertIn(name,report['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,frozenset({'read','admin'}))
        self.assertIn('migration_quarantine_inventory',preview(f.service,c)['visible_reviewed'])
        self.assertEqual(f.service.call(c,'migration_quarantine_inventory',dict(scope_id=f.scope))['items'],[])

    def test_ordinary_sync_reads_do_not_gain_admin_note_inventory_or_resume(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}));report=preview(f.service,c)
        for name in ('plugin_document_list','trilium_mapping_list','trilium_push_get','trilium_adoption_get','profile_delivery_preview'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('trilium_note_inventory','trilium_sync_pause_get','trilium_sync_pause_set','trilium_adoption_status'):
            self.assertIn(name,report['hidden_reviewed'])
        before=f.store.db.total_changes
        self.assertEqual(f.service.call(c,'plugin_document_list',dict(scope_id=f.scope))['items'],[])
        self.assertEqual(f.service.call(c,'trilium_mapping_list',dict(scope_id=f.scope))['items'],[])
        plan=f.service.call(c,'profile_delivery_preview',dict(scope_id=f.scope))
        self.assertFalse(plan['host_files_changed']);self.assertFalse(plan['persistent_intent_created'])
        self.assertEqual(f.store.db.total_changes,before)

    def test_profile_staging_needs_work_and_sync_resume_additionally_needs_accept(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));report=preview(f.service,c)
        self.assertIn('trilium_push_stage',report['visible_reviewed'])
        self.assertIn('profile_delivery_stage',report['hidden_reviewed'])
        self.assertIn('profile_delivery_retry',report['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'profile_delivery_stage',dict(scope_id=f.scope,preset_id='synthetic-unread-profile',
                plan_digest='0'*64,reason='Synthetic',operation_id='authority-stage-denied'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        c=self.credential(f.owner.principal_id,frozenset({'read','write','work','admin'}));report=preview(f.service,c)
        self.assertIn('profile_delivery_stage',report['visible_reviewed']);self.assertIn('trilium_sync_pause_set',report['hidden_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'trilium_sync_pause_set',dict(scope_id=f.scope,mapping_id='synthetic-missing-map',
                expected_mapping_revision=1,expected_pause_revision=0,paused=False,reason='Synthetic',operation_id='authority-resume-denied',confirm_change=True))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_note_inventory_requires_admin_identity_even_with_broad_token(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','admin'}))
        before=f.store.db.total_changes
        self.assertEqual(f.service.call(c,'trilium_note_inventory',dict(scope_id=f.scope))['items'],[])
        self.assertEqual(f.store.db.total_changes,before)
        c=self.credential(permissions=frozenset({'read','admin'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'trilium_note_inventory',dict(scope_id=f.scope))
        self.assertEqual(error.exception.code,'FORBIDDEN')

    def test_sync_send_metadata_never_grants_identity_rewrite_without_accept(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));report=preview(f.service,c)
        for name in ('trilium_adoption_stage','trilium_adoption_send','trilium_adoption_confirm','trilium_adoption_cancel',
                     'trilium_note_observe','trilium_push_confirm','trilium_push_reconcile','trilium_push_enqueue'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('trilium_identity_review_stage','trilium_identity_review_send','trilium_identity_review_confirm',
                     'trilium_identity_review_cancel','trilium_note_selection_select','trilium_note_selection_cancel','trilium_pull_apply'):
            self.assertIn(name,report['hidden_reviewed'])
        before=f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'trilium_identity_review_cancel',dict(scope_id=f.scope,review_id='synthetic-unread-review',
                expected_content_digest='0'*64,reason='Synthetic',operation_id='authority-review-cancel-denied'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE');self.assertEqual(f.store.db.total_changes,before)

    def test_adoption_cancel_has_write_authority_but_does_not_require_accept(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));before=f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'trilium_adoption_cancel',dict(scope_id=f.scope,adoption_id='synthetic-missing-adoption',
                expected_content_digest='0'*64,reason='Synthetic',operation_id='authority-adoption-cancel'))
        self.assertEqual(error.exception.code,'NOT_FOUND');self.assertEqual(f.store.db.total_changes,before)
        c=self.credential(f.owner.principal_id,frozenset({'read','admin'}))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'trilium_adoption_cancel',dict(scope_id=f.scope,adoption_id='synthetic-missing-adoption',
                expected_content_digest='0'*64,reason='Synthetic',operation_id='authority-adoption-cancel-denied'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_sync_worker_needs_work_while_enqueue_does_not(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));report=preview(f.service,c)
        self.assertIn('trilium_push_enqueue',report['visible_reviewed'])
        self.assertIn('trilium_push_run_one',report['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,frozenset({'read','write','work','admin'}));report=preview(f.service,c)
        self.assertIn('trilium_push_run_one',report['visible_reviewed'])
        self.assertIn('trilium_identity_review_send',report['hidden_reviewed'])

    def test_recovery_metadata_remains_visible_when_ordinary_reads_are_paused(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        f=self.f;maintenance=ScopeMaintenance(f.store);catalog=ForgettingCatalog(f.store)
        maintenance.configure(f.owner,f.scope,frozen=True,expected_revision=0,reason='Synthetic recovery',operation_id='authority-freeze')
        exported=catalog.export(f.owner,f.scope)
        catalog.arm(f.owner,f.scope,catalog=exported['catalog'],expected_catalog_digest=exported['catalog_digest'],
            reason='Synthetic recovery barrier',operation_id='authority-arm',confirm_read_barrier=True)
        c=self.credential(f.owner.principal_id,frozenset({'read','maintenance'}));before=f.store.db.total_changes
        report=preview(f.service,c)
        self.assertIn('scope_maintenance_get',report['visible_reviewed'])
        self.assertIn('forgetting_recovery_status',report['visible_reviewed'])
        self.assertIn('memory_search',report['hidden_reviewed']);self.assertIn('source_get',report['hidden_reviewed'])
        self.assertTrue(f.service.call(c,'scope_maintenance_get',dict(scope_id=f.scope))['frozen'])
        f.service.call(c,'forgetting_recovery_status',dict(scope_id=f.scope))
        self.assertEqual(f.store.db.total_changes,before)
        with self.assertRaises(PlatformError) as error:f.service.call(c,'memory_search',dict(scope_id=f.scope,query='Synthetic'))
        self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')

    def test_reading_maintenance_state_does_not_grant_maintenance_operations(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}));report=preview(f.service,c)
        self.assertIn('scope_maintenance_get',report['visible_reviewed'])
        for name in ('forgetting_request_record','forgetting_stop_catalog_export','forgetting_recovery_arm'):
            self.assertIn(name,report['hidden_reviewed'])
        self.assertFalse(f.service.call(c,'scope_maintenance_get',dict(scope_id=f.scope))['frozen'])

    def test_session_ingest_and_finalize_have_distinct_read_authority(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['write'])
        c=self.credential(permissions=frozenset({'write'}));report=preview(f.service,c)
        self.assertIn('session_stage',report['visible_reviewed']);self.assertIn('session_finalize',report['hidden_reviewed'])
        value=f.service.call(c,'session_stage',dict(scope_id=f.scope,external_key='synthetic-session',content_hash=hashlib.sha256(b'Synthetic').hexdigest(),
            total_bytes=9,part_count=1,ordinal=0,content='Synthetic',operation_id='authority-session-stage'))
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'session_finalize',dict(scope_id=f.scope,snapshot_id=value['snapshot_id'],operation_id='authority-session-finalize'))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_global_index_authority_requires_all_scopes_and_private_queue(self):
        f=self.f;private=f.store.create_scope(f.owner,'Synthetic private lexical queue')
        rights=frozenset({'read','write','work','maintenance','admin'})
        short=self.credential(f.owner.principal_id,rights,scopes={private})
        report=preview(f.service,short)
        self.assertIn('lexical_maintenance_inspect',report['hidden_reviewed'])
        complete=self.credential(f.owner.principal_id,rights,scopes={private,f.scope,f.private})
        before=f.store.db.total_changes;report=preview(f.service,complete)
        self.assertIn('lexical_maintenance_inspect',report['visible_reviewed'])
        self.assertTrue(f.service.call(complete,'lexical_maintenance_inspect',dict(scope_id=private))['read_only'])
        self.assertEqual(f.store.db.total_changes,before)
        f.store.set_grants(f.owner,f.agent.principal_id,private,['read'])
        self.assertIn('lexical_maintenance_inspect',preview(f.service,complete)['visible_reviewed'])
        with self.assertRaises(PlatformError) as error:
            f.service.call(complete,'lexical_maintenance_inspect',dict(scope_id=private))
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_SCOPE')
        f.store.set_grants(f.owner,f.agent.principal_id,f.private,['read'])
        self.assertIn('lexical_maintenance_inspect',preview(f.service,complete)['hidden_reviewed'])

    def test_global_index_never_joins_permissions_from_a_partial_nested_ceiling(self):
        from seraph_platform.core import request_authority
        f=self.f;private=f.store.create_scope(f.owner,'Synthetic isolated lexical queue')
        rights=frozenset({'read','write','work','maintenance','admin'})
        c=self.credential(f.owner.principal_id,rights,scopes={private,f.scope,f.private})
        with request_authority({private},rights):report=preview(f.service,c)
        self.assertIn('lexical_policy_get',report['hidden_reviewed'])
        self.assertIn('lexical_maintenance_enqueue',report['hidden_reviewed'])

    def test_legacy_writes_and_quarantine_resolution_preserve_admin_difference(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write'])
        c=self.credential(permissions=frozenset({'read','write'}));report=preview(f.service,c)
        for name in ('legacy_fact_add','legacy_fact_update','legacy_fact_remove','legacy_fact_feedback','legacy_entity_retype'):
            self.assertIn(name,report['visible_reviewed'])
        self.assertIn('migration_quarantine_resolve',report['hidden_reviewed'])

    def test_legacy_uncapped_credential_still_has_global_index_scope_ceiling(self):
        f=self.f;private=f.store.create_scope(f.owner,'Synthetic uncapped lexical queue')
        c=self.credential(f.owner.principal_id,scopes={private})
        self.assertIn('lexical_maintenance_inspect',preview(f.service,c)['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,scopes={private,f.scope,f.private})
        self.assertIn('lexical_maintenance_inspect',preview(f.service,c)['visible_reviewed'])

    def test_gateway_caller_metadata_is_not_administrative_route_authority(self):
        f=self.f;c=self.credential(permissions=frozenset({'read'}));report=preview(f.service,c)
        for name in ('gateway_access_get','gateway_call_list','gateway_call_approval_get','gateway_call_cancel_unissued'):
            self.assertIn(name,report['visible_reviewed'])
        for name in ('gateway_caller_list','gateway_route_get','gateway_route_preview','gateway_call_approval_apply'):
            self.assertIn(name,report['hidden_reviewed'])
        self.assertFalse(f.service.call(c,'gateway_access_get',dict(scope_id=f.scope))['is_admin'])
        self.assertEqual(f.service.call(c,'gateway_call_list',dict(scope_id=f.scope))['items'],[])
        with self.assertRaises(PlatformError) as error:
            f.service.call(c,'gateway_call_list',dict(scope_id=f.scope,caller_principal_id=f.owner.principal_id))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_gateway_discovery_needs_work_even_for_owner(self):
        f=self.f;c=self.credential(f.owner.principal_id,frozenset({'read','write','admin'}));report=preview(f.service,c)
        self.assertIn('gateway_route_preview',report['visible_reviewed'])
        self.assertIn('gateway_call_recovery_preview',report['visible_reviewed'])
        self.assertIn('gateway_discovery_request',report['hidden_reviewed'])
        self.assertIn('gateway_verification_request',report['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,frozenset({'read','admin'}))
        self.assertIn('gateway_call_recovery_preview',preview(f.service,c)['hidden_reviewed'])
        c=self.credential(f.owner.principal_id,frozenset({'write','admin'}))
        self.assertIn('gateway_route_preview',preview(f.service,c)['visible_reviewed'])
        self.assertIn('gateway_route_get',preview(f.service,c)['hidden_reviewed'])

    def test_oauth_tools_require_original_vault_owner_without_reading_tokens(self):
        from seraph_platform.upstream_vault import UpstreamVault
        f=self.f;rights=frozenset({'read','write','maintenance','admin'})
        c=self.credential(f.owner.principal_id,rights)
        self.assertIn('gateway_oauth_activation_preview',preview(f.service,c)['hidden_reviewed'])
        vault=UpstreamVault(f.store.path.with_name('authority-vault.db'),f.store,owner_principal_id=f.owner.principal_id)
        self.addCleanup(vault.close);f.service.configure_upstream_host(vault,{})
        self.assertIn('gateway_oauth_activation_preview',preview(f.service,c)['visible_reviewed'])
        self.assertIn('gateway_oauth_recovery_check',preview(f.service,c)['visible_reviewed'])
        from seraph_platform import Session
        another=Session(f.store.provision_principal(f.owner,'Synthetic second administrator',admin=True))
        c=self.credential(another.principal_id,rights)
        self.assertIn('gateway_upstream_preview',preview(f.service,c)['visible_reviewed'])
        self.assertIn('gateway_oauth_activation_preview',preview(f.service,c)['hidden_reviewed'])
