"""Held proposals keep raw IDs while explicit review pins current identity paths."""
import json,unittest
from seraph_platform import PlatformError
from seraph_platform.entity_redirects import EntityRedirects
import test_extraction as fixtures

class ReviewIdentityTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.ExtractionTests();f.setUp();self.addCleanup(f.doCleanups)
  self.ids=[f.store.create_entity(f.admin,f.scope,namespace='review-host',external_key=str(i),type_key='host',name='Synthetic host',operation_id='review-host-'+str(i))['entity_id'] for i in range(3)]
  self.quote='Service uses Host.';self.target=None
 def body(self,subject=None):return dict(text=self.quote,subject_id=subject or self.ids[0],predicate='state',object_value={'type':'string','value':'ready'})
 def held(self,body=None):
  raw=body or self.body();f=self.f
  class Model:
   def language(_,values,*,instructions,content):
    request=json.loads(content);return json.dumps({'schema':'seraph.extraction/1','facts':[{'body':raw,'evidence':{'segment_id':request['segments'][0]['id'],'quote':self.quote}}]})
  f.extraction.transport=Model();self.job=f.enqueue();self.assertEqual(f.process()['state'],'succeeded')
  saved=f.extraction.get(f.admin,f.scope,self.job['id']);self.assertEqual(saved['result']['review'][0]['reason'],'ENTITY_ID_UNRESOLVED')
  return saved
 def make_target(self,body=None):
  f=self.f;source=f.store.record_source(f.admin,f.scope,system='review.identity',external_id='target',content=self.quote,operation_id='review-target-source')
  self.target=f.store.create_assertion(f.admin,f.scope,body=body or self.body(self.ids[1]),source_id=source['source_id'],source_revision=1,operation_id='review-target')
  self.target_source=source;return self.target
 def transition(self,target,revision,state='active'):
  f=self.f
  with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=self.ids[0],target_id=target,state=state,expected_redirect_revision=revision,expected_source_revision=1,expected_target_revision=1 if target else None,reason='Synthetic identity fixture',operation_id='review-path-'+str(revision))
 def plan(self):return self.f.extraction.review_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target['assertion_id'])
 def link(self,plan):return self.f.extraction.review_resolve(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=self.target['assertion_id'],preview_digest=plan['preview_digest'],reason='Synthetic explicit current identity review',operation_id='review-identity-link')
 def test_current_alias_matches_existing_canonical_target_without_rewriting_report_or_granting_trust(self):
  f=self.f;saved=self.held();self.make_target();self.transition(self.ids[1],0);before=f.store.db.total_changes;plan=self.plan()
  self.assertEqual(plan['schema'],'seraph.extraction-review-preview/3');self.assertEqual(plan['blockers'],[]);self.assertEqual(f.store.db.total_changes,before)
  identity=plan['endpoint_identity']['proposal']['subject_id'];self.assertEqual(identity['requested_id'],self.ids[0]);self.assertEqual(identity['canonical_id'],self.ids[1])
  count=f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
  accepted=f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0];result=self.link(plan)
  self.assertEqual(result['linked_assertion'],self.target);self.assertFalse(result['assessment_applied']);self.assertFalse(result['promoted'])
  self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],count)
  self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],accepted)
  self.assertEqual(f.extraction.get(f.admin,f.scope,self.job['id']),saved)
 def test_same_canonical_id_with_new_path_history_invalidates_old_preview(self):
  self.held();self.make_target();self.transition(self.ids[1],0);old=self.plan()
  self.transition(None,1,'released');self.transition(self.ids[1],2);new=self.plan();self.assertEqual(new['blockers'],[])
  self.assertNotEqual(old['preview_digest'],new['preview_digest'])
  with self.assertRaises(PlatformError) as error:self.link(old)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(len(self.f.store.get_assertion(self.f.admin,self.f.scope,self.target['assertion_id'])['evidence']),1)
 def test_entity_revision_change_without_assertion_change_invalidates_old_preview(self):
  f=self.f;self.held();self.make_target();self.transition(self.ids[1],0);old=self.plan()
  f.store.revise_entity(f.admin,f.scope,self.ids[0],name='Synthetic renamed alias',description='',expected_revision=1,reason='Synthetic later alias metadata',operation_id='review-alias-revision')
  self.assertNotEqual(old['preview_digest'],self.plan()['preview_digest'])
  with self.assertRaises(PlatformError) as error:self.link(old)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
 def test_noncanonical_current_target_requires_explicit_revision_before_link(self):
  f=self.f;self.held();self.make_target(self.body());self.transition(self.ids[1],0);old=self.plan()
  self.assertIn('TARGET_CANONICAL_REVISION_REQUIRED',old['blockers'])
  with self.assertRaises(PlatformError) as error:self.link(old)
  self.assertEqual(error.exception.code,'REVIEW_REQUIRED')
  current=f.store.get_assertion(f.admin,f.scope,self.target['assertion_id'])
  self.target=f.store.revise_assertion(f.admin,f.scope,self.target['assertion_id'],body=current['body'],source_id=self.target_source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic explicit canonical revision',operation_id='review-target-canonical')
  plan=self.plan();self.assertEqual(plan['blockers'],[]);self.assertEqual(self.link(plan)['linked_assertion'],self.target)
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.target['assertion_id'],1)['body']['subject_id'],self.ids[0])
 def test_canonical_self_relation_is_a_readonly_blocker(self):
  raw=dict(text=self.quote,subject_id=self.ids[0],predicate='uses',object_entity_id=self.ids[1]);self.held(raw)
  self.make_target({**raw,'subject_id':self.ids[1]});self.transition(self.ids[1],0);plan=self.plan()
  self.assertIn('CANONICAL_SELF_RELATION_REVIEW_REQUIRED',plan['blockers'])
  with self.assertRaises(PlatformError):self.link(plan)
 def test_distinct_reserved_owners_remain_ambiguous_after_alias_resolution(self):
  f=self.f;self.held();self.make_target()
  other=f.store.create_assertion(f.admin,f.scope,body=self.body(),source_id=self.target_source['source_id'],source_revision=1,operation_id='review-other-owner')
  changed=self.body();changed['object_value']={'type':'string','value':'changed'}
  f.store.revise_assertion(f.admin,f.scope,other['assertion_id'],body=changed,source_id=self.target_source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic reserved historical owner',operation_id='review-other-change')
  self.transition(self.ids[1],0);plan=self.plan();self.assertIn('ASSERTION_IDENTITY_AMBIGUOUS',plan['blockers'])
  with self.assertRaises(PlatformError):self.link(plan)
