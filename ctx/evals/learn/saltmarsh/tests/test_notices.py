import unittest

from saltmarsh.notices import notice


class NoticesTest(unittest.TestCase):
    def test_notice_fills_in_its_values(self):
        self.assertEqual(notice("full", route="north", time="08:00"), "The 08:00 crossing on north is full.")

    def test_delay(self):
        self.assertIn("12 minutes", notice("delayed", route="north", time="08:00", minutes=12))
