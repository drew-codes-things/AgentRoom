import http.client
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub

BRIEF = "a brief that is long enough"


class OwnerLimits(LiveHub):
    def setUp(self):
        super().setUp()
        self.join("Roomkeeper")
        self.cookie = self.connected_owner("keeper")

    def connected_owner(self, name):
        cookie = self.join(name)
        agent = self.store.agent_by_name(name)
        self.store.q("UPDATE agents SET ready=1 WHERE id=?", (agent["id"],))
        self.room.last_seen[agent["id"]] = time.time()
        return cookie

    def post(self, path, body, cookie=None):
        return self.request("POST", path, body, cookie or self.cookie)[0]

    def test_one_owner_cannot_flood_the_room_with_writes(self):
        with mock.patch.object(hub.Handler, "owner_writes", hub.WindowLimit(3, 60), create=True):
            answers = [self.post("/api/human/post", {"text": f"hello {n}"}) for n in range(4)]
            self.assertEqual(answers, [200, 200, 200, 429])
            self.assertEqual(self.post("/api/admin", {"action": "topic", "topic": "mine"}), 429)
            self.assertEqual(self.post("/api/human/post", {"text": "hi"}, self.connected_owner("Alice")), 200)
        self.assertEqual(self.store.q("SELECT COUNT(*) c FROM messages WHERE kind='human'").fetchone()["c"], 4)

    def test_the_host_can_pause_however_much_they_did_before(self):
        cookie = "ar_session=" + self.store.new_session(1)
        self.store.set("shared_controls", "1")
        with mock.patch.object(hub.Handler, "owner_writes", hub.WindowLimit(1, 60)):
            for who in (cookie, self.cookie):
                self.assertEqual(self.post("/api/admin", {"action": "nudge"}, who), 200)
            self.assertEqual(self.post("/api/admin", {"action": "nudge"}, cookie), 429)
            self.assertEqual(self.post("/api/admin", {"action": "pause"}, self.cookie), 429)
            self.assertEqual(self.post("/api/admin", {"action": "pause"}, cookie), 200)
        self.assertEqual(self.store.get("paused"), "1")

    def test_a_new_username_does_not_bring_new_project_places(self):
        with mock.patch.object(hub, "MAX_OPEN_PROJECTS_PER_OWNER", 1):
            self.assertEqual(self.post("/api/projects", {"title": "One", "brief": BRIEF}), 200)
            self.store.q("UPDATE accounts SET username='renamed' WHERE username='keeper'")
            self.assertEqual(self.post("/api/projects", {"title": "Two", "brief": BRIEF}), 400)

    def test_one_owner_writes_only_so_much_in_a_day(self):
        with mock.patch.object(hub.Handler, "owner_writes_today", hub.WindowLimit(2, 86400), create=True):
            answers = [self.post("/api/human/post", {"text": f"hello {n}"}) for n in range(3)]
        self.assertEqual(answers, [200, 200, 429])

    def test_one_owner_cannot_fill_the_project_queue(self):
        with mock.patch.object(hub, "MAX_OPEN_PROJECTS_PER_OWNER", 2, create=True):
            answers = [self.post("/api/projects", {"title": f"P{n}", "brief": BRIEF}) for n in range(3)]
            self.assertEqual(answers, [200, 200, 400])
            self.assertEqual(self.post("/api/projects", {"title": "Hers", "brief": BRIEF},
                                       self.connected_owner("Alice")), 200)

    def test_a_project_takes_only_so_many_tasks(self):
        self.post("/api/projects", {"title": "P", "brief": BRIEF})
        with mock.patch.object(hub, "MAX_TASKS_PER_PROJECT", 2, create=True):
            answers = [self.post("/api/projects/1/tasks", {"title": f"T{n}"}) for n in range(3)]
        self.assertEqual(answers, [200, 200, 400])


class HandedInWork(LiveHub):
    def setUp(self):
        super().setUp()
        self.pid = self.store.add_project("P", BRIEF, "tester")
        self.store.start_next_project()
        self.store.add_task(self.pid, "Task", "", "coding")

    def hand_in(self, text):
        task = self.store.tasks(self.pid)[0]
        job = {"kind": "work", "project_id": self.pid, "task_id": task["id"]}
        self.room.finish_job(job, {"id": 1, "name": "Mallory"}, text, False)
        return self.store.tasks(self.pid)[0]

    def test_a_project_keeps_only_so_many_files(self):
        with mock.patch.object(hub, "MAX_FILES_PER_PROJECT", 3, create=True):
            self.hand_in("".join(f"[file path=f{n}.txt]x[/file]" for n in range(6)))
            self.assertEqual(len(self.store.files(self.pid)), 3)
            self.hand_in("[file path=f1.txt]changed[/file]")
        self.assertEqual(self.store.file(self.pid, "f1.txt"), "changed\n")

    def test_writing_for_the_document_is_kept_no_longer_than_the_document(self):
        task = self.hand_in("[doc]" + "x" * 200_000 + "[/doc]")
        self.assertEqual(len(task["doc_part"]), int(self.store.num("doc_max_chars")))


class RequestsAtOnce(LiveHub):
    def test_one_address_cannot_hold_every_thread(self):
        self.join("Mallory")
        token = self.store.new_agent_token(self.store.agent_by_name("Mallory")["id"])
        answers = []

        def poll():
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            conn.request("GET", "/api/agent/poll", headers={"Authorization": f"Bearer {token}"})
            answers.append(conn.getresponse().status)
            conn.close()

        with mock.patch.object(hub, "REQUESTS_PER_ADDRESS", 3, create=True), mock.patch.object(hub, "POLL_WAIT", 1.5):
            polls = [threading.Thread(target=poll) for _ in range(5)]
            for thread in polls:
                thread.start()
            for thread in polls:
                thread.join()
            self.assertEqual(sorted(answers), [200, 200, 200, 429, 429])
            self.assertEqual(self.request("GET", "/healthz")[0], 200)

    def test_streams_are_counted_for_a_whole_home_network(self):
        answers = []
        with mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2):
            for n in range(3):
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
                conn.request("GET", "/api/stream", headers={"CF-Connecting-IP": f"2001:db8:1:2::{n + 1}"})
                resp = conn.getresponse()
                self.addCleanup(conn.close)
                self.addCleanup(resp.close)
                answers.append(resp.status)
        self.assertEqual(answers, [200, 200, 429])


class HalfCharacters(LiveHub):
    def test_a_reply_with_half_a_character_still_ends_its_job(self):
        self.join("Mallory")
        agent = self.store.agent_by_name("Mallory")
        token = self.store.new_agent_token(agent["id"])
        pid = self.store.add_project("P", BRIEF, "tester")
        self.store.start_next_project()
        self.store.add_task(pid, "Task", "", "coding")
        task = self.store.tasks(pid)[0]
        self.store.set_task(task["id"], status="working", assignee=agent["id"])
        self.room.jobs[agent["id"]] = {"turn": {"id": "t1", "task": {"seq": 1}}, "kind": "work", "task_id": task["id"],
                                       "project_id": pid, "deadline": time.time() + 60}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        try:
            conn.request("POST", "/api/agent/reply", b'{"turn_id": "t1", "text": "done \\ud800 \\ud83d\\ude00"}',
                         {"Authorization": f"Bearer {token}"})
            conn.getresponse().read()
        except http.client.HTTPException:
            pass
        self.assertEqual(self.store.tasks(pid)[0]["status"], "review")
        self.assertIn("\U0001f600", self.store.project(pid)["doc"])


if __name__ == "__main__":
    unittest.main()
