import unittest
from seraph_platform import PlatformError
import test_retrieval as fixtures

class CanonicalAssertionTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.counter=0;self.ids=[]
  for n in range(3):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='canonical-claim',external_key=str(n),type_key='host',name='Synthetic',operation_id='claim-entity-'+str(n))['entity_id'])
  self.source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='canonical',content='Synthetic',operation_id='claim-source')['source_id']
 def edge(self,a,b):
  with self.f.store.transaction():
   self.f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(a,self.f.scope,b,'active','Synthetic','edge-'+a,0))
   self.f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,self.f.scope))
 def body(self,subject,target=None):
  result={'text':'Synthetic','subject_id':subject,'predicate':'uses'}
  result.update({'object_entity_id':target} if target else {'object_value':{'type':'string','value':'value'}})
  return result
 def create(self,body,op=None):
  self.counter+=1
  return self.f.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.source,source_revision=1,operation_id=op or 'claim-'+str(self.counter))
 def revise(self,claim,body):
  return self.f.store.revise_assertion(self.f.admin,self.f.scope,claim['assertion_id'],body=body,source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic',operation_id='revise-canonical')
 def fails(self,call):
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS')
 def test_new_subject_and_object_are_canonicalized_before_identity(self):
  a,b,c=self.ids;self.edge(a,b)
  first=self.create(self.body(a,c));second=self.create(self.body(b,c));self.assertEqual(first,second)
  body=self.f.store.get_assertion(self.f.admin,self.f.scope,first['assertion_id'])['body'];self.assertEqual(body['subject_id'],b)
  other=self.create(self.body(c,a));self.assertEqual(other,self.create(self.body(c,b)))
 def test_old_body_is_not_silently_rewritten_or_reused(self):
  a,b,_=self.ids;old=self.create(self.body(a));self.edge(a,b);before=self.f.store.db.total_changes
  self.fails(lambda:self.create(self.body(b)));self.assertEqual(before,self.f.store.db.total_changes)
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,old['assertion_id'])['body']['subject_id'],a)
 def test_explicit_revision_retains_history_and_old_acceptance(self):
  a,b,_=self.ids;claim=self.create(self.body(a))
  self.f.store.accept(self.f.admin,self.f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-old')
  self.edge(a,b);self.revise(claim,self.body(a))
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,claim['assertion_id'],1)['body']['subject_id'],a)
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,claim['assertion_id'],2)['body']['subject_id'],b)
  self.assertEqual(self.f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(claim['assertion_id'],)).fetchone()[0],1)
  self.assertEqual(self.create(self.body(a))['revision'],2)
 def test_two_existing_assertions_are_not_implicitly_combined(self):
  a,b,_=self.ids;first=self.create(self.body(a));self.create(self.body(b));self.edge(a,b)
  self.fails(lambda:self.create(self.body(b)));self.fails(lambda:self.revise(first,self.body(a)))
 def test_prior_receipt_replays_before_endpoint_normalization(self):
  a,b,_=self.ids;body=self.body(a);old=self.create(body,'old-receipt');self.edge(a,b)
  self.assertEqual(self.create(body,'old-receipt'),old)
 def test_historical_key_stays_reserved_after_endpoint_revision(self):
  a,b,c=self.ids;old=self.create(self.body(a));self.revise(old,self.body(c));self.edge(a,b)
  self.fails(lambda:self.create(self.body(b)))
 def test_json_types_remain_distinct(self):
  a,b,_=self.ids;self.edge(a,b);one=self.body(a);two=self.body(b)
  one['object_value']={'type':'json','value':1};two['object_value']={'type':'json','value':True}
  self.assertNotEqual(self.create(one)['assertion_id'],self.create(two)['assertion_id'])

 def test_complete_alias_and_key_budgets_reject_partial_checks(self):
  from unittest.mock import patch
  a,b,_=self.ids;self.create(self.body(a));different=self.body(a);different['object_value']['value']='other';self.create(different);self.edge(a,b)
  for constant in ('ALIAS_LIMIT','KEY_LIMIT'):
   before=self.f.store.db.total_changes
   with patch('seraph_platform.assertion_identity.'+constant,1),self.assertRaises(PlatformError) as error:self.create(self.body(b))
   self.assertEqual(error.exception.code,'ASSERTION_IDENTITY_LIMIT');self.assertEqual(before,self.f.store.db.total_changes)

 def test_redirect_does_not_silently_introduce_self_relation(self):
  a,b,_=self.ids;self.edge(a,b);before=self.f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.create(self.body(a,b))
  self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.f.store.db.total_changes)
