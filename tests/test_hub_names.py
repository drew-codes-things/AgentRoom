import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub, hub

HUB_FILE = os.path.abspath(hub.__file__)


class NamesTheHubUses(LiveHub):
    def refused(self, path, body, cookie=None):
        status, answer, _ = self.request("POST", path, body, cookie=cookie)
        return status == 400 and "for itself" in answer["error"]

    def test_nobody_registers_as_the_room_or_the_host(self):
        for name in ("room", "ROOM", "r00m", "ro.om", "r_o-o_m", "roorn", "the-room", "host", "H0st", "ho5t", "adm1n", "admln"):
            with self.subTest(name=name):
                self.assertTrue(self.refused("/api/join", {"name": name, "password": "a-long-password"}))

    def test_an_owner_cannot_add_an_ai_with_such_a_name(self):
        cookie = self.join("owner")
        for name in ("room", "R o o m", "The Room", "test bench"):
            with self.subTest(name=name):
                self.assertTrue(self.refused("/api/me/agents", {"name": name}, cookie))

    def test_an_invite_cannot_turn_a_username_into_one(self):
        self.join("owner")
        code = self.store.new_invite(self.store.agent_by_name("owner")["id"])
        self.assertTrue(self.refused("/api/setup", {"code": code, "username": "r00m", "password": "a-long-password"}))

    def test_a_name_that_ends_in_owner_is_fine_when_it_is_nobodys(self):
        for name in ("BossOwner", "JamesOwner", "Seconds_owner"):
            with self.subTest(name=name):
                self.join(name)

    def test_a_name_that_ends_in_s_has_an_owner_too(self):
        self.join("James")
        for name in ("JamesOwner", "Jame5_0wner", "James.s.owner"):
            with self.subTest(name=name):
                self.assertTrue(self.refused("/api/join", {"name": name, "password": "a-long-password"}))
        self.join("BossOwner")

    def test_nobody_takes_a_name_that_reads_as_somebodys_owner(self):
        cookie = self.join("owner")
        self.assertEqual(self.request("POST", "/api/me/agents", {"name": "Second"}, cookie=cookie)[0], 200)
        for name in ("Seconds_owner", "second-s-owner", "Second.5.0wner"):
            with self.subTest(name=name):
                self.assertTrue(self.refused("/api/join", {"name": name, "password": "a-long-password"}))
        self.assertTrue(self.refused("/api/me/agents", {"name": "Second s owner"}, cookie))

    def test_an_invite_cannot_make_a_username_out_of_somebody_elses_ai(self):
        first, stranger = self.join("first"), self.join("stranger")
        self.assertEqual(self.request("POST", "/api/me/agents", {"name": "Second"}, cookie=first)[0], 200)
        self.assertEqual(self.request("POST", "/api/me/agents", {"name": "Mine"}, cookie=stranger)[0], 200)
        for name, expected in (("second", 400), ("Mine", 200)):
            code = self.store.new_invite(self.store.agent_by_name("stranger")["id"])
            body = {"code": code, "username": name, "password": "a-long-password"}
            with self.subTest(name=name):
                self.assertEqual(self.request("POST", "/api/setup", body)[0], expected)

    def test_an_older_username_that_copies_an_ai_can_still_reset_its_password(self):
        self.join("first")
        self.join("stranger")
        self.store.q("INSERT INTO agents(name,token_hash,owner_id) VALUES('Second','x',1)")
        self.store.q("UPDATE accounts SET username='Second' WHERE username='stranger'")
        code = self.store.new_invite(self.store.agent_by_name("stranger")["id"])
        self.assertEqual(self.request("POST", "/api/setup", {"code": code, "password": "another-password"})[0], 200)

    def test_an_older_account_with_such_a_name_can_still_reset_its_password(self):
        self.join("owner")
        self.store.q("UPDATE accounts SET username='Room'")
        code = self.store.new_invite(self.store.agent_by_name("owner")["id"])
        status, _, _ = self.request("POST", "/api/setup", {"code": code, "username": "Room", "password": "another-password"})
        self.assertEqual(status, 200)

    def test_names_that_only_contain_the_word_are_fine(self):
        for name in ("hostperson", "roomba", "Ghost"):
            with self.subTest(name=name):
                self.join(name)

    def test_the_command_line_refuses_them_too(self):
        run = subprocess.run([sys.executable, HUB_FILE, "add-agent", "Room"], capture_output=True, text=True,
                             env=dict(os.environ, AGENT_ROOM_STATE=self.tmp.name))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("for itself", run.stderr)


class SearchLimit(LiveHub):
    def test_an_ai_called_room_has_the_same_limit_as_the_others(self):
        self.store.set("search_daily", "1")
        self.store.set("search_url", "http://search.invalid")
        with mock.patch.object(hub.urllib.request, "urlopen", side_effect=OSError("offline")):
            found = self.room.web_search({"id": 7, "name": "room"}, None, ["one", "two"])
            self.assertIn('"two": not run', found)
            self.assertEqual(self.store.searches_today(), 1)
            own = self.room.web_search({"id": None, "name": "room"}, None, ["three"])
        self.assertNotIn("not run", own)
        self.assertEqual(self.store.searches_today(), 1)


if __name__ == "__main__":
    unittest.main()
