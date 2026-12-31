import gzip
import hashlib
import importlib.util
import io
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUPERVISOR = os.path.join(ROOT, "deploy", "docker", "supervisor.py")
PATIENCE_SECONDS = 90
LAUNCHER = """
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("supervisor", sys.argv[1])
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
s.API = s.DOWNLOADS = sys.argv[2]
s.PORT, s.HOST, s.SHIPPED = int(sys.argv[3]), "127.0.0.1", sys.argv[4]
s.FIRST_CHECK_SECONDS = s.CHECK_SECONDS = 0.3
s.LONGEST_WAIT_SECONDS, s.START_SECONDS, s.QUIET_POLL_SECONDS = 1, 15, 0.2
s.LOOK_SECONDS, s.LOOK_LIMIT_SECONDS, s.MISSES_BEFORE_RESTART, s.MISSES_BEFORE_THE_FIRST_ANSWER = 0.3, 2, 4, 200
exec(sys.argv[5])
sys.argv[1:] = sys.argv[6:]
s.main()
"""


def load_supervisor():
    spec = importlib.util.spec_from_file_location("supervisor_under_test", SUPERVISOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def room_files():
    files = {}
    for name in ("hub.py", "city.py", "connector.py"):
        with open(os.path.join(ROOT, name), "rb") as f:
            files[name] = f.read()
    static = os.path.join(ROOT, "static")
    for folder, _, names in os.walk(static):
        for name in names:
            with open(os.path.join(folder, name), "rb") as f:
                files[os.path.relpath(os.path.join(folder, name), ROOT)] = f.read()
    return files


def with_start(code):
    source = room_files()["hub.py"].decode()
    return source.replace('if __name__ == "__main__":\n', 'if __name__ == "__main__":\n' + code, 1).encode()


def on_the_real_room(code):
    return with_start("    if sys.argv[1] == 'serve' and not STATE.endswith('trial'):\n"
                      + "".join(f"        {line}\n" for line in code.splitlines()))


def packed(files, extra=(), top="AgentRoom-x"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, content in files.items():
            member = tarfile.TarInfo(f"{top}/{name}")
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
        for member in extra:
            tar.addfile(member, io.BytesIO(b"x" * member.size) if member.isreg() else None)
    return gzip.compress(out.getvalue(), 1)


class FakeGitHubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, code, body=b"", headers=()):
        self.send_response(code)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        github, url = self.server.github, urlparse(self.path)
        kind = "archive" if "/tar.gz/" in url.path else "tests" if "/runs" in url.path else "tip"
        github.asked.append(kind)
        if github.sends_to:
            return self.answer(302, b"", [("Location", github.sends_to + self.path)])
        if github.is_down:
            self.close_connection = True
            return self.connection.close()
        if kind == "archive":
            return self.send_archive(github.archives[url.path.rsplit("/", 1)[1]])
        if github.is_limited:
            return self.answer(403, b"{}", [("X-RateLimit-Reset", str(int(time.time()) + 900))])
        if kind == "tip":
            body = github.tip.encode()
        else:
            sha = parse_qs(url.query)["head_sha"][0]
            body = json.dumps({"workflow_runs": github.runs.get(sha, [])}).encode()
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        if self.headers.get("If-None-Match") == etag:
            github.unchanged += 1
            return self.answer(304)
        self.answer(200, body, [("ETag", etag)])

    def send_archive(self, content):
        if not self.server.github.cuts_downloads:
            return self.answer(200, content)
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content[:len(content) // 2])
        self.close_connection = True


class FakeGitHub:
    def __init__(self):
        self.tip, self.runs, self.archives, self.asked = "0" * 40, {}, {}, []
        self.is_down = self.is_limited = self.cuts_downloads = False
        self.unchanged, self.sends_to = 0, ""
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHubHandler)
        self.server.daemon_threads = True
        self.server.github = self
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def commit(self, changes, result="success", extra=()):
        files = {**room_files(), **changes}
        archive = packed(files, extra)
        sha = hashlib.sha1(archive).hexdigest()
        self.archives[sha] = archive
        self.set_tests(sha, result)
        self.tip = sha
        return sha

    def set_tests(self, sha, result, event="push", branch="main", head_sha=None):
        if result == "unknown":
            self.runs[sha] = []
            return
        is_done = result != "in_progress"
        self.runs[sha] = [{"id": 7, "head_sha": head_sha or sha, "head_branch": branch, "event": event,
                           "status": "completed" if is_done else result, "conclusion": result if is_done else None}]


class DockerRoom(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.state, self.code, self.shipped = (os.path.join(folder.name, name) for name in ("state", "code", "shipped"))
        os.mkdir(self.state)
        os.mkdir(self.code)
        self.write_shipped({})
        self.github = FakeGitHub()
        self.addCleanup(self.github.close)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.lines, self.process = [], None
        self.addCleanup(self.kill)

    def write_shipped(self, changes):
        for name, content in {**room_files(), **changes}.items():
            place = os.path.join(self.shipped, name)
            os.makedirs(os.path.dirname(place), exist_ok=True)
            with open(place, "wb") as f:
                f.write(content)

    def start(self, setup="", **environment):
        names = {"AGENT_ROOM_STATE": self.state, "AGENT_ROOM_CODE": self.code, **environment}
        self.process = subprocess.Popen(
            [sys.executable, "-c", LAUNCHER, SUPERVISOR, self.github.address, str(self.port), self.shipped, setup],
            env={**os.environ, **names}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        threading.Thread(target=self.read, args=(self.process,), daemon=True).start()

    def read(self, process):
        with process.stdout:
            for line in process.stdout:
                self.lines.append(line.rstrip())

    def kill(self):
        if self.process:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.process.wait()

    def stop(self):
        self.process.send_signal(signal.SIGTERM)
        self.assertEqual(self.process.wait(30), 0)

    def log(self):
        return "\n".join(self.lines)

    def until(self, what, is_true):
        deadline = time.monotonic() + PATIENCE_SECONDS
        while time.monotonic() < deadline:
            if is_true():
                return
            time.sleep(0.05)
        self.fail(f"never happened: {what}\n{self.log()}")

    def until_logged(self, text, times=1):
        self.until(f"{text!r} in the log", lambda: self.log().count(text) >= times)

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
                return r.read().decode()
        except (OSError, urllib.error.URLError):
            return ""

    def until_up(self):
        self.until("the room answers", lambda: self.get("/healthz"))

    def room_process(self):
        found = subprocess.run(["ps", "-o", "pid=,args=", "--ppid", str(self.process.pid)], capture_output=True, text=True).stdout
        return next(int(line.split()[0]) for line in found.splitlines() if "hub.py serve" in line)

    def starts_of_the_room(self):
        return self.log().count(f"agent-room hub on http://127.0.0.1:{self.port} ")

    def ask_database(self, sql, *values):
        db = sqlite3.connect(os.path.join(self.state, "room.db"), timeout=10)
        try:
            with db:
                return db.execute(sql, values).fetchall()
        finally:
            db.close()

    def write_message(self, text):
        self.ask_database("INSERT INTO messages(ts,kind,author,text) VALUES(1,'agent','nova',?)", text)

    def messages(self):
        return [row[0] for row in self.ask_database("SELECT text FROM messages WHERE author='nova' ORDER BY id")]
