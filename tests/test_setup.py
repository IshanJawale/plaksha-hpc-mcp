"""Offline tests for sign-in: SSH key only, password used once, pinned host key, uninstall."""

import contextlib
import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import paramiko

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
import setup  # noqa: E402

HOSTS = ("login.hpc.example.org", "login-alt.hpc.example.org")


class TempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class FakeClient:
    instances: list["FakeClient"] = []

    def __init__(self):
        self.policy = self.kwargs = None
        self.host_keys = paramiko.HostKeys()
        FakeClient.instances.append(self)

    def get_host_keys(self):
        return self.host_keys

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, *args, **kwargs):
        self.kwargs = dict(kwargs, **({"hostname": args[0]} if args else {}))


class ServerConnection(TempDir):
    def setUp(self):
        super().setUp()
        FakeClient.instances.clear()
        self.patch(server.paramiko, "SSHClient", FakeClient)
        self.patch(server, "CONFIG_PATH", self.dir / "config.json")
        self.patch(server.environment, "cluster_settings", lambda: {
            "host": HOSTS[0], "port": 22, "aliases": HOSTS,
            "key_type": "ssh-ed25519",
            "key": base64.b64encode(paramiko.Ed25519Key.generate().asbytes()).decode(),
        })

    def config(self, key_path):
        server.CONFIG_PATH.write_text(json.dumps({"username": "u", "key_path": key_path}))

    def test_logs_in_with_the_key_only_and_rejects_unknown_hosts(self):
        key = self.dir / "key"
        key.write_text("k")
        self.config(str(key))
        server.Connection()._connect()
        client = FakeClient.instances[0]
        self.assertEqual(client.kwargs["key_filename"], str(key))
        self.assertNotIn("password", client.kwargs)
        self.assertIsInstance(client.policy, paramiko.RejectPolicy)
        self.assertEqual(client.host_keys.lookup(HOSTS[0]) is not None, True)

    def test_missing_key_says_to_run_the_installer(self):
        for key_path in (None, str(self.dir / "gone")):
            with self.subTest(key_path=key_path):
                self.config(key_path)
                with self.assertRaisesRegex(RuntimeError, "install"):
                    server.Connection()._connect()

    def test_server_never_reads_a_saved_password(self):
        self.assertFalse(hasattr(server, "keyring"))


class Keys(TempDir):
    def test_creates_a_key_that_can_be_loaded_and_keeps_it(self):
        key = self.dir / ".ssh" / "plaksha_hpc_ed25519"
        line = setup.ensure_key(key)
        loaded = paramiko.Ed25519Key.from_private_key_file(str(key))
        self.assertEqual(line.split()[1], loaded.get_base64())
        self.assertTrue(line.endswith(setup.KEY_COMMENT))
        before = key.read_bytes()
        self.assertEqual(setup.ensure_key(key), line)
        self.assertEqual(key.read_bytes(), before)

    def test_uses_its_own_key_file(self):
        self.assertEqual(setup.DEFAULT_KEY.name, "plaksha_hpc_ed25519")

    def test_authorized_line_is_restricted(self):
        command = setup.install_command("ssh-ed25519 AAAAblob plaksha-hpc-mcp")
        self.assertIn("no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAAblob", command)


class SshConfig(TempDir):
    def setUp(self):
        super().setUp()
        self.patch(setup.environment, "cluster_settings", lambda: {"aliases": HOSTS})

    def test_adds_one_block_keeps_the_rest_and_removes_cleanly(self):
        cfg = self.dir / "config"
        original = "Host other\n    User me\n"
        cfg.write_text(original)
        key = Path.home() / ".ssh" / "plaksha_hpc_ed25519"
        setup.add_ssh_config(cfg, HOSTS[0], key)
        setup.add_ssh_config(cfg, HOSTS[0], key)
        text = cfg.read_text()
        self.assertTrue(text.startswith(original))
        self.assertEqual(text.count(setup.BLOCK_START), 1)
        self.assertIn("Host login.hpc.example.org login-alt.hpc.example.org", text)
        self.assertIn('IdentityFile "~/.ssh/plaksha_hpc_ed25519"', text)
        setup.remove_ssh_config(cfg)
        self.assertEqual(cfg.read_text(), original)

    def test_creates_the_file_and_tolerates_its_absence(self):
        cfg = self.dir / "new" / "config"
        setup.remove_ssh_config(cfg)
        self.assertFalse(cfg.exists())
        setup.add_ssh_config(cfg, HOSTS[0], self.dir / "k")
        self.assertIn(setup.BLOCK_END, cfg.read_text())


class Flow(TempDir):
    """setup() and uninstall() with the cluster replaced by `authorized`."""

    def setUp(self):
        super().setUp()
        self.key = self.dir / ".ssh" / "plaksha_hpc_ed25519"
        self.old_key = self.dir / ".ssh" / "id_ed25519"
        self.authorized: set[str] = set()  # key paths the cluster accepts
        self.prompts = 0
        self.forgotten: list[str] = []
        self.commands: list[str] = []
        self.offline = False
        test = self

        class Client:
            def close(self):
                pass

        def connect(host, port, username, **auth):
            if test.offline:
                raise OSError("unreachable")
            if auth.get("password") == "right" or auth.get("key_filename") in test.authorized:
                return Client()
            raise paramiko.AuthenticationException("denied")

        def run_remote(client, command):
            test.commands.append(command)
            if "grep -vF" in command:
                test.authorized.discard(str(test.key))
            else:
                test.authorized.add(str(test.key))

        def ask(prompt):
            test.prompts += 1
            return "right"

        self.patch(setup, "connect", connect)
        self.patch(setup, "run_remote", run_remote)
        self.patch(setup.getpass, "getpass", ask)
        self.patch(setup, "forget_password", lambda u: self.forgotten.append(u))
        self.patch(setup, "CONFIG_PATH", self.dir / "config.json")
        self.patch(setup, "SSH_CONFIG", self.dir / ".ssh" / "config")

    def run_setup(self, *argv):
        setup.main(["--key", str(self.key), *argv])

    def saved(self):
        return json.loads(setup.CONFIG_PATH.read_text())

    def test_first_install_asks_once_and_never_again(self):
        self.run_setup("--username", "u")
        self.assertEqual(self.prompts, 1)
        self.assertEqual(self.saved()["key_path"], str(self.key))
        with mock.patch("builtins.input", side_effect=AssertionError("asked for username again")):
            self.run_setup()
        self.assertEqual(self.prompts, 1)

    def test_nothing_secret_is_saved_and_old_saved_password_is_removed(self):
        self.run_setup("--username", "u")
        self.assertNotIn("right", setup.CONFIG_PATH.read_text())
        self.assertEqual(self.forgotten, ["u"])

    def test_upgrade_uses_the_old_key_without_asking(self):
        self.old_key.parent.mkdir(parents=True)
        self.old_key.write_text("old")
        self.authorized.add(str(self.old_key))
        setup.CONFIG_PATH.write_text(json.dumps({"username": "u", "key_path": str(self.old_key)}))
        self.run_setup()
        self.assertEqual(self.prompts, 0)
        self.assertEqual(self.saved()["key_path"], str(self.key))
        self.assertEqual(self.old_key.read_text(), "old")

    def test_wrong_password_gives_up_after_three_tries(self):
        with mock.patch.object(setup.getpass, "getpass", return_value="wrong") as ask:
            with self.assertRaises(SystemExit):
                self.run_setup("--username", "u")
        self.assertEqual(ask.call_count, 3)
        self.assertFalse(setup.CONFIG_PATH.exists())
        self.assertEqual(self.forgotten, [])

    def test_password_cannot_come_from_the_environment(self):
        with mock.patch.dict(setup.os.environ, {"PLAKSHA_HPC_PASSWORD": "right"}):
            self.run_setup("--username", "u")
        self.assertEqual(self.prompts, 1)

    def test_uninstall_revokes_the_key_then_deletes_local_files(self):
        self.run_setup("--username", "u")
        self.commands.clear()
        self.run_setup("--uninstall")
        self.assertIn("grep -vF", self.commands[0])
        for path in (self.key, Path(f"{self.key}.pub"), setup.CONFIG_PATH):
            self.assertFalse(path.exists(), path)
        self.assertNotIn(setup.BLOCK_START, setup.SSH_CONFIG.read_text())

    def test_uninstall_offline_keeps_the_key_so_it_can_be_retried(self):
        self.run_setup("--username", "u")
        self.offline = True
        with self.assertRaises(SystemExit):
            self.run_setup("--uninstall")
        self.assertTrue(self.key.exists())
        self.assertTrue(setup.CONFIG_PATH.exists())


class Installers(unittest.TestCase):
    def test_install_only_accepts_pinned_hashed_packages(self):
        for name in ("install.ps1", "install.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("--require-hashes -r requirements.lock", text, name)
            self.assertNotIn("--upgrade pip", text, name)
        lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
        for package in ("mcp==", "paramiko==", "keyring=="):
            self.assertIn(package, lock)
        self.assertIn("--hash=sha256:", lock)

    def test_uninstall_scripts_exist(self):
        for name in ("uninstall.ps1", "uninstall.sh"):
            self.assertIn("--uninstall", (ROOT / name).read_text(encoding="utf-8"), name)

    def test_readme_no_longer_suggests_approving_everything(self):
        self.assertNotIn("mcp__plaksha-hpc__*", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
