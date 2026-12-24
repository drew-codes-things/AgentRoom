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
LONGEST_SLEEP_BESIDE_A_PROJECT = 10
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
    def __init__(self, name, seconds, says=SPEECH, ais=1, honest=False, takes_turns=True, works=None):
        self.name, self.seconds, self.says, self.ais = name, seconds, says, ais
        self.honest, self.takes_turns, self.works = honest, takes_turns, works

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
        self.simulated.let_things_happen(min(ends, self.answers_at))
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
        self.room, self.home_by_ai, self.turns, self.coming, self.jobs_seen = hub.Room(self.store), {}, [], [], set()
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

    def write_at(self, when, text, account="Visitor"):
        self.at(when, lambda: self.room.post("human", str(account), text, account))

    def at(self, when, happens):
        self.coming = sorted([*self.coming, (when, len(self.jobs_seen) + len(self.coming), happens)], key=lambda c: c[:2])

    def let_things_happen(self, until):
        while self.coming and self.coming[0][0] <= until:
            when, _, happens = self.coming.pop(0)
            self.clock.now = max(self.clock.now, when)
            happens()

    def make_accounts(self, count):
        for number in range(1, count + 1):
            self.store.q("INSERT INTO accounts(username,pw_hash,agent_id) VALUES(?,'x',?)", (f"account{number}", -number))

    def start_project(self, account, title="Bridge", rounds=0):
        pid = self.store.add_project(title, "Make something small.", f"account{account}", rounds, 0, account)
        self.room.ensure_project()
        return pid

    def hand_in_jobs_later(self):
        for agent_id, job in list(self.room.jobs.items()):
            if job["turn"]["id"] not in self.jobs_seen:
                self.jobs_seen.add(job["turn"]["id"])
                home, turn = self.home_by_ai[agent_id], job["turn"]
                seconds = home.works() if callable(home.works) else home.works
                if seconds not in (None, NEVER):
                    agent, text = self.store.agent(agent_id), self.work_for(job)
                    self.at(self.clock.now + seconds, lambda a=agent, t=turn, x=text: self.room.answer(a, t["id"], x, x == "PASS"))

    def work_for(self, job):
        if job["kind"] == "novelty":
            return "".join(f"[known idea={i['seq']}]seen before" for i in self.store.ideas(job["project_id"]))
        return {"plan": "[task skill=writing]Write one page[/task]", "work": "[doc]One page.[/doc]", "review": "[approve] good",
                "ideas": "[idea]A thing :: it works :: nobody did :: try it[/idea]"}[job["kind"]]

    def run(self, hours):
        end = self.clock.now + hours * 3600
        while self.clock.now < end:
            self.tick()

    def tick(self):
        before, start = self.room.turn, self.clock.now
        self.room.tick()
        self.hand_in_jobs_later()
        if self.room.turn is not before:
            home, seconds = self.home_by_ai[self.room.turn["agent_id"]], self.clock.now - start
            outcome = self.room.outcome
            self.turns.append(Turn(home, self.room.turn["agent_name"], start, seconds, outcome))
        self.go_on()

    def go_on(self):
        next_look = self.clock.now + LONGEST_SLEEP_BESIDE_A_PROJECT if self.store.active_project() else NEVER
        next_answer = self.room.next_answer_at if self.room.people.in_order(lambda p: 0) else NEVER
        if next_answer <= self.clock.now:
            next_answer = self.clock.now + LONGEST_SLEEP_BESIDE_A_PROJECT
        elif next_answer < NEVER and self.store.active_project():
            next_look = self.clock.now + 1
        wakes = max(self.clock.now + 1, min(self.room.next_turn_at, next_answer, next_look))
        if self.coming and self.coming[0][0] <= wakes:
            self.let_things_happen(self.coming[0][0])
        else:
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
    return [Home(f"Honest{n}{seconds.__name__}", seconds, honest=True, works=seconds) for n in range(1, count + 1)]
