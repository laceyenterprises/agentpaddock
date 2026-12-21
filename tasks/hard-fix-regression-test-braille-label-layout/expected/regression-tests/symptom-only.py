import unittest

from label_printer import label_rows


class LabelTests(unittest.TestCase):
    def test_forced_break(self):
        self.assertEqual(label_rows("fern\nmoss", 12), ["fern", "moss"])
