import http.client
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub

SCHOOL = "198.51.100.7"
PASSWORD = "a-long-password"


class WrongSignIns(LiveHub):
    def setUp(self):
        super().setUp()
        for name in ("pupil", "teacher"):
            self.join(name)
        hub.Handler.limiter = hub.Limiter()
        for patch in (mock.patch.object(hub, "hash_pw", lambda pw, salt=None: "s$" + pw),
                      mock.patch.object(hub.Handler, "deny", self.deny_without_waiting())):
            patch.start()
            self.addCleanup(patch.stop)
        self.store.q("UPDATE accounts SET pw_hash=?", ("s$" + PASSWORD,))

    @staticmethod
    def deny_without_waiting():
        deny = hub.Handler.deny

        def quickly(handler, *args):
            with mock.patch.object(hub.time, "sleep"):
                return deny(handler, *args)
        return quickly

    def post(self, path, body, address=SCHOOL, cookie=""):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("POST", path, json.dumps(body), {"CF-Connecting-IP": address, "Cookie": cookie})
        resp = conn.getresponse()
        return resp.status, (resp.getheader("Set-Cookie") or "").split(";")[0]

    def sign_in(self, name, password=PASSWORD, address=SCHOOL):
        return self.post("/api/login", {"username": name, "password": password}, address)[0]

    def test_wrong_tries_for_one_name_do_not_stop_the_others_at_that_address(self):
        self.assertEqual([self.sign_in("pupil", "wrong") for _ in range(13)], [401] * 12 + [429])
        self.assertEqual(self.sign_in("pupil"), 429)
        self.assertEqual(self.sign_in("teacher"), 200)

    def test_an_address_has_a_higher_limit_of_its_own(self):
        with mock.patch.object(hub, "WRONG_TRIES_PER_ADDRESS", 20):
            hub.Handler.limiter = hub.Limiter()
        self.assertEqual({self.sign_in(f"name{n}", "wrong") for n in range(20)}, {401})
        self.assertEqual(self.sign_in("teacher"), 429)
        self.assertEqual(self.sign_in("teacher", address="203.0.113.9"), 200)

    def test_right_passwords_are_never_counted(self):
        self.assertEqual({self.sign_in("teacher") for _ in range(20)}, {200})

    def test_one_account_is_guessed_slowly_from_many_addresses_and_its_owner_still_gets_in(self):
        _, cookie = self.post("/api/login", {"username": "teacher", "password": PASSWORD}, "203.0.113.9")
        self.post("/api/me/recovery", {}, "203.0.113.9", cookie)
        guesses = [self.sign_in("teacher", "wrong", f"192.0.2.{n}") for n in range(60)]
        self.assertEqual(guesses.count(401), hub.WRONG_TRIES_PER_NAME)
        self.assertEqual(self.sign_in("teacher", address="192.0.2.200"), 429)
        self.assertEqual(self.sign_in("teacher", address="203.0.113.9"), 200)
        code = self.store.new_recovery(self.store.q("SELECT id FROM accounts WHERE username='teacher'").fetchone()["id"])
        body = {"username": "teacher", "recovery": code, "password": "another-password"}
        self.assertEqual(self.post("/api/reset", body, "192.0.2.201")[0], 200)

    def test_an_ai_with_an_old_key_does_not_use_up_its_homes_sign_ins(self):
        for _ in range(13):
            self.assertEqual(self.post("/api/agent/reply", {})[0], 401)
        self.assertEqual(self.sign_in("teacher"), 200)


if __name__ == "__main__":
    unittest.main()
