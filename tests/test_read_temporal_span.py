"""A span proves stable time decisions, not positive truth, DB state or access."""
from contextlib import ExitStack
from contextvars import copy_context
from datetime import datetime,timezone
from threading import Thread
from unittest.mock import patch
import unittest
import random
from seraph_platform.retrieval_time import TemporalEligibility
from seraph_platform.read_temporal_span import ReadTemporalSpan
from seraph_platform import read_temporal_span as tracker

BASE=1800000000.
def stamp(offset):return datetime.fromtimestamp(BASE+offset,timezone.utc).isoformat()

class TemporalSpanTests(unittest.TestCase):
    def test_untimed_stable_and_requires_closed_nonempty_scope(self):
        with ReadTemporalSpan() as empty:pass
        self.assertFalse(empty.safe_through(BASE))
        with ReadTemporalSpan() as span:
            self.assertTrue(TemporalEligibility(BASE).observe({}))
            self.assertFalse(span.safe_through(BASE))
        self.assertTrue(span.safe_through(BASE+100));self.assertFalse(span.safe_through(BASE-1))
        self.assertEqual(span.evaluations,1)
        with self.assertRaises(RuntimeError):span.__enter__()

    def test_future_start_and_active_expiry_boundaries_are_exclusive(self):
        for field in ('valid_from','valid_until'):
            with self.subTest(field=field),ReadTemporalSpan() as span:
                actual=TemporalEligibility(BASE).observe({field:stamp(1)})
                self.assertEqual(actual,field=='valid_until')
            self.assertTrue(span.safe_through(BASE+.999));self.assertFalse(span.safe_through(BASE+1))

    def test_expired_false_decision_is_stable_from_its_past_boundary(self):
        with ReadTemporalSpan() as span:self.assertFalse(TemporalEligibility(BASE+1).observe({'valid_until':stamp(1)}))
        self.assertTrue(span.safe_through(BASE+2));self.assertEqual(span.lower_bound,datetime.fromtimestamp(BASE+1,timezone.utc))

    def test_past_transition_between_evaluations_refuses_grouped_result(self):
        with ReadTemporalSpan() as span:
            TemporalEligibility(BASE).observe({})
            self.assertTrue(TemporalEligibility(BASE+2).observe({'valid_from':stamp(1)}))
        self.assertFalse(span.safe_through(BASE+2))
        self.assertEqual(span.invalid_reason,None)  # The interval itself fails.

    def test_intersection_collects_all_windows_and_parent_reuse_is_not_rollback(self):
        with ReadTemporalSpan() as span:
            parent=TemporalEligibility(BASE+2);parent.observe({'valid_from':stamp(1)})
            TemporalEligibility(BASE+3).observe({'valid_until':stamp(4)})
            self.assertTrue(parent.observe({}))
        self.assertTrue(span.safe_through(BASE+3.5));self.assertFalse(span.safe_through(BASE+4))
        self.assertEqual(span.evaluations,2)

    def test_clock_rollback_and_invalid_reuse_clock_fail_closed(self):
        with ReadTemporalSpan() as span:
            window=TemporalEligibility(BASE+2);window.observe({})
            self.assertFalse(window.time_unchanged(BASE+1))
        self.assertFalse(span.safe_through(BASE+3));self.assertEqual(span.invalid_reason,'CLOCK_ROLLBACK')
        with ReadTemporalSpan() as invalid:
            window=TemporalEligibility(BASE);window.observe({})
            self.assertFalse(window.time_unchanged(float('nan')))
        self.assertFalse(invalid.safe_through(BASE));self.assertEqual(invalid.invalid_reason,'INVALID_CLOCK')

    def test_external_windows_cannot_silently_import_old_decisions(self):
        old=TemporalEligibility(BASE)
        for reuse in (False,True):
            with self.subTest(reuse=reuse),ReadTemporalSpan() as span:
                TemporalEligibility(BASE+1).observe({})
                self.assertTrue(old.time_unchanged(BASE+1) if reuse else old.observe({}))
            self.assertFalse(span.safe_through(BASE+2));self.assertEqual(span.invalid_reason,'EXTERNAL_WINDOW')

    def test_exception_reset_and_caught_observation_failure_do_not_certify(self):
        with self.assertRaisesRegex(RuntimeError,'synthetic'):
            with ReadTemporalSpan() as failed:
                TemporalEligibility(BASE).observe({});raise RuntimeError('synthetic')
        self.assertFalse(failed.safe_through(BASE))
        with ReadTemporalSpan() as caught:
            with self.assertRaises(ValueError):TemporalEligibility(BASE).observe({'valid_from':'invalid'})
        self.assertFalse(caught.safe_through(BASE))
        with ReadTemporalSpan() as fresh:TemporalEligibility(BASE).observe({})
        self.assertTrue(fresh.safe_through(BASE))

    def test_nested_spans_propagate_bounds_and_validation_to_parent(self):
        with ReadTemporalSpan() as parent:
            TemporalEligibility(BASE).observe({})
            with ReadTemporalSpan() as child:TemporalEligibility(BASE).observe({'valid_until':stamp(2)})
            self.assertTrue(child.safe_through(BASE+1))
        self.assertTrue(parent.safe_through(BASE+1));self.assertFalse(parent.safe_through(BASE+2))
        self.assertEqual(parent.evaluations,3)

    def test_unrelated_closed_span_cannot_supply_an_active_parent_certificate(self):
        with ReadTemporalSpan() as old:TemporalEligibility(BASE).observe({})
        with ReadTemporalSpan() as parent:
            TemporalEligibility(BASE).observe({});self.assertTrue(old.safe_through(BASE))
        self.assertFalse(parent.safe_through(BASE));self.assertEqual(parent.invalid_reason,'EXTERNAL_SPAN')

    def test_depth_limit_is_bounded_and_restores_context(self):
        with patch.object(tracker,'MAX_DEPTH',2),ExitStack() as stack:
            spans=[stack.enter_context(ReadTemporalSpan()) for _ in range(4)]
            TemporalEligibility(BASE).observe({})
        self.assertTrue(all(not span.safe_through(BASE) for span in spans))
        with ReadTemporalSpan() as fresh:TemporalEligibility(BASE).observe({})
        self.assertTrue(fresh.safe_through(BASE))

    def test_copied_context_on_another_thread_invalidates_the_span(self):
        with ReadTemporalSpan() as span:
            TemporalEligibility(BASE).observe({});context=copy_context()
            thread=Thread(target=lambda:context.run(lambda:TemporalEligibility(BASE).observe({})))
            thread.start();thread.join(2);self.assertFalse(thread.is_alive())
        self.assertFalse(span.safe_through(BASE));self.assertEqual(span.invalid_reason,'THREAD_CHANGED')

    def test_state_does_not_retain_windows_or_bodies(self):
        with ReadTemporalSpan() as span:
            for _ in range(10000):TemporalEligibility(BASE).observe({'valid_until':stamp(1)})
        self.assertFalse(hasattr(span,'__dict__'));self.assertEqual(span.evaluations,10000)
        self.assertEqual(span.observations,10000);self.assertTrue(span.safe_through(BASE+.5))

    def test_caught_invalid_constructor_clock_does_not_certify_other_windows(self):
        with ReadTemporalSpan() as span:
            TemporalEligibility(BASE).observe({})
            with self.assertRaises((ValueError,OverflowError)):TemporalEligibility(float('inf'))
        self.assertFalse(span.safe_through(BASE));self.assertEqual(span.invalid_reason,'INVALID_CLOCK')

    def test_nested_failure_cannot_be_hidden_by_catching_it(self):
        with ReadTemporalSpan() as outer:
            TemporalEligibility(BASE).observe({})
            try:
                with ReadTemporalSpan():raise ValueError('synthetic')
            except ValueError:pass
        self.assertFalse(outer.safe_through(BASE))

    def test_past_expiry_between_evaluations_refuses_certificate(self):
        with ReadTemporalSpan() as span:
            TemporalEligibility(BASE).observe({})
            self.assertFalse(TemporalEligibility(BASE+2).observe({'valid_until':stamp(1)}))
        self.assertFalse(span.safe_through(BASE+2))

    def test_future_start_preserves_short_circuit_over_invalid_end(self):
        body={'valid_from':stamp(1),'valid_until':'invalid'}
        with ReadTemporalSpan() as span:
            self.assertFalse(TemporalEligibility(BASE).observe(body))
        self.assertTrue(span.safe_through(BASE+.5))
        self.assertFalse(span.safe_through(BASE+1))

    def test_certified_multi_window_decisions_hold_across_whole_interval(self):
        rng=random.Random(91264)
        certified=0;refused=0
        for _ in range(1000):
            times=sorted(rng.randint(0,16)/4 for _ in range(4))
            samples=[]
            with ReadTemporalSpan() as span:
                for at in times:
                    body={field:stamp(rng.randint(-4,24)/4)
                        for field in ('valid_from','valid_until') if rng.randrange(3)}
                    decision=TemporalEligibility(BASE+at).observe(body)
                    samples.append((body,decision))
            end=BASE+times[-1]+rng.randint(0,8)/4
            if not span.safe_through(end):
                refused+=1;continue
            certified+=1
            # Check all transition instants and their left neighbors, not only
            # the endpoint. This oracle uses the original eligibility directly.
            points={BASE+times[0],end}
            for body,_ in samples:
                for value in body.values():
                    boundary=datetime.fromisoformat(value).timestamp()
                    points.update((boundary,boundary-.000001))
            for at in points:
                if BASE+times[0]<=at<=end:
                    for body,expected in samples:
                        self.assertEqual(TemporalEligibility(at).observe(body),expected)
        self.assertGreater(certified,10);self.assertGreater(refused,10)
