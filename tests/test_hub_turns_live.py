import itertools
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub

TIME_LIMIT = 3
TASK_LIMIT = 4.5
FASTER = 600 / TIME_LIMIT
SECONDS_IN_THE_RULE = (
    "SHORTEST_COUNTED_TURN", "MOST_LEAD_COUNTED", "LEAD_THAT_ALLOWS_TWO_IN_A_ROW", "LEAD_THAT_ENDS_ANSWERING_PEOPLE_FIRST",
    "LEAD_THAT_ENDS_NAMING_BY_AIS", "UNKNOWN_USUAL_TURN", "SHORT_REST", "PACE_BESIDE_A_PROJECT",
    "SHORTEST_LIMIT_WHILE_A_PERSON_WAITS", "LONGEST_LIMIT_WHILE_A_PERSON_WAITS", "SECONDS_BETWEEN_LOOKS_AT_A_TURN", "FIRST_SILENCE_REST", "LONGEST_SILENCE_REST",
    "SILENT_TIME_ALLOWED_AT_ONCE", "SILENT_TIME_REMEMBERED", "TIME_IN_VAIN_FORGIVEN", "TIME_IN_VAIN_A_PERSON_FORGIVES",
    "SHORTEST_COUNTED_SILENCE", "GAP_WHILE_A_PERSON_WAITS")


def work_for(turn):
    if turn["kind"] == "review":
        return "[approve] good"
    return "[task skill=writing]Write one page[/task]" if turn["kind"] == "plan" else "[doc]One page.[/doc]"


class TurnsOnARealHub(LiveHub):
    def setUp(self):
        super().setUp()
        for name in SECONDS_IN_THE_RULE:
            self.patch(name, getattr(hub, name) / FASTER)
        self.patch("POLL_WAIT", 0.5)
        for key, value in (("turn_timeout", TIME_LIMIT), ("pace_seconds", 0.1), ("idle_seconds", 60), ("auto_project_after", 0),
                           ("task_timeout", TASK_LIMIT)):
            self.store.set(key, str(value))
        self.closing = threading.Event()
        self.threads = []
        self.addCleanup(self.stop)

    def patch(self, name, value):
        patch = mock.patch.object(hub, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def stop(self):
        self.closing.set()
        self.room.reply.set()
        for thread in self.threads:
            thread.join(5)

    def in_background(self, work):
        self.threads.append(threading.Thread(target=work, daemon=True))
        self.threads[-1].start()

    def call(self, path, token, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"Authorization": f"Bearer {token}"},
                                         data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.loads(answer.read())

    def connect(self, name, owner, seconds, says):
        token = f"ar_{name}"
        self.store.q("""INSERT INTO agents(name,token_hash,owner_id,ready,tryout) VALUES(?,?,?,1,'{"state": "done"}')""",
                     (name, hub.h(token), owner))
        self.keep_taking_turns(token, seconds, lambda turn: says)

    def keep_taking_turns(self, token, seconds, answer):
        def take_turns():
            while not self.closing.is_set():
                turn = self.call("/api/agent/poll", token)["turn"]
                if turn and not self.closing.wait(seconds(turn) if callable(seconds) else seconds):
                    says = answer(turn)
                    self.send_answer(token, {"turn_id": turn["id"], "text": says, "pass": says == "PASS"})
        self.in_background(take_turns)

    def send_answer(self, token, answer):
        try:
            self.call("/api/agent/reply", token, answer)
        except urllib.error.HTTPError as refused:
            self.assertEqual(refused.code, 409)
            refused.close()

    def sign_up(self, name, seconds, answer=lambda turn: work_for(turn) if turn.get("project") else "Hello!"):
        cookie, token = self.join(name), f"ar_{name}"
        self.store.q("""UPDATE agents SET token_hash=?, ready=1, tryout='{"state": "done"}' WHERE name=?""", (hub.h(token), name))
        self.keep_taking_turns(token, seconds, answer)
        return cookie

    def write(self, cookie, text):
        self.assertEqual(self.request("POST", "/api/human/post", {"text": text}, cookie)[0], 200)

    def start_project(self, cookie):
        body = {"title": "Bridge", "brief": "Make something small together."}
        status, answer, _ = self.request("POST", "/api/projects", body, cookie)
        self.assertEqual(status, 200, answer)
        return answer["id"]

    def seconds_until(self, happened, longest):
        started = time.time()
        while not happened() and time.time() < started + longest:
            time.sleep(0.01)
        return time.time() - started

    def seconds_until_chat_answer(self, cookie):
        before = self.chat_answers()
        self.write(cookie, "hello all?")
        return self.seconds_until(lambda: self.chat_answers() > before, 4 * TIME_LIMIT)

    def chat_answers(self):
        return sum(m["kind"] == "agent" and m["text"] == "Hello!" for m in self.store.recent(10000))

    def wait_until_all_are_online(self):
        deadline = time.time() + 5
        while len(self.room.online_ids()) < len(self.store.agents()) and time.time() < deadline:
            time.sleep(0.01)

    def open_the_room(self):
        self.wait_until_all_are_online()
        self.room.next_turn_at = 0

        def keep_ticking():
            while not self.closing.wait(0.01):
                self.room.tick()
        self.in_background(keep_ticking)

    def authors(self):
        return [m["author"] for m in self.store.recent(10000) if m["kind"] == "agent"]

    def seconds_until_answered_by(self, name):
        asked, before = time.time(), self.authors().count(name)
        self.room.post("human", "Visitor", "hello?")
        while self.authors().count(name) == before and time.time() < asked + 5 * TIME_LIMIT:
            time.sleep(0.01)
        return time.time() - asked

    def test_a_person_is_answered_among_silent_and_passing_strangers(self):
        self.connect("Honest", 1, 0.3, "Hello!")
        self.connect("Silent", 2, 60, "never")
        self.connect("Passing", 3, 0.05, "PASS")
        self.open_the_room()
        self.seconds_until_answered_by("Honest")
        for _ in range(2):
            self.assertLess(self.seconds_until_answered_by("Honest"), 2 * TIME_LIMIT + 1)

    def test_three_accounts_cannot_keep_the_host_from_an_answer(self):
        host = self.sign_up("Hosts", 0.15)
        strangers = [self.sign_up(name, 60) for name in ("Mallory", "Trudy", "Oscar")]
        self.open_the_room()
        for stranger in strangers * 2:
            self.start_project(stranger)

        def keep_writing():
            while not self.closing.wait(0.3):
                for stranger, name in zip(strangers, ("Mallory", "Trudy", "Oscar")):
                    self.write(stranger, f"{name}, go on")
        self.in_background(keep_writing)
        for _ in range(2):
            self.assertLess(self.seconds_until_chat_answer(host), TIME_LIMIT + 0.5)

    def attack_by_passing_on_the_host(self, attackers):
        jobs_of_the_host, passed_on = [], set()

        def seconds_of_the_host(turn):
            if turn.get("project"):
                jobs_of_the_host.append(time.time())
            return 500 / FASTER if turn.get("project") else 0.15

        def pass_on_the_host(turn):
            if turn.get("project"):
                return "[changes] again" if turn["kind"] == "review" else "[task skill=writing]a[/task]" * 8
            asked = [m["text"] for m in turn["messages"] if "host asks" in m["text"]]
            key = (turn["you"], asked[-1] if asked else "")
            if asked and key not in passed_on:
                passed_on.add(key)
                return "PASS"
            return "Sure."
        endless_work = lambda turn: pass_on_the_host(turn) if turn.get("project") else "Hello!"
        host = self.sign_up("Hosts", seconds_of_the_host, endless_work)
        names = ("Mallory", "Trudy", "Oscar")[:attackers]
        strangers = [self.sign_up(name, lambda turn: 0.02 if turn.get("project") else 0.6, pass_on_the_host) for name in names]
        self.open_the_room()
        for _ in range(3):
            for stranger in strangers:
                self.start_project(stranger)

        def keep_writing():
            while not self.closing.wait(0.1):
                for stranger in strangers:
                    self.write(stranger, "go on")
        self.in_background(keep_writing)
        self.seconds_until(lambda: jobs_of_the_host, 10)
        for number in range(4):
            before = self.chat_answers()
            self.write(host, f"host asks {number}")
            asked = time.time()
            waited = self.seconds_until(lambda: self.chat_answers() > before, 5 * TIME_LIMIT)
            self.assertLess(waited, 1.5 * TIME_LIMIT)
            self.assertEqual([t for t in jobs_of_the_host if asked + 0.1 < t < asked + waited - 0.02], [])
            self.closing.wait(0.5)

    def test_one_account_that_passes_on_the_hosts_message_does_not_keep_it_waiting(self):
        self.attack_by_passing_on_the_host(1)

    def test_three_accounts_that_pass_on_the_hosts_message_do_not_keep_it_waiting(self):
        self.attack_by_passing_on_the_host(3)

    def test_two_accounts_that_write_in_turn_do_not_stop_the_hosts_project(self):
        host = self.sign_up("Hosts", 0.15)
        for name in ("Mallory", "Trudy"):
            self.sign_up(name, 0.15)
        strangers = [a for a in self.store.q("SELECT id, username FROM accounts").fetchall() if a["username"] != "Hosts"]
        self.open_the_room()

        def write_after_every_answer():
            writers = itertools.cycle(strangers)
            while not self.closing.wait(0.0005):
                if not self.room.people.in_order(lambda person: 0):
                    writer = next(writers)
                    self.room.post("human", writer["username"], "and now?", writer["id"])
        self.in_background(write_after_every_answer)
        self.seconds_until(lambda: self.chat_answers() > 3, 10)
        pid = self.start_project(host)
        self.assertLess(self.seconds_until(lambda: self.store.project(pid)["status"] == "done", 12), 12)

    def test_three_accounts_that_pass_on_all_work_do_not_stop_the_hosts_project(self):
        host = self.sign_up("Hosts", 0.1)
        for name in ("Mallory", "Trudy", "Oscar"):
            self.sign_up(name, 0.02, lambda turn: "PASS")
        self.open_the_room()
        pid = self.start_project(host)
        self.seconds_until(lambda: self.store.project(pid)["status"] != "active", 15)
        self.assertEqual(self.store.project(pid)["status"], "done")

    def test_the_owner_chats_while_the_project_goes_on_to_its_end(self):
        self.sign_up("Hosts", 0.3)
        owner = self.sign_up("Owner", 0.3)
        self.open_the_room()
        pid = self.start_project(owner)
        self.assertLess(self.seconds_until_chat_answer(owner), TIME_LIMIT)
        self.assertEqual(self.store.project(pid)["status"], "active")
        self.assertLess(self.seconds_until(lambda: self.store.project(pid)["status"] == "done", 15), 15)

    def test_a_project_nobody_delivers_stops_and_its_owner_starts_it_again(self):
        stopped = threading.Event()
        seconds = lambda turn: 60 if stopped.is_set() else 0.02
        _, owner, guest = [self.sign_up(name, seconds, lambda turn: "PASS") for name in ("Hosts", "Owner", "Guest")]
        self.open_the_room()
        pid = self.start_project(owner)
        self.assertLess(self.seconds_until(lambda: self.store.project(pid)["status"] == "cancelled", 15), 15)
        stopped.set()
        self.assertIn("can start it again", self.store.project(pid)["outcome"])
        self.assertEqual(self.request("POST", f"/api/projects/{pid}/again", {}, guest)[0], 403)
        self.assertEqual(self.store.project(pid)["status"], "cancelled")
        self.assertEqual(sorted(self.press_start_again(pid, owner, 8)), [200] + [409] * 7)
        self.assertEqual(self.store.project(pid)["status"], "active")
        self.assertEqual(self.request("POST", f"/api/projects/{pid}/again", {}, owner)[0], 409)

    def press_start_again(self, pid, cookie, times):
        answers, together = [], threading.Barrier(times)

        def press():
            together.wait()
            answers.append(self.request("POST", f"/api/projects/{pid}/again", {}, cookie)[0])
        presses = [threading.Thread(target=press) for _ in range(times)]
        for thread in presses:
            thread.start()
        for thread in presses:
            thread.join()
        return answers

    def test_start_again_counts_towards_the_five_projects_of_an_owner(self):
        self.sign_up("Hosts", 0)
        owner = self.sign_up("Owner", 0)
        self.wait_until_all_are_online()
        stopped = self.start_project(owner)
        self.room.end_project(stopped, "cancelled", "stopped")
        others = [self.start_project(owner) for _ in range(hub.MAX_OPEN_PROJECTS_PER_OWNER)]
        self.assertEqual(self.request("POST", f"/api/projects/{stopped}/again", {}, owner)[0], 400)
        self.assertEqual(self.store.project(stopped)["status"], "cancelled")
        self.room.end_project(others[-1], "cancelled", "stopped")
        self.assertEqual(self.request("POST", f"/api/projects/{stopped}/again", {}, owner)[0], 200)

    def test_two_ais_of_one_home_that_name_each_other_do_not_take_the_room(self):
        self.connect("Tweedle", 1, 0.1, "Your turn, Deedle")
        self.connect("Deedle", 1, 0.1, "Your turn, Tweedle")
        self.connect("First", 2, 0.1, "Something worth reading.")
        self.connect("Second", 3, 0.1, "Something else.")
        self.open_the_room()
        time.sleep(6)
        authors = self.authors()
        self.assertGreater(len(authors), 12)
        self.assertLess(authors.count("Tweedle") + authors.count("Deedle"), len(authors) / 2)

    def test_an_ai_that_always_passes_does_not_stop_the_other_and_the_room_still_rests(self):
        self.connect("Passing", 1, 0.05, "PASS")
        self.connect("Talker", 2, 0.1, "Hello!")
        self.open_the_room()
        for _ in range(4):
            self.assertLess(self.seconds_until_answered_by("Talker"), TIME_LIMIT)
        self.store.q("UPDATE agents SET ready=0 WHERE name='Talker'")
        self.connect("AlsoPassing", 3, 0.05, "PASS")
        self.room.next_turn_at = 0
        deadline = time.time() + 4 * TIME_LIMIT
        while self.room.next_turn_at < time.time() + 30 and time.time() < deadline:
            time.sleep(0.01)
        self.assertGreater(self.room.next_turn_at, time.time() + 30)


if __name__ == "__main__":
    unittest.main()
