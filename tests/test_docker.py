import contextlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hub
from dockerroom import ROOT, SUPERVISOR, DockerRoom, FakeGitHub, load_supervisor, on_the_real_room, packed, room_files, with_start

try:
    import yaml
except ImportError:
    yaml = None

NEW_FRONT_PAGE = {"static/home.html": b"<!doctype html><p>the new front page</p>"}
CHANGES_THE_DATABASE = """db = sqlite3.connect(os.path.join(STATE, 'room.db'))
db.execute('ALTER TABLE messages RENAME COLUMN text TO words')
db.commit()
db.close()
"""


class NewVersions(DockerRoom):
    def is_new(self):
        return "the new front page" in self.get("/")

    def test_a_green_commit_goes_live_and_keeps_what_was_written(self):
        self.start()
        self.until_up()
        self.write_message("written before")
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until("the new front page", self.is_new)
        self.until_logged(f"now on {sha[:7]}")
        self.assertEqual(self.messages(), ["written before"])
        away = float(self.log().split("The room was away for ")[1].split(" ")[0])
        self.assertLess(away, 5)
        self.assertTrue(os.path.exists(os.path.join(self.state, "before-update", "room.db")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "trial")))

    def test_it_waits_until_the_tests_of_that_commit_are_green(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE, "unknown")
        for result in ("unknown", "in_progress", "failure", "cancelled"):
            self.github.set_tests(sha, result)
            self.until_logged(f"{sha[:7]} is new, but its tests are not green ({result})")
        self.github.set_tests(sha, "success", event="pull_request")
        self.until_logged(f"{sha[:7]} is new, but its tests are not green (unknown)", times=2)
        self.assertNotIn("archive", self.github.asked)
        self.github.set_tests(sha, "success")
        self.until("the new front page", self.is_new)

    def test_green_is_asked_again_right_before_the_switch(self):
        self.start(setup="""
wait = s.Supervisor.wait_for_a_quiet_moment
def waits(supervisor):
    s.log("WAITING")
    while not os.path.exists(os.path.join(s.STATE, "go-on")):
        s.time.sleep(0.05)
    wait(supervisor)
s.Supervisor.wait_for_a_quiet_moment = waits
""")
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged("WAITING")
        self.github.set_tests(sha, "failure")
        with open(os.path.join(self.state, "go-on"), "w"):
            pass
        self.until_logged(f"the tests of {sha[:7]} are no longer green (failure)")
        self.until_logged(f"{sha[:7]} is new, but its tests are not green (failure)")
        self.assertFalse(self.is_new())
        self.github.set_tests(sha, "success")
        self.until("the new front page", self.is_new)

    def test_the_newest_run_decides(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.github.runs[sha].append({**self.github.runs[sha][0], "id": 9, "conclusion": "failure"})
        self.github.runs[sha].insert(0, {**self.github.runs[sha][0], "id": 8})
        self.until_logged("not green (failure)")
        self.assertFalse(self.is_new())

    def test_a_commit_that_changes_only_other_files_needs_no_restart(self):
        self.start()
        self.until_up()
        sha = self.github.commit({"README.md": b"new words", "mobile/app.kt": b"x"})
        self.until_logged(f"{sha[:7]} changes nothing in the room itself")
        self.assertEqual(self.starts_of_the_room(), 1)

    def test_after_a_restart_the_new_version_is_still_there_without_internet(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"now on {sha[:7]}")
        self.stop()
        self.github.is_down = True
        self.start()
        self.until_up()
        self.assertTrue(self.is_new())
        self.assertIn(f"starting {sha[:7]}", self.log())

    def test_an_update_keeps_the_settings_of_the_room(self):
        self.start(AGENT_ROOM_SITE="https://site.example", AGENT_ROOM_SITE_NAME="Our Site", AGENT_ROOM_CONTACT="help@site.example")
        self.until_up()
        newer = room_files()["static/home.html"].replace(b"<body>", b"<body data-newer>")
        sha = self.github.commit({"static/home.html": newer})
        self.until_logged(f"now on {sha[:7]}")
        page = self.get("/")
        self.assertIn("<body data-newer>", page)
        self.assertIn('<a href="https://site.example">Our Site</a>', page)
        self.assertIn("mailto:help@site.example", page)

    def test_a_bad_setting_is_logged_and_the_room_starts(self):
        self.start(AGENT_ROOM_UPDATES="off", AGENT_ROOM_SITE="http://site.example")
        self.until_up()
        self.until_logged("AGENT_ROOM_SITE must be an https address")
        self.assertNotIn("site.example", self.get("/"))

    def test_a_setting_that_is_too_long_is_logged_and_the_room_starts(self):
        self.start(AGENT_ROOM_UPDATES="off", AGENT_ROOM_CONTACT="a" * 300 + "@site.example")
        self.until_up()
        self.until_logged("AGENT_ROOM_CONTACT must be a mail address, at most 254 characters: it is ignored")
        self.assertNotIn("@site.example", self.get("/"))

    def test_a_rebuilt_image_brings_its_own_version(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"now on {sha[:7]}")
        self.stop()
        self.write_shipped({"static/home.html": b"<p>from the rebuilt image</p>"})
        self.start(AGENT_ROOM_UPDATES="off")
        self.until("the rebuilt page", lambda: "from the rebuilt image" in self.get("/"))

    def test_damaged_files_are_noticed_at_the_start(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"now on {sha[:7]}")
        self.stop()
        with open(os.path.join(self.code, "versions", sha, "hub.py"), "w") as f:
            f.write("half a fi")
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_logged("are damaged")
        self.until_up()


class BrokenVersions(DockerRoom):
    def refused(self, changes, reason, extra=()):
        self.start()
        self.until_up()
        sha = self.github.commit(changes, extra=extra)
        self.until_logged(f"{sha[:7]} is not used: {reason}")
        asked = len(self.github.asked)
        self.until("three more looks", lambda: len(self.github.asked) > asked + 3)
        self.assertEqual(self.github.asked.count("archive"), 1)
        self.assertTrue(self.get("/healthz"))
        self.assertEqual([os.listdir(os.path.join(self.code, name)) for name in ("versions", "tmp")], [[], []])

    def test_code_that_is_not_python_is_refused_once(self):
        self.refused({"city.py": b"def broken(:\n"}, "city.py is not valid Python")
        self.assertEqual(self.starts_of_the_room(), 1)

    def test_a_link_in_the_archive_is_refused(self):
        link = tarfile.TarInfo("AgentRoom-x/static/keys")
        link.type, link.linkname = tarfile.SYMTYPE, "/var/lib/agent-room/room.db"
        self.refused({}, "the archive holds a link", extra=[link])

    def test_a_version_that_does_not_start_never_touches_the_room(self):
        self.refused({"hub.py": with_start("    sys.exit('broken')\n")}, "it does not start on a copy of this room")
        self.assertEqual(self.starts_of_the_room(), 1)
        self.assertFalse(os.path.exists(os.path.join(self.state, "before-update")))

    def test_a_version_that_breaks_the_real_database_is_taken_back(self):
        self.start()
        self.until_up()
        self.write_message("written before")
        sha = self.github.commit({"hub.py": on_the_real_room(CHANGES_THE_DATABASE + "time.sleep(60)")})
        self.until_logged(f"{sha[:7]} is not used: it did not answer after the update")
        self.until_up()
        self.assertEqual(self.messages(), ["written before"])
        asked = len(self.github.asked)
        self.until("three more looks", lambda: len(self.github.asked) > asked + 3)
        self.assertEqual(self.github.asked.count("archive"), 1)

    def test_the_next_good_commit_is_taken_after_a_bad_one(self):
        self.refused({"city.py": b"def broken(:\n"}, "city.py is not valid Python")
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"now on {sha[:7]}")

    def test_a_version_that_keeps_falling_goes_back_and_loses_no_message(self):
        self.start()
        self.until_up()
        falls = "threading.Timer(5, lambda: os._exit(3)).start()"
        sha = self.github.commit({"hub.py": on_the_real_room(falls)})
        self.until_logged(f"now on {sha[:7]}")
        self.write_message("written on the new version")
        self.until_logged(f"{sha[:7]} keeps stopping: going back to the version in the image")
        self.until_up()
        self.assertEqual(self.messages(), ["written on the new version"])


class BadDays(DockerRoom):
    def test_the_first_start_works_without_internet_and_hides_the_keys(self):
        self.github.is_down = True
        self.start()
        self.until_up()
        self.until_logged("GitHub can't be reached")
        keys = os.path.join(self.state, "first-keys.txt")
        with open(keys) as f:
            words = f.read().split()
        self.assertEqual(stat.S_IMODE(os.stat(keys).st_mode), 0o600)
        self.assertIn("admin", words)
        self.assertNotIn(words[-1], self.log())

    def test_a_kill_while_the_keys_are_made_loses_no_key(self):
        for command, setup in (("init", "run = s.subprocess.run\ndef runs(*a, **k):\n    made = run(*a, **k)\n    os._exit(9)\ns.subprocess.run = runs"),
                               ("rotate-keys", "replace = s.os.replace\ndef stops(a, b):\n    os._exit(9) if 'first-keys' in b else replace(a, b)\ns.os.replace = stops")):
            with self.subTest(killed_in=command):
                self.start(setup=setup, AGENT_ROOM_UPDATES="off")
                self.assertEqual(self.process.wait(30), 9)
                self.assertFalse(os.path.exists(os.path.join(self.state, "first-keys.txt")))
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_up()
        with open(os.path.join(self.state, "first-keys.txt")) as f:
            keys = [line.split()[-1] for line in f.read().splitlines()]
        known = [self.ask_database("SELECT v FROM settings WHERE k=?", f"{name}_key_hash")[0][0] for name in ("viewer", "admin")]
        self.assertEqual([hub.h(key) for key in keys], known)
        self.assertFalse(os.path.exists(os.path.join(self.state, "first-keys.txt.new")))

    def test_an_existing_room_gets_no_new_keys(self):
        self.start()
        self.until_up()
        self.stop()
        os.unlink(os.path.join(self.state, "first-keys.txt"))
        self.start()
        self.until_up()
        self.assertFalse(os.path.exists(os.path.join(self.state, "first-keys.txt")))

    def test_half_a_download_is_tried_again_later(self):
        self.start()
        self.until_up()
        self.github.cuts_downloads = True
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged("the download broke off")
        self.assertTrue(self.get("/healthz"))
        self.github.cuts_downloads = False
        self.until_logged(f"now on {sha[:7]}")

    def test_a_full_disk_leaves_the_room_alone(self):
        self.start(setup="import collections; s.shutil.disk_usage = lambda path: collections.namedtuple('U', 'free')(1)")
        self.until_up()
        self.github.commit(NEW_FRONT_PAGE)
        self.until_logged("the disk is too full")
        self.assertEqual(self.starts_of_the_room(), 1)
        self.assertNotIn("archive", self.github.asked)

    def test_a_disk_that_fills_up_in_the_middle_brings_the_old_version_back(self):
        full = """
save = s.Record.save
def fails(record):
    if record.now and record.now["code"] != "image" or record.bad:
        raise OSError("No space left on device")
    save(record)
s.Record.save = fails
"""
        self.start(setup=full)
        self.until_up()
        self.write_message("written before")
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"{sha[:7]} is not used: the disk would not keep the note")
        self.until_up()
        self.write_message("written after")
        self.kill()
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_logged("was interrupted")
        self.until_up()
        self.assertEqual(self.messages(), ["written before", "written after"])

    def test_power_lost_in_the_middle_of_an_update(self):
        self.start()
        self.until_up()
        self.write_message("written before")
        sha = self.github.commit({"hub.py": on_the_real_room(CHANGES_THE_DATABASE + "print('CHANGED', flush=True)\ntime.sleep(60)")})
        self.until_logged("CHANGED")
        self.kill()
        self.github.is_down = True
        self.start()
        self.until_logged(f"the update to {sha[:7]} was interrupted")
        self.until_up()
        self.assertEqual(self.messages(), ["written before"])

    def test_a_room_that_falls_is_started_again(self):
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_up()
        children = subprocess.run(["ps", "-o", "pid=", "--ppid", str(self.process.pid)], capture_output=True, text=True).stdout.split()
        for pid in children:
            os.kill(int(pid), signal.SIGKILL)
        self.until_logged("the room stopped by itself")
        self.until("the room starts again", lambda: self.starts_of_the_room() == 2)
        self.until_up()

    def test_it_stops_cleanly_and_leaves_nothing_running(self):
        self.start()
        self.until_up()
        began = time.monotonic()
        self.stop()
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(self.get("/healthz"), "")
        self.assertTrue(self.lines[-1].endswith("stopped"))


class HangingRoom(DockerRoom):
    def test_a_room_that_hangs_after_an_update_goes_back_to_the_old_code(self):
        self.start()
        self.until_up()
        sha = self.github.commit(NEW_FRONT_PAGE)
        self.until_logged(f"now on {sha[:7]}")
        self.write_message("written on the new version")
        os.kill(self.room_process(), signal.SIGSTOP)
        self.until_logged("gave no answer 4 times in a row and was stopped")
        self.until_logged(f"{sha[:7]} keeps stopping: going back to the version in the image")
        self.until_up()
        self.assertNotIn("the new front page", self.get("/"))
        self.assertEqual(self.messages(), ["written on the new version"])

    def test_a_room_that_hangs_is_started_again(self):
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_up()
        time.sleep(1)
        os.kill(self.room_process(), signal.SIGSTOP)
        self.until_logged("gave no answer 4 times in a row and was stopped")
        self.until("the room starts again", lambda: self.starts_of_the_room() == 2)
        self.until_up()

    def test_a_room_that_never_answers_can_be_stopped_during_a_long_pause(self):
        self.write_shipped({"hub.py": on_the_real_room("time.sleep(600)")})
        self.start("s.MISSES_BEFORE_THE_FIRST_ANSWER = 2", AGENT_ROOM_UPDATES="off")
        self.until_logged("starting it again in 16 s")
        self.assertEqual(self.log().count("restarting does not help"), 1)
        began = time.monotonic()
        self.stop()
        self.assertLess(time.monotonic() - began, 5)

    def test_a_computer_that_sleeps_restarts_nothing(self):
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_up()
        time.sleep(1)
        for _ in range(2):
            os.killpg(self.process.pid, signal.SIGSTOP)
            time.sleep(4)
            os.killpg(self.process.pid, signal.SIGCONT)
            time.sleep(1.5)
        self.until_up()
        self.assertNotIn("starting it again", self.log())
        self.assertEqual(self.starts_of_the_room(), 1)


class Watching(unittest.TestCase):
    def setUp(self):
        self.module = load_supervisor()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now, self.hub_is_up = 1000.0, True
        for patch in (mock.patch.multiple(self.module, CODE=folder.name, STATE=folder.name, is_whole=lambda version: bool(version)),
                      mock.patch.object(self.module.time, "monotonic", lambda: self.now), mock.patch.dict(os.environ),
                      mock.patch.object(self.module, "is_alive", side_effect=lambda port: self.hub_is_up),
                      mock.patch.object(self.module, "start_hub", side_effect=lambda *a: mock.Mock(**{"poll.return_value": None}))):
            patch.start()
            self.addCleanup(patch.stop)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.supervisor = self.new_supervisor()
        self.supervisor.record.now = {"code": "image", "commit": None, "digest": "old"}
        self.supervisor.start()
        self.assertTrue(self.supervisor.accept({"code": "a" * 40, "commit": "a" * 40, "digest": "new"}))

    def new_supervisor(self):
        supervisor = self.module.Supervisor()
        supervisor.works_on_a_copy = lambda version: True
        return supervisor

    def look(self, times=1, is_up=True):
        self.hub_is_up = is_up
        for _ in range(times):
            self.now += self.module.LOOK_SECONDS
            self.supervisor.watch()

    def fall(self):
        self.supervisor.room.poll.return_value = 3
        self.supervisor.watch()
        self.now += self.module.LONGEST_RESTART_SECONDS
        self.supervisor.watch()

    def is_on_the_new_version(self):
        return self.supervisor.record.now["commit"] == "a" * 40

    def test_a_busy_moment_restarts_nothing(self):
        room = self.supervisor.room
        for _ in range(20):
            self.look(self.module.MISSES_BEFORE_RESTART - 1, is_up=False)
            self.look()
        room.kill.assert_not_called()
        self.assertIs(self.supervisor.room, room)

    def test_only_several_misses_over_a_minute_are_a_hang(self):
        room = self.supervisor.room
        self.assertGreaterEqual((self.module.MISSES_BEFORE_RESTART - 1) * self.module.LOOK_SECONDS, 60)
        self.look(self.module.MISSES_BEFORE_RESTART, is_up=False)
        room.kill.assert_called_once()
        self.assertFalse(self.is_on_the_new_version())

    def test_a_hang_long_after_the_update_is_one_fall(self):
        self.now += self.module.FRESH_SECONDS
        self.look()
        self.look(self.module.MISSES_BEFORE_RESTART, is_up=False)
        self.assertTrue(self.is_on_the_new_version())
        self.assertEqual(self.supervisor.record.proving["falls"], 1)

    def test_a_slow_first_start_gets_more_time(self):
        self.fall()
        room = self.supervisor.room
        self.look(self.module.MISSES_BEFORE_THE_FIRST_ANSWER - 1, is_up=False)
        room.kill.assert_not_called()
        self.look(is_up=False)
        room.kill.assert_called_once()

    def pause_after_silence(self):
        while self.supervisor.room:
            self.look(is_up=False)
        stopped_at = self.now
        while not self.supervisor.room:
            self.now += 1
            self.supervisor.watch()
        return self.now - stopped_at

    def test_a_room_that_never_answers_gets_growing_pauses_until_it_answers(self):
        self.supervisor.record.before = self.supervisor.record.proving = None
        self.supervisor.start()
        with mock.patch.object(self.module, "log") as log:
            pauses = [self.pause_after_silence() for _ in range(9)]
            self.assertEqual(pauses, sorted(pauses))
            self.assertLess(pauses[0], 60)
            self.assertEqual(pauses[-2:], [30 * 60] * 2)
            said = [call.args[0] for call in log.call_args_list if "restarting does not help" in call.args[0]]
            self.assertEqual(len(said), 1)
            self.assertIn("port 8790", said[0])
        self.look()
        self.assertEqual(self.pause_after_silence(), pauses[0])

    def test_another_version_starts_without_the_pauses_of_the_one_before(self):
        before, self.supervisor.record.before = self.supervisor.record.before, None
        for _ in range(5):
            self.pause_after_silence()
        self.supervisor.record.before = before
        self.pause_after_silence()
        self.assertFalse(self.is_on_the_new_version())
        self.assertLess(self.pause_after_silence(), 60)

    def test_nobody_looks_during_a_switch(self):
        self.module.is_alive.reset_mock()
        with self.supervisor.switching:
            looking = threading.Thread(target=self.look, args=(50, False))
            looking.start()
            looking.join()
        self.module.is_alive.assert_not_called()

    def test_falls_hours_apart_lead_back_even_over_a_restart_of_the_container(self):
        for _ in range(2):
            self.look(2000)
            self.fall()
        self.assertTrue(self.is_on_the_new_version())
        self.supervisor = self.new_supervisor()
        self.supervisor.start()
        self.look(2000)
        self.fall()
        self.assertFalse(self.is_on_the_new_version())
        self.assertEqual(self.supervisor.record.bad, {"a" * 40: "it kept stopping"})

    def test_a_version_that_ran_for_a_day_has_proven_itself(self):
        self.fall()
        self.look(24 * 3600 // self.module.LOOK_SECONDS)
        for _ in range(5):
            self.look(2000)
            self.fall()
        self.assertTrue(self.is_on_the_new_version())
        self.assertIsNone(self.new_supervisor().record.proving)

    def test_notes_from_before_this_count_are_still_read(self):
        path = os.path.join(self.module.CODE, "record.json")
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        del saved["proving"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(saved, f)
        self.assertEqual(self.new_supervisor().record.now["commit"], "a" * 40)


class SignsOfLife(unittest.TestCase):
    def test_a_refusal_is_an_answer_and_silence_is_none(self):
        module = load_supervisor()
        busy = urllib.error.HTTPError("http://127.0.0.1/healthz", 429, "too many", {}, io.BytesIO(b"{}"))
        for happens, expected in ((busy, True), (TimeoutError(), False), (ConnectionRefusedError(), False)):
            with mock.patch.object(module.LOCAL, "open", side_effect=happens) as opened:
                self.assertEqual(module.is_alive(1), expected)
            self.assertLessEqual(opened.call_args.kwargs["timeout"], 5)


class Choices(DockerRoom):
    def test_updates_can_be_switched_off(self):
        self.github.commit(NEW_FRONT_PAGE)
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_logged("updates are switched off")
        self.until_up()
        time.sleep(1)
        self.assertEqual(self.github.asked, [])

    def test_a_pinned_version_is_fetched_and_kept(self):
        wanted = self.github.commit(NEW_FRONT_PAGE, "unknown")
        self.github.commit({"static/home.html": b"<p>newer</p>"})
        self.start(AGENT_ROOM_VERSION=wanted)
        self.until_logged(f"now on {wanted[:7]}")
        time.sleep(1)
        self.assertEqual(self.github.asked, ["archive"])

    def test_a_pin_that_is_no_commit_changes_nothing(self):
        self.start(AGENT_ROOM_VERSION="v1.0")
        self.until_logged("AGENT_ROOM_VERSION must be a whole commit number")
        self.until_up()
        self.assertEqual(self.github.asked, [])

    def test_the_hub_command_uses_the_running_version(self):
        self.start(AGENT_ROOM_UPDATES="off")
        self.until_up()
        with mock.patch.dict(os.environ, {"AGENT_ROOM_STATE": self.state, "AGENT_ROOM_CODE": self.code}):
            supervisor = load_supervisor()
        supervisor.SHIPPED = self.shipped
        with mock.patch.object(sys, "argv", ["supervisor.py", "hub", "list"]), mock.patch.object(os, "execv") as run:
            run.side_effect = SystemExit
            with self.assertRaises(SystemExit):
                supervisor.main()
        self.assertEqual(run.call_args.args[1][1:], [os.path.join(self.shipped, "hub.py"), "list"])


class Archives(unittest.TestCase):
    def setUp(self):
        self.supervisor = load_supervisor()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.archive, self.folder = os.path.join(folder.name, "archive"), os.path.join(folder.name, "fresh")
        os.mkdir(self.folder)

    def unpack(self, content):
        with open(self.archive, "wb") as f:
            f.write(content)
        self.supervisor.unpack(self.archive, self.folder)

    def member(self, name, kind=tarfile.REGTYPE, size=0):
        member = tarfile.TarInfo(name)
        member.type, member.size, member.linkname = kind, size, "hub.py"
        return member

    def test_only_the_rooms_own_files_are_written(self):
        self.unpack(packed({"hub.py": b"1", "static/brand/a.css": b"2", "README.md": b"3", "deploy/x.py": b"4", "LICENSE": b"5"}))
        found = sorted(os.path.relpath(os.path.join(base, name), self.folder) for base, _, names in os.walk(self.folder) for name in names)
        self.assertEqual(found, ["LICENSE", "hub.py", "static/brand/a.css"])

    def test_links_devices_and_outside_paths_are_refused(self):
        for name, kind in (("AgentRoom-x/a", tarfile.SYMTYPE), ("AgentRoom-x/a", tarfile.LNKTYPE), ("AgentRoom-x/a", tarfile.FIFOTYPE),
                           ("AgentRoom-x/a", tarfile.CHRTYPE), ("AgentRoom-x/../../a.py", tarfile.REGTYPE), ("/a.py", tarfile.REGTYPE),
                           ("AgentRoom-x/static/..\\a", tarfile.REGTYPE), ("Other/a.py", tarfile.REGTYPE), ("a.py", tarfile.REGTYPE)):
            with self.subTest(name=name, kind=kind), self.assertRaises(self.supervisor.Refused):
                self.unpack(packed({}, [self.member("AgentRoom-x/static/ok"), self.member(name, kind)]))
        self.assertEqual(sorted(os.listdir(self.folder)), [])

    def test_too_much_is_refused(self):
        with mock.patch.object(self.supervisor, "MAX_UNPACKED", 1000), self.assertRaises(self.supervisor.Refused):
            self.unpack(packed({"static/big": b"0" * 100_000}))
        with mock.patch.object(self.supervisor, "MAX_FILES", 3), self.assertRaises(self.supervisor.Refused):
            self.unpack(packed({f"static/{n}": b"" for n in range(9)}))

    def test_unpacking_stops_at_the_limit_and_leaves_nothing_behind(self):
        plain = self.archive + ".tar"
        with open(self.archive, "wb") as f:
            f.write(packed({"static/big": b"0" * 1_000_000}))
        with mock.patch.object(self.supervisor, "MAX_UNPACKED", 100_000):
            with self.assertRaises(self.supervisor.Refused):
                self.supervisor.expand(self.archive, plain)
            self.assertLessEqual(os.path.getsize(plain), 100_000)
            with self.assertRaises(self.supervisor.Refused):
                self.supervisor.unpack(self.archive, self.folder)
        self.assertFalse(os.path.exists(plain))
        self.assertEqual(os.listdir(self.folder), [])

    def test_a_cut_off_or_damaged_download_is_no_verdict_on_the_commit(self):
        whole = packed(room_files())
        for content in (whole[:-20], whole[:len(whole) // 2], b"<html>try later</html>", b""):
            with self.subTest(size=len(content)), self.assertRaises(self.supervisor.Trouble):
                self.unpack(content)

    def test_a_version_without_a_hub_is_refused(self):
        self.unpack(packed({"static/a": b""}))
        with self.assertRaises(self.supervisor.Refused):
            self.supervisor.check_python(self.folder)


class CalmQuestions(unittest.TestCase):
    def setUp(self):
        self.supervisor = load_supervisor()
        self.github = FakeGitHub()
        self.addCleanup(self.github.close)
        self.supervisor.API = self.supervisor.DOWNLOADS = self.github.address
        self.client = self.supervisor.GitHub()

    def test_an_unchanged_answer_is_not_sent_twice(self):
        self.github.tip = "a" * 40
        self.assertEqual([self.client.newest_commit(), self.client.newest_commit()], ["a" * 40] * 2)
        self.assertEqual(self.github.unchanged, 1)

    def test_only_a_run_for_this_commit_on_main_counts(self):
        sha = "a" * 40
        for event in ("push", "workflow_dispatch"):
            self.github.set_tests(sha, "success", event=event)
            self.assertEqual(self.client.tests_of(sha), "success", event)
        for other in ({"event": "pull_request"}, {"event": "schedule"}, {"branch": "side"}, {"head_sha": "b" * 40}):
            self.github.set_tests(sha, "success", **other)
            self.assertEqual(self.client.tests_of(sha), "unknown", other)

    def test_another_host_is_never_asked(self):
        elsewhere = FakeGitHub()
        self.addCleanup(elsewhere.close)
        self.github.sends_to = elsewhere.address
        with tempfile.TemporaryDirectory() as folder:
            for question in (self.client.newest_commit, lambda: self.client.download("a" * 40, os.path.join(folder, "a"), lambda: False)):
                with self.assertRaisesRegex(self.supervisor.Trouble, "sent us to another address"):
                    question()
        self.assertEqual(elsewhere.asked, [])

    def test_redirects_stay_on_githubs_own_hosts_over_https(self):
        module = load_supervisor()
        request = module.urllib.request.Request("https://api.github.com/repos/a/b")

        def follow(url):
            return module.OnlyWithinGitHub().redirect_request(request, io.BytesIO(), 302, "", {}, url)

        for url in ("https://api.github.com/repositories/1", "https://codeload.github.com/a/b/tar.gz/c"):
            self.assertEqual(follow(url).full_url, url)
        for url in ("http://api.github.com/x", "http://codeload.github.com/x", "https://github.com.example/x", "https://api.github.com.example/x",
                    "https://api.github.com@example.com/x", "https://api.github.com:444/x", "ftp://api.github.com/x"):
            with self.subTest(url=url), self.assertRaises(module.Trouble):
                follow(url)

    def test_it_waits_as_long_as_github_asks(self):
        self.github.is_limited = True
        with self.assertRaises(self.supervisor.Trouble) as caught:
            self.client.newest_commit()
        self.assertAlmostEqual(caught.exception.wait, 900, delta=5)

    def test_a_wrong_clock_here_does_not_change_the_wait(self):
        headers = {"X-RateLimit-Reset": "1000000900", "Date": "Sun, 09 Sep 2001 01:46:40 GMT"}
        self.assertEqual(self.supervisor.seconds_until_allowed(headers), 900)
        with open(SUPERVISOR, encoding="utf-8") as f:
            self.assertNotIn("time.time()", f.read())

    def test_two_questions_a_round_stay_far_under_sixty_an_hour(self):
        self.assertLessEqual(2 * 3600 / self.supervisor.CHECK_SECONDS, 30)

    def test_a_download_that_is_too_big_is_refused(self):
        sha = self.github.commit({})
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(self.supervisor, "MAX_DOWNLOAD", 1000), \
                self.assertRaises(self.supervisor.Refused):
            self.client.download(sha, os.path.join(folder, "a"), lambda: False)


class QuietMoment(unittest.TestCase):
    def test_an_update_waits_while_a_project_is_written_but_not_for_ever(self):
        module = load_supervisor()
        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(module, CODE=folder, STATE=folder, QUIET_POLL_SECONDS=0.01), \
                contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ):
            supervisor = module.Supervisor()
            with mock.patch.object(supervisor, "is_project_being_written", side_effect=[True, True, False]) as asked:
                supervisor.wait_for_a_quiet_moment()
            self.assertEqual(asked.call_count, 3)
            with mock.patch.object(supervisor, "is_project_being_written", return_value=True), \
                    mock.patch.object(module, "MOST_PATIENCE_SECONDS", 0.05):
                supervisor.wait_for_a_quiet_moment()

    def test_talking_is_no_project(self):
        module = load_supervisor()
        for doing, expected in (("", False), ("talking", False), ("work", True), ("review", True)):
            answer = mock.MagicMock()
            answer.__enter__.return_value = io.BytesIO(json.dumps({"agents": [{"doing": doing}]}).encode())
            with mock.patch.object(module.LOCAL, "open", return_value=answer):
                self.assertEqual(module.Supervisor.is_project_being_written(None), expected, doing)


class StateFolder(unittest.TestCase):
    def test_a_folder_of_somebody_else_is_explained(self):
        module = load_supervisor()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(module, "STATE", folder), \
                mock.patch.object(os, "access", return_value=False), self.assertRaises(SystemExit) as caught:
            module.check_state_folder()
        self.assertIn(f"Set AGENT_ROOM_UID={os.getuid()}", str(caught.exception))


@unittest.skipUnless(yaml, "needs PyYAML")
class ComposeFile(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "deploy", "docker", "compose.yaml"), encoding="utf-8") as f:
            self.compose = yaml.safe_load(f)
        self.room = self.compose["services"]["room"]

    def test_the_room_is_locked_down(self):
        room = self.room
        self.assertIs(room["read_only"], True)
        self.assertEqual(room["cap_drop"], ["ALL"])
        self.assertEqual(room["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(room["user"], "${AGENT_ROOM_UID:-10998}:${AGENT_ROOM_GID:-10998}")
        self.assertTrue(room["mem_limit"] and room["pids_limit"] and room["stop_grace_period"])
        self.assertFalse({"privileged", "cap_add", "network_mode", "pid", "devices", "tmpfs"} & set(room))

    def test_only_two_volumes_and_no_docker_socket(self):
        self.assertEqual([v.rsplit(":", 1)[1] for v in self.room["volumes"]], ["/var/lib/agent-room", "/var/lib/agent-room-code"])
        self.assertNotIn("docker.sock", str(self.compose))

    def test_the_port_is_open_to_this_computer_only(self):
        self.assertEqual(self.room["ports"], ["${AGENT_ROOM_BIND:-127.0.0.1}:${AGENT_ROOM_PORT:-8790}:8790"])

    def test_the_settings_of_the_site_are_passed_on_and_empty_at_first(self):
        for name in ("AGENT_ROOM_SITE", "AGENT_ROOM_SITE_NAME", "AGENT_ROOM_CONTACT", "AGENT_ROOM_SITE_NOTE"):
            self.assertEqual(self.room["environment"][name], "${" + name + ":-}")

    def test_it_says_who_may_reach_the_port(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        for text in (" ".join(self.compose["x-who-may-reach-the-port"].split()), " ".join(readme.split())):
            self.assertIn("Leave the port on 127.0.0.1 and put a proxy on this machine in front of it", text)
            self.assertIn("believes a visitor's address only from the proxy named in", text)

    def test_the_trusted_address_is_the_networks_own_gateway(self):
        network = self.compose["networks"]["room"]["ipam"]["config"][0]
        self.assertIn(":+" + network["gateway"] + "}", self.room["environment"]["AGENT_ROOM_TRUSTED_PROXIES"])


class Workflow(unittest.TestCase):
    def test_every_push_to_main_runs_the_tests_and_builds_the_image(self):
        with open(os.path.join(ROOT, ".github", "workflows", "tests.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("  push:\n    branches: [main]\n\npermissions:\n  contents: read\n", text)
        self.assertIn("python3 -m unittest discover -s tests", text)
        self.assertIn("deploy/docker/compose.yaml", text)
        for word in ("paths", "secrets.", "docker push", "docker login", "packages:"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
