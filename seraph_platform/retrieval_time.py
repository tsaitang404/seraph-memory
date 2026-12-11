"""Temporal eligibility only; this is not a database/authorization certificate."""
from datetime import datetime, timezone
from . import read_temporal_span as _span


class TemporalEligibility:
    """Track the interval over which observed canonical time decisions hold.

    Call observe for matching candidates, including not-yet-valid ones. Other
    mutable eligibility gates still need independent snapshot validation before
    any result reuse. A fixed TTL cannot replace the next transition boundary.
    """
    def __init__(self, timestamp):
        try:self.evaluated_at = datetime.fromtimestamp(timestamp, timezone.utc)
        except (ValueError,OverflowError,TypeError,OSError):
            _span.invalidate('INVALID_CLOCK');raise
        self._span_origins=_span.evaluated(self.evaluated_at) if _span._SPANS.get() else ()
        self.next_transition = None

    def _observe_future(self, boundary):
        if _span._SPANS.get():_span.boundary(boundary,self.evaluated_at,self._span_origins)
        if boundary > self.evaluated_at and (self.next_transition is None or boundary < self.next_transition):
            self.next_transition = boundary

    def observe(self, body):
        if _span._SPANS.get():_span.observed(self._span_origins)
        try:
            start = body.get('valid_from')
            if start:
                start = datetime.fromisoformat(start.replace('Z', '+00:00'))
                if start > self.evaluated_at:
                    self._observe_future(start)
                    return False
                if _span._SPANS.get():_span.boundary(start,self.evaluated_at,self._span_origins)
            end = body.get('valid_until')
            if end:
                end = datetime.fromisoformat(end.replace('Z', '+00:00'))
                if end <= self.evaluated_at:
                    if _span._SPANS.get():_span.boundary(end,self.evaluated_at,self._span_origins)
                    return False
                self._observe_future(end)
            return True
        except Exception:
            _span.invalidate('TEMPORAL_OBSERVATION_ERROR');raise

    def time_unchanged(self, timestamp):
        """Only the temporal part of a future reuse decision; never authorizes."""
        try:
            now = datetime.fromtimestamp(timestamp, timezone.utc)
        except (ValueError, OverflowError, TypeError, OSError):
            _span.invalidate('INVALID_CLOCK');return False
        if _span._SPANS.get():_span.checked(now,self._span_origins)
        return now >= self.evaluated_at and (self.next_transition is None or now < self.next_transition)
