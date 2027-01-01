import unittest

from saltmarsh.timetable import Crossing, clock, day_plan, next_crossing

CROSSINGS = [Crossing("north", 480, 35), Crossing("north", 600, 35), Crossing("south", 495, 50)]


class TimetableTest(unittest.TestCase):
    def test_next_crossing_is_the_first_at_or_after_now(self):
        self.assertEqual(next_crossing(CROSSINGS, "north", 481).departs, 600)

    def test_no_crossing_left_today(self):
        self.assertIsNone(next_crossing(CROSSINGS, "south", 500))

    def test_clock(self):
        self.assertEqual(clock(495), "08:15")

    def test_day_plan_lists_a_route_in_order(self):
        self.assertEqual(day_plan(CROSSINGS, "north"), ["08:00 to 08:35", "10:00 to 10:35"])
