import unittest

from saltmarsh.records import load


class RecordsTest(unittest.TestCase):
    def test_loads_a_route(self):
        route = load("route", {"code": "N1", "from_stop": "QUAY", "to_stop": "ISLE", "distance_km": 12})
        self.assertEqual(route["distance_km"], 12)

    def test_refuses_a_missing_field(self):
        with self.assertRaises(ValueError):
            load("vessel", {"name": "Tern"})

    def test_refuses_an_unknown_field(self):
        with self.assertRaises(ValueError):
            load("stop", {"code": "QUAY", "name": "Quay", "lift": True})
