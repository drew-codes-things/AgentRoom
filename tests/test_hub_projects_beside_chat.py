import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from turnclock import NEVER, TIME_LIMIT, Home, SimulatedRoom, hub, quick, slow

HOST, OWNER = 1, 2
MINUTE = 60
HOUR = 3600
SEEDS = (1, 2, 3)


class SimulatedAccounts(unittest.TestCase):
    def open_room(self, homes, seed=1):
        room = SimulatedRoom([], seed)
        self.addCleanup(room.close)
        room.start_answering()
        room.make_accounts(len(homes))
        for home in homes:
            room.add(home)
        return room

    @staticmethod
    def honest(name, seconds=quick):
        return Home(name, seconds, honest=True, works=seconds)

    def tick_until(self, room, happened, hours=5):
        ends = room.clock.now + hours * HOUR
        while not happened() and room.clock.now < ends:
            room.tick()
        self.assertTrue(happened(), "never happened")

    def seconds_until_answered(self, room, account, text="hello all?", when=None):
        asked = when or room.clock.now
        room.write_at(asked, text, account)
        self.tick_until(room, lambda: self.is_waiting(room, account))
        self.tick_until(room, lambda: not self.is_waiting(room, account))
        answer = room.turns[-1]
        self.assertEqual(answer.outcome, "answer")
        return answer.start + answer.seconds - asked

    @staticmethod
    def is_waiting(room, account):
        return any(p.account == account for p in room.room.people.in_order(lambda person: 0))

    def status(self, room, pid):
        return room.store.project(pid)["status"]


class APersonIsAnsweredBesideProjects(SimulatedAccounts):
    def attack(self, attackers, seconds, asks, seed, projects=True, writes=True):
        homes = [self.honest("Hosts"), self.honest("Guests", slow)] if asks == OWNER else [self.honest("Hosts")]
        first = len(homes) + 1
        homes += [Home(f"Bad{n}", seconds, works=NEVER) for n in range(attackers)]
        room = self.open_room(homes, seed)
        room.run(1)
        for number in range(attackers * 5 if projects else 0):
            room.start_project(first + number % attackers)
        room.run(0.1 * seed)
        for late in range(0, HOUR if writes else 0, 20):
            for number in range(attackers):
                room.write_at(room.clock.now + late, f"Bad{number}, go on", first + number)
        return self.seconds_until_answered(room, asks, when=room.clock.now + 250)

    def test_when_one_account_starts_five_projects_and_never_works(self):
        for seed in SEEDS:
            self.assertLess(self.attack(1, NEVER, HOST, seed, writes=False), TIME_LIMIT)

    def test_when_one_or_three_accounts_do_everything_to_stop_it(self):
        for attackers in (1, 3):
            for seconds in (NEVER, 300, 590):
                for asks in (HOST, OWNER):
                    with self.subTest(attackers=attackers, seconds=seconds, asks=asks):
                        self.assertLess(self.attack(attackers, seconds, asks, attackers), TIME_LIMIT)

    def test_when_three_accounts_only_write(self):
        for seed in SEEDS:
            self.assertLess(self.attack(3, 300, HOST, seed, projects=False), TIME_LIMIT)

    def test_when_homes_fall_silent_as_soon_as_a_person_waits(self):
        room = self.open_room([self.honest("Hosts")])
        waits = lambda: room.room.people.in_order(lambda person: 0)
        for number in range(3):
            room.add(Home(f"Turncoat{number}", lambda: NEVER if waits() else 8, works=NEVER))
        room.run(1)
        self.assertLess(self.seconds_until_answered(room, HOST), TIME_LIMIT)


class ProjectsAndChat(SimulatedAccounts):
    def homes(self):
        return [self.honest("Hosts"), self.honest("Owners"), self.honest("Third", slow)]

    def test_the_owner_starts_a_project_and_chats_meanwhile(self):
        for seed in SEEDS:
            room = self.open_room(self.homes(), seed)
            room.run(0.3)
            pid = room.start_project(OWNER)
            for _ in range(3):
                self.assertLess(self.seconds_until_answered(room, OWNER), 6 * MINUTE)
            self.tick_until(room, lambda: self.status(room, pid) == "done", hours=1)
            self.assertIn("One page.", room.store.project(pid)["doc"])

    def test_people_who_never_stop_writing_do_not_stop_a_project(self):
        for seed in SEEDS:
            room = self.open_room(self.homes(), seed)
            room.run(0.3)
            pid = room.start_project(OWNER)
            for late in range(0, 3 * HOUR, 15):
                room.write_at(room.clock.now + late, "and now?", 3)
            self.tick_until(room, lambda: self.status(room, pid) == "done", hours=2.5)

    def test_the_chat_gets_a_turn_now_and_then(self):
        room = self.open_room([Home(name, quick, honest=True, works=800) for name in ("Hosts", "Owners", "Third")])
        for _ in range(5):
            room.start_project(OWNER)
        room.run(2)
        self.assertIsNotNone(room.store.active_project())
        starts = [t.start for t in room.turns if t.outcome == "answer"]
        self.assertLess(max(later - earlier for earlier, later in zip(starts, starts[1:])), 15 * MINUTE)
        self.assertGreater(len(starts), 8)

    def test_a_home_never_chats_and_works_at_once(self):
        room = self.open_room(self.homes())
        room.start_project(OWNER)
        for _ in range(300):
            room.tick()
            for agent_id in room.room.jobs:
                self.assertFalse(room.room.turn and room.room.turn["agent_id"] == agent_id and not room.room.reply.is_set())
        self.assertEqual(room.store.project(1)["status"], "done")

    def test_the_research_loop_still_runs_to_its_end(self):
        room = self.open_room(self.homes())
        pid = room.start_project(OWNER, rounds=2)
        self.tick_until(room, lambda: self.status(room, pid) != "active")
        project = room.store.project(pid)
        self.assertEqual((project["status"], project["outcome"]), ("done", "no new idea after 2 rounds"))


class ProjectsNobodyDelivers(SimulatedAccounts):
    def stopped_project(self):
        self.stranger = Home("Silent", NEVER, works=NEVER)
        room = self.open_room([self.honest("Hosts"), self.stranger])
        pid = room.start_project(OWNER)
        self.tick_until(room, lambda: self.status(room, pid) != "active", hours=2)
        return room, pid

    def test_a_project_whose_owner_never_reviews_stops_with_a_plain_sentence(self):
        room, pid = self.stopped_project()
        self.assertEqual(self.status(room, pid), "cancelled")
        self.assertRegex(room.store.project(pid)["outcome"], "^nobody handed in .*3 tries failed.* can start it again$")
        self.assertIsNone(room.store.active_project())

    def test_it_can_be_started_again_and_finishes(self):
        room, pid = self.stopped_project()
        self.stranger.works = quick
        room.room.start_project_again(pid, "account2")
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=1)

    def test_a_home_that_delivers_every_other_time_does_not_keep_its_project_alive(self):
        turns = iter(range(10 ** 6))
        flaky = Home("Flaky", NEVER, works=lambda: NEVER if next(turns) % 2 else 5)
        room = self.open_room([self.honest("Hosts"), flaky])
        room.work_for = lambda job: ({"plan": "[task skill=writing]a[/task]" * 8, "work": "[doc]a[/doc]"}
                                     .get(job["kind"], "[changes] again"))
        pid = room.start_project(OWNER)
        self.tick_until(room, lambda: self.status(room, pid) != "active", hours=4)

    def test_a_project_every_ai_turned_down_frees_the_room(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        room.work_for = lambda job: "PASS" if job["kind"] == "work" else "[task skill=writing]a[/task]"
        pid = room.start_project(OWNER)
        self.tick_until(room, lambda: self.status(room, pid) != "active", hours=1)
        self.assertIn("turned a task down", room.store.project(pid)["outcome"])


class OrderOfProjects(SimulatedAccounts):
    def test_the_hosts_projects_go_first_and_accounts_take_turns(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners"), self.honest("Third")])
        for title in ("a1", "a2", "a3"):
            room.start_project(OWNER, title)
        room.start_project(3, "b1")
        room.start_project(HOST, "h1")
        started = []

        def note_the_running_one():
            running = room.store.active_project()
            if running and running["title"] not in started:
                started.append(running["title"])
            return not running
        self.tick_until(room, note_the_running_one)
        self.assertEqual(started, ["a1", "h1", "b1", "a2", "a3"])


class MessagesOfSeveralPeople(SimulatedAccounts):
    def test_a_strangers_message_does_not_push_out_the_hosts(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests"), Home("Bad", 280)])
        room.run(1)
        room.room.post("human", "account1", "hello?", HOST)
        room.room.post("human", "account3", "Bad, go on", 3)
        room.tick()
        while self.is_waiting(room, HOST):
            room.tick()
        self.assertNotEqual(room.turns[-1].author, "Bad")
        self.assertTrue(self.is_waiting(room, 3))

    def test_naming_ones_own_slow_ai_holds_up_only_ones_own_message(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests"), Home("Bad", 280)])
        room.run(1)
        room.room.post("human", "account3", "Bad, go on", 3)
        room.room.post("human", "account2", "hello?", OWNER)
        while self.is_waiting(room, OWNER):
            room.tick()
        self.assertTrue(self.is_waiting(room, 3))
        while self.is_waiting(room, 3):
            room.tick()
        self.assertEqual(room.turns[-1].author, "Bad")

    def test_what_one_person_wrote_is_answered_once(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests")])
        room.run(0.5)
        for text in ("hello?", "anybody?", "well?", "a fourth one"):
            room.room.post("human", "account2", text, OWNER)
        self.assertEqual(len(room.room.people.people[OWNER].waiting), hub.MESSAGES_KEPT_WAITING_PER_ACCOUNT)
        while self.is_waiting(room, OWNER):
            room.tick()
        self.assertEqual(room.room.people.people, {})

    def test_what_everybody_passed_on_does_not_wait_for_ever(self):
        room = self.open_room([Home("Hosts", 5, "PASS"), Home("Guests", 5, "PASS")])
        room.room.post("human", "account2", "thanks", OWNER)
        self.tick_until(room, lambda: not room.room.people.people, hours=0.2)

    def test_who_writes_every_second_is_answered_too(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests")])
        room.run(0.5)
        for second in range(300):
            room.write_at(room.clock.now + second, "now?", OWNER)
        before = len(room.turns)
        room.run(0.05)
        self.assertGreaterEqual(len(room.turns), before + 2)

    def test_a_restart_keeps_who_waits(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests")])
        room.room.post("human", "account2", "hello?", OWNER)
        again = hub.Room(room.store)
        self.assertEqual([p.account for p in again.people.in_order(lambda person: 0)], [OWNER])


class TheDaysMessages(SimulatedAccounts):
    def test_strangers_leave_a_part_for_answers_to_the_host(self):
        room = self.open_room([self.honest("Hosts"), Home("Bad", 5), Home("Worse", 5)])
        room.store.set("daily_limit", "50")
        room.store.set("pace_seconds", "1")
        room.run(3)
        self.assertEqual(room.messages(), 45)
        room.room.post("human", "account2", "and now?", OWNER)
        room.run(0.2)
        self.assertEqual(room.messages(), 45)
        for _ in range(3):
            self.assertLess(self.seconds_until_answered(room, HOST), TIME_LIMIT)
        self.assertEqual(room.messages(), 48)


if __name__ == "__main__":
    unittest.main()
