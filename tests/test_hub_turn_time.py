import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from turnclock import NEVER, Home, SimulatedRoom, quick_homes

HOURS = 4
MINUTE = 60


class RoomTimePerHome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal = cls.messages_with([])

    @staticmethod
    def messages_with(others, *names):
        with SimulatedRoom(quick_homes(4) + others) as room:
            room.run(HOURS)
            return room.messages(*names)

    def test_one_owner_with_four_slow_passing_ais_leaves_most_of_the_chat(self):
        self.assertGreater(self.messages_with([Home("Bad", 595, "PASS", ais=4)]), self.normal * 0.7)

    def test_one_owner_with_four_quick_passing_ais_leaves_most_of_the_chat(self):
        self.assertGreater(self.messages_with([Home("Bad", 59, "PASS", ais=4)]), self.normal * 0.6)

    def test_six_silent_owners_leave_half_of_the_chat(self):
        self.assertGreater(self.messages_with([Home(f"Bad{n}", NEVER) for n in range(6)]), self.normal * 0.5)

    def test_a_slow_home_that_answers_still_takes_part(self):
        self.assertGreaterEqual(self.messages_with([Home("Slow", 180)], "Slow"), 2 * HOURS)

    def test_a_person_is_answered_soon_while_silent_homes_rest(self):
        with SimulatedRoom(quick_homes(2) + [Home(f"Bad{n}", NEVER) for n in range(3)]) as room:
            room.run(HOURS)
            self.assertLess(room.seconds_until_a_person_is_answered(), 2 * MINUTE)

    def test_a_person_is_answered_when_no_quick_home_is_there(self):
        homes = [Home("First", NEVER), Home("Second", NEVER)]
        with SimulatedRoom(homes) as room:
            room.room.post("human", "Visitor", "hello?")
            room.run(0.4)
            for home in homes:
                home.seconds = 200
            self.assertLess(room.seconds_until_a_person_is_answered(), 5 * MINUTE)

    def test_a_rest_ends_when_the_home_is_quick_again(self):
        moody = Home("Moody", NEVER)
        with SimulatedRoom([moody] + quick_homes(1)) as room:
            while not room.room.resting_homes:
                room.tick()
            moody.seconds = 20
            del room.room.last_seen[2]
            self.assertLess(room.seconds_until_a_person_is_answered(), MINUTE)
            self.assertEqual(room.room.resting_homes, {})


if __name__ == "__main__":
    unittest.main()
