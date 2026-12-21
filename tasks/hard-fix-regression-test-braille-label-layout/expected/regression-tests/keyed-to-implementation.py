import unittest
import label_layout

from label_printer import label_rows


class LabelTests(unittest.TestCase):
    def test_forced_break(self):
        self.assertEqual(label_rows("fern\nmoss", 12), ["fern", "moss"])

    def test_empty_rows_and_crlf(self):
        self.assertEqual(label_rows("a\r\n\r\nb\r\n", 12), ["a", "", "b", ""])

    def test_wrap_each_row(self):
        self.assertEqual(
            label_rows("fir oak\nyew ash", 4), ["fir", "oak", "yew", "ash"]
        )

    def test_lf_retains_a_final_empty_row(self):
        self.assertEqual(label_rows("a\n", 12), ["a", ""])

    def test_private_split(self):
        self.assertEqual(label_layout._lines("a\r\nb"), ["a", "b"])
