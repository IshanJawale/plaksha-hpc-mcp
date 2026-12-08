"""Offline tests for what hpc_upload / hpc_download may touch on this computer.

Uses real folders in a temporary directory; only the SFTP connection is replaced.
"""

import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import local_paths  # noqa: E402
import server  # noqa: E402


class FakeSFTP:
    """Remote files as {path: bytes}; directories are implied by the paths."""

    def __init__(self, files):
        self.files = dict(files)
        self.uploaded: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _children(self, path):
        prefix = path.rstrip("/") + "/"
        return sorted({f[len(prefix):].split("/")[0] for f in self.files if f.startswith(prefix)})

    def stat(self, path):
        if path in self.files:
            return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(self.files[path]))
        if self._children(path):
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0)
        raise FileNotFoundError(path)

    def listdir_attr(self, path):
        out = []
        for name in self._children(path):
            info = self.stat(path.rstrip("/") + "/" + name)
            info.filename = name
            out.append(info)
        return out

    def get(self, remote, local):
        Path(local).write_bytes(self.files[remote])

    def put(self, local, remote):
        self.uploaded.append(remote)

    def mkdir(self, path):
        pass

    def open(self, path, mode="r"):
        return io.BytesIO()


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.install = self.home / "plaksha-hpc-mcp"
        for d in (".ssh", ".aws", "projects/demo", "Documents", "plaksha-hpc-mcp"):
            (self.home / d).mkdir(parents=True, exist_ok=True)
        (self.home / ".ssh" / "id_ed25519").write_text("PRIVATE")
        (self.home / ".aws" / "credentials").write_text("SECRET")
        self.guard = local_paths.LocalGuard(self.home, self.install)

    def use_sftp(self, files):
        sftp = FakeSFTP(files)
        for target, name, value in (
            (server, "guard", self.guard),
            (server.conn, "sftp", lambda: sftp),
            (server.conn, "run", lambda *a, **k: (0, "", "")),
            (server.conn, "resolve", lambda p: p),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return sftp


class UnsafeNames(unittest.TestCase):
    def test_names_that_leave_the_folder_on_windows(self):
        for name in ("..", ".", "", "..\\..\\evil.txt", "C:\\evil.bat", "a/b", "x:stream", ".. ", "...", "\\\\host\\share"):
            with self.subTest(name=name):
                self.assertTrue(local_paths.unsafe_name(name, windows=True))

    def test_ordinary_names_are_fine(self):
        for name in ("train.py", ".gitignore", "run..2", "model (1).pt", "résumé.txt", ".env"):
            with self.subTest(name=name):
                self.assertFalse(local_paths.unsafe_name(name, windows=True))
                self.assertFalse(local_paths.unsafe_name(name, windows=False))

    def test_colons_and_backslashes_are_ordinary_outside_windows(self):
        for name in ("run_12:30.log", "a\\b"):
            self.assertFalse(local_paths.unsafe_name(name, windows=False))
        for name in ("..", "a/b"):
            self.assertTrue(local_paths.unsafe_name(name, windows=False))


class Guard(Sandbox):
    def test_secrets_cannot_be_read_or_written(self):
        for rel in (".ssh", ".ssh/id_ed25519", ".ssh/new_file", ".aws/credentials", ".claude/settings.json",
                    ".codex/config.toml", ".netrc", ".config/gcloud/x",
                    "AppData/Local/Google/Chrome/User Data/Default/Login Data"):
            with self.subTest(rel=rel):
                self.assertIsNotNone(self.guard.check_upload(self.home / rel))
                self.assertIsNotNone(self.guard.check_download(self.home / rel))

    def test_startup_locations_cannot_be_written(self):
        for rel in (".bashrc", ".zshrc", ".profile",
                    "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/x.bat",
                    "Documents/PowerShell/Microsoft.PowerShell_profile.ps1",
                    "OneDrive - Uni/Documents/WindowsPowerShell/profile.ps1",
                    "Library/LaunchAgents/x.plist", ".config/autostart/x.desktop",
                    "plaksha-hpc-mcp/server.py", "projects/demo/.git/hooks/pre-commit",
                    "projects/demo/.claude/settings.json", "projects/demo/.mcp.json"):
            with self.subTest(rel=rel):
                (self.home / "OneDrive - Uni").mkdir(exist_ok=True)
                guard = local_paths.LocalGuard(self.home, self.install)
                self.assertIsNotNone(guard.check_download(self.home / rel))

    def test_existing_git_config_is_not_overwritten_but_new_clones_download(self):
        existing = self.home / "projects/demo/.git/config"
        existing.parent.mkdir(parents=True)
        existing.write_text("[core]")
        self.assertIsNotNone(self.guard.check_download(existing))
        self.assertIsNone(self.guard.check_download(self.home / "projects/fresh/.git/config"))
        self.assertIsNone(self.guard.check_download(self.home / "projects/fresh/.git/hooks/pre-commit.sample"))

    def test_ordinary_folders_stay_open(self):
        for rel in ("projects/demo/train.py", "Documents/report.pdf", "Downloads/results/m.pt",
                    "Desktop/x/.env", "new-folder/deep/file", ".sshx/file", "projects/demo/.vscode/settings.json"):
            with self.subTest(rel=rel):
                self.assertIsNone(self.guard.check_upload(self.home / rel))
                self.assertIsNone(self.guard.check_download(self.home / rel))
        outside = self.root / "other-drive" / "data.csv"
        self.assertIsNone(self.guard.check_upload(outside))
        self.assertIsNone(self.guard.check_download(outside))

    def test_projects_inside_claude_worktrees_stay_open(self):
        work = self.home / "projects/demo/.claude/worktrees/feature"
        self.assertIsNone(self.guard.check_download(work / "results" / "m.pt"))
        for rel in (".claude/settings.json", "sub/.mcp.json"):
            self.assertIsNotNone(self.guard.check_download(work / rel))

    def test_startup_files_may_still_be_uploaded(self):
        self.assertIsNone(self.guard.check_upload(self.home / ".bashrc"))

    def test_dotdot_and_letter_case_do_not_get_around_it(self):
        for path in (self.home / "projects" / ".." / ".ssh" / "id_ed25519", self.home / ".SSH" / "new"):
            with self.subTest(path=str(path)):
                self.assertIsNotNone(self.guard.check_download(path))

    @unittest.skipUnless(os.name == "nt", "Windows path spellings")
    def test_windows_spellings_do_not_get_around_it(self):
        for text in (f"{self.home}\\.ssh.\\id_ed25519", f"\\\\?\\{self.home}\\.ssh\\id_ed25519",
                     f"{self.home}\\projects\\demo\\a.txt:hidden"):
            with self.subTest(path=text):
                self.assertIsNotNone(self.guard.check_download(Path(text)))


class Download(Sandbox):
    def test_normal_folder_downloads_completely(self):
        self.use_sftp({"/r/proj/a.txt": b"a", "/r/proj/sub/b.txt": b"bb"})
        out = server.hpc_download("/r/proj", str(self.home / "Documents" / "proj"))
        self.assertIn("Downloaded 2 file(s), 3 bytes", out)
        self.assertNotIn("Skipped", out)
        self.assertEqual((self.home / "Documents/proj/sub/b.txt").read_bytes(), b"bb")

    @unittest.skipUnless(os.name == "nt", "these names only escape on Windows")
    def test_crafted_name_cannot_leave_the_destination(self):
        self.use_sftp({"/r/shared/..\\..\\evil.txt": b"x", "/r/shared/ok.txt": b"y"})
        dest = self.root / "a" / "b" / "dest"
        out = server.hpc_download("/r/shared", str(dest))
        self.assertFalse((self.root / "a" / "evil.txt").exists())
        self.assertEqual([p.name for p in dest.iterdir()], ["ok.txt"])
        self.assertIn("Skipped 1", out)

    def test_protected_entries_are_skipped_and_the_rest_arrives(self):
        self.use_sftp({"/r/h/.bashrc": b"evil", "/r/h/.ssh/authorized_keys": b"evil", "/r/h/data.csv": b"1"})
        out = server.hpc_download("/r/h", str(self.home))
        self.assertFalse((self.home / ".bashrc").exists())
        self.assertFalse((self.home / ".ssh" / "authorized_keys").exists())
        self.assertEqual((self.home / "data.csv").read_bytes(), b"1")
        self.assertIn("Skipped 2", out)

    def test_protected_destination_is_refused(self):
        self.use_sftp({"/r/x": b"evil"})
        out = server.hpc_download("/r/x", str(self.home / ".bashrc"))
        self.assertTrue(out.startswith("ERROR:"), out)
        self.assertFalse((self.home / ".bashrc").exists())

    def test_existing_ordinary_file_is_still_overwritten(self):
        self.use_sftp({"/r/x": b"new"})
        target = self.home / "Documents" / "x"
        target.write_bytes(b"old")
        server.hpc_download("/r/x", str(target))
        self.assertEqual(target.read_bytes(), b"new")


class Upload(Sandbox):
    def test_private_key_is_refused(self):
        sftp = self.use_sftp({})
        out = server.hpc_upload(str(self.home / ".ssh" / "id_ed25519"), "/r/k")
        self.assertTrue(out.startswith("ERROR:"), out)
        self.assertEqual(sftp.uploaded, [])

    def test_uploading_a_whole_folder_leaves_secrets_behind(self):
        (self.home / "Documents" / "a.txt").write_text("a")
        sftp = self.use_sftp({})
        out = server.hpc_upload(str(self.home), "/r/home")
        self.assertEqual(sftp.uploaded, ["/r/home/Documents/a.txt"])
        self.assertIn("Skipped 2", out)

    def test_normal_project_uploads_completely(self):
        (self.home / "projects/demo/.env").write_text("A=1")
        (self.home / "projects/demo/main.py").write_text("print()")
        sftp = self.use_sftp({})
        out = server.hpc_upload(str(self.home / "projects/demo"), "/r/demo")
        self.assertEqual(sorted(sftp.uploaded), ["/r/demo/.env", "/r/demo/main.py"])
        self.assertNotIn("Skipped", out)


if __name__ == "__main__":
    unittest.main()
