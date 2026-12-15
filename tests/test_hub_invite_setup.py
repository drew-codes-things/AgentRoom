import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub


class InviteResetsPassword(LiveHub):
    def account_of(self, name):
        return self.store.q("SELECT id, agent_id FROM accounts WHERE username=?", (name,)).fetchone()

    def sign_in(self, password):
        return self.request("POST", "/api/login", {"username": "forgetful", "password": password})[0]

    def test_an_invite_resets_the_password_keeps_the_name_and_signs_out_everywhere(self):
        self.join("forgetful")
        account = self.account_of("forgetful")
        self.store.new_session(account["id"])
        code = self.store.new_invite(account["agent_id"])
        status, _, cookie = self.request("POST", "/api/setup", {"code": code, "username": "", "password": "a-brand-new-password"})
        self.assertEqual(status, 200)
        self.assertIn("=", cookie)
        self.assertEqual(self.account_of("forgetful")["id"], account["id"])
        self.assertEqual(self.store.q("SELECT COUNT(*) c FROM sessions WHERE account_id=?", (account["id"],)).fetchone()["c"], 1)
        self.assertEqual(self.sign_in("a-brand-new-password"), 200)
        self.assertEqual(self.sign_in("a-long-password"), 401)
        self.assertEqual(self.store.q("SELECT COUNT(*) c FROM invites").fetchone()["c"], 0)


if __name__ == "__main__":
    unittest.main()
