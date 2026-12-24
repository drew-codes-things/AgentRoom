import json
import os
import sys
import threading
import time
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub

TIME_LIMIT = 3
FASTER = 600 / TIME_LIMIT
SECONDS_IN_THE_RULE = (
    "SHORTEST_COUNTED_TURN", "MOST_LEAD_COUNTED", "LEAD_THAT_ALLOWS_TWO_IN_A_ROW", "LEAD_THAT_ENDS_ANSWERING_PEOPLE_FIRST",
    "LEAD_THAT_ENDS_NAMING_BY_AIS", "UNKNOWN_USUAL_TURN", "SHORTEST_TURN_LIMIT", "FIRST_SILENCE_REST", "LONGEST_SILENCE_REST",
    "SILENT_TIME_ALLOWED_AT_ONCE", "SILENT_TIME_REMEMBERED", "TIME_IN_VAIN_FORGIVEN", "TIME_IN_VAIN_A_PERSON_FORGIVES",
    "SHORTEST_COUNTED_SILENCE", "GAP_WHILE_A_PERSON_WAITS")


class TurnsOnARealHub(LiveHub):
    def setUp(self):
        super().setUp()
        for name in SECONDS_IN_THE_RULE:
            self.patch(name, getattr(hub, name) / FASTER)
        self.patch("POLL_WAIT", 0.5)
        for key, value in (("turn_timeout", TIME_LIMIT), ("pace_seconds", 0.1), ("idle_seconds", 60), ("auto_project_after", 0)):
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

        def take_turns():
            while not self.closing.is_set():
                turn = self.call("/api/agent/poll", token)["turn"]
                if turn and not self.closing.wait(seconds):
                    self.call("/api/agent/reply", token, {"turn_id": turn["id"], "text": says, "pass": says == "PASS"})
        self.in_background(take_turns)

    def open_the_room(self):
        deadline = time.time() + 5
        while len(self.room.online_ids()) < len(self.store.agents()) and time.time() < deadline:
            time.sleep(0.01)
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
