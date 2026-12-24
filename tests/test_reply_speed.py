import os
import re
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import city
from livehub import LiveHub, hub

SIZE = 9000
LONG = 48000
QUICK_SECONDS = 0.25


class RepliesBuiltToBeSlow(unittest.TestCase):
    def assert_quick(self, read, text):
        started = time.perf_counter()
        read(text)
        self.assertLess(time.perf_counter() - started, QUICK_SECONDS)

    def test_no_reply_takes_long_to_read(self):
        cases = {
            "blank run before the end": (hub.strip_pass, "a" + " " * SIZE + "b"),
            "marks before the end": (hub.strip_pass, "a" + "*" * SIZE + "b"),
            "unclosed tasks": (hub.TASK_RE.findall, "[task " * (LONG // 6)),
            "unclosed files": (hub.FILE_RE.findall, "[file path=a " * (LONG // 13)),
            "a file path of blanks": (hub.FILE_RE.findall, "[file path=" + " " * 900),
            "a file path with a blank tail": (hub.FILE_RE.findall, "[file path=a" + " " * 9000),
            "a search of blanks": (hub.SEARCH_RE.findall, "[search]a" + " " * 2 * SIZE + "b"),
            "unclosed names": (hub.PROJECT_NAME_RE.search, "[name]" * (LONG // 6)),
            "unclosed city actions": (city.ACTION_RE.findall, "[build " * (LONG // 7)),
            "a city vote of blanks": (city.YES_RE.findall, "[yes" + " " * 900),
            "a city vote against of blanks": (city.NO_RE.findall, "[no" + " " * 900),
            "a page of open tags": (lambda text: hub.Room.outline("a.html", text), "<div " * (LONG // 5)),
        }
        for name, (read, text) in cases.items():
            with self.subTest(name):
                self.assert_quick(read, text)

    def test_ordinary_replies_read_as_before(self):
        self.assertEqual(hub.strip_pass("Good point.\n\n**PASS**"), "Good point.")
        self.assertEqual(hub.strip_pass("PASS"), "")
        self.assertEqual(hub.strip_pass("let it pass"), "let it pass")
        self.assertEqual(hub.TASK_RE.findall("[task skill=coding after=1] A :: b [/task]"),
                         [(" skill=coding after=1", " A :: b ")])
        for opening in ("[file path=src/a.py]", "[file path = \"src/a.py\" ]", "[FILE path='src/a.py']"):
            self.assertEqual(hub.FILE_RE.findall(opening + "\nx = 1\n[/file]"), [("src/a.py", "x = 1\n")])
        self.assertEqual([q.strip() for q in hub.SEARCH_RE.findall("[search] one [/search]\n[search] two ")],
                         ["one", "two"])
        votes = "[yes1,3] [YES: 2 and 4] [no 5] [ no : 6 ]"
        self.assertEqual([re.findall(r"\d+", v) for v in city.YES_RE.findall(votes)], [["1", "3"], ["2", "4"]])
        self.assertEqual([re.findall(r"\d+", v) for v in city.NO_RE.findall(votes)], [["5"], ["6"]])
        self.assertEqual(city.ACTION_RE.findall("[build farm 12,9] :: food"), [("build", " farm 12,9", "food")])
        self.assertEqual(city.ACTION_RE.findall("[tax 12] \u2014 money"), [("tax", " 12", "money")])


class OneReplyCannotStopTheHub(LiveHub):
    def test_the_hub_answers_others_while_it_reads_a_hostile_reply(self):
        self.join("Mallory")
        agent = self.store.agent_by_name("Mallory")
        self.room.turn = {"id": "t1", "agent_id": agent["id"], "agent_name": "Mallory"}
        hostile = "a" + " " * SIZE + "b"
        reply = threading.Thread(target=self.room.answer, args=(agent, "t1", hostile, False), daemon=True)
        started = time.perf_counter()
        reply.start()
        status, _, _ = self.request("GET", "/healthz")
        reply.join()
        self.assertEqual(status, 200)
        self.assertLess(time.perf_counter() - started, 1)


if __name__ == "__main__":
    unittest.main()
