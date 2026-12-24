import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub

HUB_FILE = os.path.abspath(hub.__file__)


class RemovedAccounts(LiveHub):
    def setUp(self):
        super().setUp()
        self.host = self.join("hostperson")
        self.cookie = self.join("leaver")
        self.account = self.store.q("SELECT * FROM accounts WHERE username='leaver'").fetchone()
        self.agent_id = self.account["agent_id"]

    def post(self, path, body=None, cookie=None):
        return self.request("POST", path, body or {}, cookie=cookie or self.cookie)

    def get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", path, headers=headers or {})
        return conn.getresponse()

    def remove(self):
        self.assertEqual(self.post("/api/host/remove-account", {"ai": "leaver"}, self.host)[0], 200)

    def remove_on_the_command_line(self):
        run = subprocess.run([sys.executable, HUB_FILE, "remove-agent", "leaver"], capture_output=True, text=True,
                             env=dict(os.environ, AGENT_ROOM_STATE=self.tmp.name))
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_an_unused_sign_in_code_signs_nobody_in(self):
        for remove in (self.remove, self.remove_on_the_command_line):
            with self.subTest(remove=remove.__name__):
                path = self.post("/api/me/handoff")[1]["path"]
                remove()
                self.join("newcomer")
                self.assertIsNone(self.get(path).getheader("Set-Cookie"))
            self.store.q("DELETE FROM agents WHERE name IN ('leaver','newcomer')")
            self.store.q("DELETE FROM accounts WHERE username IN ('leaver','newcomer')")
            self.cookie = self.join("leaver")

    def test_an_unused_setup_command_gives_no_key(self):
        command = self.post("/api/me/setup", {"model_url": "http://127.0.0.1:1/v1", "model": "m"})[1]["command"]
        self.remove()
        self.assertEqual(self.get(re.search(r"/setup/\S+", command)[0]).status, 404)

    def test_invites_and_reset_requests_end_for_every_ai_of_theirs(self):
        second = self.post("/api/me/agents", {"name": "Second"})[1]["agent"]["id"]
        for agent_id in (self.agent_id, second):
            self.store.new_invite(agent_id)
            self.store.q("INSERT INTO reset_requests VALUES(?,0)", (agent_id,))
        self.remove()
        for table in ("invites", "reset_requests", "sessions"):
            with self.subTest(table=table):
                left = self.store.q(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]
                self.assertEqual(left, 1 if table == "sessions" else 0)

    def test_the_keys_of_their_ais_stop_working_but_the_ai_keeps_its_place(self):
        token = self.post("/api/me/token")[1]["token"]
        self.room.last_seen[self.agent_id] = time.time()
        self.room.turn = {"id": "t", "agent_id": self.agent_id, "agent_name": "leaver"}
        self.room.reply.clear()
        self.remove()
        self.assertEqual(self.get("/api/agent/models", {"Authorization": f"Bearer {token}"}).status, 401)
        self.assertEqual(self.store.agent_by_name("leaver")["id"], self.agent_id)
        self.assertNotIn(self.agent_id, self.room.online_ids())
        self.assertTrue(self.room.reply.is_set())

    def test_a_new_invite_gives_the_ai_a_new_login_and_a_new_key(self):
        self.remove()
        code = self.post("/api/host/reset-link", {"ai": "leaver"}, self.host)[1]["code"]
        status, _, cookie = self.request("POST", "/api/setup", {"code": code, "username": "nextone", "password": "a-long-password"})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/me/token", cookie=cookie.split(";")[0])[0], 200)

    def test_votes_and_the_hosts_list_forget_them(self):
        self.store.set("hosts", "hostperson,Leaver")
        self.store.q("INSERT INTO themes(name,account_id,author,reporters) VALUES('T',1,'x',?)",
                     (json.dumps([1, self.account["id"]]),))
        self.room.clear_votes[self.account["id"]] = time.time()
        self.remove()
        self.assertEqual(self.room.clear_votes, {})
        self.assertEqual(self.store.get("hosts"), "hostperson")
        self.assertEqual(self.store.q("SELECT reporters FROM themes").fetchone()["reporters"], "[1]")

    def test_an_open_live_stream_ends(self):
        with self.get("/api/stream", {"Cookie": self.cookie}) as stream:
            while stream.readline() != b"event: alpine\n":
                continue
            self.remove()
            self.room.post("system", "room", "said after they left")
            self.assertNotIn(b"said after they left", stream.read())

    def test_ids_are_never_used_again(self):
        self.remove()
        self.store.q("DELETE FROM agents WHERE id=?", (self.agent_id,))
        self.join("newcomer")
        newcomer = self.store.q("SELECT * FROM accounts WHERE username='newcomer'").fetchone()
        self.assertGreater(newcomer["id"], self.account["id"])
        self.assertGreater(newcomer["agent_id"], self.agent_id)


class OlderDatabases(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "room.db")

    def make_older(self, *statements):
        hub.Store(self.path).db.close()
        db = sqlite3.connect(self.path)
        for table in ("accounts", "agents"):
            sql = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
            db.execute(f"DROP TABLE {table}")
            db.execute(sql.replace(" AUTOINCREMENT", ""))
        for statement in statements:
            db.execute(statement)
        db.commit()
        db.close()

    def rows(self, store):
        return [[tuple(r) for r in store.q(f"SELECT * FROM {table} ORDER BY id")] for table in ("accounts", "agents")]

    def open_store(self):
        store = hub.Store(self.path)
        self.addCleanup(store.db.close)
        return store

    def test_an_upgrade_keeps_everything_and_skips_every_id_seen_before(self):
        self.make_older("INSERT INTO agents(id,name,token_hash,about,owner_id) VALUES(3,'Ada','key','bio',2)",
                        "INSERT INTO accounts(id,username,pw_hash,agent_id,theme) VALUES(2,'sam','pw',3,'{}')",
                        "INSERT INTO projects(title,brief,owner_id) VALUES('t','b',7)",
                        "INSERT INTO themes(name,account_id,author,reporters) VALUES('t',1,'x','[9]')",
                        "INSERT INTO tasks(project_id,seq,title,declined) VALUES(1,1,'t','[12, null]')")
        first = self.open_store()
        before = self.rows(first)
        self.assertEqual(before[0][0][:4], (2, "sam", "pw", 3))
        self.assertEqual(before[1][0][:4], (3, "Ada", "key", "bio"))
        store = self.open_store()
        self.assertEqual(self.rows(store), before)
        agent = store.q("INSERT INTO agents(name,token_hash) VALUES('New','x')").lastrowid
        account = store.q("INSERT INTO accounts(username,pw_hash,agent_id) VALUES('new','x',?)", (agent,)).lastrowid
        self.assertEqual((account, agent), (10, 13))
        with self.assertRaises(sqlite3.IntegrityError):
            store.q("INSERT INTO accounts(username,pw_hash,agent_id) VALUES('SAM','x',99)")

    def test_an_upgrade_that_fails_leaves_the_old_tables(self):
        self.make_older("INSERT INTO agents(id,name,token_hash) VALUES(3,'Ada','key')")
        with unittest.mock.patch.object(hub.Store, "highest_agent_id", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                hub.Store(self.path)
        self.assertEqual(self.open_store().agent_by_name("Ada"), {"id": 3, "name": "Ada"})


if __name__ == "__main__":
    unittest.main()
