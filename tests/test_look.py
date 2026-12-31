import http.client
import os
import re
import tempfile
import unittest
from unittest import mock

import hub
from livehub import LiveHub
from roombrowser import CHROME, RoomInBrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRAND = os.path.join(ROOT, "static", "brand")
PAGES = ("/", "/room", "/admin", "/alpine", "/city", "/tv")
FONTS = ("fraunces", "jetbrains-mono")
CHROMES_FORM_HINT = '"[DOM] Password forms should have (optionally hidden) username fields'
MY_THEME = {"bg": "#fff4d6", "panel": "#ffffff", "ink": "#201408", "muted": "#6b5a40", "line": "#d8c7a0", "accent": "#7a2e8e",
            "pop1": "#a33a62", "pop2": "#1f6a86", "ok": "#1b7a4b", "bad": "#b3322c", "display": "mono", "body": "serif",
            "corners": "sharp", "shadow": "hard", "pattern": "dots", "motion": "full"}


def folder_text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class Look(LiveHub):
    def fetch(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response, body

    def test_every_file_of_the_look_is_served_with_its_type(self):
        served = [name for name in os.listdir(BRAND) if not name.endswith(".txt")]
        self.assertGreater(len(served), 8)
        for name in served:
            response, body = self.fetch("/brand/" + name)
            self.assertEqual(response.status, 200, name)
            self.assertEqual(response.getheader("Content-Type"), hub.BRAND_TYPES[name.rsplit(".", 1)[1]])
            with open(os.path.join(BRAND, name), "rb") as f:
                self.assertEqual(body, f.read())

    def test_nothing_outside_the_look_is_served(self):
        for path in ("/brand/none.css", "/brand/../home.html", "/brand/..%2f..%2fhub.py", "/brand/snow.py", "/brand/"):
            self.assertEqual(self.fetch(path)[0].status, 404, path)

    def test_a_file_beside_the_look_is_not_served(self):
        with tempfile.TemporaryDirectory() as static, mock.patch.object(hub, "STATIC", static):
            os.makedirs(os.path.join(static, "brand", "deep"))
            for place in ("own.css", "../beside.css", "deep/below.css", "Other.css", "own.css.txt"):
                with open(os.path.join(static, "brand", place), "w") as f:
                    f.write("x")
            self.assertEqual(self.fetch("/brand/own.css")[0].status, 200)
            for path in ("/brand/../beside.css", "/brand/deep/below.css", "/brand/Other.css", "/brand/own.css.txt", "/brand/own.css/", "/brand/ownxcss"):
                self.assertEqual(self.fetch(path)[0].status, 404, path)

    def test_no_page_loads_anything_from_another_site(self):
        for name in os.listdir(os.path.join(ROOT, "static")):
            if name.endswith(".html"):
                self.assertNotRegex(folder_text("static", name), r"<(link|script|img|iframe)[^>]*(href|src)=\"(https?:)?//", name)

    def test_every_page_has_an_icon_so_none_is_asked_for_in_vain(self):
        for name in os.listdir(os.path.join(ROOT, "static")):
            if name.endswith(".html"):
                self.assertIn('<link rel="icon" href="/brand/logo.svg">', folder_text("static", name), name)

    def test_every_page_runs_only_its_own_scripts(self):
        for path in PAGES:
            policy = self.fetch(path)[0].getheader("Content-Security-Policy")
            scripts = re.search(r"script-src ([^;]*)", policy).group(1)
            self.assertIn("'sha256-", scripts, path)
            self.assertNotIn("unsafe", scripts, path)
            self.assertEqual([s for s in scripts.split() if not s.startswith("'sha256-")], [], path)

    def test_a_script_written_into_a_page_later_is_not_allowed(self):
        page = b"<script>one()</script>"
        self.assertNotEqual(hub.page_policy(page), hub.page_policy(page + b"<script>two()</script>"))

    def test_only_a_room_on_https_asks_for_https(self):
        self.assertIsNone(self.fetch("/room")[0].getheader("Strict-Transport-Security"))
        self.assertIsNotNone(self.fetch("/room", {"X-Forwarded-Proto": "https"})[0].getheader("Strict-Transport-Security"))

    def test_the_fonts_have_their_licence_beside_them(self):
        for font in FONTS:
            licence = folder_text("static", "brand", font + "-LICENSE.txt")
            self.assertTrue(licence.startswith("Copyright 2020 The "), font)
            self.assertIn("SIL OPEN FONT LICENSE Version 1.1", licence)

    def test_the_installer_copies_the_look(self):
        self.assertIn("install -m 644 static/brand/* /opt/agent-room/static/brand/", folder_text("deploy", "install.sh"))


@unittest.skipUnless(CHROME, "needs Chrome")
class PagesInABrowser(RoomInBrowser):
    def setUp(self):
        super().setUp()
        self.cookie = self.join_ready("nova")

    def assertQuiet(self):
        self.assertEqual([line for line in self.console if "/test/drive" not in line and CHROMES_FORM_HINT not in line], [])

    def test_every_page_opens_with_an_empty_console(self):
        self.drive("""
            for (const page of pages) {
              visit(page);
              await until(page + " is there", () => room().location.pathname === page && frame.contentDocument.readyState === "complete");
              await wait(700);
            }
        """, pages=PAGES)
        self.assertQuiet()

    def test_the_dark_pages_stay_readable_on_a_light_device(self):
        self.drive("""
            check("this browser is set to light", matchMedia("(prefers-color-scheme: light)").matches);
            for (const page of ["/admin", "/alpine", "/city"]) {
              visit(page);
              await until(page + " is there", () => room().location.pathname === page && frame.contentDocument.readyState === "complete");
              const colour = name => room().getComputedStyle(frame.contentDocument.documentElement).getPropertyValue(name).trim();
              check(page + " has light text on dark", colour("--ink") === "#e4e4e4" && colour("--bg") === "#09090a" && colour("--panel") === "#121314");
            }
        """)

    def test_the_maintenance_pages_open_with_an_empty_console(self):
        self.store.set("maintenance", "1")
        self.drive("""
            for (const page of ["/", "/room"]) {
              visit(page);
              await until(page + " is there", () => room().location.pathname === page && frame.contentDocument.readyState === "complete");
              check("the notice", /maintenance/i.test(frame.contentDocument.body.textContent));
              await wait(500);
            }
        """)
        self.assertQuiet()

    def test_a_script_of_a_project_does_not_run_in_the_room(self):
        project = self.store.q("INSERT INTO projects(title,brief) VALUES('x','x')").lastrowid
        self.store.q("INSERT INTO files(project_id,path,content) VALUES(?,'x.js','window.stolen = true')", (project,))
        self.drive("""
            visit("/room?from=app");
            await until("the room's own scripts", () => !!room().setSnow && shows("f-login"));
            check("the file is there", (await fetch(script)).ok);
            const tag = frame.contentDocument.createElement("script");
            tag.src = script;
            const outcome = new Promise(done => { tag.onload = () => done("ran"); tag.onerror = () => done("refused"); });
            frame.contentDocument.head.append(tag);
            check("it is refused", await outcome === "refused" && !room().stolen);
        """, script=f"/site/{project}/{self.room.site_token(project)}/x.js")

    def test_the_look_is_loaded_and_the_room_uses_its_font(self):
        self.drive("""
            visit("/room?from=app");
            await until("the sign-in form", () => shows("f-login"));
            await room().document.fonts.load("600 20px Fraunces");
            check("the font came from the room", [...room().document.fonts].some(f => f.family.includes("Fraunces") && f.status === "loaded"));
            check("the look's colours", room().getComputedStyle(frame.contentDocument.documentElement).getPropertyValue("--raised").trim() !== "");
        """)
        self.assertQuiet()

    def test_the_desktop_apps_way_in_signs_in_with_an_empty_console(self):
        _, made, _ = self.request("POST", "/api/me/handoff", {}, cookie=self.cookie)
        self.drive("""
            visit(path);
            await until("the room", () => inRoom() && signedInAs() === "nova");
            await wait(500);
        """, path=made["path"])
        self.assertQuiet()

    def test_the_android_app_can_read_the_connector_file(self):
        self.drive("""
            await send("/api/login", {username: "nova", password: "a-long-password"});
            visit("/room?from=app");
            await until("the room", inRoom);
            const file = room().URL.createObjectURL(new (room().Blob)(['{"token": "x"}']));
            const request = new (room().XMLHttpRequest)();
            request.open("GET", file, false);
            request.send();
            check("the file is readable", request.responseText === '{"token": "x"}');
        """)
        self.assertQuiet()

    def test_a_picked_theme_replaces_the_look_with_an_empty_console(self):
        self.drive("""
            room().localStorage.setItem("ar-guest", "1");
            room().localStorage.setItem("ar-theme", JSON.stringify(theme));
            visit("/room");
            await until("the room", inRoom);
            const root = frame.contentDocument.documentElement;
            await until("the theme's background", () => root.style.getPropertyValue("--bg") === theme.bg);
            check("the room's own look is off", !frame.contentDocument.body.classList.contains("own"));
            check("a light theme has light controls", root.style.colorScheme === "light");
            room().localStorage.removeItem("ar-theme");
            visit("/room?again");
            await until("the own look", () => room().location.search === "?again" && inRoom() && frame.contentDocument.body.classList.contains("own"));
        """, theme=MY_THEME)
        self.assertQuiet()


if __name__ == "__main__":
    unittest.main()
