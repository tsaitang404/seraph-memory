"""Pending-only cohorts cannot become a reusable or cross-window read cache."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
import unittest
from seraph_platform.read_request_batches import PendingReadBatches


class PendingReadBatchTests(unittest.TestCase):
    def test_sealing_excludes_later_arrivals_even_before_result_is_ready(self):
        groups=PendingReadBatches()
        owner=groups.join(b'caller-A/query');follower=groups.join(b'caller-A/query')
        other=groups.join(b'caller-B/query')
        self.assertTrue(owner.producer);self.assertFalse(follower.producer);self.assertTrue(other.producer)
        self.assertFalse(follower.wait_started());self.assertEqual(follower.outcome().state,'pending')
        with patch('seraph_platform.read_request_batches.monotonic',return_value=100.0):
            self.assertEqual(owner.seal(),100.0)
        later=groups.join(b'caller-A/query');self.assertTrue(later.producer)
        owner.finish({'version':'earlier'});self.assertEqual(follower.outcome().value,{'version':'earlier'})
        self.assertEqual(later.outcome().state,'pending');later.seal();later.finish({'version':'later'})
        self.assertEqual(later.outcome().value,{'version':'later'})
        with self.assertRaises(RuntimeError):owner.seal()
        with self.assertRaises(RuntimeError):owner.finish({'version':'overwrite'})
        for ticket in (owner,follower,other,later):ticket.release()
        self.assertEqual(groups.statistics()['live_groups'],0)
        self.assertEqual(groups.statistics()['retained_key_bytes'],0)

    def test_recipients_and_original_result_do_not_share_mutable_objects(self):
        groups=PendingReadBatches();owner=groups.join(b'one');first=groups.join(b'one');second=groups.join(b'one')
        value={'items':[{'text':'中文 Straße a\0b','nested':[1,.125,None]}]}
        owner.seal();self.assertTrue(owner.finish(value))
        value['items'][0]['text']='producer mutation'
        a=first.outcome().value;a['items'][0]['nested'].append('recipient mutation')
        b=second.outcome().value
        self.assertEqual(b,{'items':[{'text':'中文 Straße a\0b','nested':[1,.125,None]}]})
        self.assertNotIn('中文',repr(second.outcome()))
        for ticket in (owner,first,second):ticket.release()
        self.assertEqual(groups.statistics()['retained_payload_bytes'],0)
        self.assertFalse(first.release())
        with self.assertRaises(RuntimeError):first.outcome()

    def test_only_the_producer_can_seal_complete_or_abort(self):
        groups=PendingReadBatches();owner=groups.join(b'key');follower=groups.join(b'key')
        for action in (follower.seal,lambda:follower.finish({'a':1}),follower.abort):
            with self.assertRaises(PermissionError):action()
        with self.assertRaises(RuntimeError):owner.finish({'too':'early'})
        owner.abort();self.assertFalse(owner.abort())
        self.assertFalse(follower.wait_started());self.assertEqual(follower.outcome().state,'aborted')
        owner.release();follower.release()
        self.assertEqual(groups.statistics()['participants'],0)

    def test_oversize_or_unserializable_values_require_independent_reads(self):
        deep={};current=deep
        for _ in range(1200):current['next']={};current=current['next']
        for value in ({'large':'x'*1000},{'unsupported':object()},{'bad':float('nan')},{'cycle':None},deep):
            if 'cycle' in value:value['cycle']=value
            groups=PendingReadBatches(max_result_bytes=1048576 if value is deep else 256)
            owner=groups.join(b'key');follower=groups.join(b'key');owner.seal()
            self.assertFalse(owner.finish(value));self.assertEqual(follower.outcome().state,'independent')
            self.assertIsNone(follower.outcome().value)
            self.assertEqual(groups.statistics()['retained_payload_bytes'],0)
            owner.release();follower.release()

    def test_cancelled_participant_frees_its_own_admission_without_settling_group(self):
        groups=PendingReadBatches(limit=2);owner=groups.join(b'key');first=groups.join(b'key')
        with self.assertRaises(RuntimeError):groups.join(b'new')
        self.assertEqual(first.outcome(timeout=0).state,'pending');first.release()
        second=groups.join(b'key');self.assertFalse(second.producer)
        owner.seal();owner.finish({'ok':True});owner.release()
        self.assertEqual(second.outcome().value,{'ok':True});second.release()
        self.assertEqual(groups.statistics()['participants'],0)

    def test_owner_exception_aborts_followers_without_retaining_exception_details(self):
        groups=PendingReadBatches();owner=groups.join(b'key');follower=groups.join(b'key')
        with self.assertRaisesRegex(ValueError,'synthetic'):
            with owner:
                owner.seal();raise ValueError('synthetic private failure')
        outcome=follower.outcome();self.assertEqual(outcome.state,'aborted');self.assertIsNone(outcome.value)
        self.assertNotIn('private',repr(outcome));follower.release()
        self.assertEqual(groups.statistics()['live_groups'],0)

    def test_close_aborts_pending_groups_but_allows_sealed_groups_to_drain(self):
        groups=PendingReadBatches();pending=groups.join(b'pending');sealed=groups.join(b'sealed');sealed.seal()
        groups.close();groups.close()
        self.assertEqual(pending.outcome().state,'aborted')
        with self.assertRaises(RuntimeError):groups.join(b'new')
        self.assertTrue(sealed.finish({'drained':True}));self.assertEqual(sealed.outcome().value,{'drained':True})
        pending.release();sealed.release()
        self.assertEqual(groups.statistics(),{'participants':0,'open_groups':0,'live_groups':0,'retained_key_bytes':0,'retained_payload_bytes':0,'closed':True})

    def test_waiters_wake_on_completion_and_receive_separate_values(self):
        groups=PendingReadBatches();owner=groups.join(b'key');followers=[groups.join(b'key') for _ in range(3)]
        entered=[Event() for _ in followers]
        def receive(number):
            with followers[number] as ticket:
                entered[number].set();self.assertTrue(ticket.wait_started(2));return ticket.outcome(2)
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures=[executor.submit(receive,n) for n in range(3)]
            for event in entered:self.assertTrue(event.wait(2))
            owner.seal();owner.finish({'items':[1,2]})
            results=[future.result(2) for future in futures]
        self.assertTrue(all(result.state=='shared' for result in results))
        self.assertIsNot(results[0].value,results[1].value)
        owner.release();self.assertEqual(groups.statistics()['participants'],0)

    def test_key_admission_and_wait_bounds_do_not_mutate_registry(self):
        for kwargs in ({'limit':True},{'limit':11},{'max_key_bytes':0},{'max_result_bytes':255},{'max_result_bytes':1048577}):
            with self.assertRaises(ValueError):PendingReadBatches(**kwargs)
        groups=PendingReadBatches(max_key_bytes=4)
        for key in ('text',b'',b'12345'):
            with self.assertRaises(ValueError):groups.join(key)
        self.assertEqual(groups.statistics()['participants'],0)
        owner=groups.join(b'key')
        for timeout in (True,-1,6,float('inf'),float('nan')):
            with self.assertRaises(ValueError):owner.outcome(timeout)
        owner.release();self.assertEqual(groups.statistics()['retained_key_bytes'],0)

    def test_late_serialization_cannot_overwrite_an_aborted_or_new_group(self):
        groups=PendingReadBatches();owner=groups.join(b'key');follower=groups.join(b'key');owner.seal()
        entered=Event();release=Event();encode=groups._encode
        def blocked(value):
            entered.set()
            if not release.wait(2):raise RuntimeError('Synthetic serialization gate expired')
            return encode(value)
        with patch.object(groups,'_encode',side_effect=blocked),ThreadPoolExecutor(max_workers=1) as executor:
            future=executor.submit(owner.finish,{'stale':'result'})
            try:
                self.assertTrue(entered.wait(2));owner.abort()
                newer=groups.join(b'key');self.assertTrue(newer.producer)
            finally:release.set()
            with self.assertRaisesRegex(RuntimeError,'already settled'):future.result(2)
        self.assertEqual(follower.outcome().state,'aborted')
        newer.seal();newer.finish({'current':'result'})
        self.assertEqual(newer.outcome().value,{'current':'result'})
        for ticket in (owner,follower,newer):ticket.release()
        self.assertEqual(groups.statistics()['retained_payload_bytes'],0)

    def test_close_wakes_a_waiting_pending_recipient(self):
        groups=PendingReadBatches();owner=groups.join(b'key');follower=groups.join(b'key');entered=Event()
        def receive():
            entered.set();return follower.outcome(2)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future=executor.submit(receive);self.assertTrue(entered.wait(2));groups.close()
            self.assertEqual(future.result(2).state,'aborted')
        owner.release();follower.release()
        self.assertEqual(groups.statistics()['participants'],0)

    def test_participant_cancelled_during_decode_cannot_return_a_result(self):
        import json
        groups=PendingReadBatches();owner=groups.join(b'key');follower=groups.join(b'key')
        owner.seal();owner.finish({'private':'synthetic result'})
        entered=Event();release=Event();loads=json.loads
        def blocked(payload):
            entered.set()
            if not release.wait(2):raise RuntimeError('Synthetic decode gate expired')
            return loads(payload)
        with patch('seraph_platform.read_request_batches.json.loads',side_effect=blocked),ThreadPoolExecutor(max_workers=1) as executor:
            future=executor.submit(follower.outcome)
            try:self.assertTrue(entered.wait(2));follower.release()
            finally:release.set()
            with self.assertRaisesRegex(RuntimeError,'no longer active'):future.result(2)
        owner.release();self.assertEqual(groups.statistics()['retained_payload_bytes'],0)
