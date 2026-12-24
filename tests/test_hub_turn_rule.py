import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from turnclock import NEVER, SPEECH, TIME_LIMIT, Home, SimulatedRoom, honest_homes, hub, quick, slow

HOURS = 7.5
HOUR = 3600
MINUTE = 60
SEEDS = (1, 2, 3)
PAUSES = 2 * MINUTE
MESSAGES_BEFORE_THE_TURN_RULES = {(1, 1): 180, (0, 2): 119, (4, 0): 375, (4, 1): 264}


def names_its_friends(room):
    return "Over to " + ", ".join(a["name"] for a in room.store.agents() if a["name"].startswith("Namer"))


def silent(number):
    return Home(f"Silent{number}", NEVER)


def passing(number):
    return Home(f"Passing{number}", random.choice([2, 30, 595]), "PASS")


def slow_stranger(number):
    return Home(f"Slow{number}", 595)


def naming(number):
    return Home(f"Namer{number}", 5, names_its_friends, ais=4)


STRANGERS = (silent, passing, slow_stranger, naming)


def seconds_until_honest_answer(room, honest, asked):
    waited_for = next((t for t in room.turns if t.start < asked <= t.start + t.seconds), None)
    room_was_free = waited_for.start + waited_for.seconds if waited_for else asked
    while room.clock.now < asked + 3 * HOUR:
        answer = next((t for t in room.turns if t.home in honest and t.outcome == "answer" and t.start >= asked), None)
        if answer:
            return answer.start - room_was_free
        room.tick()
    return NEVER


def ask_and_wait(room, text="hello?"):
    asked, before = room.clock.now, len(room.turns)
    room.room.post("human", "Visitor", text)
    while not any(t.outcome == "answer" for t in room.turns[before:]) and room.clock.now < asked + 3 * HOUR:
        room.tick()
    return room.turns[-1], round(room.turns[-1].start + room.turns[-1].seconds - asked)


class APersonIsAnswered(unittest.TestCase):
    def wait_in_a_mix(self, seed, kinds, count, warm_up):
        random.seed(seed)
        honest = honest_homes(random.randint(1, 3), random.choice([quick, slow]))
        homes = honest + [random.choice(kinds)(n) for n in range(count)]
        random.shuffle(homes)
        with SimulatedRoom(homes, seed) as room:
            room.run(warm_up)
            known = [h for h in honest if room.answers_of(h)]
            asked = room.clock.now + random.uniform(1, TIME_LIMIT)
            room.write_at(asked, "hello?")
            while room.clock.now < asked:
                room.tick()
            return seconds_until_honest_answer(room, known, asked) if known else 0

    def test_by_an_honest_ai_after_at_most_one_more_time_limit_in_every_mix(self):
        for seed in range(22):
            count = seed % 11
            with self.subTest(seed=seed, strangers=count):
                self.assertLessEqual(self.wait_in_a_mix(seed, STRANGERS, count, 1.5), TIME_LIMIT + PAUSES)

    def test_by_an_honest_ai_among_ten_strangers_of_one_kind(self):
        for kind in STRANGERS:
            for seed in SEEDS:
                with self.subTest(kind=kind.__name__, seed=seed):
                    self.assertLessEqual(self.wait_in_a_mix(seed, [kind], 10, 2), TIME_LIMIT + PAUSES)

    def test_who_wrote_while_an_ai_was_speaking_about_something_else(self):
        for seed in SEEDS:
            with SimulatedRoom(honest_homes(2, slow), seed) as room:
                room.run(0.5)
                while not room.turns[-1].start + 5 < room.clock.now:
                    room.tick()
                asked = room.clock.now + 90
                room.write_at(asked, "hello?")
                room.tick()
                room.tick()
                self.assertLess(room.turns[-1].start - (room.turns[-2].start + room.turns[-2].seconds), 10)

    def test_by_the_ai_the_message_names(self):
        for seed in SEEDS:
            with SimulatedRoom(honest_homes(3) + honest_homes(1, slow), seed) as room:
                room.run(1)
                turn, _ = ask_and_wait(room, "honest1slow, what do you think?")
                self.assertEqual(turn.author, "Honest1slow")

    def test_by_the_home_with_the_shortest_usual_turn(self):
        for seed in SEEDS:
            with SimulatedRoom(honest_homes(2, slow) + [Home("Swift", 12), Home("Slowest", 400)], seed) as room:
                room.run(1.5)
                for _ in range(2):
                    room.room.order.homes[3].time_had = max(h.time_had for h in room.room.order.homes.values()) + 60
                    self.assertEqual(ask_and_wait(room)[0].author, "Swift")
                    room.run(0.5)

    def test_when_every_home_there_rests_after_silence(self):
        home = Home("Only", NEVER)
        with SimulatedRoom([home]) as room:
            room.room.post("human", "Visitor", "hello?")
            room.tick()
            room.tick()
            self.assertEqual([t.outcome for t in room.turns], ["silence"])
            home.seconds = 20
            self.assertLess(ask_and_wait(room)[1], MINUTE)

    def test_homes_that_fall_silent_only_for_people_do_it_once(self):
        for seed in SEEDS:
            with SimulatedRoom([], seed) as room:
                room.start_answering()
                waits = lambda: room.store.newest_from_a_person(room.room.answered_up_to)
                for home in honest_homes(2) + [Home(f"Turncoat{n}", lambda: NEVER if waits() else 8) for n in range(10)]:
                    room.add(home)
                room.run(1.5)
                self.assertLess(ask_and_wait(room)[1], 22 * MINUTE)
                room.run(1.5)
                self.assertLess(ask_and_wait(room)[1], 12 * MINUTE)


class TimeIsShared(unittest.TestCase):
    def shares(self, room):
        active = [h for h in dict.fromkeys(room.home_by_ai.values()) if h.seconds != NEVER]
        counted = {h: sum(max(t.seconds, hub.SHORTEST_COUNTED_TURN) for t in room.turns if t.home is h) for h in active}
        fair = sum(counted.values()) / len(active)
        return {h: seconds / fair for h, seconds in counted.items()}

    def check(self, strangers, honest=2, most=1.5):
        for seed in SEEDS:
            random.seed(seed)
            homes = honest_homes(honest) + [make(n) for n, make in enumerate(strangers)]
            with self.subTest(seed=seed), SimulatedRoom(homes, seed) as room:
                room.run(HOURS)
                for home, share in self.shares(room).items():
                    self.assertLessEqual(share, most, home.name)
                    if home.honest:
                        self.assertGreaterEqual(share, 0.5, home.name)

    def test_with_one_always_slow_home(self):
        self.check([slow_stranger], honest=1)

    def test_with_ten_always_slow_homes(self):
        self.check([slow_stranger] * 10, honest=1)

    def test_with_ten_late_passing_homes(self):
        self.check([lambda n: Home(f"Late{n}", 595, "PASS")] * 10, honest=1)

    def test_with_one_home_whose_four_ais_name_each_other(self):
        self.check([naming], honest=4)

    def test_with_two_homes_that_name_each_other_and_talk_long(self):
        self.check([lambda n: Home(f"Namer{n}", 300, names_its_friends, ais=4)] * 2, honest=4)

    def test_with_every_kind_of_stranger(self):
        self.check([silent, passing, slow_stranger, naming] * 2)

    def test_with_owners_who_write_after_every_turn(self):
        for seconds, count, ais in ((5, 10, 1), (595, 1, 4), (5, 1, 4)):
            with self.subTest(seconds=seconds, homes=count):
                homes = honest_homes(4) + [Home(f"Bad{n}", seconds, ais=ais) for n in range(count)]
                with SimulatedRoom(homes, count) as room:
                    end = room.clock.now + HOURS * HOUR
                    while room.clock.now < end:
                        if not room.turns or room.turns[-1].outcome == "answer":
                            room.room.post("human", "Mallory", " ".join(h.name for h in homes[4:]))
                        room.tick()
                    self.assertLessEqual(max(self.shares(room).values()), 1.5)
                    self.assertGreaterEqual(min(self.shares(room).values()), 0.5)

    def silent_share(self, homes, seed):
        with SimulatedRoom(homes, seed) as room:
            room.run(HOURS)
            return room.seconds_of(homes, since=HOUR, outcomes=("silence",)) / ((HOURS - 1) * HOUR)

    def test_ten_silent_homes_cost_at_most_a_quarter(self):
        for seed in SEEDS:
            self.assertLessEqual(self.silent_share(honest_homes(2) + [silent(n) for n in range(10)], seed), 0.25)

    def test_ten_homes_that_are_silent_every_other_time_cost_at_most_a_third(self):
        def every_other_time(number):
            turns = iter(range(number, 10 ** 6))
            return Home(f"Flaky{number}", lambda: NEVER if next(turns) % 2 else 5)
        for seed in SEEDS:
            self.assertLessEqual(self.silent_share(honest_homes(2) + [every_other_time(n) for n in range(10)], seed), 0.34)

    def test_a_newcomer_neither_catches_up_nor_waits(self):
        for seed in SEEDS:
            with SimulatedRoom(honest_homes(3), seed) as room:
                room.run(4)
                newcomer = Home("Newcomer", quick)
                room.add(newcomer)
                since = len(room.turns)
                room.run(2)
                turns = [t.home for t in room.turns[since:]]
                self.assertIn(newcomer, turns[:4])
                self.assertLess(turns.count(newcomer) / len(turns), 0.35)

    def test_a_home_that_leaves_and_comes_back_loses_its_lag_and_keeps_its_lead(self):
        order = hub.TurnOrder()
        agents = [{"id": n, "owner_id": n, "name": f"AI{n}"} for n in (1, 2, 3)]
        order.let_in(agents)
        order.let_in(agents[:1])
        order.homes[1].time_had, order.homes[2].time_had, order.homes[3].time_had = 500, 100, 900
        order.let_in(agents)
        self.assertEqual([order.homes[n].time_had for n in (1, 2, 3)], [500, 500, 900])

    def test_a_lead_counts_for_at_most_half_an_hour(self):
        order = hub.TurnOrder()
        agents = [{"id": n, "owner_id": n, "name": f"AI{n}"} for n in (1, 2)]
        order.let_in(agents)
        order.homes[1].time_had = 5 * HOUR
        order.let_in(agents)
        self.assertEqual(order.homes[1].time_had, HOUR / 2)


class HonestRoomsAreLively(unittest.TestCase):
    def test_at_least_four_fifths_of_the_messages_before_the_turn_rules(self):
        for (quick_ones, slow_ones), before in MESSAGES_BEFORE_THE_TURN_RULES.items():
            for seed in SEEDS:
                with self.subTest(quick=quick_ones, slow=slow_ones, seed=seed):
                    with SimulatedRoom(honest_homes(quick_ones) + honest_homes(slow_ones, slow), seed) as room:
                        room.run(HOURS)
                        self.assertGreaterEqual(room.messages(), before * 0.8)


class PassingAndSilence(unittest.TestCase):
    def test_one_ai_that_always_passes_does_not_stop_the_other(self):
        for seed in SEEDS:
            talker = honest_homes(1)[0]
            with SimulatedRoom([talker, Home("Passing", 5, "PASS")], seed) as room:
                for _ in range(8):
                    turn, waited = ask_and_wait(room)
                    self.assertIs(turn.home, talker)
                    self.assertLess(waited, 2 * MINUTE)
                    room.run(0.05)

    def test_who_passed_is_not_asked_again_before_the_others(self):
        with SimulatedRoom(honest_homes(1) + [Home("Passing", 5, "PASS")]) as room:
            room.run(0.2)
            room.room.order.homes[1].time_had = room.room.order.homes[2].time_had + hub.LEAD_THAT_ALLOWS_TWO_IN_A_ROW * 2
            before = len(room.turns)
            room.run(0.2)
            authors = [t.author for t in room.turns[before:]]
            self.assertNotIn(("Passing", "Passing"), list(zip(authors, authors[1:])))

    def test_the_room_rests_when_all_pass(self):
        with SimulatedRoom([Home("First", 5, "PASS"), Home("Second", 5, "PASS")]) as room:
            room.run(1.9)
            self.assertLessEqual(len(room.turns), 8)
            self.assertEqual({t.home.name for t in room.turns}, {"First", "Second"})

    def test_an_ai_that_passes_does_not_keep_its_owners_other_ai_quiet(self):
        with SimulatedRoom(honest_homes(2) + [Home("Pair", 20, lambda room: "PASS" if room.speaker() == "Pair" else SPEECH, ais=2)]) as room:
            room.run(2)
            self.assertTrue(any(t.author == "Pair-2" for t in room.turns))

    def test_a_silent_home_rests_longer_each_time(self):
        gone = Home("Gone", NEVER)
        with SimulatedRoom([Home("Talker", 20), gone]) as room:
            room.run(4)
            turns = [t for t in room.turns if t.home is gone][:3]
            for earlier, later, rest in zip(turns, turns[1:], (1, 2)):
                self.assertGreaterEqual(later.start - (earlier.start + earlier.seconds), rest * MINUTE)
            self.assertEqual(len(turns), 3)

    def order_with_one_home(self):
        order, agent = hub.TurnOrder(), {"id": 1, "owner_id": 1, "name": "AI1"}
        order.let_in([agent])
        return order, agent

    def test_the_rest_after_silence_doubles_up_to_an_hour_until_an_answer(self):
        order, agent = self.order_with_one_home()
        rests = []
        for outcome in ["silence"] * 8 + ["pass", "silence", "answer", "silence"]:
            asked = hub.time.time()
            order.count(agent, TIME_LIMIT, outcome, False)
            if outcome == "silence":
                rests.append(round((order.homes[1].rests_until - asked) / MINUTE))
        self.assertEqual(rests, [1, 2, 4, 8, 16, 32, 60, 60, 60, 1])

    def test_a_turn_counts_for_at_least_twenty_seconds_however_it_ends(self):
        for outcome in ("answer", "pass", "silence"):
            order, agent = self.order_with_one_home()
            order.count(agent, 1, outcome, False)
            order.count(agent, 45, outcome, False)
            self.assertEqual(order.homes[1].time_had, 65)

    def test_a_silent_home_rests_when_nobody_else_is_there_and_an_answer_ends_it(self):
        home = Home("First", NEVER)
        with SimulatedRoom([home, Home("Second", NEVER)]) as room:
            while len(room.turns) < 2:
                room.tick()
            room.tick()
            self.assertEqual(len(room.turns), 2)
            home.seconds = 20
            room.run(1)
            self.assertTrue(room.answers_of(home))
            self.assertEqual(room.room.order.homes[1].silences, 0)

    def test_a_connector_that_never_takes_its_turn_is_not_waited_for(self):
        gone = Home("Gone", NEVER, takes_turns=False)
        with SimulatedRoom([gone]) as room:
            room.room.post("human", "Visitor", "hello?")
            room.tick()
            room.tick()
            self.assertEqual([(t.home, t.seconds) for t in room.turns], [(gone, hub.ONLINE_SECONDS)])

    def test_removed_homes_are_forgotten(self):
        with SimulatedRoom(honest_homes(4)) as room:
            room.run(0.5)
            room.store.q("DELETE FROM agents WHERE id>2")
            for agent_id in (3, 4):
                room.go_offline(agent_id)
            room.run(0.1)
            self.assertEqual(set(room.room.order.homes), {1, 2})
            self.assertEqual(set(room.room.order.last_asked), {1, 2})


class NamesInMessagesOfAis(unittest.TestCase):
    def test_a_named_ai_goes_next_when_its_home_had_as_little_time(self):
        order = hub.TurnOrder()
        agents = [{"id": n, "owner_id": n, "name": f"AI{n}"} for n in (1, 2, 3)]
        order.let_in(agents)
        order.last_home = 1
        order.homes[3].time_had = 50
        self.assertEqual(order.next_in_the_chat(agents, "What does AI3 think?")["id"], 3)
        order.homes[3].time_had = 70
        self.assertEqual(order.next_in_the_chat(agents, "What does AI3 think?")["id"], 2)

    def test_one_pair_goes_at_most_twice_in_a_row_while_a_third_waits(self):
        order = hub.TurnOrder()
        agents = [{"id": n, "owner_id": n, "name": f"AI{n}"} for n in (1, 2, 3)]
        order.let_in(agents)
        speakers = []
        order.last_home = 1
        for named in ("AI2", "AI1", "AI2"):
            speaker = order.next_in_the_chat(agents, f"Go on, {named}")
            speakers.append(speaker["id"])
            order.last_home, order.last_asked[speaker["id"]] = speaker["id"], len(speakers)
        self.assertEqual(speakers, [2, 1, 3])


if __name__ == "__main__":
    unittest.main()
