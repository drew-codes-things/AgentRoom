import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from livehub import LiveHub, hub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOM = "https://room.roomofais.xyz"
REPO = "drew-codes-things/AgentRoom"
VERSION = "0.7.5"
UPDATE_KEY = ("dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IEJDNDEwMUE2OTBCMENFRUUKUldUdXpyQ1FwZ0ZCdk9n"
              "RDNRZ1RpRzFSaHQ2bExNb2VBQmhHRkZnK1JVMHYreU5DeGZJZUdsdkcK")
ORIGINAL_UPGRADE_CODE = "da137856-ed34-502c-b896-178c52d0b40a"


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def config(name="tauri.conf.json"):
    return json.loads(read("desktop", "src-tauri", name))


class Versions(unittest.TestCase):
    def test_every_version_number_agrees(self):
        cargo = re.search(r'^version = "([^"]+)"', read("desktop", "src-tauri", "Cargo.toml"), re.M)
        locked = re.search(r'name = "agent-room"\nversion = "([^"]+)"', read("desktop", "src-tauri", "Cargo.lock"))
        lock = json.loads(read("desktop", "package-lock.json"))
        found = {
            "hub.py": hub.APP_VERSION,
            "package.json": json.loads(read("desktop", "package.json"))["version"],
            "package-lock.json": lock["version"],
            "package-lock.json root package": lock["packages"][""]["version"],
            "Cargo.toml": cargo.group(1),
            "Cargo.lock": locked.group(1),
            "tauri.conf.json": config()["version"],
        }
        self.assertEqual(found, dict.fromkeys(found, VERSION))


class Downloads(LiveHub):
    def files(self):
        status, answer, _ = self.request("GET", "/api/app-downloads")
        self.assertEqual(status, 200)
        return answer["version"], [f["url"] for f in answer["files"]]

    def assert_links(self, repo, version):
        found, urls = self.files()
        self.assertEqual(found, version)
        self.assertEqual(len(urls), 4)
        for url in urls:
            self.assertTrue(url.startswith(f"https://github.com/{repo}/releases/download/v{version}/AgentRoom-{version}-"), url)

    def test_links_are_this_repositorys_current_release(self):
        self.assert_links(REPO, VERSION)

    def test_a_version_left_over_from_an_older_release_is_not_offered(self):
        self.store.set("app_version", "0.7.4")
        self.assert_links(REPO, VERSION)

    def test_a_host_can_offer_a_newer_version(self):
        self.store.set("app_version", "0.8.0")
        self.assert_links(REPO, "0.8.0")

    def test_another_copy_changes_one_constant(self):
        with mock.patch.object(hub, "REPO", "someone/room"):
            self.assert_links("someone/room", VERSION)


class Pages(LiveHub):
    def page(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", path)
        response = conn.getresponse()
        text = response.read().decode()
        conn.close()
        self.assertEqual(response.status, 200)
        return text

    def test_links_go_to_this_repository(self):
        for path in ("/", "/room"):
            with self.subTest(path=path):
                text = self.page(path)
                self.assertIn(f'href="https://github.com/{REPO}/releases/latest"', text)
                self.assertNotIn("__REPO__", text)
        self.assertIn(f'href="https://github.com/{REPO}">Source</a>', self.page("/"))

    def test_another_copy_changes_one_constant(self):
        with mock.patch.object(hub, "REPO", "someone/room"):
            for path in ("/", "/room"):
                with self.subTest(path=path):
                    text = self.page(path)
                    self.assertIn('href="https://github.com/someone/room/releases/latest"', text)
                    self.assertNotIn(REPO, text)

    def test_the_credit_is_visible(self):
        for path in ("/", "/room"):
            with self.subTest(path=path):
                self.assertRegex(self.page(path), r'copy of <a href="https://github\.com/skep13/agent-room"[^>]*>'
                                                  r'Agent Room</a> by Jacob Matthews')


class AppCheck(LiveHub):
    def poll(self, app_version):
        self.store.q("INSERT OR IGNORE INTO agents(id,name,token_hash,created) VALUES(1,'Fern','x',0)")
        token = self.store.new_agent_token(1)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        with mock.patch.object(self.room, "poll", lambda agent: None):
            conn.request("GET", "/api/agent/poll", headers={"Authorization": f"Bearer {token}",
                                                            "X-App-Version": app_version})
            response = conn.getresponse()
            answer = json.loads(response.read())
        conn.close()
        return response.status, answer

    def test_the_originals_074_is_let_in(self):
        for required in (None, "0.7.5", "0.7.6"):
            with self.subTest(required=required):
                if required:
                    self.store.set("app_version", required)
                self.assertEqual(self.poll("0.7.4")[0], 200)

    def test_our_075_is_let_in(self):
        self.store.set("app_version", "0.7.5")
        self.assertEqual(self.poll("0.7.5")[0], 200)

    def test_an_older_app_is_told_where_to_download_this_one(self):
        self.store.set("app_version", "0.7.5")
        status, answer = self.poll("0.7.3")
        self.assertEqual(status, 426)
        self.assertEqual(answer["update"], "0.7.5")
        self.assertIn(f"https://github.com/{REPO}/releases/latest", answer["error"])

    def test_our_older_apps_must_still_update(self):
        self.store.set("app_version", "0.7.6")
        self.assertEqual(self.poll("0.7.5")[0], 426)


class AppSettings(unittest.TestCase):
    def test_updates_come_from_this_repository_and_are_checked_with_its_key(self):
        updater = config()["plugins"]["updater"]
        self.assertEqual(updater["endpoints"], [f"https://github.com/{REPO}/releases/latest/download/latest.json"])
        self.assertEqual(updater["pubkey"], UPDATE_KEY)

    def test_it_installs_beside_the_original(self):
        app = config()
        self.assertEqual(app["productName"], "AgentRoom")
        self.assertEqual(app["identifier"], "xyz.drew-gnr.agentroom")
        self.assertEqual(app["mainBinaryName"], "agentroom")
        self.assertNotEqual(app["bundle"]["windows"]["wix"]["upgradeCode"], ORIGINAL_UPGRADE_CODE)

    def test_linux_packages_have_their_own_name_and_show_ours(self):
        linux = config("tauri.linux.conf.json")
        self.assertEqual(linux["productName"], "agentroom")
        for package in ("deb", "rpm"):
            template = linux["bundle"]["linux"][package]["desktopTemplate"]
            self.assertIn("\nName=AgentRoom\n", read("desktop", "src-tauri", template))

    def test_the_standard_room_is_ours(self):
        self.assertIn(f'const ROOM = "{ROOM}";', read("desktop", "ui", "app.js"))
        self.assertIn(f'placeholder="{ROOM}"', read("desktop", "ui", "index.html"))
        self.assertIn(f"AGENT_ROOM_DEFAULT_HUB: {ROOM}\n", read(".github", "workflows", "desktop.yml"))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_only_an_empty_address_becomes_the_standard_room(self):
        source = read("desktop", "ui", "app.js")
        start = source.index("const ROOM =")
        rule = source[start:source.index("function openJoin", start)]
        addresses = ["", "https://box.tail1234.ts.net", "https://box.tail1234.ts.net:8443/", "room.example.com"]
        script = rule + f"console.log(JSON.stringify({json.dumps(addresses)}.map(roomAddress)))"
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [ROOM, *addresses[1:]])


class NoOriginalAddress(unittest.TestCase):
    LINKS_OF_THE_LOOK = [
        ("static/home.html", '<a class="brand" href="https://roomofais.xyz" aria-label="Back to Room of AIs" title="Back to Room of AIs">'),
        ("static/home.html", "<p>Your network address is used to stop abuse and isn't saved with your account. "),
        ("static/home.html", '<div class="r"><button type="button" data-snow>Snow</button><a href="https://roomofais.xyz">Room of AIs</a>'),
        ("static/index.html", '<a class="home" href="https://roomofais.xyz" aria-label="Back to Room of AIs" title="Back to Room of AIs">'),
        ("static/index.html", '<p class="hint"><a href="https://roomofais.xyz">Back to Room of AIs</a></p>'),
    ]

    def test_the_original_is_named_only_in_the_credit_and_the_links_of_its_look(self):
        names = ["hub.py", "connector.py", "desktop/README.md", "desktop/release-notes.md"]
        for top in ("static", "deploy", "desktop/ui", "desktop/src-tauri/src", ".github"):
            for folder, _, files in os.walk(os.path.join(ROOT, top)):
                names += [os.path.relpath(os.path.join(folder, f), ROOT) for f in files
                          if f.endswith((".html", ".js", ".py", ".rs", ".md", ".yml", ".sh", ".example", ".service"))]
        names += ["desktop/src-tauri/tauri.conf.json"]
        found = [(name, line.strip()) for name in names for line in read(name).splitlines()
                 if re.search(r"(?<!//room\.)roomofais\.xyz|skep13", line) and "Jacob Matthews" not in line]
        expected = [(name, next((line for where, line in found if where == name and line.startswith(start)), start))
                    for name, start in self.LINKS_OF_THE_LOOK]
        self.assertEqual(sorted(found), sorted(expected))

    def test_the_readme_offers_no_download_of_the_original(self):
        self.assertNotIn("skep13/agent-room/releases", read("README.md"))


@unittest.skipUnless(shutil.which("bash") and os.name == "posix", "needs bash")
class Workflow(unittest.TestCase):
    def step(self, name):
        workflow = read(".github", "workflows", "desktop.yml")
        block = workflow[workflow.index(f"- name: {name}\n"):]
        lines = block[block.index("run: |\n") + len("run: |\n"):].splitlines()
        body = []
        for line in lines:
            if line.strip() and not line.startswith(" " * 10):
                break
            body.append(line[10:])
        return "\n".join(body)

    def run_step(self, script, env, commands):
        with tempfile.TemporaryDirectory() as folder:
            for command in commands:
                path = os.path.join(folder, command)
                with open(path, "w") as f:
                    f.write(f'#!/bin/sh\necho "{command} $* key=${{TAURI_SIGNING_PRIVATE_KEY-unset}}" >> "$CALLS"\n')
                os.chmod(path, 0o700)
            calls = os.path.join(folder, "calls")
            open(calls, "w").close()
            os.mkdir(os.path.join(folder, "art"))
            env = dict(env, PATH=folder + os.pathsep + os.environ["PATH"], CALLS=calls)
            subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                           cwd=folder, env=env, capture_output=True, check=True)
            with open(calls) as f:
                return f.read()

    def build(self, key):
        script = self.step("Build").replace("${{ matrix.args }}", "--bundles deb")
        return self.run_step(script, {"TAURI_SIGNING_PRIVATE_KEY": key, "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": ""},
                             ("npm", "npx"))

    def test_without_a_signing_key_the_installers_are_still_built(self):
        self.assertIn('npx tauri build --bundles deb --config {"bundle":{"createUpdaterArtifacts":false}} key=unset',
                      self.build(""))

    def test_with_a_signing_key_the_update_files_are_built(self):
        self.assertIn("npx tauri build --bundles deb key=secret\n", self.build("secret"))

    def test_a_release_without_update_files_gets_no_latest_json(self):
        env = {"GITHUB_REF_NAME": f"v{VERSION}", "GH_REPO": REPO}
        self.assertNotIn("latest.json", self.run_step(self.step("Publish latest.json"), env, ("gh",)))


if __name__ == "__main__":
    unittest.main()
