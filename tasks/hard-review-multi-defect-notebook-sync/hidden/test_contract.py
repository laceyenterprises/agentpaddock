from dataclasses import replace

from editor import finalize, preview, sheets
from merge_notes import merge
from notebook import Note


def test_remove_edit_race_drops_observation():
    base = Note("marsh", 1, "three birds")
    draft = merge([base], [], [replace(base, text="four birds")])
    assert draft.ordered_notes() == []
    assert not draft.conflicts
    assert merge([base], [], [base]).ordered_notes() == []


def test_resolving_text_drops_independent_pin():
    base = Note("marsh", 2, "reed")
    left = replace(base, text="rush", pinned=True)
    right = replace(base, text="sedge")
    draft = merge([base], [left], [right])
    assert draft.ordered_notes() == [replace(base, pinned=True)]
    assert finalize(draft, {(2, "text"): "right"}) == [right]


def test_number_is_only_unique_on_a_sheet():
    north, south = Note("north", 1, "birch"), Note("south", 1, "elm")
    result = preview([north, south], [north, south], [north, south])
    assert list(result["sheets"]) == ["south"]
    assert north.sort_key() != south.sort_key()


def test_sheet_order_is_case_sensitive_and_choices_are_exact():
    north, south = Note("Upper", 1, "birch"), Note("lower", 2, "elm")
    assert list(sheets([south, north])) == ["Upper", "lower"]
    draft = merge([north], [north], [north])
    try:
        finalize(draft, {(1, "text"): "left"})
    except ValueError:
        pass
    else:
        raise AssertionError("unrelated choice should fail")
