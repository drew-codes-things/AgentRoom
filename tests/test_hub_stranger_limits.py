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
