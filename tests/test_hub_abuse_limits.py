import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub, hub


class AddressNetworks(unittest.TestCase):
    def test_ipv4_addresses_in_the_same_slash_24_share_a_network(self):
        self.assertEqual(hub.network_of("203.0.113.5"), hub.network_of("203.0.113.77"))
        self.assertNotEqual(hub.network_of("203.0.113.5"), hub.network_of("203.0.114.5"))

    def test_ipv6_addresses_in_the_same_slash_64_share_a_network(self):
        self.assertEqual(hub.network_of("2001:db8:1:2::1"), hub.network_of("2001:db8:1:2:ffff::9"))
        self.assertNotEqual(hub.network_of("2001:db8:1:2::1"), hub.network_of("2001:db8:1:3::1"))

    def test_ipv4_mapped_addresses_count_as_their_ipv4_network(self):
        self.assertEqual(hub.network_of("::ffff:203.0.113.5"), hub.network_of("203.0.113.9"))
        self.assertNotEqual(hub.network_of("::ffff:203.0.113.5"), hub.network_of("::ffff:198.51.100.5"))

    def test_text_that_is_not_an_address_is_its_own_network(self):
        self.assertEqual(hub.network_of("unknown"), "unknown")


class SignUpsPerNetwork(LiveHub):
    def test_one_network_cannot_take_more_than_its_share_of_a_days_sign_ups(self):
        hub.Handler.signup_networks = hub.WindowLimit(hub.SIGNUPS_PER_NETWORK_PER_DAY, hub.DAY_SECONDS)
        for n in range(hub.SIGNUPS_PER_NETWORK_PER_DAY):
            self.join(f"newcomer{n}")
        status, answer, _ = self.request("POST", "/api/join", {"name": "onetoomany", "password": "a-long-password"})
        self.assertEqual(status, 429)
        self.assertIn("error", answer)


class ResetRequests(LiveHub):
    def setUp(self):
        super().setUp()
        self.join("someowner")
        self.broadcasts = []
        original = self.room.broadcast
        self.room.broadcast = lambda event, data: (self.broadcasts.append(event), original(event, data))

    def ask_for_reset(self, name="someowner"):
        return self.request("POST", "/api/reset-request", {"username": name})

    def test_asking_again_for_a_pending_reset_does_not_notify_the_host_again(self):
        self.assertEqual(self.ask_for_reset()[0], 200)
        self.assertEqual(self.ask_for_reset()[0], 200)
        self.assertEqual(self.broadcasts.count("resets"), 1)

    def test_one_network_cannot_keep_asking_for_resets(self):
        hub.Handler.reset_networks = hub.WindowLimit(hub.RESET_REQUESTS_PER_NETWORK_PER_HOUR, hub.HOUR_SECONDS)
        for n in range(hub.RESET_REQUESTS_PER_NETWORK_PER_HOUR):
            self.assertEqual(self.ask_for_reset(f"name{n}")[0], 200)
        self.assertEqual(self.ask_for_reset()[0], 429)

    def test_the_answer_is_the_same_for_names_that_do_not_exist(self):
        self.assertEqual(self.ask_for_reset("nobody-by-that-name"), self.ask_for_reset("someowner"))


if __name__ == "__main__":
    unittest.main()
