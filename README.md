# Plaksha HPC MCP server

Lets your AI agent (**Claude Code**, Codex, Cursor and others) use the Plaksha HPC cluster
(`plakshahpc`) for you: run commands, submit Slurm jobs, check the queue, read logs, and copy
files between your laptop and the cluster, from any project, just by asking. The cluster guide's
rules are built in.

You don't need to keep anything running. The agent starts the server on its own, and the server
connects to the HPC only when a tool is used.

**Contents:** [Quick start](#quick-start) · [Where it works](#where-it-works) ·
[Install](#install-one-time) · [Other agents](#other-agents) · [Using it](#using-it) ·
[Troubleshooting](#troubleshooting) · [Safety](#safety-rules-built-into-the-server) ·
[Uninstall](#uninstall) · [For the HPC team](#for-the-hpc-team-maintainers)

## Quick start
1. Copy `.env.example` to `.env` and fill in the cluster hostname, port, aliases, and verified SSH
   host key supplied by your HPC administrator. Keep `.env` private; it is ignored by Git.
2. Connect to the network or VPN required by your HPC provider.
3. In the `plaksha-hpc-mcp` folder run `powershell -ExecutionPolicy Bypass -File install.ps1`
   (Windows) or `bash install.sh` (macOS / Linux). Enter your username and password once.
4. Restart your agent and ask: **"check my HPC jobs"**.

## Where it works

| | Works? |
|---|---|
| Agents on your own computer that support local (stdio) MCP servers: Claude Code, Codex, Cursor, VS Code, Claude Desktop, Windsurf, Gemini CLI | Yes |
| Agents that run in a browser or in the cloud (ChatGPT or Claude on the web, cloud coding agents) | **No**: they cannot start a program on your computer |
| Windows, macOS, Linux | Designed for all three |

Tested so far on **Windows with Claude Code**. Please report how it goes elsewhere.

## Requirements
- **Python 3.10 or newer.** Check with `python --version` (macOS / Linux: `python3 --version`).
  - Windows and macOS: get it from [python.org](https://www.python.org/downloads/). The Python
    that ships with macOS can be too old.
  - Ubuntu / Debian also need the venv package: `sudo apt install python3-venv` (on your own
    computer, never on the cluster).
- An agent from the table above, e.g. [Claude Code](https://claude.com/claude-code)
- Your HPC account (username = your Plaksha email before the `@`, e.g. `first.last.pg26`)
- The network or VPN required by your HPC provider
- Internet access during installation, to download the Python packages

## Install (one time)

### 1. Download and check
Get the zip only from the official HPC team location. Compare its fingerprint with the one the
HPC team published (in `SHA256SUMS`). Run this in the folder holding the download:

| System | Command |
|---|---|
| Windows (PowerShell) | `Get-FileHash plaksha-hpc-mcp.zip` (compare by eye; capital letters don't matter) |
| Linux | `sha256sum -c SHA256SUMS` |
| macOS | `shasum -a 256 -c SHA256SUMS` |

If it doesn't match, don't install it. Download it again or ask the HPC team.

### 2. Unzip somewhere permanent
Use your home folder, not Downloads: the agent runs the server from wherever the folder is.

```powershell
Expand-Archive plaksha-hpc-mcp.zip -DestinationPath $HOME      # Windows (PowerShell)
```
```bash
unzip plaksha-hpc-mcp.zip -d ~                                 # macOS / Linux
```
If you unzip by double-clicking, use the folder that directly contains `install.ps1`.

### 3. Change your initial password
Only if you haven't yet: connect to the host configured in `.env`, run `passwd`, then `exit`.

### 4. Run the installer
**Windows** (PowerShell):
```powershell
cd $HOME\plaksha-hpc-mcp
powershell -ExecutionPolicy Bypass -File install.ps1
```

**macOS / Linux:**
```bash
cd ~/plaksha-hpc-mcp
bash install.sh
```

Type your username, then your password. **Nothing appears while you type the password**; that is
normal. The installer:
1. creates a private Python environment (`.venv`) with exact package versions, checked by hash;
2. runs `setup.py`, which asks for your **username and password once** and then:
   - connects only to a server that matches the SSH host key pinned in `.env`;
   - creates an SSH key used just for this tool (`~/.ssh/plaksha_hpc_ed25519`) and installs it on
     the cluster. **Your password is not saved anywhere**;
   - adds a marked block to `~/.ssh/config`, so plain `ssh`, `scp` and `rsync` to the cluster use
     the key too (add `--no-ssh-config` to the install command to skip this);
3. registers the server with Claude Code for all your projects (`claude mcp add --scope user`).
   Without Claude Code it prints the command instead; see [Other agents](#other-agents).

### 5. Check it works
Restart your agent, then ask **"check my HPC jobs"**. You should see a job list, which is empty if
you have none. In Claude Code, `claude mcp list` should show `plaksha-hpc` as connected.

Running the installer again is safe and asks nothing while the key still works. Changing your
cluster password later does not affect it.

**Upgrading from an earlier version:** copy these files over your old folder and run the
installer. It uses your existing key to set up the new one and deletes the saved password. If it
used your own `~/.ssh/id_ed25519` before, that key stays authorised on the cluster; remove it from
`~/.ssh/authorized_keys` there if you don't want it.

## Other agents
Run the installer first. Then give your agent the **full paths** of two files inside the folder:
the Python in `.venv`, and `server.py`.

**Codex**, in `~/.codex/config.toml` (single quotes keep Windows backslashes intact):
```toml
[mcp_servers.plaksha-hpc]
command = 'C:\Users\you\plaksha-hpc-mcp\.venv\Scripts\python.exe'   # macOS / Linux: /home/you/plaksha-hpc-mcp/.venv/bin/python
args = ['C:\Users\you\plaksha-hpc-mcp\server.py']                   # macOS / Linux: /home/you/plaksha-hpc-mcp/server.py
tool_timeout_sec = 1900
```
The longer timeout lets `hpc_srun` wait for a compute node.

**Cursor, Claude Desktop, Windsurf, Gemini CLI**, on Windows (double every backslash):
```json
{
  "mcpServers": {
    "plaksha-hpc": {
      "command": "C:\\Users\\you\\plaksha-hpc-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Users\\you\\plaksha-hpc-mcp\\server.py"]
    }
  }
}
```
On macOS / Linux (macOS home folders start with `/Users/you`):
```json
{
  "mcpServers": {
    "plaksha-hpc": {
      "command": "/home/you/plaksha-hpc-mcp/.venv/bin/python",
      "args": ["/home/you/plaksha-hpc-mcp/server.py"]
    }
  }
}
```
If the file already lists other servers, add only the `plaksha-hpc` entry inside `mcpServers`.
Where the file usually lives (check your agent's documentation if it differs):

| Agent | Settings file |
|---|---|
| Cursor | `~/.cursor/mcp.json` |
| Claude Desktop | Settings → Developer → Edit Config |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` |
| Gemini CLI | `~/.gemini/settings.json` |

**VS Code** (`.vscode/mcp.json`, or the command "MCP: Open User Configuration") uses `servers`
instead of `mcpServers`:
```json
{
  "servers": {
    "plaksha-hpc": {
      "type": "stdio",
      "command": "C:\\Users\\you\\plaksha-hpc-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Users\\you\\plaksha-hpc-mcp\\server.py"]
    }
  }
}
```

## Using it
Just ask in plain language. Say where things are and how big the job is.

### A typical session
1. "Upload `./my_project` to `~/my_project` on the HPC."
2. "Create a venv at `~/envs/myproject` with system site packages and install
   `requirements.txt`."
3. "Run a 2-minute test of `train.py` on an rtx24 slice."
4. "Submit `python train.py` on an rtx24 slice for 2 hours from `~/my_project`, using that venv."
5. "Is my job running? Show me the last 50 lines of its logs."
6. "Download `~/my_project/results` to `./results`."

### More things to ask
- "What GPUs are free on the HPC right now?"
- "Why did job 12345 fail?"
- "Cancel job 12345."
- "How many GPU hours have I used this month?"
- "What does the HPC guide say about storage?"

### Good habits
- Start with the smallest GPU (`rtx24`) and a realistic time limit.
- Use batch jobs for anything longer than a few minutes; they keep running when your laptop is off.
- The queue can be long. `hpc_srun` gives up after `timeout_seconds` without output (30 minutes
  by default) and cancels its job, so prefer a batch job when the cluster is busy.
- Keep code and results in `/home`, heavy temporary data in `/scratch/$USER` (not backed up).
- Read what the agent wants to run before approving it.

### Tools

| Tool | What it does |
|---|---|
| `hpc_guide` | The cluster user guide, or one section of it |
| `hpc_run` | Light shell command on the login node |
| `hpc_srun` | Short blocking run on a compute node (GPU checks, quick tests) |
| `hpc_submit_job` | Write and `sbatch` a job script from a preset: `rtx24`, `rtx48`, `h200`, `h200x2`, `cpu` |
| `hpc_jobs` / `hpc_job_info` / `hpc_job_logs` / `hpc_cancel_job` | Manage your jobs |
| `hpc_cluster_status` | Free nodes and GPUs (`sinfo`) |
| `hpc_usage` | QOS, GPU and CPU hours this month, storage use |
| `hpc_list_dir` / `hpc_read_file` / `hpc_write_file` | Remote files |
| `hpc_upload` / `hpc_download` | Copy files or folders laptop ⇄ HPC (SFTP, like `scp -r`) |

Which GPUs you may use depends on your account class. The cluster has no CPU-only partition, so
the `cpu` preset runs on `rtx` without a GPU.

If `hpc_srun` sees no output for `timeout_seconds` (queue wait included), or the connection
drops, it cancels its job. If it cannot, it names the job so you can cancel it. A job can still be
left behind if the server itself is closed mid-run: check `hpc_jobs`.

## Troubleshooting

### During installation
| What you see | What to do |
|---|---|
| `Python 3.10+ not found` | Install a newer Python (see [Requirements](#requirements)), open a new terminal, run the installer again |
| `ensurepip is not available` (Linux) | `sudo apt install python3-venv`, delete the `.venv` folder, run the installer again |
| `Installing dependencies failed` | Check your internet connection and the message above it, delete `.venv`, retry |
| `Could not complete setup ... campus network / VPN?` | Connect to the campus network or VPN and retry |
| `Wrong username or password` | The username is your email before the `@`. Check your password by logging in with `ssh` |
| `STOPPED: ... did not present the cluster's key` | **Do not continue.** Tell the HPC team: either something is impersonating the cluster or its key changed |
| `The key was installed but the cluster did not accept it` | Send the message to the HPC team |
| Wrong username entered earlier | Run the installer with `--username first.last.pg26` |

### While using it
| What you see | What to do |
|---|---|
| The agent has no `hpc_` tools | Restart the agent. Check the two paths in its settings, or run the installer again |
| Timeouts or "could not connect" | Check the campus network / VPN |
| `The cluster rejected the SSH key` or `No SSH key is set up` | Run the installer again; it asks for your password if needed |
| `Host key ... does not match` / `BadHostKeyException` | **Stop and tell the HPC team** |
| You moved or renamed the folder | Delete `.venv` in the new place and run the installer there (other agents: update the paths) |
| `Probably stopped by the login node limit` | The command is too heavy for the login node: run it as a job. Large `pip install`s can hit this too; run them in a job or in your own `ssh` session |
| `this job needs the user's agreement` | Expected for H200 and jobs over 24 hours: tell the agent whether you agree |
| `Skipped ... for safety` | That location is protected; see [Files on your computer](#files-on-your-computer). Choose another folder |
| A job stays `PENDING` | The cluster is busy, or you are at your account's limit. Ask "when will my job start?" |
| `invalid partition` or a QOS error | Your account may not be allowed that GPU; try `rtx24` or ask the HPC team |

## Safety rules built into the server

### Login node
- Each `hpc_run` process gets 60 CPU-seconds, and each call at most 5 minutes.
- `sbatch`, `srun`, `salloc` (including from shell scripts) and obvious training launchers
  (`torchrun`, `accelerate launch`, `mpirun`, `python train*.py`, Jupyter servers, ...) are
  refused with the tool to use instead.
- `hpc_srun` and `hpc_submit_job` reject malformed `mem`, `time` and `cpus` values.

### Spending
H200 jobs and jobs longer than 24 hours are refused until the agent calls again with
`confirmed_by_user=True`, which it is told to do only after you agree. Several shorter jobs are
not counted together.

### Files on your computer
All ordinary folders can be uploaded from and downloaded to. Exceptions:
- **never copied either way:** key, password and sign-in data (`~/.ssh`, `~/.aws`, `~/.gnupg`,
  browser profiles, agent settings in your home folder, ...);
- **never written:** shell profiles, startup folders, editor settings, system folders, this
  server's own folder, git hooks, an existing `.git/config`, and `.claude` / `.codex` /
  `.mcp.json` anywhere;
- downloaded file names that could escape the destination folder are rejected.

Skipped files are listed in the result. The full lists are in `local_paths.py`.

### What these rules cannot do
They catch mistakes and the obvious tricks, **not a determined bypass**:
- The SSH key has no passphrase (so you are never asked again). Any program running as you,
  including an agent with a terminal, can use it directly and skip every rule above.
  **Keep approval prompts on for terminal commands**, and never share the key.
- `hpc_run` and `hpc_write_file` can change or delete anything your cluster account can.
- Many short processes, an already-running `tmux`, or plain SSH get around the login node limits.
  A Python script that calls `sbatch` from `hpc_run` isn't refused, and its job would inherit the
  60-second CPU limit.
- A job script that submits further jobs is not checked for cost.
- Whatever the agent reads from your files or the cluster is sent to your AI provider. Follow
  the HPC team's rules on which data that may include.

**Approval prompts:** keep your agent asking before it uses these tools. If you want fewer
prompts, auto-approve only the read-only ones: `hpc_guide`, `hpc_jobs`, `hpc_job_info`,
`hpc_cluster_status`, `hpc_usage`.

## What stays on your machine (never share these)
`.env` (cluster connection details), `config.json` (your username), `.venv/` and
`~/.ssh/plaksha_hpc_ed25519` (your private key) are local files. `.env` is excluded by Git. If you
pass this package on, share a clean source checkout, not your installed folder.

## Lost laptop
From another computer, log in to the cluster and delete the line ending `plaksha-hpc-mcp` from
`~/.ssh/authorized_keys`.

## Uninstall
In the `plaksha-hpc-mcp` folder:
```powershell
powershell -ExecutionPolicy Bypass -File uninstall.ps1    # macOS / Linux: bash uninstall.sh
```
This removes the key from the cluster and your computer, the `~/.ssh/config` block and the Claude
Code registration. It needs the campus network or VPN. Remove `plaksha-hpc` from any other agent's
settings, then delete this folder.

## For the HPC team (maintainers)
- **Host key:** verify the host key with the HPC administrator through a trusted channel before
  placing it in `.env`. Never disable host key checking.
- **Packages:** after editing `requirements.txt`, regenerate the lock:
  `uv pip compile requirements.txt --universal --python-version 3.10 --generate-hashes -o requirements.lock`
- **Tests:** `.venv/Scripts/python -m unittest discover -s tests` (macOS/Linux: `.venv/bin/python`).
- **Release:** publish the zip in one official place, and post its fingerprint somewhere separate
  too. Rebuild `SHA256SUMS` every time the zip is rebuilt.
- **Cluster side:** only the cluster can truly enforce limits (login node CPU limits per user,
  QOS job and credit limits). Also publish a data policy for AI agents, and make sure initial
  passwords are not predictable.
