"""Which files on this computer the HPC tools may copy.

Every ordinary folder stays open. The exceptions are places that hold secrets (never read or
written) and places whose files run by themselves (never written), so that a malicious
instruction or file name coming from the cluster cannot steal keys or plant a program here.
"""

from __future__ import annotations

import os
from pathlib import Path

# Relative to the home folder. Never uploaded, never overwritten.
SECRETS = (
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".config/gcloud", ".config/gh", ".docker/config.json",
    ".netrc", "_netrc", ".git-credentials", ".npmrc", ".pypirc",
    ".claude", ".claude.json", ".codex", ".gemini",
    ".mozilla", ".config/google-chrome", ".config/chromium", ".local/share/keyrings",
    "Library/Keychains", "Library/Application Support/Google/Chrome", "Library/Application Support/Firefox",
    "AppData/Local/Google/Chrome/User Data", "AppData/Local/Microsoft/Edge/User Data",
    "AppData/Local/BraveSoftware", "AppData/Roaming/Mozilla", "AppData/Roaming/GitHub CLI",
    "AppData/Local/Microsoft/Credentials", "AppData/Roaming/Microsoft/Credentials",
    "AppData/Roaming/Microsoft/Protect",
)

# Relative to the home folder. May be uploaded, never written: they run or configure programs.
AUTORUN = (
    ".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".profile",
    ".zshrc", ".zshenv", ".zprofile", ".zlogin", ".config/fish", ".gitconfig", ".config/git",
    ".config/autostart", ".config/systemd", "Library/LaunchAgents", ".cursor", ".vscode",
    "AppData/Roaming/Code/User", "AppData/Roaming/Claude", "AppData/Local/Microsoft/WindowsApps",
    "AppData/Roaming/Microsoft/Windows/Start Menu",
)
# Also relative to each "Documents" folder, including OneDrive's.
POWERSHELL = ("PowerShell", "WindowsPowerShell")

# Anywhere on disk: files that make an agent or git run commands.
AGENT_NAMES = {".claude", ".codex", ".mcp.json"}


def unsafe_name(name: str, windows: bool = os.name == "nt") -> bool:
    """True if a file name from the cluster could land outside the folder it belongs in."""
    if name in ("", ".", "..") or "/" in name:
        return True
    # Linux allows these in names; Windows reads them as folders, drives or hidden streams,
    # and ignores trailing dots and spaces.
    return windows and ("\\" in name or ":" in name or not name.rstrip(" ."))


def _normal(path: Path) -> str:
    text = str(path).replace("\\", "/")
    for prefix in ("//?/UNC/", "//?/"):
        if text.startswith(prefix):
            text = ("//" if "UNC" in prefix else "") + text[len(prefix):]
    return "/".join(part.rstrip(" .") or part for part in text.split("/")).casefold()


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return (info.st_dev, info.st_ino) if info.st_ino else None


class _PathSet:
    """Matches a path inside any listed folder, however the path happens to be spelled."""

    def __init__(self, paths) -> None:
        real = [Path(os.path.realpath(p)) for p in paths]
        self.names = {_normal(p) for p in real}
        self.ids = {i for i in map(_identity, real) if i}

    def covers(self, path: Path) -> bool:
        return any(_normal(p) in self.names or _identity(p) in self.ids for p in (path, *path.parents))


class LocalGuard:
    def __init__(self, home: Path, install_dir: Path) -> None:
        secrets = [home / rel for rel in SECRETS]
        autorun = [home / rel for rel in AUTORUN]
        documents = [home / "Documents", *(d / "Documents" for d in home.glob("OneDrive*"))]
        autorun += [d / name for d in documents for name in POWERSHELL]
        autorun.append(install_dir)  # replacing the server's own code would run it
        if os.name == "nt":
            system = [os.environ.get(v) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")]
        else:
            system = ["/etc", "/usr", "/bin", "/sbin", "/boot", "/Library", "/System"]
        self._secrets = _PathSet(secrets)
        self._no_write = _PathSet(autorun + [Path(p) for p in system if p])

    def check_upload(self, path: Path) -> str | None:
        """Why this local file must not be sent to the cluster, or None."""
        if self._secrets.covers(Path(os.path.realpath(path))):
            return "it holds passwords, keys or sign-in data"
        return None

    def check_download(self, path: Path) -> str | None:
        """Why nothing from the cluster may be written here, or None."""
        if os.name == "nt" and ":" in str(path).removeprefix("\\\\?\\")[2:]:
            return "the path contains a hidden file stream"
        real = Path(os.path.realpath(path))
        if self._secrets.covers(real):
            return "it holds passwords, keys or sign-in data"
        if self._no_write.covers(real):
            return "files there run or configure programs on this computer"
        parts = [p.rstrip(" .").casefold() for p in real.parts]
        # A ".claude/worktrees/..." folder holds ordinary project checkouts, not settings.
        if any(p in AGENT_NAMES and not (p == ".claude" and parts[i + 1 : i + 2] == ["worktrees"])
               for i, p in enumerate(parts)):
            return "agent settings there can run commands"
        if ".git" in parts:
            inside = parts[parts.index(".git") + 1:]
            if inside[:1] == ["hooks"] and len(inside) > 1 and not inside[-1].endswith(".sample"):
                return "git hooks run commands"
            if inside == ["config"] and real.exists():
                return "an existing git config can run commands"
        return None
