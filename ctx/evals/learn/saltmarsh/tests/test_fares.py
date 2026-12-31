import unittest

from saltmarsh.fares import crossing_fare, format_cents, vehicle_fare
from saltmarsh.passes import pass_price, refund


class FaresTest(unittest.TestCase):
    def test_adults_and_children(self):
        self.assertEqual(crossing_fare(10, passengers=2, children=1), 2000)

    def test_vehicle_by_length(self):
        self.assertEqual(vehicle_fare(10, 5), 4000)

    def test_format(self):
        self.assertEqual(format_cents(1205), "12.05")

    def test_week_pass(self):
        self.assertEqual(pass_price("week", 10), 7200)

    def test_refund_for_unused_crossings(self):
        self.assertEqual(refund("week", 10, 4), 4320)
