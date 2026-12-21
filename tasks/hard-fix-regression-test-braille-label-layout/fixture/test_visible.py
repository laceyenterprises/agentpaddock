import unittest

from label_printer import label_rows


class PrinterTests(unittest.TestCase):
    def test_plain_label(self):
        self.assertEqual(label_rows("reed", 12), ["reed"])
