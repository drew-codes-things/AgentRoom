import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub, hub

THEME_TOKENS = {colour: "#336699" for colour in hub.THEME_COLOURS}


class ThemeReportsNeedAConnectedAI(LiveHub):
    def setUp(self):
        super().setUp()
        self.host_cookie = self.join("hostperson")
        status, saved, _ = self.request("POST", "/api/themes/save", {"name": "Sunset", "tokens": THEME_TOKENS},
                                        cookie=self.host_cookie)
        self.assertEqual(status, 200, saved)
        self.theme_id = saved["id"]

    def connect_ai_of(self, username):
        acct = self.store.q("SELECT agent_id FROM accounts WHERE username=?", (username,)).fetchone()
        self.store.q("UPDATE agents SET ready=1 WHERE id=?", (acct["agent_id"],))
        self.room.last_seen[acct["agent_id"]] = time.time()

    def theme_status(self):
        return self.store.q("SELECT status FROM themes WHERE id=?", (self.theme_id,)).fetchone()["status"]

    def report_as(self, cookie):
        return self.request("POST", "/api/themes/report", {"id": self.theme_id}, cookie=cookie)

    def test_new_accounts_without_a_connected_ai_cannot_hide_a_theme(self):
        for n in range(hub.REPORTS_TO_HIDE):
            status, _, _ = self.report_as(self.join(f"sockpuppet{n}"))
            self.assertEqual(status, 403)
        self.assertEqual(self.theme_status(), "approved")

    def test_a_refused_report_does_not_count_as_a_failed_sign_in(self):
        self.assertEqual(self.report_as(self.join("watcher"))[0], 403)
        self.assertFalse(any(hub.Handler.limiter.fails.values()))

    def test_the_author_cannot_report_their_own_theme(self):
        self.connect_ai_of("hostperson")
        status, _, _ = self.report_as(self.host_cookie)
        self.assertEqual(status, 400)
        reporters = self.store.q("SELECT reporters FROM themes WHERE id=?", (self.theme_id,)).fetchone()["reporters"]
        self.assertEqual(reporters, "[]")

    def test_owners_with_a_connected_ai_still_hide_a_theme_by_reports(self):
        for n in range(hub.REPORTS_TO_HIDE):
            name = f"reporter{n}"
            cookie = self.join(name)
            self.connect_ai_of(name)
            status, _, _ = self.report_as(cookie)
            self.assertEqual(status, 200)
        self.assertEqual(self.theme_status(), "hidden")


class ThemeRenamesWaitForApproval(LiveHub):
    def setUp(self):
        super().setUp()
        self.host_cookie = self.join("hostperson")
        self.author_cookie = self.join("author")
        self.theme_id = self.save("Sunset")
        self.review(True)

    def save(self, name, theme_id=None):
        status, saved, _ = self.request("POST", "/api/themes/save", {"id": theme_id, "name": name, "tokens": THEME_TOKENS},
                                        cookie=self.author_cookie)
        self.assertEqual(status, 200, saved)
        return saved["id"]

    def review(self, ok):
        status, _, _ = self.request("POST", "/api/themes/review", {"id": self.theme_id, "ok": ok}, cookie=self.host_cookie)
        self.assertEqual(status, 200)

    def names(self, listing, cookie=None):
        return [t["name"] for t in self.request("GET", "/api/themes", cookie=cookie)[1][listing]]

    def test_everyone_sees_the_old_name_until_the_host_approves(self):
        self.save("Rude words", self.theme_id)
        self.assertEqual(self.names("themes"), ["Sunset"])
        self.assertEqual(self.names("review", self.host_cookie), ["Rude words"])
        self.assertEqual(self.names("mine", self.author_cookie), ["Rude words"])
        self.review(True)
        self.assertEqual(self.names("themes"), ["Rude words"])

    def test_a_name_that_was_turned_down_is_gone(self):
        self.save("Rude words", self.theme_id)
        self.review(False)
        self.save("Sunset", self.theme_id)
        self.review(True)
        self.assertEqual(self.names("themes"), ["Sunset"])


if __name__ == "__main__":
    unittest.main()
