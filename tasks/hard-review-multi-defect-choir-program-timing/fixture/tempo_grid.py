from dataclasses import dataclass


@dataclass(frozen=True)
class TempoGrid:
    """Piecewise tempo changes as (absolute beat, milliseconds per beat).

    Changes are ascending, with the first entry at beat zero. A new
    rate applies from its change beat up to the following change.
    """

    changes: tuple[tuple[int, int], ...]

    def ms_at(self, beat):
        """Elapsed time from program beat zero to an absolute beat."""
        elapsed = 0
        for index, (start, rate) in enumerate(self.changes):
            if beat <= start:
                break
            next_change = (
                self.changes[index + 1][0] if index + 1 < len(self.changes) else beat
            )
            elapsed += (min(beat, next_change) - start) * rate
        return elapsed
