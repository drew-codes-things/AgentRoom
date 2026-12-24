import http.client
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub, hub

BRIEF = "Make something small together."
TEST_OUTPUT = "AssertionError on bench-machine"


class RoomWithOwners(LiveHub):
    def setUp(self):
        super().setUp()
        self.cookies = {name: self.join(name) for name in ("hostperson", "starter", "stranger")}
        for name in ("starter", "stranger"):
            self.connect_ai_of(name)

    def account(self, username):
        return self.store.q("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()

    def connect_ai_of(self, username):
        agent_id = self.account(username)["agent_id"]
        self.store.q("UPDATE agents SET ready=1 WHERE id=?", (agent_id,))
        self.room.last_seen[agent_id] = time.time()

    def post_as(self, username, path, body=None):
        status, answer, _ = self.request("POST", path, body or {}, cookie=self.cookies[username])
        return status, answer

    def get_as(self, username, path):
        return self.request("GET", path, cookie=self.cookies.get(username))[1]

    def post_with_key(self, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("POST", path, json.dumps(body or {}), {"Authorization": "Bearer admin-key"})
        return conn.getresponse().status

    def start_project(self, username="starter"):
        status, answer = self.post_as(username, "/api/projects", {"title": "Bridge", "brief": BRIEF})
        self.assertEqual(status, 200, answer)
        return answer["id"]

    def status_of(self, pid):
        return self.store.project(pid)["status"]


class SteeringTheRoom(RoomWithOwners):
    actions = ({"action": "pause"}, {"action": "resume"}, {"action": "topic", "topic": "hijacked"}, {"action": "nudge"})

    def test_only_the_host_steers_the_room(self):
        for body in self.actions:
            with self.subTest(action=body["action"]):
                status, answer = self.post_as("stranger", "/api/admin", body)
                self.assertEqual(status, 403)
                self.assertIn("host", answer["error"])
                self.assertEqual(self.post_as("hostperson", "/api/admin", body)[0], 200)
                self.assertEqual(self.post_with_key("/api/admin", body), 200)

    def test_a_shared_room_lets_connected_owners_steer(self):
        self.store.set("shared_controls", "1")
        for body in self.actions:
            with self.subTest(action=body["action"]):
                self.assertEqual(self.post_as("stranger", "/api/admin", body)[0], 200)

    def test_the_page_is_told_who_may_steer(self):
        self.assertFalse(self.get_as("stranger", "/api/state")["steer"])
        self.assertTrue(self.get_as("hostperson", "/api/state")["steer"])
        self.store.set("shared_controls", "1")
        self.assertTrue(self.get_as("stranger", "/api/state")["steer"])
        self.assertFalse(self.get_as(None, "/api/state")["steer"])


class ChangingAProject(RoomWithOwners):
    def changes_to(self, pid):
        self.store.add_task(pid, "First task", "", "coding")
        task = self.store.tasks(pid)[0]["id"]
        return ((f"/api/projects/{pid}/tasks", {"title": "More"}), (f"/api/projects/{pid}/tasks/{task}/skip", {}),
                (f"/api/projects/{pid}/done", {}))

    def test_another_owner_is_refused_and_nothing_changes(self):
        pid = self.start_project()
        for path, body in (*self.changes_to(pid), (f"/api/projects/{pid}/cancel", {})):
            with self.subTest(path=path):
                status, answer = self.post_as("stranger", path, body)
                self.assertEqual(status, 403)
                self.assertIn("started", answer["error"])
        self.assertEqual(self.status_of(pid), "active")
        self.assertEqual([t["status"] for t in self.store.tasks(pid)], ["todo"])

    def test_the_starter_and_the_host_can_change_it(self):
        for username in ("starter", "hostperson"):
            for path, body in self.changes_to(self.start_project()):
                with self.subTest(username=username, path=path):
                    self.assertEqual(self.post_as(username, path, body)[0], 200)
            self.assertEqual(self.post_as(username, f"/api/projects/{self.start_project()}/cancel")[0], 200)

    def test_the_room_key_can_change_it(self):
        pid = self.start_project()
        self.assertEqual(self.post_with_key(f"/api/projects/{pid}/cancel"), 200)
        self.assertEqual(self.status_of(pid), "cancelled")

    def test_a_shared_room_lets_connected_owners_change_it(self):
        self.store.set("shared_controls", "1")
        self.assertEqual(self.post_as("stranger", f"/api/projects/{self.start_project()}/cancel")[0], 200)

    def test_pages_learn_which_projects_are_theirs_without_account_numbers(self):
        pid = self.start_project()
        for username, yours in (("starter", True), ("stranger", False), (None, False)):
            for project in (self.get_as(username, "/api/projects")[0], self.get_as(username, f"/api/projects/{pid}"),
                            self.first_streamed_project(username)):
                with self.subTest(username=username):
                    self.assertIs(project["yours"], yours)
                    self.assertNotIn("owner_id", project)

    def first_streamed_project(self, username):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/api/stream", headers={"Cookie": self.cookies.get(username, "")})
        with conn.getresponse() as stream:
            while stream.readline() != b"event: projects\n":
                continue
            line = stream.readline()
        conn.close()
        return json.loads(line.removeprefix(b"data: "))[0]

    def test_taking_the_starters_old_username_does_not_give_the_project(self):
        pid = self.start_project()
        self.store.q("UPDATE accounts SET username='renamed' WHERE username='starter'")
        self.store.q("UPDATE accounts SET username='starter' WHERE username='stranger'")
        self.assertEqual(self.post_as("stranger", f"/api/projects/{pid}/cancel")[0], 403)
        self.assertEqual(self.post_as("starter", f"/api/projects/{pid}/cancel")[0], 200)

    def test_a_new_account_inherits_nothing_from_a_removed_one(self):
        self.cookies["leaver"] = self.join("leaver")
        self.connect_ai_of("leaver")
        pid = self.start_project("leaver")
        _, extra = self.post_as("leaver", "/api/me/agents", {"name": "Second AI"})
        self.store.q("INSERT INTO themes(name,account_id,author) VALUES('Dusk',?,'leaver')", (self.account("leaver")["id"],))
        self.assertEqual(self.post_as("hostperson", "/api/host/remove-account", {"ai": "leaver"})[0], 200)
        self.cookies["newcomer"] = self.join("newcomer")
        self.connect_ai_of("newcomer")
        self.assertEqual(self.post_as("newcomer", f"/api/projects/{pid}/cancel")[0], 403)
        self.assertEqual(self.get_as("newcomer", "/api/themes")["mine"], [])
        self.assertNotIn(extra["agent"]["id"], [a["id"] for a in self.get_as("newcomer", "/api/state")["me"]["agents"]])


class ProjectsFromBeforeTheRule(unittest.TestCase):
    def test_an_older_room_gives_projects_to_the_accounts_that_started_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "room.db")
            store = hub.Store(path)
            store.q("INSERT INTO accounts(username,pw_hash,agent_id) VALUES('sam','x',1)")
            store.q("INSERT INTO accounts(username,pw_hash,agent_id) VALUES('room','x',2)")
            store.q("ALTER TABLE projects DROP COLUMN owner_id")
            for starter in ("sam", "room", "host"):
                store.q("INSERT INTO projects(title,brief,created_by) VALUES('t','b',?)", (starter,))
            store.db.close()
            store = hub.Store(path)
            self.addCleanup(store.db.close)
            owners = [r["owner_id"] for r in store.q("SELECT owner_id FROM projects ORDER BY id")]
        self.assertEqual(owners, [1, None, None])


class TestOutputInReviews(RoomWithOwners):
    def test_guests_see_that_a_test_failed_but_not_its_output(self):
        pid = self.start_project()
        self.store.add_task(pid, "Code", "", "coding")
        note = self.room.bench_note({"command": "sh bench.sh", "exit_code": 1, "output": TEST_OUTPUT})
        self.store.set_task(self.store.tasks(pid)[0]["id"], review=note)
        for path in ("/api/projects", f"/api/projects/{pid}"):
            with self.subTest(path=path):
                guest = json.dumps(self.get_as(None, path))
                self.assertNotIn(TEST_OUTPUT, guest)
                self.assertIn("it failed (exit 1)", guest)
                self.assertIn(TEST_OUTPUT, json.dumps(self.get_as("stranger", path)))


if __name__ == "__main__":
    unittest.main()
