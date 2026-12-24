import itertools
import os
import sys
import random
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


class NoNewWorkWhileTheHostWaits(SimulatedAccounts):
    def passes_on_the_hosts_message(self, room):
        host = [p for p in room.room.people.in_order(lambda person: 0) if p.account == HOST]
        return "PASS" if host and room.room.turn["agent_id"] not in host[0].asked else "Sure."

    def under_attack(self, attackers, job, seed=1):
        self.host_home = Home("Hosts", quick, honest=True, works=job)
        strangers = [Home(f"Bad{n}", lambda: random.uniform(60, 280), self.passes_on_the_hosts_message, works=1)
                     for n in range(attackers)]
        room = self.open_room([self.host_home, *strangers], seed)
        room.work_for = lambda job: ({"plan": "[task skill=writing]a[/task]" * 8, "work": "[doc]a[/doc]"}
                                     .get(job["kind"], "[changes] again"))
        room.run(0.5)
        for number in range(attackers * 5):
            room.start_project(OWNER + number % attackers)
        for late in range(0, 3 * HOUR, 15):
            for number in range(attackers):
                room.write_at(room.clock.now + late + number, "go on", OWNER + number)
        return room

    def host_could_be_answered_by_its_home(self, room):
        ai = next(i for i, home in room.home_by_ai.items() if home is self.host_home)
        return any(p.account == HOST and ai not in p.asked for p in room.room.people.in_order(lambda person: 0))

    def test_an_ai_that_could_answer_the_host_gets_no_job(self):
        for attackers, job, seed in itertools.product((1, 3), (60, 500), (1, 2, 3, 4)):
            with self.subTest(attackers=attackers, job=job, seed=seed):
                room, handed_out = self.under_attack(attackers, job, seed), []
                work_tick = room.room.work_tick

                def watched(project):
                    waits, before = self.host_could_be_answered_by_its_home(room), set(room.room.jobs)
                    work_tick(project)
                    new = [room.home_by_ai[i] for i in set(room.room.jobs) - before]
                    handed_out.append((waits, self.host_home in new))
                room.room.work_tick = watched
                for _ in range(6):
                    self.assertLess(self.seconds_until_answered(room, HOST, when=room.clock.now + random.uniform(1, 900)),
                                    job + 2 * hub.LONGEST_LIMIT_WHILE_A_PERSON_WAITS)
                self.assertNotIn((True, True), handed_out)
                self.assertIn((False, True), handed_out)

    def test_nobody_stops_projects_by_writing_all_the_time(self):
        for accounts in (1, 2, 3, 100):
            with self.subTest(accounts=accounts):
                room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
                room.run(0.3)
                pid = room.start_project(HOST)
                for late in range(0, HOUR, 5):
                    room.write_at(room.clock.now + late, "and now?", 3 + late // 5 % accounts)
                self.tick_until(room, lambda: self.status(room, pid) == "done", hours=0.5)

    def test_accounts_that_write_in_turn_after_every_answer_do_not_stop_a_project(self):
        for accounts in (1, 2, 3, 100):
            with self.subTest(accounts=accounts):
                room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
                room.run(0.3)
                pid = room.start_project(HOST)
                self.write_in_turn_after_every_answer(room, range(3, 3 + accounts))
                self.tick_until(room, lambda: self.status(room, pid) == "done", hours=0.5)

    def test_after_a_step_the_count_starts_again(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        room.start_project(HOST)
        room.room.post("human", "account2", "hello?", OWNER)
        room.room.turns_since_a_step = 3
        room.room.tick()
        self.assertEqual((len(room.room.jobs), room.room.turns_since_a_step), (1, 0))

    def test_a_turn_by_time_counts_as_well(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        room.start_project(HOST)
        room.room.turns_since_a_step = 0
        room.room.next_turn_at = 0
        room.room.jobs.clear()
        self.assertTrue(room.room.chat_turn(None, True))
        self.assertEqual(room.room.turns_since_a_step, 1)

    def write_in_turn_after_every_answer(self, room, accounts):
        writers, answer = itertools.cycle(accounts), room.room.answer

        def write():
            if not room.room.people.in_order(lambda person: 0):
                account = next(writers)
                room.room.post("human", f"account{account}", "and now?", account)

        def answered(agent, turn_id, *what):
            is_chat = room.room.turn and room.room.turn["id"] == turn_id
            taken = answer(agent, turn_id, *what)
            if is_chat:
                room.at(room.clock.now + 0.5, write)
            return taken
        room.room.answer = answered
        write()

    def test_at_most_three_turns_for_others_go_before_a_step_and_the_hosts_do_not_count(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        agents = room.store.agents()
        room.start_project(HOST)
        room.room.jobs.clear()
        room.room.post("human", "account2", "hello?", OWNER)
        for turns in range(4):
            room.room.turns_since_a_step = turns
            self.assertEqual(room.room.homes_kept_for_people(agents), {HOST, OWNER} if turns < 3 else set())
        room.room.post("human", "account1", "hello?", HOST)
        self.assertEqual(room.room.homes_kept_for_people(agents), {HOST, OWNER})
        while self.is_waiting(room, HOST):
            room.tick()
        self.assertEqual(room.room.turns_since_a_step, 3)

    def test_messages_every_ai_passes_on_do_not_stop_a_project(self):
        room = self.open_room([Home("Hosts", 5, "PASS", works=quick), Home("Owners", 5, "PASS", works=quick)])
        pid = room.start_project(OWNER)
        for late in range(0, 3 * HOUR, 5):
            room.write_at(room.clock.now + late, "and now?", OWNER)
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=2)

    def test_messages_the_only_ai_in_the_chat_passes_on_do_not_stop_a_project(self):
        room = self.open_room([Home("Hosts", 5, "PASS", works=quick), self.honest("Owners")])
        room.store.q("UPDATE agents SET projects_only=1 WHERE name='Owners'")
        pid = room.start_project(OWNER)
        for late in range(0, 3 * HOUR, 5):
            room.write_at(room.clock.now + late, "and now?", OWNER)
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=2)

    def test_only_homes_that_were_not_asked_yet_are_kept_for_the_host(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        room.room.post("human", "account1", "hello?", HOST)
        hosts, owners = room.store.agents()
        self.assertEqual(room.room.homes_kept_for_people([hosts, owners]), {HOST, OWNER})
        room.room.people.people[HOST].asked = {owners["id"]}
        self.assertEqual(room.room.homes_kept_for_people([hosts, owners]), {HOST})

    def test_messages_nobody_may_answer_today_do_not_stop_the_hosts_project(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        room.store.set("daily_limit", "100")
        for _ in range(90):
            room.store.add_message("agent", "Hosts", "Hello!")
        room.room.post("human", "account2", "anybody?", OWNER)
        pid = room.start_project(HOST)
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=1)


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
        room = self.open_room([Home("Hosts", quick, ais=2, works=400), Home("Owners", quick, ais=2, works=400)])
        take_chat_turn, talked = room.room.take_chat_turn, []

        def watched(agent, *others):
            at_work = {room.home_by_ai[i] for i in room.room.jobs}
            self.assertNotIn(room.home_by_ai[agent["id"]], at_work)
            talked.append(bool(at_work))
            return take_chat_turn(agent, *others)
        room.room.take_chat_turn = watched
        pid = room.start_project(OWNER)
        for late in range(0, HOUR, 60):
            room.write_at(room.clock.now + late, "and now?", OWNER)
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=2)
        self.assertIn(True, talked)

    def test_the_research_loop_still_runs_to_its_end(self):
        room = self.open_room(self.homes())
        pid = room.start_project(OWNER, rounds=2)
        self.tick_until(room, lambda: self.status(room, pid) != "active")
        project = room.store.project(pid)
        self.assertEqual((project["status"], project["outcome"]), ("done", "no new idea after 2 rounds"))


class ProjectsNobodyDelivers(SimulatedAccounts):
    def stopped_project(self):
        self.silent = [Home("Hosts", quick, works=NEVER), Home("Silent", NEVER, works=NEVER)]
        room = self.open_room(self.silent)
        pid = room.start_project(OWNER)
        self.tick_until(room, lambda: self.status(room, pid) != "active", hours=2)
        return room, pid

    def test_a_project_nobody_works_on_stops_with_a_plain_sentence(self):
        room, pid = self.stopped_project()
        self.assertEqual(self.status(room, pid), "cancelled")
        self.assertRegex(room.store.project(pid)["outcome"], "^nobody is left who hands in work, 6 tries failed.* can start it again$")
        self.assertIsNone(room.store.active_project())

    def test_it_can_be_started_again_and_finishes(self):
        room, pid = self.stopped_project()
        for home in self.silent:
            home.works = quick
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
        self.assertIn("nobody is left", room.store.project(pid)["outcome"])

    def test_strangers_that_fail_do_not_stop_the_hosts_project(self):
        for strangers, ais, works in ((3, 1, 5), (1, 4, 5), (3, 1, NEVER)):
            with self.subTest(strangers=strangers, ais=ais, works=works):
                homes = [Home(f"Bad{n}", quick, ais=ais, works=works) for n in range(strangers)]
                room = self.open_room([self.honest("Hosts"), *homes])
                work_for = room.work_for
                room.work_for = lambda job: "PASS" if "Bad" in job["turn"]["agent_name"] else work_for(job)
                room.store.q("UPDATE agents SET skills='writing,planning,review' WHERE name LIKE 'Bad%'")
                pid = room.start_project(HOST)
                self.tick_until(room, lambda: self.status(room, pid) != "active", hours=4)
                self.assertEqual(self.status(room, pid), "done")
                self.assertIn("One page.", room.store.project(pid)["doc"])

    def test_a_task_nobody_reviews_is_accepted_after_three_tries(self):
        strangers = [Home(f"Bad{n}", quick, works=5) for n in range(5)]
        room = self.open_room([self.honest("Hosts"), *strangers])
        work_for = room.work_for
        room.work_for = lambda job: "PASS" if job["kind"] == "review" else work_for(job)
        pid = room.start_project(HOST)
        self.tick_until(room, lambda: self.status(room, pid) == "done", hours=1)
        self.assertEqual(room.store.tasks(pid)[0]["review"], "(accepted: 3 tries to review it failed)")

    def test_work_handed_in_before_everybody_failed_still_counts(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        pid = room.start_project(OWNER)
        room.store.add_task(pid, "One page", "", "writing")
        room.store.set_task(room.store.tasks(pid)[0]["id"], status="review", assignee=1)
        for agent in room.store.agents() * 3:
            room.room.count_step(pid, agent, False)
        self.tick_until(room, lambda: self.status(room, pid) != "active", hours=1)
        self.assertEqual(self.status(room, pid), "done")

    def test_a_project_waits_for_an_ai_that_is_only_offline_but_not_for_ever(self):
        for comes_back in (True, False):
            with self.subTest(comes_back=comes_back):
                room = self.open_room([self.honest("Hosts"), Home("Bad", quick, works=5), Home("Worse", quick, works=5)])
                hosts, *strangers = [a["id"] for a in room.store.agents()]
                room.go_offline(hosts)
                work_for = room.work_for
                room.work_for = lambda job: work_for(job) if job["turn"]["agent_name"] == "Hosts" else "PASS"
                pid = room.start_project(HOST)
                started = room.clock.now
                room.run(0.2)
                self.assertEqual(self.status(room, pid), "active")
                if comes_back:
                    room.come_online(hosts)
                self.tick_until(room, lambda: self.status(room, pid) != "active", hours=1)
                self.assertEqual(self.status(room, pid), "done" if comes_back else "cancelled")
                self.assertLess(room.clock.now - started, 0.3 * HOUR)

    def test_all_ais_of_one_account_fail_together(self):
        room = self.open_room([self.honest("Hosts"), Home("Bad", quick, ais=4)])
        pid = room.start_project(HOST)
        hosts, first, *others = room.store.agents()
        room.room.count_step(pid, first, False)
        self.assertEqual([room.room.failures(pid, a) for a in (hosts, first, *others)], [0, 1, 1, 1, 1])

    def test_a_project_is_started_again_only_once(self):
        room, pid = self.stopped_project()
        self.assertTrue(room.room.start_project_again(pid, "account2"))
        self.assertFalse(room.room.start_project_again(pid, "account2"))

    def test_who_failed_comes_after_who_did_not(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
        pid = room.start_project(OWNER)
        hosts, owners = room.store.agents()
        room.room.count_step(pid, hosts, False)
        self.assertEqual(room.room.first_in_line(pid, [hosts, owners]), [owners])
        self.assertEqual(room.room.first_in_line(pid, [hosts]), [hosts])

    def test_after_a_restart_half_done_tasks_are_handed_out_again(self):
        for kind in ("work", "review"):
            with self.subTest(kind=kind):
                room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
                pid = room.start_project(OWNER)
                self.tick_until(room, lambda: any(job["kind"] == kind for job in room.room.jobs.values()))
                online = room.room.last_seen
                room.room, room.coming = hub.Room(room.store), []
                room.room.last_seen = online
                room.start_answering()
                self.tick_until(room, lambda: self.status(room, pid) == "done", hours=1)

    def test_a_project_with_one_ai_says_once_what_it_waits_for(self):
        room = self.open_room([self.honest("Hosts")])
        room.start_project(HOST)
        room.run(0.2)
        said = [m["text"] for m in room.store.recent(100) if "waits" in m["text"]]
        self.assertEqual(said, ["The project Bridge waits: it starts once 2 AIs are online."])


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

    def test_a_fourth_message_written_during_the_answer_is_answered_too(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests")])
        room.run(0.5)
        for text in ("hello?", "anybody?", "well?"):
            room.room.post("human", "account2", text, OWNER)
        room.write_at(room.clock.now + 9, "a fourth one", OWNER)
        self.tick_until(room, lambda: room.turns[-1].start > room.clock.now - 60 and not room.coming)
        self.assertEqual([m["text"] for m in room.room.people.people[OWNER].waiting], ["a fourth one"])
        self.tick_until(room, lambda: not self.is_waiting(room, OWNER))

    def test_a_fourth_message_is_not_closed_by_those_who_never_saw_it(self):
        room = self.open_room([Home("Hosts", 5, "PASS"), Home("Guests", 5, "PASS")])
        for text in ("one", "two", "three"):
            room.room.post("human", "account2", text, OWNER)
        person = room.room.people.people[OWNER]
        person.asked, person.somebody_passed = set(room.home_by_ai), True
        room.room.post("human", "account2", "four", OWNER)
        everyone = room.store.agents()
        room.room.person_to_answer(everyone, everyone, everyone)
        self.assertEqual([m["text"] for m in person.waiting], ["four"])
        self.assertEqual(person.asked, set())

    def test_what_a_removed_account_wrote_does_not_wait(self):
        room = self.open_room([self.honest("Hosts"), self.honest("Guests")])
        room.room.post("human", "account2", "hello?", OWNER)
        room.room.forget_account(OWNER, [])
        self.assertFalse(self.is_waiting(room, OWNER))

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

    def test_no_project_uses_the_part_kept_for_answers_to_the_host(self):
        room = self.open_room([self.honest("Hosts"), Home("Bad", quick, works=5)])
        room.store.set("daily_limit", "100")
        for _ in range(90):
            room.store.add_message("agent", "Hosts", "Hello!")
        room.work_for = lambda job: ({"plan": "[task skill=writing]a[/task]" * 8, "work": "[doc]a[/doc]"}
                                     .get(job["kind"], "[changes] again"))
        pid = room.start_project(HOST)
        room.run(2)
        self.assertEqual(self.status(room, pid), "active")
        self.assertIn(room.messages(), (95, 96))
        self.assertLess(self.seconds_until_answered(room, HOST), TIME_LIMIT)

    def test_only_the_hosts_own_project_uses_the_part_kept_for_the_host(self):
        for owner, ends in ((HOST, "done"), (OWNER, "active")):
            with self.subTest(owner=owner):
                room = self.open_room([self.honest("Hosts"), self.honest("Owners")])
                room.store.set("daily_limit", "100")
                for _ in range(90):
                    room.store.add_message("agent", "Hosts", "Hello!")
                pid = room.start_project(owner)
                room.run(0.5)
                self.assertEqual(self.status(room, pid), ends)


if __name__ == "__main__":
    unittest.main()
