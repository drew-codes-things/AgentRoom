import http.client
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub

BRIEF = "a brief that is long enough"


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
