"""Offline tests for hpc_job_logs and hpc_usage.

The log script is run for real in a local bash, with `scontrol` replaced by a stub.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def find_bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")  # Git's bash; the bash.exe in System32 starts WSL instead
    if git:
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").exists():
                return str(folder / "bin" / "bash.exe")
    return None


BASH = find_bash()


class Captured(unittest.TestCase):
    def setUp(self):
        self.sent: list[str] = []

        def run(command, timeout=120):
            self.sent.append(command)
            return 0, "", ""

        for name, value in (("run", run), ("resolve", lambda p: ".")):
            patcher = mock.patch.object(server.conn, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


@unittest.skipUnless(BASH, "needs bash")
class JobLogs(Captured):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "logs").mkdir()

    def logs(self, scontrol_out="", scontrol_err=""):
        server.hpc_job_logs("5")
        stub = "scontrol() { :; }\n"
        if scontrol_out:
            stub = f"scontrol() {{ printf '   StdErr=%s\\n   StdOut=%s\\n' '{scontrol_err}' '{scontrol_out}'; }}\n"
        return subprocess.run([BASH, "-c", stub + self.sent[-1]], cwd=self.dir, capture_output=True,
                              text=True, timeout=60)

    def write(self, name, text):
        (self.dir / "logs" / name).write_bytes(text.encode())

    def test_finished_job_found_in_the_logs_folder_succeeds(self):
        self.write("x-5.out", "hello out\n")
        self.write("x-5.err", "hello err\n")
        done = self.logs()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("hello out", done.stdout)
        self.assertIn("hello err", done.stdout)
        self.assertNotIn("No log files found", done.stdout)

    def test_paths_reported_by_slurm_succeed(self):
        self.write("a.out", "from scontrol\n")
        done = self.logs("logs/a.out", "logs/a.err")  # only one of the two exists
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("from scontrol", done.stdout)
        self.assertNotIn("No log files found", done.stdout)

    def test_no_logs_is_said_plainly_and_is_not_a_failure(self):
        for paths in ((), ("logs/not-yet.out", "logs/not-yet.err")):  # second: still pending
            with self.subTest(paths=paths):
                done = self.logs(*paths)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("No log files found", done.stdout)


class Usage(Captured):
    def test_gpu_hours_are_asked_for_and_labelled(self):
        server.hpc_usage()
        command = self.sent[0]
        # sreport counts only CPU hours unless told otherwise
        self.assertIn("-T gres/gpu,cpu", command)
        self.assertIn("TRESName", command)
        self.assertIn("gres/gpu = GPU hours", command)


if __name__ == "__main__":
    unittest.main()
