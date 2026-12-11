"""Temporal stability of fresh synchronous evaluation; never DB/auth authority."""
from contextvars import ContextVar
from datetime import datetime,timezone
from threading import get_ident
from dataclasses import dataclass

_SPANS=ContextVar('seraph_read_temporal_spans',default=())
MAX_DEPTH=16

@dataclass(frozen=True,slots=True)
class _StableInterval:
    evaluated_at: object
    next_transition: object


def invalidate(reason):
    for span in _SPANS.get():span._invalidate(reason)


def evaluated(instant):
    spans=_SPANS.get()
    if not spans:return ()
    for span in spans:span._evaluation(instant)
    return tuple(span._identity for span in spans)


def observed(origins):
    for span in _SPANS.get():span._observation(origins)


def boundary(instant,evaluated_at,origins):
    for span in _SPANS.get():
        if not span._accept(origins):continue
        if instant>evaluated_at:
            if span.upper_bound is None or instant<span.upper_bound:span.upper_bound=instant
        elif span.lower_bound is None or instant>span.lower_bound:span.lower_bound=instant


def checked(instant,origins):
    for span in _SPANS.get():
        span._observation(origins);span._evaluation(instant)


class ReadTemporalSpan:
    """Constant-space intersection of all observed temporal decisions.

    Consumers supply a fresh end timestamp after closing the span. A true
    result means the decisions were stable from their first evaluation through
    that timestamp. It does not certify a database snapshot, permissions, clock
    provenance or that the caller registered every dependency.
    """
    __slots__=('first_evaluated_at','last_evaluated_at','lower_bound','upper_bound',
        'evaluations','observations','invalid_reason','_entered','_closed','_failed',
        '_identity','_reset','_thread','_parents','_allow_union_reuse')

    def __init__(self,*,_allow_union_reuse=False):
        if type(_allow_union_reuse) is not bool:raise ValueError('Use an explicit internal union-reuse marker.')
        self._allow_union_reuse=_allow_union_reuse
        self.first_evaluated_at=None;self.last_evaluated_at=None
        self.lower_bound=None;self.upper_bound=None;self.evaluations=0;self.observations=0
        self.invalid_reason=None;self._entered=False;self._closed=False;self._failed=False
        self._identity=object();self._reset=None;self._thread=None;self._parents=()

    def _invalidate(self,reason):
        if self.invalid_reason is None:self.invalid_reason=reason

    def _evaluation(self,instant):
        if get_ident()!=self._thread:self._invalidate('THREAD_CHANGED');return
        if self._closed:self._invalidate('CLOSED_SPAN');return
        if self.last_evaluated_at is not None and instant<self.last_evaluated_at:self._invalidate('CLOCK_ROLLBACK')
        if self.first_evaluated_at is None:self.first_evaluated_at=instant
        self.last_evaluated_at=instant;self.evaluations+=1

    def _accept(self,origins):
        if get_ident()!=self._thread:self._invalidate('THREAD_CHANGED');return False
        if self._closed:self._invalidate('CLOSED_SPAN');return False
        if self._identity not in origins:self._invalidate('EXTERNAL_WINDOW');return False
        return True

    def _observation(self,origins):
        if self._accept(origins):self.observations+=1

    def __enter__(self):
        if self._entered:raise RuntimeError('Temporal spans cannot be reused.')
        self._entered=True;self._thread=get_ident();previous=_SPANS.get()
        self._parents=tuple(span._identity for span in previous)
        if len(previous)>=MAX_DEPTH:
            self._invalidate('DEPTH_LIMIT')
            for span in previous:span._invalidate('DEPTH_LIMIT')
            self._reset=_SPANS.set(previous)
        else:self._reset=_SPANS.set((*previous,self))
        return self

    def __exit__(self,kind,value,traceback):
        if not self._entered or self._closed:raise RuntimeError('Temporal span is not active.')
        if get_ident()!=self._thread:self._invalidate('THREAD_CHANGED');raise RuntimeError('Temporal span belongs to another thread.')
        if kind is not None:
            self._failed=True
            for span in _SPANS.get():span._failed=True
        try:_SPANS.reset(self._reset)
        finally:self._reset=None;self._closed=True
        return False

    def safe_through(self,timestamp):
        if not self._closed or self.first_evaluated_at is None or get_ident()!=self._thread:return False
        try:end=datetime.fromtimestamp(timestamp,timezone.utc)
        except (ValueError,OverflowError,TypeError,OSError):
            invalidate('INVALID_CLOCK');return False
        # Fresh nested evaluations already propagated into their original
        # parents. Importing an unrelated closed proof is deliberately refused.
        for parent in _SPANS.get():
            if parent._identity not in self._parents:parent._invalidate('EXTERNAL_SPAN')
            parent._evaluation(end)
        return (self._closed and not self._failed and self.invalid_reason is None
            and get_ident()==self._thread and self.first_evaluated_at is not None
            and end>=self.last_evaluated_at
            and (self.lower_bound is None or self.lower_bound<=self.first_evaluated_at)
            and (self.upper_bound is None or end<self.upper_bound))

    def stable_interval(self,timestamp):
        """Export time bounds only, never this span or any authority proof."""
        if not self.safe_through(timestamp):return None
        return _StableInterval(datetime.fromtimestamp(timestamp,timezone.utc),self.upper_bound)
