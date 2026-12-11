"""Explicit evidence attachment preserves exact retained meaning and provenance."""
from dataclasses import replace
import unittest
import test_interpretation_revision as fixtures
from seraph_platform.candidate_evidence_target import CandidateEvidenceTarget
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.trust import EvidenceTrust
from seraph_platform.core import digest
from seraph_platform import PlatformError

class CandidateEvidenceTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InterpretationRevisionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store
  self.extra=self.store.record_source(self.f.admin,self.f.scope,system='synthetic',external_id='explicit-new-evidence',content='Synthetic additional original evidence',operation_id='explicit-new-evidence')['source_id'];EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,self.extra,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='explicit-original',origin_ref='synthetic-explicit',reason='Reviewed explicit original',operation_id='explicit-original-proof')
 def frame(self):
  body=dict(self.h.original['body'],text='Corrected text retaining endpoints');result=self.h.revise(body);current=self.store.get_assertion(self.f.admin,self.f.scope,self.h.aid);meaning=AssertionInterpretation(self.store)._interpret_in_snapshot(self.f.scope,self.h.aid,2)
  payload=dict(assertion_id=self.h.aid,body=body,source_id=self.h.source,source_revision=1,expected_revision=1,reason='Synthetic ordinary correction')
  return CandidateEvidenceTarget(self.store,self.store._transaction_token,self.f.admin.principal_id,self.f.scope,self.h.aid,2,digest(current['body']),digest(meaning),'revise-pinned',payload,((self.extra,1),)),current['body']
 def attach(self,frame,body,**kw):return self.store._create_assertion(self.f.admin,self.f.scope,body=body,source_id=kw.get('source',self.extra),source_revision=1,operation_id='explicit-candidate-attachment',_candidate=frame)
 def test_exact_attachment_keeps_retained_meaning_and_attributed_native_origin(self):
  with self.store.transaction():
   frame,body=self.frame();before=AssertionInterpretation(self.store)._interpret_in_snapshot(self.f.scope,self.h.aid,2);value=self.attach(frame,body);self.assertEqual(value,dict(assertion_id=self.h.aid,revision=2));self.assertEqual(before,AssertionInterpretation(self.store)._interpret_in_snapshot(self.f.scope,self.h.aid,2))
  record=self.store.get_assertion(self.f.admin,self.f.scope,self.h.aid);self.assertEqual(len(record['evidence']),2);row=self.store.db.execute('SELECT origin_kind,assertion_revision FROM evidence_contributions WHERE operation_id=?',('explicit-candidate-attachment',)).fetchone();self.assertEqual(tuple(row),('assertion.create',2));self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
 def test_capability_cannot_cross_transaction_boundary(self):
  with self.store.transaction():frame,body=self.frame()
  before=list(self.store.db.iterdump())
  with self.store.transaction(),self.assertRaises(PlatformError):self.attach(frame,body)
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_unlisted_source_cannot_be_added(self):
  with self.store.transaction():
   frame,body=self.frame();before=list(self.store.db.iterdump())
   with self.assertRaises(PlatformError):self.attach(frame,body,source=self.h.source)
   self.assertEqual(before,list(self.store.db.iterdump()))
 def test_body_or_origin_receipt_mismatch_cannot_be_attached(self):
  with self.store.transaction():
   frame,body=self.frame();before=list(self.store.db.iterdump())
   for bad,document in ((frame,dict(body,text='Different body')),(replace(frame,revision_payload=dict(frame.revision_payload,reason='Wrong original reason')),body),(replace(frame,principal_id='wrong'),body)):
    with self.assertRaises(PlatformError):self.attach(bad,document)
    self.assertEqual(before,list(self.store.db.iterdump()))
 def test_normal_ingestion_cannot_receive_private_target_argument(self):
  with self.store.transaction():
   frame,body=self.frame()
   with self.assertRaises(TypeError):self.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.extra,source_revision=1,operation_id='not-public',_candidate=frame)
