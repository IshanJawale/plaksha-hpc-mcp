"""Sign this computer in to the Plaksha HPC for the MCP server (or sign it out).

    python setup.py                       # asks for username + password, the first time only
    python setup.py --username first.last.pg26
    python setup.py --no-ssh-config       # don't make plain `ssh`/`scp` use the new key
    python setup.py --uninstall           # remove this computer's access

What it does:
  1. Connects only to a server holding the administrator-verified key pinned in .env.
  2. Creates an SSH key used only for this tool (~/.ssh/plaksha_hpc_ed25519).
  3. Uses your password once to install that key on the cluster. The password is never saved,
     and a password saved by an earlier version is deleted from the OS keychain.
  4. Points `ssh`, `scp` and `rsync` for the cluster at the key (a marked block in ~/.ssh/config).
  5. Writes config.json (host, username, key path -- no secrets).

Running it again asks nothing while the key still works.
"""

import argparse
import base64
import getpass
import json
import os
import re
import shlex
from pathlib import Path

import paramiko
import environment
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
SSH_CONFIG = Path.home() / ".ssh" / "config"
DEFAULT_KEY = Path.home() / ".ssh" / "plaksha_hpc_ed25519"
SERVICE = "plaksha-hpc"  # keychain entry written by earlier versions
KEY_COMMENT = "plaksha-hpc-mcp"
# Terminal logins and port forwarding keep working; the key can't reach your other agents.
KEY_OPTIONS = "no-agent-forwarding,no-X11-forwarding"
BLOCK_START = "# >>> plaksha-hpc >>>"
BLOCK_END = "# <<< plaksha-hpc <<<"


# --------------------------------------------------------------------------- key


def ensure_key(path: Path) -> str:
    """Create the key pair at `path` if it is missing. Returns the public key line."""
    pub = Path(f"{path}.pub")
    created = not path.exists()
    if created:
        data = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
        )
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        print(f"Created a new SSH key: {path}")
    elif pub.exists():
        return pub.read_text(encoding="utf-8").strip()
    key = paramiko.Ed25519Key.from_private_key_file(str(path))
    # The comment marks keys this tool made, which are the only ones uninstall deletes.
    line = f"{key.get_name()} {key.get_base64()}" + (f" {KEY_COMMENT}" if created else "")
    pub.write_bytes((line + "\n").encode())
    return line


def install_command(pub_line: str) -> str:
    """Shell command that adds the key to authorized_keys once."""
    blob, entry = shlex.quote(pub_line.split()[1]), shlex.quote(f"{KEY_OPTIONS} {pub_line}")
    return (
        'umask 077; mkdir -p ~/.ssh && f=~/.ssh/authorized_keys && touch "$f" && '
        f'if ! grep -qF -- {blob} "$f"; then '
        'if [ -n "$(tail -c1 "$f")" ]; then echo >> "$f"; fi; '
        f"printf '%s\\n' {entry} >> \"$f\"; fi && "
        'chmod 700 ~/.ssh && chmod 600 "$f"'
    )


def remove_command(pub_line: str) -> str:
    """Shell command that removes the key from authorized_keys, leaving other keys alone."""
    blob = shlex.quote(pub_line.split()[1])
    return (
        'f=~/.ssh/authorized_keys; [ -f "$f" ] || exit 0; t=$(mktemp "$f.XXXXXX") || exit 1; '
        f'grep -vF -- {blob} "$f" > "$t"; [ $? -le 1 ] && chmod 600 "$t" && mv "$t" "$f"'
    )


# --------------------------------------------------------------------------- SSH


def connect(host: str, port: int, username: str, **auth) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    settings = environment.cluster_settings()
    host_key = paramiko.PKey.from_type_string(
        str(settings["key_type"]), base64.b64decode(str(settings["key"]))
    )
    for alias in settings["aliases"]:
        lookup_name = f"[{alias}]:{port}" if port != 22 else alias
        client.get_host_keys().add(lookup_name, host_key.get_name(), host_key)
    # The password is sent only after the administrator-pinned host key matches.
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(host, port=port, username=username, timeout=15, allow_agent=False,
                   look_for_keys=False, **auth)
    return client


def run_remote(client: paramiko.SSHClient, command: str) -> None:
    _, out, err = client.exec_command(command, timeout=60)
    if out.channel.recv_exit_status() != 0:
        raise SystemExit(f"Command on the cluster failed: {err.read().decode('utf-8', 'replace').strip()}")


def try_key(host: str, port: int, username: str, key: Path):
    try:
        return connect(host, port, username, key_filename=str(key))
    except paramiko.BadHostKeyException:
        raise
    except paramiko.SSHException:
        return None


def password_login(host: str, port: int, username: str):
    for attempt in range(3):
        password = getpass.getpass(f"Password for {username}@{host} (used once, not saved): ")
        try:
            return connect(host, port, username, password=password)
        except paramiko.AuthenticationException:
            print("Wrong username or password." if attempt < 2 else "")
    raise SystemExit("Login failed three times. Nothing was changed.")


# --------------------------------------------------------------------------- local files


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", "surrogateescape") if path.exists() else ""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_bytes(text.encode("utf-8", "surrogateescape"))


def remove_ssh_config(path: Path) -> None:
    text = _read(path)
    cleaned = re.sub(rf"{re.escape(BLOCK_START)}.*?{re.escape(BLOCK_END)}\r?\n?", "", text, flags=re.S)
    if cleaned != text:
        _write(path, cleaned)


def add_ssh_config(path: Path, host: str, key: Path) -> None:
    remove_ssh_config(path)
    text = _read(path)
    if text and not text.endswith("\n"):
        text += "\n"
    try:
        identity = "~/" + key.relative_to(Path.home()).as_posix()
    except ValueError:
        identity = key.as_posix()
    aliases = environment.cluster_settings()["aliases"]
    hosts = " ".join(dict.fromkeys([host, *aliases]))
    _write(path, f'{text}{BLOCK_START}\nHost {hosts}\n    IdentityFile "{identity}"\n{BLOCK_END}\n')


def forget_password(username: str) -> None:
    """Delete the password an earlier version saved in the OS keychain."""
    try:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(SERVICE, username)
            print("Deleted the password saved by an earlier version from your OS keychain.")
        except PasswordDeleteError:
            pass  # nothing was saved
    except Exception as e:
        print(f"Could not check the OS keychain for an old password ({type(e).__name__}).")


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}


# --------------------------------------------------------------------------- actions


def setup(args, cfg: dict) -> None:
    username = args.username or cfg.get("username") or input("HPC username (e.g. first.last.pg26): ")
    username = username.strip()
    key = Path(os.path.expanduser(args.key))
    pub_line = ensure_key(key)

    print(f"Connecting to {args.host} ... (you must be on the campus network / VPN)")
    client = try_key(args.host, args.port, username, key)
    if client:
        print("This computer is already signed in; no password needed.")
    else:
        old = Path(os.path.expanduser(cfg["key_path"])) if cfg.get("key_path") else None
        if old and old != key and old.exists():
            client = try_key(args.host, args.port, username, old)
        if not client:
            client = password_login(args.host, args.port, username)
        run_remote(client, install_command(pub_line))
        client.close()
        client = try_key(args.host, args.port, username, key)
        if not client:
            raise SystemExit("The key was installed but the cluster did not accept it. Ask the HPC team.")
        print("Installed the key on the cluster. You won't need your password again.")
    client.close()

    CONFIG_PATH.write_text(
        json.dumps({"host": args.host, "port": args.port, "username": username, "key_path": str(key)}, indent=2),
        encoding="utf-8",
    )
    if not args.no_ssh_config:
        add_ssh_config(SSH_CONFIG, args.host, key)
        print(f"`ssh {username}@{args.host}` now uses the key too ({SSH_CONFIG}).")
    forget_password(username)
    print(f"Wrote {CONFIG_PATH}\nSetup complete.")


def uninstall(args, cfg: dict) -> None:
    username = args.username or cfg.get("username")
    key = Path(os.path.expanduser(cfg.get("key_path") or args.key))
    pub = Path(f"{key}.pub")
    pub_line = pub.read_text(encoding="utf-8").strip() if pub.exists() else ""
    ours = pub_line.endswith(KEY_COMMENT)

    if args.local_only:
        print("Skipping the cluster: remove the key from ~/.ssh/authorized_keys there yourself.")
    elif ours and username:
        try:
            client = connect(args.host, args.port, username, key_filename=str(key))
            run_remote(client, remove_command(pub_line))
            client.close()
            print("Removed this computer's key from the cluster.")
        except paramiko.AuthenticationException:
            print("The cluster no longer accepts this key; nothing to remove there.")
        except (OSError, paramiko.SSHException) as e:
            raise SystemExit(f"Could not reach the cluster ({e}). Nothing was deleted: connect to the "
                             "campus network / VPN and retry, or add --local-only.")
    else:
        print("No key made by this version was found. Check ~/.ssh/authorized_keys on the cluster.")

    if ours:
        key.unlink(missing_ok=True)
        pub.unlink(missing_ok=True)
    remove_ssh_config(SSH_CONFIG)
    if username:
        forget_password(username)
    CONFIG_PATH.unlink(missing_ok=True)
    print("Uninstalled from this computer.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Sign in to the Plaksha HPC for the MCP server.")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--username", help="your HPC username (Plaksha email before the @)")
    ap.add_argument("--key", default=str(DEFAULT_KEY), help="SSH private key to use (created if missing)")
    ap.add_argument("--no-ssh-config", action="store_true", help="leave ~/.ssh/config alone")
    ap.add_argument("--uninstall", action="store_true", help="remove this computer's access")
    ap.add_argument("--local-only", action="store_true", help="with --uninstall: don't contact the cluster")
    args = ap.parse_args(argv)

    cfg = load_config()
    settings = environment.cluster_settings()
    args.host = args.host or cfg.get("host") or settings["host"]
    args.port = args.port or cfg.get("port") or settings["port"]
    try:
        (uninstall if args.uninstall else setup)(args, cfg)
    except paramiko.BadHostKeyException:
        raise SystemExit(f"STOPPED: {args.host} did not present the cluster's key. Your password was not sent. "
                         "Do not continue; tell the HPC team.")
    except paramiko.SSHException as e:
        raise SystemExit(f"SSH problem with {args.host}: {e}")
    except OSError as e:
        raise SystemExit(f"Could not complete setup: {e}. Are you on the campus network / VPN?")


if __name__ == "__main__":
    main()
