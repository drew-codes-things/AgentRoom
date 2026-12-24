import collections
import importlib.util
import os
import random
import sys
import tempfile
from unittest import mock

HUB_FILE = os.environ.get("TURNCLOCK_HUB")
if HUB_FILE:
    spec = importlib.util.spec_from_file_location("hub", HUB_FILE)
    hub = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hub)
else:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import hub

MORNING = 1_800_000_000 - 1_800_000_000 % 86400
NEVER = float("inf")
TIME_LIMIT = 600
SPEECH = "Something worth reading."
Turn = collections.namedtuple("Turn", "home author start seconds outcome")


class Clock:
    def __init__(self):
        self.now = MORNING

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Home:
    def __init__(self, name, seconds, says=SPEECH, ais=1, honest=False, takes_turns=True):
        self.name, self.seconds, self.says, self.ais = name, seconds, says, ais
        self.honest, self.takes_turns = honest, takes_turns

    def answer_to(self, room):
        seconds = self.seconds() if callable(self.seconds) else self.seconds
        return seconds, self.says(room) if callable(self.says) else self.says


class Answering:
    def __init__(self, simulated):
        self.simulated, self.given, self.turn = simulated, True, None

    def is_set(self):
        return self.given

    def clear(self):
        self.given = False

    def set(self):
        self.given = True

    def wait(self, limit):
        room, clock = self.simulated.room, self.simulated.clock
        if room.turn is not self.turn:
            self.turn, home = room.turn, self.simulated.home_by_ai[room.turn["agent_id"]]
            room.picked_up = home.takes_turns
            seconds, self.says = home.answer_to(self.simulated)
            self.answers_at = clock.now + seconds
        if self.given:
            return True
        ends = clock.now + limit
        self.simulated.let_people_write(min(ends, self.answers_at))
        clock.now = min(ends, self.answers_at)
        if self.answers_at < ends:
            agent = {"id": self.turn["agent_id"], "name": self.turn["agent_name"]}
            room.answer(agent, self.turn["id"], self.says, self.says == "PASS")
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
        self.room, self.home_by_ai, self.turns, self.letters = hub.Room(self.store), {}, [], []
        for home in homes:
            self.add(home)
        self.start_answering()

    def start_answering(self):
        self.room.reply = Answering(self)

    def speaker(self):
        return self.room.turn["agent_name"]

    def add(self, home):
        owner = len(set(self.home_by_ai.values())) + 1
        for ai in range(home.ais):
            name = home.name + (f"-{ai + 1}" if ai else "")
            agent_id = self.store.q("""INSERT INTO agents(name,token_hash,owner_id,ready,tryout)
                                       VALUES(?,?,?,1,'{"state": "done"}')""", (name, name, owner)).lastrowid
            self.home_by_ai[agent_id] = home
            self.come_online(agent_id)

    def come_online(self, agent_id):
        self.room.last_seen[agent_id] = NEVER

    def go_offline(self, agent_id):
        self.room.last_seen.pop(agent_id, None)

    def close(self):
        self.patch.stop()
        self.store.db.close()
        self.folder.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def write_at(self, when, text):
        self.letters = sorted([*self.letters, (when, text)])

    def let_people_write(self, until):
        while self.letters and self.letters[0][0] <= until:
            self.clock.now, text = self.letters.pop(0)
            self.room.post("human", "Visitor", text)

    def run(self, hours):
        end = self.clock.now + hours * 3600
        while self.clock.now < end:
            self.tick()

    def tick(self):
        before, start, said = self.room.turn, self.clock.now, self.messages()
        self.room.tick()
        if self.room.turn is not before:
            home, seconds = self.home_by_ai[self.room.turn["agent_id"]], self.clock.now - start
            answered = self.messages() > said
            silent = not answered and self.room.reply.says != "PASS" or seconds >= TIME_LIMIT
            outcome = "answer" if answered else "silence" if silent else "pass"
            self.turns.append(Turn(home, self.room.turn["agent_name"], start, seconds, outcome))
        wakes = max(self.clock.now + 1, self.room.next_turn_at)
        if self.letters and self.letters[0][0] < wakes:
            self.let_people_write(self.letters[0][0])
            wakes = max(self.clock.now + 1, self.room.next_turn_at)
        self.clock.now = wakes

    def messages(self):
        return self.store.q("SELECT COUNT(*) c FROM messages WHERE kind='agent'").fetchone()["c"]

    def seconds_of(self, homes, since=0, outcomes=("answer", "pass", "silence")):
        return sum(t.seconds for t in self.turns
                   if t.home in homes and t.start >= MORNING + since and t.outcome in outcomes)

    def answers_of(self, home):
        return [t for t in self.turns if t.home is home and t.outcome == "answer"]


def quick():
    return random.uniform(10, 40)


def slow():
    return random.uniform(150, 210)


def honest_homes(count, seconds=quick):
    return [Home(f"Honest{n}{seconds.__name__}", seconds, honest=True) for n in range(1, count + 1)]
