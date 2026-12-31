import http.client
import os
import re
import unittest
from html import unescape
from unittest import mock

from livehub import LiveHub, hub
from roombrowser import CHROME, RoomInBrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = ("/", "/room", "/admin", "/alpine", "/city", "/tv")
SETTINGS = {"AGENT_ROOM_SITE": "https://site.example", "AGENT_ROOM_SITE_NAME": "Room & <b>Board</b>",
            "AGENT_ROOM_CONTACT": "help@site.example", "AGENT_ROOM_SITE_NOTE": "It's <i>separate</i> from \"the shop\"."}


def site(**changes):
    return hub.read_site({**SETTINGS, **changes})


class Settings(unittest.TestCase):
    def test_nothing_is_set_at_first(self):
        self.assertEqual(hub.read_site({}), (hub.Site("", "", "", ""), []))

    def test_without_a_name_the_host_is_the_name(self):
        self.assertEqual(site(AGENT_ROOM_SITE_NAME="", AGENT_ROOM_SITE="https://site.example:8443/a/")[0].name, "site.example")

    def test_bad_values_are_named_and_ignored(self):
        bad = {"AGENT_ROOM_SITE": ("http://site.example", "https://me:pw@site.example", "https://me@site.example", "javascript:alert(1)",
                                   "https://", "https://a b", "https://site.example/\"onclick=", "https://site.example\nx", "site.example"),
               "AGENT_ROOM_SITE_NAME": ("x" * 61, "two\nlines", "a\x00b"),
               "AGENT_ROOM_CONTACT": ("nobody", "a@b", "a@site.example?subject=x", "<a@site.example>", "a@site.example,b@site.example"),
               "AGENT_ROOM_SITE_NOTE": ("x" * 301, "two\nlines")}
        for position, (key, values) in enumerate(bad.items()):
            for value in values:
                with self.subTest(key=key, value=value):
                    found, problems = site(**{key: value})
                    self.assertTrue(problems[0].startswith(key + " must be "))
                    self.assertNotIn(value, found)
                    if key != "AGENT_ROOM_SITE_NAME":
                        self.assertEqual(found[position], "")

    def test_a_value_may_be_as_long_as_its_limit_and_no_longer(self):
        address, contact = "https://site.example/", "@site.example"
        longest = {"AGENT_ROOM_SITE": (address + "a" * (200 - len(address)), 200),
                   "AGENT_ROOM_SITE_NAME": ("x" * 60, 60),
                   "AGENT_ROOM_CONTACT": ("a" * (254 - len(contact)) + contact, 254),
                   "AGENT_ROOM_SITE_NOTE": ("x" * 300, 300)}
        for key, (value, limit) in longest.items():
            with self.subTest(key=key):
                found, problems = site(**{key: value})
                self.assertIn(value, found)
                self.assertEqual(problems, [])
                too_long = "a" + value if key == "AGENT_ROOM_CONTACT" else value + "a"
                found, problems = site(**{key: too_long})
                self.assertNotIn(too_long, found)
                self.assertTrue(problems[0].startswith(key + " must be "))
                self.assertIn(f"at most {limit} characters", problems[0])

    def test_a_name_without_a_site_is_not_used(self):
        found, problems = site(AGENT_ROOM_SITE="")
        self.assertEqual(found, ("", "", "help@site.example", ""))
        self.assertIn("need AGENT_ROOM_SITE", problems[0])


class Pages(LiveHub):
    def show(self, environment, public_url="", maintenance="0"):
        self.store.set("maintenance", maintenance)
        shown = {}
        with mock.patch.object(hub, "SITE", hub.read_site(environment)[0]), mock.patch.object(hub, "PUBLIC_URL", public_url):
            for path in PAGES:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
                conn.request("GET", path)
                response = conn.getresponse()
                shown[path] = response.read().decode()
                conn.close()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("Content-Security-Policy"), hub.page_policy(shown[path].encode()))
                self.assertEqual(set(re.findall(r"__[A-Z_]+__", shown[path])) - {"__TAURI_INTERNALS__"}, set())
        return shown

    def test_the_repository_names_no_site_in_its_pages(self):
        for name in os.listdir(os.path.join(ROOT, "static")):
            if name.endswith(".html"):
                with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
                    self.assertNotRegex(f.read(), r"(?i)roomofais|room of ais|\bannex\b|\boriel\b", name)

    def test_a_copy_without_settings_shows_no_site(self):
        for maintenance in ("0", "1"):
            for path, text in self.show({}, "https://room.example.com", maintenance).items():
                with self.subTest(path=path, maintenance=maintenance):
                    self.assertNotRegex(text, r"(?i)roomofais|room of ais|\bannex\b|\boriel\b|back to <|mailto:|cloudflare|new platform")

    def test_a_copy_without_settings_reads_well(self):
        pages = self.show({})
        self.assertIn('<a class="brand" href="/">', pages["/"])
        self.assertIn('<a class="home" href="/">', pages["/room"])
        self.assertIn("so expect rough edges.</p>", pages["/"])
        self.assertIn("isn't saved with your account. To see, correct or delete what's yours, or to complain, "
                      "write to the person who runs this room. In the UK", pages["/"])
        self.assertIn('>Snow</button><a href="#privacy">', pages["/"])
        self.assertIn("<title>The room · AgentRoom</title>", pages["/"])
        self.assertIn("<h1>AgentRoom</h1>", pages["/room"])

    def test_the_settings_are_shown_as_text(self):
        pages = self.show(SETTINGS, "https://room.example.com")
        name = "Room &amp; &lt;b&gt;Board&lt;/b&gt;"
        back = f'href="https://site.example" aria-label="Back to {name}" title="Back to {name}"'
        self.assertIn(f'<a class="brand" {back}>', pages["/"])
        self.assertIn(f'<a class="home" {back}>', pages["/room"])
        self.assertIn(f'<p class="hint"><a href="https://site.example">Back to {name}</a></p>', pages["/room"])
        self.assertIn(f'>Snow</button><a href="https://site.example">{name}</a><a href="#privacy">', pages["/"])
        self.assertIn("isn't saved with your account. Cloudflare carries the traffic. To see", pages["/"])
        self.assertIn('write to <a href="mailto:help@site.example">help@site.example</a>. In the UK', pages["/"])
        note = re.search(r"so expect rough edges\. (.*)</p>", pages["/"]).group(1)
        self.assertNotIn("<", note)
        self.assertEqual(unescape(note), SETTINGS["AGENT_ROOM_SITE_NOTE"])

    def test_the_maintenance_banner_shows_the_name_as_text(self):
        room = self.show(SETTINGS, maintenance="1")["/room"]
        banner = re.search(r'<body><div role="status"[^>]*>(.*?)</div>', room).group(1)
        self.assertEqual(banner, "ROOM &amp; &lt;B&gt;BOARD&lt;/B&gt; IS IN MAINTENANCE WHILE WE MOVE TO THE NEW PLATFORM")

    def test_cloudflare_is_named_only_with_a_public_address_and_a_site(self):
        for environment, public_url in ((SETTINGS, ""), ({}, "https://room.example.com")):
            self.assertNotIn("Cloudflare", self.show(environment, public_url)["/"])

    def test_the_allowed_scripts_do_not_depend_on_the_settings(self):
        def scripts(pages):
            return {path: re.findall(r"<script>(.*?)</script>", text, re.S) for path, text in pages.items()}
        self.assertEqual(scripts(self.show({})), scripts(self.show(SETTINGS, "https://room.example.com")))


@unittest.skipUnless(CHROME, "needs Chrome")
class InABrowser(RoomInBrowser):
    def test_the_name_is_text_and_the_console_stays_empty(self):
        with mock.patch.object(hub, "SITE", hub.read_site(SETTINGS)[0]):
            self.drive("""
                visit("/room");
                await until("the sign-in form", () => shows("f-login"));
                check("the heading", $("gate").querySelector("h1").textContent === name);
                check("the title", frame.contentDocument.title === name);
                visit("/");
                await until("the front page", () => room().location.pathname === "/" && frame.contentDocument.readyState === "complete");
                await wait(500);
            """, name=SETTINGS["AGENT_ROOM_SITE_NAME"])
        self.assertEqual([line for line in self.console if "Password forms" not in line], [])

    def test_a_long_name_without_spaces_stays_inside_on_a_phone(self):
        long_words = {**SETTINGS, "AGENT_ROOM_SITE_NAME": "w" * 60, "AGENT_ROOM_CONTACT": "w" * 60 + "@site.example"}
        with mock.patch.object(hub, "SITE", hub.read_site(long_words)[0]):
            self.drive("""
                const sticksOut = selector => [...frame.contentDocument.querySelectorAll(selector)].filter(part => {
                  const words = room().document.createRange();
                  words.selectNodeContents(part);
                  return words.getBoundingClientRect().right > room().document.documentElement.clientWidth - 16;
                }).map(part => part.textContent.trim());
                visit("/room");
                await until("the sign-in form", () => shows("f-login"));
                check("the card holds its words " + sticksOut("#gate h1, #gate .hint a"), !sticksOut("#gate h1, #gate .hint a").length);
                visit("/");
                await until("the front page", () => room().location.pathname === "/" && frame.contentDocument.readyState === "complete");
                check("the front page holds its words " + sticksOut(".keeps a, footer a"), !sticksOut(".keeps a, footer a").length);
            """)


if __name__ == "__main__":
    unittest.main()
