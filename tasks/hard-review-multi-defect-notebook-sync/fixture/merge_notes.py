"""Three-way merge of snapshots supplied by the notebook editor."""

from dataclasses import dataclass, replace

from notebook import Note

FIELDS = ("text", "label", "pinned")
RECORD = "record"


@dataclass(frozen=True)
class Conflict:
    key: int
    field: str
    left: object
    right: object


@dataclass(frozen=True)
class Merge:
    notes: dict[int, Note]
    conflicts: tuple[Conflict, ...]
    base: dict[int, Note]

    def ordered_notes(self):
        return sorted(self.notes.values(), key=Note.sort_key)


def _index(notes):
    return {note.number: note for note in notes}


def _merge_fields(key, base, left, right):
    values = {}
    conflicts = []
    for field in FIELDS:
        original = getattr(base, field)
        a, b = getattr(left, field), getattr(right, field)
        if a == b:
            values[field] = a
        elif a == original:
            values[field] = b
        elif b == original:
            values[field] = a
        else:
            values[field] = original
            conflicts.append(Conflict(key, field, a, b))
    return replace(base, **values), conflicts


def _merge_one(key, base, left, right):
    if left == right:
        return left, []
    unchanged = _merge_unchanged_side(base, left, right)
    if unchanged is not None:
        return unchanged
    if left is None or right is None:
        return None, []
    if base is None:
        return None, [Conflict(key, RECORD, left, right)]
    return _merge_fields(key, base, left, right)


def merge(base, left, right):
    originals, first, second = _index(base), _index(left), _index(right)
    kept, conflicts = {}, []
    for key in sorted(originals.keys() | first.keys() | second.keys()):
        note, pending = _merge_one(
            key, originals.get(key), first.get(key), second.get(key)
        )
        if note is not None:
            kept[key] = note
        conflicts.extend(pending)
    return Merge(kept, tuple(conflicts), originals)


def _merge_unchanged_side(base, left, right):
    if left == base:
        return right, []
    if right == base:
        return left, []
    return None
