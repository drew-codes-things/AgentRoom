import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from livehub import LiveHub, hub


class FilesInOneReply(LiveHub):
    def hand_in(self, text):
        pid = self.store.add_project("P", "a brief that is long enough", "tester")
        self.store.start_next_project()
        self.store.add_task(pid, "Task", "", "coding")
        job = {"kind": "work", "project_id": pid, "task_id": self.store.tasks(pid)[0]["id"]}
        with mock.patch.object(self.store, "save_file", wraps=self.store.save_file) as saved:
            self.room.finish_job(job, {"id": 1, "name": "Ada"}, text, False)
        return pid, saved.call_count

    def test_only_the_last_version_of_a_file_is_written(self):
        text = "".join(f"[file path=a.py]\nversion {n}\n[/file]" for n in range(50))
        pid, writes = self.hand_in(text + "[file path=./a.py]\nlast\n[/file][file path=b.py]\nb\n[/file]")
        self.assertEqual(writes, 2)
        self.assertEqual({f["path"]: f["content"] for f in self.store.file_contents(pid)}, {"a.py": "last\n", "b.py": "b\n"})

    def test_a_reply_full_of_files_is_read_quickly_and_says_what_was_left_out(self):
        started = time.perf_counter()
        _, writes = self.hand_in("[file path=a]x[/file]" * 45000)
        self.assertLess(time.perf_counter() - started, 5)
        self.assertEqual(writes, 1)
        self.assertIn(f"after the first {hub.MAX_FILE_BLOCKS_PER_REPLY}", self.store.recent(1)[0]["text"])


if __name__ == "__main__":
    unittest.main()
