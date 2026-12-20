"""Preview unresolved merges and apply explicit editor choices."""

from collections import defaultdict
from dataclasses import asdict, dataclass, replace

from merge_notes import RECORD, Conflict, Merge, merge


def _candidate(conflict, side):
    if side == "left":
        return conflict.left
    if side == "right":
        return conflict.right
    raise ValueError("expected a left or right choice")


def _choice_key(conflict):
    return conflict.key, conflict.field


def finalize(draft: Merge, choices):
    """Apply every pending choice to the preview and return ordered notes.

    Choices are keyed by the conflict identity and field. Extra or
    missing choices are rejected before altering the draft.
    """
    _validate_choices(draft, choices)
    resolved = draft.notes.copy()
    for conflict in draft.conflicts:
        choice = _candidate(conflict, choices[_choice_key(conflict)])
        if conflict.field == RECORD:
            if choice is None:
                resolved.pop(conflict.key, None)
            else:
                resolved[conflict.key] = choice
        else:
            previous = draft.base[conflict.key]
            resolved[conflict.key] = replace(previous, **{conflict.field: choice})
    return sorted(resolved.values(), key=lambda note: note.sort_key())


def _for_display(value):
    if hasattr(value, "sort_key"):
        return asdict(value)
    return value


@dataclass(frozen=True)
class Panel:
    conflict: Conflict

    def as_row(self):
        return {
            "key": self.conflict.key,
            "field": self.conflict.field,
            "from_left": _for_display(self.conflict.left),
            "from_right": _for_display(self.conflict.right),
        }


def panels(draft):
    return tuple(Panel(conflict) for conflict in draft.conflicts)


def sheets(notes):
    grouped = defaultdict(list)
    for note in sorted(notes, key=lambda item: item.sort_key()):
        grouped[note.sheet].append(asdict(note))
    return dict(grouped)


def preview(base, left, right):
    draft = merge(base, left, right)
    return {
        "sheets": sheets(draft.ordered_notes()),
        "conflicts": [panel.as_row() for panel in panels(draft)],
    }


def issue_counts(draft):
    """Return the number of unresolved disagreements by editable field."""
    counts = defaultdict(int)
    for conflict in draft.conflicts:
        counts[conflict.field] += 1
    return dict(counts)


def preview_sheet(draft, sheet):
    """Filter the displayed preview without changing the set of pending choices."""
    return [asdict(note) for note in draft.ordered_notes() if note.sheet == sheet]


def export_merged(draft, choices):
    return sheets(finalize(draft, choices))


def _validate_choices(draft, choices):
    if set(choices) != {_choice_key(conflict) for conflict in draft.conflicts}:
        raise ValueError("a choice is required for each pending conflict")
