"""Temporal eligibility only; this is not a database/authorization certificate."""
from datetime import datetime, timezone


class TemporalEligibility:
    """Track the interval over which observed canonical time decisions hold.

    Call observe for matching candidates, including not-yet-valid ones. Other
    mutable eligibility gates still need independent snapshot validation before
    any result reuse. A fixed TTL cannot replace the next transition boundary.
    """
    def __init__(self, timestamp):
        self.evaluated_at = datetime.fromtimestamp(timestamp, timezone.utc)
        self.next_transition = None

    def _observe_future(self, boundary):
        if boundary > self.evaluated_at and (self.next_transition is None or boundary < self.next_transition):
            self.next_transition = boundary

    def observe(self, body):
        start = body.get('valid_from')
        if start:
            start = datetime.fromisoformat(start.replace('Z', '+00:00'))
            if start > self.evaluated_at:
                self._observe_future(start)
                return False
        end = body.get('valid_until')
        if end:
            end = datetime.fromisoformat(end.replace('Z', '+00:00'))
            if end <= self.evaluated_at:
                return False
            self._observe_future(end)
        return True

    def time_unchanged(self, timestamp):
        """Only the temporal part of a future reuse decision; never authorizes."""
        try:
            now = datetime.fromtimestamp(timestamp, timezone.utc)
        except (ValueError, OverflowError, TypeError, OSError):
            return False
        return now >= self.evaluated_at and (self.next_transition is None or now < self.next_transition)
