"""Offline tests: presets match the cluster's partitions, and hpc_srun leaves no job behind."""

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

CLUSTER_PARTITIONS = {"rtx", "h200"}  # `scontrol show partition -a`


class Presets(unittest.TestCase):
    def test_every_preset_uses_a_partition_that_exists(self):
        for name, preset in server.PRESETS.items():
            self.assertIn(preset["partition"], CLUSTER_PARTITIONS, name)

    def test_cpu_preset_asks_for_no_gpu(self):
        flags = server.slurm_flags("cpu", 4, "8G", "00:10:00")
        self.assertIn("--partition=rtx", flags)
        self.assertFalse([f for f in flags if "gres" in f or "gpu" in f])

    def test_guide_does_not_send_agents_to_a_missing_partition(self):
        guide = (ROOT / "hpc_guide.md").read_text(encoding="utf-8")
        used = set(re.findall(r"(?:--partition=|partition `)(\w+)", guide))
        self.assertLessEqual(used, CLUSTER_PARTITIONS)


class Srun(unittest.TestCase):
    def setUp(self):
        self.sent: list[str] = []
        self.srun_error: Exception | None = None
        self.scancel_result = (0, "", "")

        def run(command, timeout=120):
            self.sent.append(command)
            if "scancel" in command:
                if isinstance(self.scancel_result, Exception):
                    raise self.scancel_result
                return self.scancel_result
            if self.srun_error:
                raise self.srun_error
            return 0, "cn02", ""

        for name, value in (("run", run), ("resolve", lambda p: "/home/u")):
            patcher = mock.patch.object(server.conn, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def job_name(self, command):
        return re.search(r"--job-name=(\S+)", command).group(1)

    def test_each_run_gets_its_own_job_name(self):
        server.hpc_srun("hostname")
        server.hpc_srun("hostname")
        names = [self.job_name(c) for c in self.sent]
        self.assertNotEqual(*names)
        for name in names:
            self.assertRegex(name, r"^mcp-srun-[0-9a-f]+$")

    def test_finished_run_cancels_nothing(self):
        out = server.hpc_srun("hostname")
        self.assertIn("cn02", out)
        self.assertEqual(len(self.sent), 1)

    def test_timeout_or_lost_connection_cancels_that_job_only(self):
        for error in (TimeoutError(), ConnectionResetError("dropped")):
            with self.subTest(error=type(error).__name__):
                self.sent.clear()
                self.srun_error = error
                out = server.hpc_srun("sleep 999", timeout_seconds=5)
                name = self.job_name(self.sent[0])
                self.assertEqual(self.sent[1:], [f"scancel --user=$USER --name={name}"])
                self.assertTrue(out.startswith("ERROR:"), out)
                self.assertIn(f"Cancelled job {name}", out)

    def test_says_so_when_the_job_could_not_be_cancelled(self):
        self.srun_error = TimeoutError()
        for result in ((1, "", "slurmctld unreachable"), OSError("gone")):
            with self.subTest(result=str(result)):
                self.sent.clear()
                self.scancel_result = result
                out = server.hpc_srun("sleep 999")
                self.assertNotIn("Cancelled job", out)
                self.assertIn(self.job_name(self.sent[0]), out)
                self.assertIn("hpc_jobs", out)


if __name__ == "__main__":
    unittest.main()
