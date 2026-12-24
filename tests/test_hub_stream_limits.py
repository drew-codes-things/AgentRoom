import http.client
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from livehub import LiveHub, hub


class LiveStreamLimits(LiveHub):
    def setUp(self):
        super().setUp()
        self.connections = []
        self.addCleanup(self.close_all)

    def close_all(self):
        for conn, resp in self.connections:
            resp.close()
            conn.close()

    def open_stream(self, address="127.0.0.1", cookie=""):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/api/stream", headers={"CF-Connecting-IP": address, "Cookie": cookie})
        resp = conn.getresponse()
        self.connections.append((conn, resp))
        return conn, resp

    def wait_until_streams_are(self, count):
        deadline = time.time() + 5
        while self.room.open_streams_total != count and time.time() < deadline:
            self.room.broadcast("message", {"text": "nudge"})
            time.sleep(0.05)
        return self.room.open_streams_total

    def test_one_address_cannot_hold_more_than_its_share_of_streams(self):
        with mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2):
            self.assertEqual(self.open_stream()[1].status, 200)
            self.assertEqual(self.open_stream()[1].status, 200)
            self.assertEqual(self.open_stream()[1].status, 429)

    def test_the_room_caps_streams_in_all(self):
        with mock.patch.object(hub, "STREAMS_TOTAL", 1):
            self.assertEqual(self.open_stream()[1].status, 200)
            self.assertEqual(self.open_stream()[1].status, 429)

    def test_guests_leave_places_for_people_who_are_signed_in(self):
        self.join("hostperson")
        owner = self.join("someowner")
        with mock.patch.object(hub, "STREAMS_TOTAL", 8), mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2), \
                mock.patch.object(hub, "STREAMS_KEPT_FOR_THE_HOST", 1):
            guests = [self.open_stream(f"198.51.100.{n}")[1].status for n in range(8)]
            self.assertEqual(guests, [200] * 6 + [429] * 2)
            self.assertEqual(self.open_stream("198.51.100.99", owner)[1].status, 200)

    def test_one_account_cannot_take_the_kept_places_from_many_addresses(self):
        self.join("hostperson")
        owner = self.join("someowner")
        with mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2):
            answers = [self.open_stream(f"198.51.100.{n}", owner)[1].status for n in range(3)]
        self.assertEqual(answers, [200, 200, 429])

    def test_other_peoples_pages_never_keep_the_host_out(self):
        host, others = self.join("hostperson"), [self.join(f"owner{n}") for n in range(4)]
        with mock.patch.object(hub, "STREAMS_TOTAL", 8), mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2), \
                mock.patch.object(hub, "STREAMS_KEPT_FOR_THE_HOST", 2):
            answers = [self.open_stream(f"198.51.100.{n}", cookie)[1].status for n, cookie in enumerate(others * 3)]
            self.assertEqual(answers.count(200), 6)
            self.assertEqual([self.open_stream("198.51.100.0", host)[1].status for _ in range(3)], [200, 200, 429])

    def test_other_people_at_the_hosts_address_do_not_use_up_the_hosts_places(self):
        host = self.join("hostperson")
        with mock.patch.object(hub, "STREAMS_PER_ADDRESS", 2):
            self.assertEqual([self.open_stream()[1].status for _ in range(3)], [200, 200, 429])
            self.assertEqual(self.open_stream(cookie=host)[1].status, 200)

    def test_a_closed_stream_frees_its_place(self):
        with mock.patch.object(hub, "STREAMS_PER_ADDRESS", 1):
            conn, resp = self.open_stream()
            self.assertEqual(resp.status, 200)
            resp.close()
            conn.close()
            self.assertEqual(self.wait_until_streams_are(0), 0)
            self.assertEqual(self.open_stream()[1].status, 200)


if __name__ == "__main__":
    unittest.main()
