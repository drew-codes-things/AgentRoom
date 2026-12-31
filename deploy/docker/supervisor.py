#!/usr/bin/env python3
import collections, gzip, hashlib, http.client, json, os, re, shutil, signal, socket, sqlite3, subprocess, sys, tarfile, threading
import time, urllib.error, urllib.parse, urllib.request, zlib
from email.utils import parsedate_to_datetime

REPO = os.environ.get("AGENT_ROOM_REPO") or "drew-codes-things/AgentRoom"
BRANCH = "main"
WORKFLOW = "tests.yml"
UPDATES = (os.environ.get("AGENT_ROOM_UPDATES") or "on").strip().lower()
PINNED = (os.environ.get("AGENT_ROOM_VERSION") or "").strip().lower()
STATE = os.environ.get("AGENT_ROOM_STATE", "/var/lib/agent-room")
CODE = os.environ.get("AGENT_ROOM_CODE", "/var/lib/agent-room-code")
HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "room")
API = "https://api.github.com"
DOWNLOADS = "https://codeload.github.com"
HOST = "0.0.0.0"
PORT = 8790

IMAGE = "image"
DATABASES = ("room.db", "city.db")
KEPT_FILES = ("LICENSE", "AUTHORS")
FIRST_KEYS = "first-keys.txt"
COMMIT = re.compile(r"[0-9a-f]{40}")
MB = 1024 * 1024
MAX_ANSWER = 4 * MB
MAX_DOWNLOAD = 50 * MB
MAX_UNPACKED = 200 * MB
MAX_FILES = 5000
SPARE_ROOM = 50 * MB
CHUNK = 64 * 1024

FIRST_CHECK_SECONDS = 30
CHECK_SECONDS = 300
LONGEST_WAIT_SECONDS = 3600
REQUEST_SECONDS = 20
DOWNLOAD_SECONDS = 600
START_SECONDS = 60
STOP_SECONDS = 15
QUIET_POLL_SECONDS = 5
MOST_PATIENCE_SECONDS = 2 * 3600
FALL_WINDOW_SECONDS = 600
FALLS_BEFORE_GOING_BACK = 3
LONGEST_RESTART_SECONDS = 60
LONGEST_SILENCE_PAUSE_SECONDS = 1800
SILENCE_PAUSE_GROWTH = 4
LOOK_SECONDS = 10
LOOK_LIMIT_SECONDS = 5
MISSES_BEFORE_RESTART = 8
MISSES_BEFORE_THE_FIRST_ANSWER = 60
FRESH_SECONDS = 1800
ANSWERS_THAT_PROVE_A_VERSION = 24 * 3600 // LOOK_SECONDS
ANSWERS_BETWEEN_NOTES = 3600 // LOOK_SECONDS
INTERRUPTIONS_BEFORE_GIVING_UP = 2
MOST_BAD_REMEMBERED = 20


LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Trouble(Exception):
    def __init__(self, message, wait=0):
        super().__init__(message)
        self.wait = wait


class Refused(Exception):
    pass


class Stopping(Exception):
    pass


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "supervisor:", message, flush=True)


def short(version):
    if version["commit"]:
        return version["commit"][:7]
    return "the version in the image" if version["code"] == IMAGE else version["code"][:7]


def runtime_files(folder):
    found = [name for name in os.listdir(folder) if name.endswith(".py")]
    for base, _, names in os.walk(os.path.join(folder, "static")):
        found += [os.path.relpath(os.path.join(base, name), folder) for name in names]
    return sorted(found)


def digest(folder):
    total = hashlib.sha256()
    for name in runtime_files(folder):
        with open(os.path.join(folder, name), "rb") as f:
            total.update(f"{name}\0{hashlib.sha256(f.read()).hexdigest()}\n".encode())
    return total.hexdigest()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def answers(port, path="/healthz"):
    try:
        with LOCAL.open(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
            return r.status == 200
    except (OSError, http.client.HTTPException):
        return False


def is_alive(port):
    try:
        with LOCAL.open(f"http://127.0.0.1:{port}/healthz", timeout=LOOK_LIMIT_SECONDS):
            return True
    except urllib.error.HTTPError as e:
        e.close()
        return True
    except (OSError, http.client.HTTPException):
        return False


def seconds_until_allowed(headers):
    if (headers.get("Retry-After") or "").isdigit():
        return int(headers["Retry-After"])
    try:
        return int(headers["X-RateLimit-Reset"]) - parsedate_to_datetime(headers["Date"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return LONGEST_WAIT_SECONDS


def address_of(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.netloc


class OnlyWithinGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if address_of(newurl) not in (address_of(API), address_of(DOWNLOADS)):
            fp.close()
            raise Trouble(f"GitHub sent us to another address ({'://'.join(address_of(newurl))})")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHub:
    def __init__(self):
        self.remembered = {}
        self.opener = urllib.request.build_opener(OnlyWithinGitHub)

    def open(self, url, headers=None):
        request = urllib.request.Request(url, headers={"User-Agent": "agent-room-autoupdate", **(headers or {})})
        return self.opener.open(request, timeout=REQUEST_SECONDS)

    def ask(self, path, accept):
        etag, body = self.remembered.get(path, ("", b""))
        try:
            with self.open(API + path, {"Accept": accept, **({"If-None-Match": etag} if etag else {})}) as r:
                body = r.read(MAX_ANSWER + 1)
                if len(body) > MAX_ANSWER:
                    raise Trouble("GitHub's answer is too long")
                self.remembered = {k: v for k, v in self.remembered.items() if k.split("?")[0] != path.split("?")[0]}
                self.remembered[path] = (r.headers.get("ETag") or "", body)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 304 and etag:
                return body
            if e.code in (403, 429):
                raise Trouble("GitHub allows no more questions for now", seconds_until_allowed(e.headers)) from e
            raise Trouble(f"GitHub answered {e.code}") from e
        except (OSError, http.client.HTTPException) as e:
            raise Trouble(f"GitHub can't be reached ({e})") from e
        return body

    def newest_commit(self):
        sha = self.ask(f"/repos/{REPO}/commits/{BRANCH}", "application/vnd.github.sha").decode("ascii", "replace").strip()
        if not COMMIT.fullmatch(sha):
            raise Trouble("GitHub's answer names no commit")
        return sha

    def tests_of(self, sha):
        query = urllib.parse.urlencode({"head_sha": sha, "branch": BRANCH, "per_page": 50})
        try:
            runs = json.loads(self.ask(f"/repos/{REPO}/actions/workflows/{WORKFLOW}/runs?{query}", "application/vnd.github+json"))
            runs = [r for r in runs["workflow_runs"] if r["head_sha"] == sha and r["head_branch"] == BRANCH
                    and r["event"] in ("push", "workflow_dispatch")]
            newest = max(runs, key=lambda r: r["id"], default=None)
            if not newest:
                return "unknown"
            return str(newest["conclusion"] if newest["status"] == "completed" else newest["status"])
        except (ValueError, KeyError, TypeError) as e:
            raise Trouble("GitHub's answer about the tests can't be read") from e

    def download(self, sha, target, is_stopping):
        deadline, size = time.monotonic() + DOWNLOAD_SECONDS, 0
        try:
            with self.open(f"{DOWNLOADS}/{REPO}/tar.gz/{sha}") as r, open(target, "wb") as f:
                promised = r.headers.get("Content-Length")
                while chunk := r.read(CHUNK):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD:
                        raise Refused("the download is too big")
                    if time.monotonic() > deadline:
                        raise Trouble("the download takes too long")
                    if is_stopping():
                        raise Stopping
                    f.write(chunk)
        except urllib.error.HTTPError as e:
            e.close()
            raise Trouble(f"the download was answered with {e.code}") from e
        except (OSError, http.client.HTTPException) as e:
            raise Trouble(f"the download broke off ({e})") from e
        if promised and promised.isdigit() and int(promised) != size:
            raise Trouble("the download broke off")


def expand(archive, target):
    size = 0
    try:
        with gzip.open(archive) as packed, open(target, "wb") as f:
            while chunk := packed.read(CHUNK):
                size += len(chunk)
                if size > MAX_UNPACKED:
                    raise Refused("the unpacked version is too big")
                f.write(chunk)
    except (OSError, EOFError, zlib.error) as e:
        raise Trouble(f"the download is damaged ({e})") from e
    if not size:
        raise Trouble("the download is empty")


def checked_members(tar):
    members, size = [], 0
    for member in tar:
        parts = member.name.split("/")
        if not (member.isreg() or member.isdir()):
            raise Refused(f"the archive holds a link or special file: {member.name!r}")
        if len(parts) == 1 and not member.isdir():
            raise Refused("the archive is not one folder")
        if member.name.startswith("/") or "\\" in member.name or "\0" in member.name or {"", ".", ".."} & set(parts):
            raise Refused(f"the archive holds a path that leads outside: {member.name!r}")
        size += member.size
        members.append((member, parts))
        if len(members) > MAX_FILES or size > MAX_UNPACKED:
            raise Refused("the archive holds too much")
    if len({parts[0] for _, parts in members}) != 1:
        raise Refused("the archive is not one folder")
    return members


def is_wanted(parts):
    return parts[0] == "static" or (len(parts) == 1 and (parts[0].endswith(".py") or parts[0] in KEPT_FILES))


def unpack(archive, folder):
    plain = archive + ".tar"
    try:
        expand(archive, plain)
        with tarfile.open(plain, "r:") as tar:
            for member, parts in checked_members(tar):
                if member.isreg() and is_wanted(parts[1:]):
                    place = os.path.join(folder, *parts[1:])
                    os.makedirs(os.path.dirname(place), exist_ok=True)
                    with tar.extractfile(member) as source, open(place, "xb") as f:
                        shutil.copyfileobj(source, f)
    except (tarfile.TarError, ValueError, FileExistsError, NotADirectoryError, IsADirectoryError) as e:
        raise Refused(f"the archive can't be read ({e})") from e
    except OSError as e:
        raise Trouble(f"the version can't be written ({e})") from e
    finally:
        if os.path.exists(plain):
            os.unlink(plain)


def check_python(folder):
    names = [name for name in os.listdir(folder) if name.endswith(".py")]
    if "hub.py" not in names:
        raise Refused("there is no hub.py in it")
    for name in names:
        with open(os.path.join(folder, name), "rb") as f:
            source = f.read()
        try:
            compile(source, name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as e:
            raise Refused(f"{name} is not valid Python ({e})") from e


def copy_databases(source, target):
    shutil.rmtree(target, ignore_errors=True)
    os.makedirs(target)
    for name in DATABASES:
        if not os.path.exists(os.path.join(source, name)):
            continue
        try:
            old = sqlite3.connect(os.path.join(source, name), timeout=30)
            new = sqlite3.connect(os.path.join(target, name))
            try:
                old.backup(new)
            finally:
                new.close()
                old.close()
        except sqlite3.Error as e:
            shutil.rmtree(target, ignore_errors=True)
            raise Trouble(f"{name} can't be copied ({e})") from e


def put_databases_back(copies):
    for name in DATABASES:
        copy = os.path.join(copies, name)
        if os.path.exists(copy):
            for ending in ("-wal", "-shm"):
                with_ending = os.path.join(STATE, name + ending)
                if os.path.exists(with_ending):
                    os.unlink(with_ending)
            os.replace(copy, os.path.join(STATE, name))


def databases_size():
    paths = [os.path.join(STATE, name + ending) for name in DATABASES for ending in ("", "-wal")]
    return sum(os.path.getsize(p) for p in paths if os.path.exists(p))


def need_space(folder, size):
    free = shutil.disk_usage(folder).free
    if free < size + SPARE_ROOM:
        raise Trouble(f"the disk is too full ({free // MB} MB free)")


def write_safely(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


class Record:
    def __init__(self):
        self.path = os.path.join(CODE, "record.json")
        self.now = self.before = self.trying = self.shipped = self.proving = None
        self.writing = threading.Lock()
        self.bad = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            self.now, self.before, self.trying = saved["now"], saved["before"], saved["trying"]
            self.shipped, self.bad, self.proving = saved["shipped"], saved["bad"], saved.get("proving")
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log(f"the notes about versions can't be read ({e}): starting with the version in the image")

    def save(self):
        with self.writing:
            self.bad = dict(list(self.bad.items())[-MOST_BAD_REMEMBERED:])
            values = {name: getattr(self, name) for name in ("now", "before", "trying", "shipped", "bad", "proving")}
            write_safely(self.path + ".new", json.dumps(values, indent=1))
            os.replace(self.path + ".new", self.path)

    def start_proving(self):
        self.proving = {"falls": 0, "answers": 0}


def folder_of(version):
    return SHIPPED if version["code"] == IMAGE else os.path.join(CODE, "versions", version["code"])


def is_whole(version):
    try:
        return bool(version) and digest(folder_of(version)) == version["digest"]
    except OSError:
        return False


def start_hub(folder, state, host, port):
    return subprocess.Popen([sys.executable, os.path.join(folder, "hub.py"), "serve", "--host", host, "--port", str(port)],
                            env={**os.environ, "AGENT_ROOM_STATE": state, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                            stdin=subprocess.DEVNULL)


def stop_hub(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Supervisor:
    def __init__(self):
        self.stopping = threading.Event()
        self.switching = threading.RLock()
        self.github = GitHub()
        self.room = None
        self.falls = collections.deque()
        self.restart_at = 0
        self.look_at = 0
        self.misses, self.has_answered = 0, False
        self.silences = 0
        self.updated_at = None
        self.interrupted = None
        self.last_message = ""
        self.copies = os.path.join(STATE, "before-update")
        self.trial = os.path.join(STATE, "trial")
        self.can_update = self.prepare_code_folder()
        self.record = Record()

    def prepare_code_folder(self):
        try:
            for name in ("versions", "tmp"):
                os.makedirs(os.path.join(CODE, name), exist_ok=True)
            for name in os.listdir(os.path.join(CODE, "tmp")):
                self.remove(os.path.join(CODE, "tmp", name))
            os.environ["TMPDIR"] = os.path.join(CODE, "tmp")
            return os.access(CODE, os.W_OK | os.X_OK)
        except OSError as e:
            log(f"{CODE} can't be written ({e}): the room runs without updates")
            return False

    @staticmethod
    def remove(path):
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.unlink(path)

    def say_once(self, message):
        if message != self.last_message:
            log(message)
        self.last_message = message

    def comes_up(self, process, port, paths=("/healthz",)):
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline and process.poll() is None:
            if self.stopping.is_set():
                raise Stopping
            if all(answers(port, path) for path in paths) and process.poll() is None:
                return True
            time.sleep(0.2)
        return False

    def works_on_a_copy(self, version):
        need_space(STATE, 2 * databases_size())
        log(f"trying {short(version)} on a copy of the databases")
        process = None
        try:
            copy_databases(STATE, self.trial)
            port = free_port()
            process = start_hub(folder_of(version), self.trial, "127.0.0.1", port)
            return self.comes_up(process, port, ("/healthz", "/", "/room"))
        finally:
            stop_hub(process)
            shutil.rmtree(self.trial, ignore_errors=True)

    def choose_version(self):
        record, shipped = self.record, {"code": IMAGE, "commit": None, "digest": digest(SHIPPED)}
        if record.trying:
            self.undo_interrupted_update()
        if record.now and not is_whole(record.now):
            log(f"the files of {short(record.now)} are damaged")
            record.now = record.before if is_whole(record.before) else None
            record.before = None
        if not record.now:
            record.now = shipped
        elif record.shipped != shipped["digest"] and record.now["digest"] != shipped["digest"]:
            self.take_rebuilt_image(shipped)
        record.shipped = shipped["digest"]
        self.save_if_possible()

    def take_rebuilt_image(self, shipped):
        try:
            if not self.works_on_a_copy(shipped):
                return log(f"the image is new, but its version does not start on this room: staying on {short(self.record.now)}")
        except (Trouble, OSError) as e:
            return log(f"the image is new, but its version could not be tried: {e}. Staying on {short(self.record.now)}")
        log("the image is new: using the version in it")
        self.record.before, self.record.now = self.record.now if self.record.now["code"] != IMAGE else None, shipped
        self.record.start_proving()

    def undo_interrupted_update(self):
        trying, self.record.trying = self.record.trying, None
        log(f"the update to {trying['commit'][:7]} was interrupted: going back to the version and the databases from before it")
        put_databases_back(self.copies)
        if trying["times"] >= INTERRUPTIONS_BEFORE_GIVING_UP:
            self.record.bad[trying["commit"]] = "it was interrupted every time"
        else:
            self.interrupted = trying

    def save_if_possible(self):
        if self.can_update:
            try:
                self.record.save()
            except OSError as e:
                log(f"the notes about versions can't be written ({e})")

    def make_first_keys(self):
        with sqlite3.connect(os.path.join(STATE, "room.db")) as db:
            has_settings = db.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone()
            is_ready = has_settings and db.execute("SELECT v FROM settings WHERE k='admin_key_hash' AND v<>''").fetchone()
        db.close()
        place = os.path.join(STATE, FIRST_KEYS)
        unfinished = place + ".new"
        if is_ready and not os.path.exists(unfinished):
            return
        write_safely(unfinished, "")
        command = ["rotate-keys", "both"] if is_ready else ["init"]
        made = subprocess.run([sys.executable, os.path.join(folder_of(self.record.now), "hub.py"), *command],
                              env={**os.environ, "AGENT_ROOM_STATE": STATE}, capture_output=True, text=True)
        if made.returncode:
            raise SystemExit(f"the new room can't be set up: {made.stderr.strip()[-500:]}")
        write_safely(unfinished, made.stdout)
        os.replace(unfinished, place)
        log(f"this is a new room. Its keys are in {place}: read them, keep them safe and delete the file")

    def start(self):
        self.room = start_hub(folder_of(self.record.now), STATE, HOST, PORT)
        self.look_from_now_on(has_answered=False)

    def look_from_now_on(self, has_answered):
        self.misses, self.has_answered = 0, has_answered
        self.look_at = time.monotonic() + LOOK_SECONDS

    def watch(self):
        if not self.switching.acquire(blocking=False):
            return
        try:
            if self.room and self.room.poll() is not None:
                self.note_fall(f"stopped by itself (code {self.room.returncode})")
            elif not self.room and time.monotonic() >= self.restart_at:
                self.start()
            elif self.room and time.monotonic() >= self.look_at:
                self.look()
        finally:
            self.switching.release()

    def look(self):
        is_up = is_alive(PORT)
        self.look_at = time.monotonic() + LOOK_SECONDS
        if is_up:
            self.misses, self.has_answered, self.silences = 0, True, 0
            return self.note_answer()
        self.misses += 1
        if self.misses < (MISSES_BEFORE_RESTART if self.has_answered else MISSES_BEFORE_THE_FIRST_ANSWER):
            return
        self.room.kill()
        self.room.wait()
        is_fresh = self.updated_at is not None and time.monotonic() - self.updated_at < FRESH_SECONDS
        self.silences += 1
        if self.silences == 2:
            log(f"the room runs but does not answer on port {PORT}, and restarting does not help: from now on the pauses grow, "
                f"up to {LONGEST_SILENCE_PAUSE_SECONDS // 60} minutes, until it answers")
        self.note_fall(f"gave no answer {self.misses} times in a row and was stopped", is_enough=is_fresh,
                       shortest_wait=min(LONGEST_SILENCE_PAUSE_SECONDS, SILENCE_PAUSE_GROWTH ** (self.silences - 1)))

    def note_answer(self):
        proving = self.record.proving
        if not proving:
            return
        proving["answers"] += 1
        if proving["answers"] >= ANSWERS_THAT_PROVE_A_VERSION:
            self.record.proving = None
        if proving["answers"] % ANSWERS_BETWEEN_NOTES == 0 or not self.record.proving:
            self.save_if_possible()

    def note_fall(self, what, is_enough=False, shortest_wait=0):
        now, proving = time.monotonic(), self.record.proving
        self.falls.append(now)
        while now - self.falls[0] > FALL_WINDOW_SECONDS:
            self.falls.popleft()
        wait = max(shortest_wait, min(LONGEST_RESTART_SECONDS, 2 ** (len(self.falls) - 1)))
        log(f"the room {what}: starting it again in {wait} s")
        self.room, self.restart_at = None, now + wait
        falls = len(self.falls)
        if proving:
            proving["falls"], proving["answers"] = proving["falls"] + 1, 0
            falls = max(falls, proving["falls"])
            self.save_if_possible()
        if self.record.before and (is_enough or falls >= FALLS_BEFORE_GOING_BACK):
            self.go_back_after_falls()

    def go_back_after_falls(self):
        record, fallen = self.record, self.record.now
        try:
            if not is_whole(record.before) or not self.works_on_a_copy(record.before):
                return log(f"{short(fallen)} keeps stopping, and {short(record.before)} does not start on the databases as they are "
                           "now: trying on with the same version. The databases are left alone")
        except (Trouble, OSError) as e:
            return log(f"{short(fallen)} keeps stopping, but the version before could not be tried: {e}")
        log(f"{short(fallen)} keeps stopping: going back to {short(record.before)}. The databases stay as they are, so nothing is lost")
        if fallen["commit"]:
            record.bad[fallen["commit"]] = "it kept stopping"
        record.now, record.before, record.proving = record.before, None, None
        self.save_if_possible()
        self.falls.clear()
        self.silences, self.restart_at, self.updated_at = 0, 0, None

    def is_project_being_written(self):
        try:
            with LOCAL.open(f"http://127.0.0.1:{PORT}/api/public", timeout=5) as r:
                return any(a["doing"] not in ("", "talking") for a in json.load(r)["agents"])
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            return False

    def wait_for_a_quiet_moment(self):
        deadline = time.monotonic() + MOST_PATIENCE_SECONDS
        while self.is_project_being_written() and time.monotonic() < deadline:
            self.say_once("a new version is ready: waiting until the AIs have finished the job they are at")
            if self.stopping.wait(QUIET_POLL_SECONDS):
                raise Stopping

    def check(self):
        record = self.record
        sha = PINNED or self.github.newest_commit()
        if sha == record.now["commit"]:
            return
        if sha in record.bad:
            return self.say_once(f"{sha[:7]} is not used: {record.bad[sha]}. Staying on {short(record.now)}")
        if not PINNED:
            result = self.github.tests_of(sha)
            if result != "success":
                return self.say_once(f"{sha[:7]} is new, but its tests are not green ({result}): staying on {short(record.now)}")
        try:
            self.update(sha)
        except Refused as e:
            record.bad[sha] = str(e)
            self.save_if_possible()
            self.forget_old_versions()
            log(f"{sha[:7]} is not used: {e}. Staying on {short(record.now)}")

    def update(self, sha):
        log(f"{sha[:7]} is new{'' if PINNED else ' and its tests are green'}: getting it")
        version = self.fetch(sha)
        if version["digest"] == self.record.now["digest"]:
            self.record.now = {**self.record.now, "commit": sha}
            self.record.save()
            return log(f"{sha[:7]} changes nothing in the room itself: no restart needed")
        if not self.works_on_a_copy(version):
            raise Refused("it does not start on a copy of this room")
        self.wait_for_a_quiet_moment()
        result = "success" if PINNED else self.github.tests_of(sha)
        if result != "success":
            return log(f"the tests of {sha[:7]} are no longer green ({result}): staying on {short(self.record.now)}")
        self.switch(version)

    def fetch(self, sha):
        need_space(CODE, 2 * MAX_DOWNLOAD)
        archive, fresh = os.path.join(CODE, "tmp", "archive"), os.path.join(CODE, "tmp", "fresh")
        shutil.rmtree(fresh, ignore_errors=True)
        try:
            self.github.download(sha, archive, self.stopping.is_set)
            os.makedirs(fresh)
            unpack(archive, fresh)
            check_python(fresh)
            version = {"code": sha, "commit": sha, "digest": digest(fresh)}
            if version["digest"] != self.record.now["digest"]:
                shutil.rmtree(folder_of(version), ignore_errors=True)
                os.replace(fresh, folder_of(version))
            return version
        finally:
            shutil.rmtree(fresh, ignore_errors=True)
            if os.path.exists(archive):
                os.unlink(archive)

    def switch(self, version):
        record, sha = self.record, version["commit"]
        times = self.interrupted["times"] if self.interrupted and self.interrupted["commit"] == sha else 0
        with self.switching:
            began = time.monotonic()
            stop_hub(self.room)
            try:
                need_space(STATE, databases_size())
                copy_databases(STATE, self.copies)
                record.trying = {"commit": sha, "times": times + 1}
                record.save()
            except (Trouble, OSError) as e:
                record.trying = None
                self.start()
                raise Trouble(f"the update was not started: {e}") from e
            self.room = start_hub(folder_of(version), STATE, HOST, PORT)
            if not self.comes_up(self.room, PORT):
                self.take_back(sha, "it did not answer after the update")
            elif not self.accept(version):
                self.take_back(sha, "the disk would not keep the note about it")
            else:
                log(f"now on {sha[:7]}. The room was away for {time.monotonic() - began:.1f} s")
        self.forget_old_versions()

    def accept(self, version):
        record, was = self.record, (self.record.now, self.record.before, self.record.proving)
        record.before, record.now, record.trying = record.now, version, None
        record.start_proving()
        try:
            record.save()
        except OSError as e:
            log(f"the notes about versions can't be written ({e})")
            record.now, record.before, record.proving = was
            return False
        self.falls.clear()
        self.silences, self.updated_at = 0, time.monotonic()
        self.look_from_now_on(has_answered=True)
        return True

    def take_back(self, sha, reason):
        stop_hub(self.room)
        put_databases_back(self.copies)
        self.record.trying = None
        self.record.bad[sha] = reason
        self.save_if_possible()
        self.start()
        log(f"{sha[:7]} is not used: {reason}. Back on {short(self.record.now)}, with the databases as they were just before the update")

    def forget_old_versions(self):
        kept = {v["code"] for v in (self.record.now, self.record.before) if v}
        for name in os.listdir(os.path.join(CODE, "versions")):
            if name not in kept:
                self.remove(os.path.join(CODE, "versions", name))

    def keep_up_to_date(self):
        wait, troubles = FIRST_CHECK_SECONDS, 0
        while not self.stopping.wait(wait):
            wait = CHECK_SECONDS
            try:
                self.check()
                troubles = 0
            except Stopping:
                return
            except Exception as e:
                troubles += 1
                asked_to_wait = getattr(e, "wait", 0)
                wait = min(LONGEST_WAIT_SECONDS, max(asked_to_wait, CHECK_SECONDS * 2 ** min(troubles - 1, 10)))
                self.say_once(f"no update for now: {str(e) if isinstance(e, Trouble) else repr(e)}. The room stays on {short(self.record.now)}")

    def are_updates_on(self):
        if UPDATES in ("off", "0", "no", "false"):
            log("updates are switched off")
        elif UPDATES not in ("on", "1", "yes", "true"):
            log(f"AGENT_ROOM_UPDATES={UPDATES!r} is neither on nor off: no updates")
        elif PINNED and not COMMIT.fullmatch(PINNED):
            log("AGENT_ROOM_VERSION must be a whole commit number (40 characters): no updates")
        elif not re.fullmatch(r"[\w.-]+/[\w.-]+", REPO):
            log("AGENT_ROOM_REPO must look like owner/name: no updates")
        elif self.can_update:
            log(f"the room is kept on {PINNED[:7]}" if PINNED else f"new versions come from {REPO}, once their tests are green")
            return True
        return False

    def run(self):
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, lambda *_: self.stopping.set())
        shutil.rmtree(self.trial, ignore_errors=True)
        updater = threading.Thread(target=self.keep_up_to_date, daemon=True)
        try:
            self.choose_version()
            self.make_first_keys()
            log(f"starting {short(self.record.now)}")
            self.start()
            if self.are_updates_on():
                updater.start()
            while not self.stopping.wait(0.5):
                self.watch()
        except Stopping:
            pass
        finally:
            self.stopping.set()
            if updater.is_alive():
                updater.join(STOP_SECONDS)
            stop_hub(self.room)
        log("stopped")


def check_state_folder():
    paths = [STATE] + [os.path.join(STATE, name) for name in DATABASES if os.path.exists(os.path.join(STATE, name))]
    for path in paths:
        if not os.access(path, os.W_OK):
            owner = os.stat(path) if os.path.exists(path) else None
            hint = f"it belongs to {owner.st_uid}:{owner.st_gid}. Set AGENT_ROOM_UID={owner.st_uid} and AGENT_ROOM_GID={owner.st_gid}, " \
                   "and build the image again" if owner and owner.st_uid else "give it to that user"
            raise SystemExit(f"{path} can't be written by user {os.getuid()}: {hint}")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "health":
        sys.exit(0 if answers(PORT) else 1)
    os.umask(0o077)
    if command == "hub":
        record = Record()
        folder = folder_of(record.now) if is_whole(record.now) else SHIPPED
        os.execv(sys.executable, [sys.executable, os.path.join(folder, "hub.py"), *sys.argv[2:]])
    check_state_folder()
    Supervisor().run()


if __name__ == "__main__":
    main()
