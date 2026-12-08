"""Offline tests: expensive jobs need the user's agreement, everyday jobs do not."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


class NoCluster(unittest.TestCase):
    def setUp(self):
        self.sent: list[str] = []
        self.written: list[str] = []
        test = self

        class SFTP:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def open(self, path, mode):
                class F:
                    def __enter__(self):
                        return self

                    def __exit__(self, *exc):
                        return False

                    def write(self, text):
                        test.written.append(text)

                return F()

        def run(command, timeout=120):
            self.sent.append(command)
            return 0, "ok", ""

        for name, value in (("run", run), ("sftp", SFTP), ("resolve", lambda p: "/home/u")):
            patcher = mock.patch.object(server.conn, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def assertRefused(self, out):
        self.assertTrue(out.startswith("ERROR:"), out)
        self.assertIn("confirmed_by_user", out)
        self.assertEqual((self.sent, self.written), ([], []))


class Times(unittest.TestCase):
    def test_every_slurm_time_format(self):
        for text, seconds in (("30", 1800), ("30:15", 1815), ("02:00:00", 7200), ("1-0", 86400),
                              ("1-12:30", 131400), ("2-00:00:01", 172801)):
            with self.subTest(text=text):
                self.assertEqual(server.slurm_seconds(text), seconds)


class Interactive(NoCluster):
    def test_h200_needs_agreement(self):
        for preset in ("h200", "h200x2"):
            with self.subTest(preset=preset):
                self.assertRefused(server.hpc_srun("hostname", preset=preset))

    def test_long_run_needs_agreement(self):
        self.assertRefused(server.hpc_srun("hostname", time="1-00:00:01"))

    def test_agreed_run_goes_ahead(self):
        server.hpc_srun("hostname", preset="h200", confirmed_by_user=True)
        self.assertIn("--partition=h200", self.sent[0])

    def test_everyday_runs_need_nothing(self):
        for kwargs in ({}, {"preset": "rtx48", "time": "24:00:00"}, {"preset": "cpu", "time": "1-0"}):
            with self.subTest(**kwargs):
                self.sent.clear()
                self.assertFalse(server.hpc_srun("hostname", **kwargs).startswith("ERROR"))
                self.assertEqual(len(self.sent), 1)


class Batch(NoCluster):
    def test_expensive_presets_and_times_need_agreement(self):
        for kwargs in ({"preset": "h200"}, {"time": "3-00:00:00"},
                       {"job_name": "x\n#SBATCH --partition=h200"}):
            with self.subTest(kwargs=kwargs):
                self.assertRefused(server.hpc_submit_job(command="python a.py", **kwargs))

    def test_hand_written_scripts_are_checked(self):
        for line in ("#SBATCH --partition=h200", "#SBATCH -p h200", "#SBATCH -ph200",
                     "#SBATCH --partition rtx,h200", "#SBATCH --gres=gpu:h200:2", "#SBATCH -G h200:1",
                     "#SBATCH --time=2-00:00:00", "#SBATCH -t 4000", "#SBATCH --time UNLIMITED",
                     "#SBATCH --cpus-per-task=4 --partition=h200"):
            with self.subTest(line=line):
                self.assertRefused(server.hpc_submit_job(script=f"#!/bin/bash\n{line}\nhostname\n"))

    def test_ordinary_script_is_submitted(self):
        script = ("#!/bin/bash\n#SBATCH --job-name=h200-comparison\n#SBATCH -o logs/h200-%j.out\n"
                  "#SBATCH --partition=rtx\n#SBATCH --time=08:00:00\n# was on h200 before\nhostname\n")
        out = server.hpc_submit_job(script=script)
        self.assertFalse(out.startswith("ERROR"), out)
        self.assertEqual(self.written, [script])

    def test_agreed_job_is_submitted(self):
        server.hpc_submit_job(command="python a.py", preset="h200x2", confirmed_by_user=True)
        self.assertIn("--partition=h200", self.written[0])


if __name__ == "__main__":
    unittest.main()
