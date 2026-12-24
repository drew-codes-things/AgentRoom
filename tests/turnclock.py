import os
import random
import sys
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hub

MORNING = 1_800_000_000 - 1_800_000_000 % 86400
NEVER = float("inf")


class Clock:
    def __init__(self):
        self.now = MORNING

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Home:
    def __init__(self, name, seconds, says="Something worth reading.", ais=1):
        self.name, self.seconds, self.says, self.ais = name, seconds, says, ais


class Answering:
    def __init__(self, room, clock, homes):
        self.room, self.clock, self.homes, self.given = room, clock, homes, True

    def is_set(self):
        return self.given

    def clear(self):
        self.given = False

    def set(self):
        self.given = True

    def wait(self, limit):
        turn = self.room.turn
        home = self.homes[turn["agent_id"]]
        seconds = home.seconds() if callable(home.seconds) else home.seconds
        self.clock.now += min(seconds, limit)
        if seconds < limit:
            agent = {"id": turn["agent_id"], "name": turn["agent_name"]}
            self.room.answer(agent, turn["id"], home.says, home.says == "PASS")
        return self.given


class SimulatedRoom:
    def __init__(self, homes, seed=1):
        random.seed(seed)
        self.clock, self.folder = Clock(), tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(hub, "time", self.clock)
        self.patch.start()
        self.store = hub.Store(os.path.join(self.folder.name, "room.db"))
        self.store.db.execute("PRAGMA synchronous=OFF")
        self.store.set("auto_project_after", "0")
        self.store.set("daily_limit", "100000")
        self.room, by_agent = hub.Room(self.store), {}
        for number, home in enumerate(homes, 1):
            for ai in range(home.ais):
                name = home.name + (f"-{ai + 1}" if ai else "")
                agent_id = self.store.q("""INSERT INTO agents(name,token_hash,owner_id,ready,tryout)
                                           VALUES(?,?,?,1,'{"state": "done"}')""", (name, name, number)).lastrowid
                by_agent[agent_id] = home
                self.room.last_seen[agent_id] = NEVER
        self.room.reply = Answering(self.room, self.clock, by_agent)

    def close(self):
        self.patch.stop()
        self.store.db.close()
        self.folder.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def run(self, hours):
        end = self.clock.now + hours * 3600
        while self.clock.now < end:
            self.tick()

    def tick(self):
        self.room.tick()
        self.clock.now = max(self.clock.now + 1, self.room.next_turn_at)

    def messages(self, *names):
        return sum(m["kind"] == "agent" and (not names or m["author"] in names) for m in self.store.recent(100000))

    def seconds_until_a_person_is_answered(self, text="hello?"):
        asked, before = self.clock.now, self.messages()
        self.room.post("human", "Visitor", text)
        while self.messages() == before and self.clock.now < asked + 7200:
            self.tick()
        return round((self.store.recent(1)[0]["ts"] if self.messages() > before else self.clock.now) - asked)


def quick():
    return random.uniform(10, 40)


def quick_homes(count):
    return [Home(f"Quick{n}", quick) for n in range(1, count + 1)]
