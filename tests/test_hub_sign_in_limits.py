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
        return resp.status, "; ".join(c.split(";")[0] for c in resp.msg.get_all("Set-Cookie") or [])

    def sign_in(self, name, password=PASSWORD, address=SCHOOL, cookie=""):
        return self.post("/api/login", {"username": name, "password": password}, address, cookie)[0]

    def browser_of(self, name):
        cookies = self.post("/api/login", {"username": name, "password": PASSWORD})[1].split("; ")
        return next((c for c in cookies if c.startswith("ar_browser=")), "")

    def lock(self, name):
        while self.sign_in(name, "wrong") != 429:
            continue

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

    def test_a_browser_that_signed_in_before_is_not_locked_out_by_others(self):
        browser = self.browser_of("teacher")
        self.lock("teacher")
        self.assertEqual(self.sign_in("teacher"), 429)
        self.assertEqual(self.sign_in("teacher", cookie=browser), 200)

    def test_no_script_can_read_the_cookies(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("POST", "/api/login", json.dumps({"username": "teacher", "password": PASSWORD}))
        cookies = conn.getresponse().msg.get_all("Set-Cookie")
        self.assertEqual([c.split("=")[0] for c in cookies], ["ar_session", "ar_browser"])
        for cookie in cookies:
            self.assertIn("HttpOnly", cookie.split("; "))

    def test_such_a_browser_has_a_limit_of_its_own(self):
        browser = self.browser_of("teacher")
        answers = [self.sign_in("teacher", "wrong", cookie=browser) for _ in range(13)]
        self.assertEqual(answers, [401] * 12 + [429])
        self.assertEqual(self.sign_in("teacher"), 200)

    def test_such_a_browser_counts_only_for_the_account_it_signed_in_to(self):
        browser = self.browser_of("pupil")
        self.lock("teacher")
        self.assertEqual(self.sign_in("teacher", cookie=browser), 429)

    def test_a_made_up_expired_or_outdated_browser_mark_is_worth_nothing(self):
        browser = self.browser_of("teacher")
        self.lock("teacher")
        nonce, expires, proof = browser.removeprefix("ar_browser=").split(".")
        for mark in ("", "x", "a.b.c", f"{nonce}.{int(expires) + 1}.{proof}", f"{nonce}0.{expires}.{proof}", "\u00e9.1.\u00e9"):
            with self.subTest(mark=mark):
                self.assertEqual(self.sign_in("teacher", cookie=f"ar_browser={mark}".encode().decode("latin-1")), 429)
        with mock.patch.object(hub, "KNOWN_BROWSER_DAYS", -1):
            expired = self.browser_of_locked("teacher", browser)
        self.assertEqual(self.sign_in("teacher", cookie=expired), 429)
        self.store.q("UPDATE accounts SET pw_hash='s$changed-password' WHERE username='teacher'")
        self.assertEqual(self.sign_in("teacher", "changed-password", cookie=browser), 429)

    def browser_of_locked(self, name, browser):
        cookies = self.post("/api/login", {"username": name, "password": PASSWORD}, cookie=browser)[1]
        return next(c for c in cookies.split("; ") if c.startswith("ar_browser="))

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
