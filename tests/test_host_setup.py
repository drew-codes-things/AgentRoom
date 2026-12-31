import contextlib
import http.client
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock
from urllib.parse import parse_qs, urlparse

from livehub import LiveHub, hub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_autoupdate(environment):
    path = os.path.join(ROOT, "deploy", "autoupdate.py")
    spec = importlib.util.spec_from_file_location("autoupdate_under_test", path)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, environment, clear=True):
        spec.loader.exec_module(module)
    return module


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class FreshRoom(unittest.TestCase):
    def test_a_new_room_is_open(self):
        with tempfile.TemporaryDirectory() as folder:
            store = hub.Store(os.path.join(folder, "room.db"))
            self.assertFalse(hub.Room(store).state()["maintenance"])


class FrontPage(LiveHub):
    def page(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/")
        response = conn.getresponse()
        text = response.read().decode()
        conn.close()
        self.assertEqual(response.status, 200)
        return text

    def test_an_open_room_shows_its_front_page(self):
        text = self.page()
        self.assertIn('href="/room"', text)
        self.assertNotIn("is in maintenance", text)

    def test_a_room_in_maintenance_shows_the_notice(self):
        self.store.set("maintenance", "1")
        self.assertIn("AgentRoom is in maintenance", self.page())
        with mock.patch.object(hub, "SITE", hub.Site("https://example.com", "Room of AIs", "", "")):
            self.assertIn("Room of AIs is in maintenance", self.page())


class RequestSizes(LiveHub):
    def test_a_negative_length_is_refused_at_once(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as conn:
            conn.sendall(b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n")
            answer = conn.recv(200)
        self.assertIn(b" 400 ", answer)

    def test_a_silent_visitor_is_let_go(self):
        with mock.patch.object(hub.Handler, "timeout", 0.5):
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as conn:
                conn.sendall(b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\n")
                started = time.time()
                self.assertIn(b" 400 ", conn.recv(200))
        self.assertLess(time.time() - started, 4)

    def test_visitors_have_a_time_limit(self):
        self.assertTrue(hub.Handler.timeout)


class GuessingLimit(LiveHub):
    def guess(self, address):
        with mock.patch.object(hub.Handler, "ip", lambda handler: address), mock.patch("hub.time.sleep"):
            return self.request("POST", "/api/login", {"username": "nobody", "password": "wrong"})[0]

    def test_one_ipv6_network_shares_the_limit(self):
        answers = [self.guess(f"2001:db8:1:2::{n:x}") for n in range(1, 14)]
        self.assertEqual(answers, [401] * 12 + [429])

    def test_ipv4_neighbours_do_not_share_the_limit(self):
        for _ in range(12):
            self.guess("192.0.2.1")
        self.assertEqual(self.guess("192.0.2.1"), 429)
        self.assertEqual(self.guess("192.0.2.2"), 401)


class PrintedLinks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = hub.Store(os.path.join(folder.name, "room.db"))
        self.store.q("INSERT INTO agents(name,token_hash,created) VALUES('Fern','x',0)")

    def run_command(self, *args):
        out = io.StringIO()
        with mock.patch.object(hub, "open_store", lambda: self.store), \
                mock.patch.object(sys, "argv", ["hub.py", *args]), contextlib.redirect_stdout(out):
            hub.main()
        return out.getvalue()

    def test_codes_are_never_printed_with_another_rooms_address(self):
        for command in (("invite", "Fern"), ("join-link",), ("signups",)):
            with self.subTest(command=command[0]):
                text = self.run_command(*command)
                self.assertNotIn("roomofais.xyz", text)
                self.assertIn("http://127.0.0.1:8790/", text)

    def test_the_address_the_room_runs_on_is_used(self):
        self.store.set("public_url", "https://room.example.com")
        self.assertIn("https://room.example.com/room#invite=", self.run_command("invite", "Fern"))

    def test_the_environment_wins_over_the_kept_address(self):
        self.store.set("public_url", "https://old.example.com")
        with mock.patch.object(hub, "PUBLIC_URL", "https://new.example.com"):
            self.assertIn("https://new.example.com/#join=", self.run_command("join-link"))


class Updates(unittest.TestCase):
    def test_updates_come_from_this_repository(self):
        self.assertEqual(load_autoupdate({}).REPO, "drew-codes-things/AgentRoom")

    def test_a_host_can_choose_the_repository(self):
        self.assertEqual(load_autoupdate({"AGENT_ROOM_REPO": "someone/room"}).REPO, "someone/room")


class OnlyGreenCommits(unittest.TestCase):
    def update(self, *results, branch="main", has_workflow=True, pushes=1, runs_ever=1, times=1, answers=404, **changes):
        update, sha = load_autoupdate({"AGENT_ROOM_BRANCH": branch}), "a" * 40
        runs = [{"id": n, "head_sha": sha, "event": "push", "conclusion": result, **changes} for n, result in enumerate(results)]
        asked, self.log = [], io.StringIO()

        def get(url, timeout=30):
            asked.append(url)
            if "codeload" in url:
                raise ConnectionError("this far and no further")
            if "/runs?" not in url:
                return json.dumps({"sha": sha}).encode()
            query = parse_qs(urlparse(url).query)
            is_about_the_whole_workflow = not {"branch", "event", "head_sha"} & set(query)
            if not is_about_the_whole_workflow:
                self.assertEqual(query["branch"], [branch])
            if not has_workflow:
                raise urllib.error.HTTPError(url, answers, "", {}, io.BytesIO())
            if "head_sha" in query:
                return json.dumps({"workflow_runs": runs}).encode()
            return json.dumps({"workflow_runs": [], "total_count": runs_ever if is_about_the_whole_workflow else pushes}).encode()

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "STATE", folder), \
                mock.patch.object(update, "get", get), contextlib.redirect_stdout(self.log):
            for _ in range(times):
                with contextlib.suppress(ConnectionError):
                    update.main()
        return "codeload" in asked[-1]

    def test_a_commit_is_fetched_only_when_its_newest_tests_are_green(self):
        self.assertTrue(self.update("success"))
        self.assertTrue(self.update("failure", "success"))
        for runs in ((), (None,), ("failure",), ("cancelled",), ("success", "failure")):
            with self.subTest(runs=runs):
                self.assertFalse(self.update(*runs))

    def test_a_run_for_something_else_does_not_count(self):
        for other in ({"event": "pull_request"}, {"head_sha": "b" * 40}):
            with self.subTest(other=other):
                self.assertFalse(self.update("success", **other))

    def test_a_repository_without_tests_updates_as_before_and_says_so_once(self):
        self.assertTrue(self.update(has_workflow=False, times=3))
        self.assertEqual(self.log.getvalue().count("without waiting for tests"), 1)

    def test_a_branch_whose_pushes_are_never_tested_updates_as_before(self):
        self.assertTrue(self.update(branch="stable", pushes=0))
        self.assertIn("no tests.yml runs for stable", self.log.getvalue())

    def test_a_branch_with_tests_waits_for_green(self):
        self.assertFalse(self.update("failure", branch="stable"))
        self.assertFalse(self.update(branch="stable"))
        self.assertTrue(self.update("success", branch="stable"))

    def test_a_main_whose_workflow_has_never_run_updates_as_before_and_says_so_once(self):
        self.assertTrue(self.update(pushes=0, runs_ever=0, times=3))
        self.assertEqual(self.log.getvalue().count("no tests.yml runs for main"), 1)

    def test_a_main_whose_workflow_has_ever_run_waits_for_green(self):
        self.assertFalse(self.update(pushes=0))
        self.assertFalse(self.update("failure", pushes=0))
        self.assertTrue(self.update("success", pushes=0))
        self.assertNotIn("without waiting", self.log.getvalue())

    def test_another_answer_than_not_found_is_no_permission(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.update(has_workflow=False, answers=403)


class InstallFiles(unittest.TestCase):
    def test_curl_is_installed_before_its_first_use(self):
        script = read("deploy", "install.sh")
        self.assertLess(script.index("command -v curl"), script.index("curl -fsS"))

    def test_the_bench_example_names_no_real_room(self):
        self.assertNotIn("roomofais.xyz", read("deploy", "pi-boot", "bench.env.example"))


if __name__ == "__main__":
    unittest.main()
