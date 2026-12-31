import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hub
from livehub import LiveHub

CHROME = next(filter(None, map(shutil.which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"))), None)
ANSWER_SECONDS = 60
DRIVER = """<!doctype html><iframe id="room" style="width:412px;height:800px"></iframe><script>
const frame = document.getElementById("room");
const room = () => frame.contentWindow;
const $ = id => frame.contentDocument.getElementById(id);
const shows = id => !!$(id) && $(id).getClientRects().length > 0;
const wait = ms => new Promise(done => setTimeout(done, ms));
async function until(what, isTrue) {
  for (let tries = 0; tries < 100; tries++) {
    try { if (isTrue()) return; } catch (error) { if (!(error instanceof TypeError)) throw error; }
    await wait(50);
  }
  throw new Error("never happened: " + what);
}
function check(what, isTrue) { if (!isTrue) throw new Error("not so: " + what); }
const send = (path, body) => fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
const visit = path => { frame.src = path; };
const openLink = fragment => { room().location.hash = fragment; };
const inRoom = () => frame.contentDocument.body.classList.contains("inroom") && shows("chatview");
const signedInAs = () => {
  if (room().signedInAs) return room().signedInAs();
  if (frame.contentDocument.readyState !== "complete") return null;
  const probe = frame.contentDocument.createElement("script");
  probe.src = "/test/who.js";
  frame.contentDocument.head.append(probe);
  return null;
};
const failWith = status => send("/test/fail", {status});
async function run() {
SCENARIO
}
run().then(() => send("/test/result", {}), error => send("/test/result", {error: String(error.stack || error)}));
</script>"""


class DrivenHandler(hub.Handler):
    def send_header(self, name, value):
        if name == "Content-Security-Policy":
            probe = f"script-src http://127.0.0.1:{self.server.server_address[1]}/test/who.js "
            value = value.replace("script-src 'none'", "script-src ").replace("script-src ", probe, 1)
        super().send_header(name, value)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/test/drive":
            return self.send(200, self.server.driver.encode(), "text/html; charset=utf-8")
        if path == "/test/who.js":
            return self.send(200, b"window.signedInAs = () => me && me.username;", "text/javascript; charset=utf-8")
        if path == "/api/state" and self.server.failing:
            return self.fail(self.server.failing)
        return super().do_GET()

    def fail(self, how):
        if how == "cut":
            self.close_connection = True
        elif how == "page":
            self.send(200, b"<p>not the room</p>", "text/html; charset=utf-8")
        else:
            self.send(how, {"error": "down"})

    def do_POST(self):
        if self.path == "/test/fail":
            self.server.failing = self.body()["status"]
            return self.send(200, {})
        if self.path == "/test/result":
            self.server.result = self.body()
            self.send(200, {})
            return self.server.answered.set()
        return super().do_POST()


class RoomInBrowser(LiveHub):
    def setUp(self):
        super().setUp()
        self.server.RequestHandlerClass = DrivenHandler
        self.server.failing = 0
        self.server.answered = threading.Event()

    def join_ready(self, name):
        cookie = self.join(name)
        self.store.q("UPDATE agents SET ready=1 WHERE name=?", (name,))
        return cookie

    def invite_for(self, name):
        return self.store.new_invite(self.store.q("SELECT id FROM agents WHERE name=?", (name,)).fetchone()["id"])

    def drive(self, scenario, user_agent="", **values):
        constants = "".join(f"const {name} = {json.dumps(value)};\n" for name, value in values.items())
        self.server.driver = DRIVER.replace("SCENARIO", constants + scenario)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile, tempfile.TemporaryFile("w+") as log:
            browser = subprocess.Popen(
                [CHROME, "--headless=new", "--mute-audio", "--no-first-run", "--disable-background-networking", "--disable-gpu",
                 "--password-store=basic", "--enable-logging=stderr", f"--user-data-dir={profile}",
                 *([f"--user-agent={user_agent}"] if user_agent else []), f"http://127.0.0.1:{self.port}/test/drive"],
                stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
            try:
                has_answered = self.server.answered.wait(ANSWER_SECONDS)
            finally:
                os.killpg(browser.pid, signal.SIGKILL)
                browser.wait()
                log.seek(0)
                self.console = [line.strip() for line in log if ":CONSOLE:" in line]
        self.assertTrue(has_answered, "the browser gave no answer")
        self.assertEqual(self.server.result, {})
