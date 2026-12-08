"""Offline tests for the login node guard. No cluster connection is made.

    .venv/Scripts/python -m unittest discover -s tests      (Windows)
    .venv/bin/python -m unittest discover -s tests          (macOS / Linux)
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


class Recorder(unittest.TestCase):
    """Replaces only the SSH boundary, recording what would be sent to the login node."""

    def setUp(self):
        self.sent: list[tuple[str, int]] = []
        self.result = (0, "ok", "")

        def fake_run(command, timeout=120):
            self.sent.append((command, timeout))
            return self.result

        for name, value in (("run", fake_run), ("resolve", lambda p: "/home/u")):
            patcher = mock.patch.object(server.conn, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class RefusedCommands(Recorder):
    REFUSED = [
        # Slurm clients: limits would carry into the job
        "sbatch job.sh",
        "srun --partition=cpu python x.py",
        "salloc -n 1",
        "cd proj && sbatch job.sh",
        "ls; srun hostname",
        "ls\nsbatch job.sh",
        "ls # list first\nsbatch job.sh",
        "# don't forget\nsbatch job.sh",
        "/usr/bin/sbatch job.sh",
        "nohup srun hostname &",
        "timeout 30 srun hostname",
        "nice -n 10 torchrun train.py",
        "OMP_NUM_THREADS=4 torchrun train.py",
        "for i in 1 2; do sbatch job$i.sh; done",
        "echo $(sbatch job.sh)",
        "bash -c 'cd p && sbatch job.sh'",
        'bash -lc "torchrun train.py"',
        "ls | xargs -n 1 sbatch",
        # training launchers
        "torchrun --nproc_per_node=2 train.py",
        "accelerate launch train.py",
        "deepspeed train.py",
        "mpirun -np 8 ./a.out",
        "mpiexec ./a.out",
        "python train.py --epochs 5",
        "python3 -u src/train_model.py",
        "python3.11 train.py",
        "~/envs/p/bin/python train.py",
        "python -m torch.distributed.run train.py",
        "module load python && python train.py",
        "jupyter notebook",
        "jupyter lab --no-browser",
        "jupyter nbconvert --to notebook --execute a.ipynb",
    ]

    ALLOWED = [
        "ls -la",
        "cat train.py",
        "grep -n torchrun job.sh",
        "git commit -m 'fix sbatch; srun flags'",
        'echo "srun python x.py" >> job.sh',
        "which sbatch",
        "command -v srun",
        "man sbatch",
        "sbatch --version",
        "srun --help",
        "torchrun --help",
        "ls # sbatch job.sh",
        "cat > job.sh <<'EOF'\n#!/bin/bash\nsrun python train.py\nEOF\nls",
        "cat <<-EOF > job.sh\n\ttorchrun train.py\n\tEOF",
        "python --version",
        "python -c 'import torch; print(torch.__version__)'",
        "python prep_labels.py --dry-run",
        "pip install -r requirements.txt",
        "jupyter kernelspec list",
        "squeue -u $USER",
        "vim train.py",
        "echo 'unbalanced",
    ]

    def test_heavy_commands_are_refused_before_reaching_the_cluster(self):
        for command in self.REFUSED:
            with self.subTest(command=command):
                self.sent.clear()
                out = server.hpc_run(command)
                self.assertTrue(out.startswith("ERROR:"), out)
                self.assertEqual(self.sent, [])

    def test_light_commands_are_sent(self):
        for command in self.ALLOWED:
            with self.subTest(command=command):
                self.sent.clear()
                out = server.hpc_run(command)
                self.assertFalse(out.startswith("ERROR:"), out)
                self.assertEqual(len(self.sent), 1)

    def test_refusal_names_the_tool_to_use_instead(self):
        for command in ("sbatch job.sh", "torchrun train.py"):
            with self.subTest(command=command):
                out = server.hpc_run(command)
                self.assertIn("hpc_submit_job", out)
        self.assertIn("hpc_srun", server.hpc_run("srun hostname"))


class Limits(Recorder):
    def test_command_is_sent_with_cpu_and_wall_clock_limits(self):
        server.hpc_run("ls", timeout_seconds=40)
        sent = self.sent[0][0]
        self.assertIn("ulimit -t 60", sent)
        self.assertIn("timeout --kill-after=5 40 ", sent)

    def test_wall_clock_is_capped_at_five_minutes(self):
        server.hpc_run("ls", timeout_seconds=100_000)
        self.assertIn("timeout --kill-after=5 300 ", self.sent[0][0])

    def test_zero_or_negative_timeout_does_not_disable_the_limit(self):
        # GNU timeout treats 0 as "no limit"
        for value in (0, -5):
            with self.subTest(value=value):
                self.sent.clear()
                server.hpc_run("ls", timeout_seconds=value)
                self.assertIn("timeout --kill-after=5 1 ", self.sent[0][0])

    def test_ssh_waits_longer_than_the_remote_limit(self):
        server.hpc_run("ls", timeout_seconds=40)
        self.assertGreater(self.sent[0][1], 45)

    def test_slurm_commands_are_blocked_inside_scripts_too(self):
        server.hpc_run("bash submit_all.sh")
        sent = self.sent[0][0]
        for name in ("sbatch", "srun", "salloc"):
            self.assertIn(name, sent)
        self.assertIn("export -f", sent)

    def test_time_limit_exit_is_explained(self):
        self.result = (124, "", "")
        self.assertIn("login node limit", server.hpc_run("sleep 999"))

    def test_cpu_limit_kill_is_explained(self):
        # -1 is what SSH reports when the command itself dies from a signal
        for code in (-1, 137, 152):
            with self.subTest(code=code):
                self.result = (code, "", "")
                self.assertIn("login node limit", server.hpc_run("./spin"))

    def test_ordinary_failure_is_not_blamed_on_the_limit(self):
        self.result = (2, "", "No such file")
        self.assertNotIn("login node limit", server.hpc_run("ls nope"))

    def test_compute_node_runs_are_not_limited(self):
        server.hpc_srun("python train.py")
        sent = self.sent[0][0]
        self.assertIn("srun ", sent)
        self.assertNotIn("ulimit", sent)


class ResourceValidation(Recorder):
    def test_srun_rejects_values_that_would_run_on_the_login_node(self):
        bad = [
            {"mem": "32G; python train.py"},
            {"mem": "32G $(hostname)"},
            {"mem": "32G\npython x.py"},
            {"mem": ""},
            {"time": "00:30:00 && python train.py"},
            {"time": "`hostname`"},
            {"time": "00:30:00\n"},
            {"cpus": "8; ls"},
            {"cpus": 0},
        ]
        for kwargs in bad:
            with self.subTest(**{k: repr(v) for k, v in kwargs.items()}):
                self.sent.clear()
                out = server.hpc_srun("hostname", **kwargs)
                self.assertTrue(out.startswith("ERROR:"), out)
                self.assertEqual(self.sent, [])

    def test_valid_slurm_values_are_accepted(self):
        for mem in ("32G", "32000", "500M", "1T", "16GB", "64g"):
            with self.subTest(mem=mem):
                self.assertIn(f"--mem={mem}", server.slurm_flags("cpu", 4, mem, "00:10:00"))
        for time in ("30", "30:00", "02:00:00", "1-0", "1-12:30", "2-00:00:00"):
            with self.subTest(time=time):
                self.assertIn(f"--time={time}", server.slurm_flags("cpu", 4, "1G", time))


if __name__ == "__main__":
    unittest.main()
