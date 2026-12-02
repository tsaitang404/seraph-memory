"""Temporal certificates preserve canonical boundaries, not authority or DB state."""
from datetime import datetime, timezone
import random
import unittest
from seraph_platform.retrieval_time import TemporalEligibility


class TemporalEligibilityTests(unittest.TestCase):
    def iso(self, value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()

    def test_future_excluded_candidates_still_close_the_reuse_interval(self):
        window=TemporalEligibility(1800000000)
        self.assertTrue(window.observe({'valid_until':self.iso(1800000002)}))
        self.assertFalse(window.observe({'valid_from':self.iso(1800000000.25),'valid_until':self.iso(1800000001)}))
        self.assertEqual(window.next_transition,self.iso_datetime(1800000000.25))
        self.assertTrue(window.time_unchanged(1800000000.249999))
        self.assertFalse(window.time_unchanged(1800000000.25))
        self.assertFalse(window.time_unchanged(1799999999.999999))

    def iso_datetime(self,value):
        return datetime.fromtimestamp(value,timezone.utc)

    def test_start_inclusive_end_exclusive_and_unbounded(self):
        now=1800000000
        for body,expected in [({},True),({'valid_from':None,'valid_until':None},True),
                ({'valid_from':self.iso(now)},True),({'valid_until':self.iso(now)},False),
                ({'valid_from':self.iso(now+.000001)},False),({'valid_until':self.iso(now+.000001)},True)]:
            self.assertIs(TemporalEligibility(now).observe(body),expected)
        window=TemporalEligibility(now);window.observe({})
        self.assertIsNone(window.next_transition);self.assertTrue(window.time_unchanged(now+1000000))
        for invalid in [float('nan'),float('inf'),None,'now']:
            self.assertFalse(window.time_unchanged(invalid))

    def test_timezone_offsets_and_input_bodies_are_preserved(self):
        body={'valid_from':'2027-01-15T09:00:00+09:00','valid_until':'2027-01-15T09:00:01+09:00'}
        original=dict(body);now=datetime.fromisoformat(body['valid_from']).timestamp()
        window=TemporalEligibility(now);self.assertTrue(window.observe(body))
        self.assertTrue(window.time_unchanged(now+.5));self.assertFalse(window.time_unchanged(now+1));self.assertEqual(body,original)

    def test_differential_decisions_and_interval_validity(self):
        rng=random.Random(618);base=1800000000
        for _ in range(2000):
            now=base+rng.randint(-100,100)/8
            start=None if rng.randrange(3)==0 else base+rng.randint(-200,200)/8
            end=None if rng.randrange(3)==0 else (start if start is not None else base)+rng.randint(1,200)/8
            body={'valid_from':None if start is None else self.iso(start),'valid_until':None if end is None else self.iso(end)}
            window=TemporalEligibility(now)
            def canonical(at):
                dt=self.iso_datetime(at)
                return not any(body.get(key) and ((datetime.fromisoformat(body[key])>dt) if key=='valid_from' else (datetime.fromisoformat(body[key])<=dt)) for key in ('valid_from','valid_until'))
            result=window.observe(body);self.assertEqual(result,canonical(now))
            for delta in [-.000001,0,.000001,.125,1,100]:
                later=now+delta
                if window.time_unchanged(later):self.assertEqual(canonical(later),result)
