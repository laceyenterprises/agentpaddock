import unittest
from dataclasses import replace

from editor import export_merged, finalize, panels, preview
from merge_notes import merge
from notebook import Note


class MergeSmoke(unittest.TestCase):
    def setUp(self):
        self.original = Note("meadow", 1, "two asters")

    def test_preview_combines_independent_fields(self):
        left = replace(self.original, text="three asters")
        right = replace(self.original, label="reviewed", pinned=True)
        result = preview([self.original], [left], [right])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(
            result["sheets"]["meadow"][0],
            {
                "sheet": "meadow",
                "number": 1,
                "text": "three asters",
                "label": "reviewed",
                "pinned": True,
            },
        )

    def test_simple_resolution(self):
        left = replace(self.original, text="three asters")
        right = replace(self.original, text="four asters")
        draft = merge([self.original], [left], [right])
        self.assertEqual(draft.ordered_notes(), [self.original])
        self.assertEqual(panels(draft)[0].as_row()["from_left"], "three asters")
        self.assertEqual(finalize(draft, {(1, "text"): "right"}), [right])
        self.assertEqual(draft.ordered_notes(), [self.original])

    def test_distinct_additions(self):
        other = Note("marsh", 2, "birch")
        draft = merge([], [self.original], [other])
        self.assertEqual(list(export_merged(draft, {})), ["marsh", "meadow"])

    def test_competing_additions(self):
        other = replace(self.original, text="three marigolds")
        draft = merge([], [other], [self.original])
        self.assertEqual(
            panels(draft)[0].as_row()["from_left"]["text"], "three marigolds"
        )
        self.assertEqual(finalize(draft, {(1, "record"): "left"}), [other])
        with self.assertRaises(ValueError):
            finalize(draft, {(1, "record"): "base"})

    def test_choosing_a_sheet_preserves_draft(self):
        from editor import issue_counts, preview_sheet

        other = Note("marsh", 6, "broadleaf")
        left = replace(self.original, label="checked")
        right = replace(self.original, label="pending")
        draft = merge([self.original, other], [left, other], [right, other])
        self.assertEqual(
            [row["text"] for row in preview_sheet(draft, "marsh")], ["broadleaf"]
        )
        self.assertEqual(preview_sheet(draft, "estuary"), [])
        self.assertEqual(issue_counts(draft), {"label": 1})
        self.assertEqual(finalize(draft, {(1, "label"): "left"}), [other, left])

    def test_pending_record_choices_are_mandatory(self):
        competing = replace(self.original, text="new note")
        draft = merge([], [self.original], [competing])
        self.assertEqual(draft.ordered_notes(), [])
        with self.assertRaises(ValueError):
            finalize(draft, {})
        with self.assertRaises(ValueError):
            finalize(draft, {(1, "record"): "right", (3, "text"): "left"})

    def test_one_sided_delete_and_one_sided_append(self):
        new = Note("meadow", 3, "blue flowers")
        draft = merge([self.original], [self.original, new], [])
        self.assertEqual(finalize(draft, {}), [new])

    def test_clear_when_both_removed(self):
        self.assertEqual(
            preview([self.original], [], []), {"sheets": {}, "conflicts": []}
        )
